"""Logging (loguru) and running external commands, which a cancel request stops."""

import errno
import os
import subprocess
import sys
import threading
from collections.abc import Callable
from functools import partial
from typing import IO, Literal, overload

from loguru import logger

from odekake import BuildCancelled, BuildError

# loguru color tags used by write_log(color=...)
_COLOR_TAGS = {
    "red": "red",
    "green": "green",
    "yellow": "yellow",
    "cyan": "cyan",
    "gray": "light-black",
}
_FILE_FORMAT = "{time:HH:mm:ss} {message}"

# The log file name needs <name>, so lines are buffered in memory until pyproject is read.
_buffer: list[str] = []
_buffer_sink_id: int | None = None
_path: str | None = None

# Prefix of the names of the threads that read the output of the commands and stop them
THREAD_PREFIX = "odekake-command"
# Longest waits for taskkill, and then (also after Ctrl+C) for the output to end. Together they must stay below
# app.CLOSE_WAIT_SECONDS, or closing the window would end the process before the command is stopped.
_TASKKILL_TIMEOUT_SECONDS = 5
_OUTPUT_END_SECONDS = 2
# How often run looks for Ctrl+C: on Windows, Python does not deliver it during a wait without a time limit
_INTERRUPT_POLL_SECONDS = 0.1
# Most characters read at a time, so that reading stops soon after abandon. Longer log lines are split.
_READ_CHARS = 64 * 1024
_cancel_requested = threading.Event()
# Held while starting a command, so that a cancel request either prevents the start or sees the command
_commands_lock = threading.Lock()
_commands: "set[_Command]" = set()


def _console_format(record) -> str:
    # Only the format string is parsed for color tags, never the message itself
    tag = _COLOR_TAGS.get(record["extra"].get("color"))
    return f"<{tag}>{{message}}</{tag}>\n" if tag else "{message}\n"


def start(on_line: Callable[[str, str | None], None] | None = None) -> None:
    """Sets up loguru for one run, forgetting the log file and buffered lines of an earlier run.

    Parameters
    ----------
    on_line
        Called with each line and its color (see write_log), such as to show the log in a window.
        It may be called from any thread.

    Notes
    -----
    Logs to the console (stderr) when there is one: under pythonw, sys.stderr is None.
    Lines are buffered in memory until open_log_file writes them to the log file.
    """
    global _buffer_sink_id, _path
    logger.remove()
    _path = None
    _buffer.clear()
    if sys.stderr is not None:
        # Colors only on a console. loguru's own detection colors redirected output too on Windows.
        logger.add(
            sys.stderr,
            format=_console_format,
            level="INFO",
            colorize=sys.stderr.isatty(),
        )
    if on_line is not None:
        callback = on_line
        logger.add(
            lambda message: callback(
                message.record["message"], message.record["extra"].get("color")
            ),
            format="{message}",
            level="INFO",
        )
    _buffer_sink_id = logger.add(_buffer.append, format=_FILE_FORMAT, level="INFO")


def log_path() -> str | None:
    return _path


def write_log(message: str = "", color: str | None = None) -> None:
    logger.bind(color=color).info(message)


def write_step(message: str) -> None:
    write_log()
    write_log(f"== {message}", color="cyan")


def open_log_file(name: str | None, log_dir: str, timestamp: str) -> None:
    """Writes the buffered lines to <log_dir>\\<timestamp>_<name>.log and logs to that file from then on."""
    global _path, _buffer_sink_id
    os.makedirs(log_dir, exist_ok=True)
    file_name = f"{timestamp}_{name}.log" if name else f"{timestamp}.log"
    _path = os.path.join(log_dir, file_name)
    with open(_path, "a", encoding="utf-8") as f:
        f.writelines(_buffer)
    _buffer.clear()
    if _buffer_sink_id is not None:
        logger.remove(_buffer_sink_id)
        _buffer_sink_id = None
    logger.add(_path, format=_FILE_FORMAT, level="INFO", encoding="utf-8")


def request_cancel() -> None:
    """Cancels the running build: stops the running commands with their descendants (see run).

    The request stays until reset_cancel. It can be called from any thread, and returns without waiting
    for the commands to end, so that the window stays responsive.
    """
    _cancel_requested.set()
    _start_thread(_stop_running_commands, "stop")


def reset_cancel() -> None:
    """Withdraws the cancel request, so that commands can run again."""
    _cancel_requested.clear()


def check_cancelled() -> None:
    """Raises BuildCancelled when cancel has been requested."""
    if _cancel_requested.is_set():
        raise BuildCancelled


class _Command:
    """A running command, whose output is read in a thread of its own.

    A descendant that cannot be stopped keeps the output open, so run waits for finished instead of
    the end of the output: it is set when the command and its output have ended, or by abandon.
    """

    def __init__(
        self, process: subprocess.Popen[str], capture: bool, input_text: str | None
    ):
        self.process = process
        self.capture = capture
        self.input_text = input_text
        self.finished = threading.Event()
        self.abandoned = False
        # Set by read_output: the output with capture, and the error that ended the reading
        self.stdout: str | None = None
        self.error: Exception | None = None

    def abandon(self) -> None:
        """Ends the wait of run, and stops reading the output: a process left running could write it forever."""
        self.abandoned = True
        self.finished.set()

    def read_output(self) -> None:
        """Passes the input, reads the output to its end, and waits for the command to end."""
        try:
            with self.process:
                if self.capture:
                    self._capture_output()
                else:
                    self._log_output()
        except OSError as e:
            self.error = e
        except Exception as e:
            self.error = e
            raise
        finally:
            self.finished.set()

    # _start_command makes the streams used below PIPEs, so they are not None.

    def _capture_output(self) -> None:
        assert self.process.stdout is not None
        assert self.process.stderr is not None
        stdout: list[str] = []
        stderr: list[str] = []
        # Both are read at the same time: the command would wait when the pipe of one is full
        readers = [
            _start_thread(partial(self._collect, stream, chunks), "capture")
            for stream, chunks in (
                (self.process.stdout, stdout),
                (self.process.stderr, stderr),
            )
        ]
        self._write_input()
        for reader in readers:
            reader.join()
        self.stdout = "".join(stdout)
        for line in "".join(stderr).splitlines():
            self._log_line(line)

    def _collect(self, stream: IO[str], chunks: list[str]) -> None:
        # Closing the stream makes a process that is left running fail to write instead of waiting forever
        with stream:
            while not self.abandoned and (chunk := stream.read(_READ_CHARS)):
                chunks.append(chunk)

    def _log_output(self) -> None:
        self._write_input()
        assert self.process.stdout is not None
        while line := self.process.stdout.readline(_READ_CHARS):
            if self.abandoned:
                return
            self._log_line(line.rstrip("\r\n"))

    def _log_line(self, line: str) -> None:
        # After abandon, the log may already be that of the next build
        if not self.abandoned:
            write_log(line)

    def _write_input(self) -> None:
        if self.input_text is None:
            return
        assert self.process.stdin is not None
        try:
            with self.process.stdin as stdin:
                stdin.write(self.input_text)
        except OSError as e:
            # The command ended without reading all of it (EINVAL on Windows); its exit code tells the result
            if not isinstance(e, BrokenPipeError) and e.errno != errno.EINVAL:
                raise


def _start_thread(target: Callable[[], None], name: str) -> threading.Thread:
    thread = threading.Thread(
        target=target, name=f"{THREAD_PREFIX}-{name}", daemon=True
    )
    thread.start()
    return thread


def _stop_running_commands() -> None:
    with _commands_lock:
        # After reset_cancel, the commands are those of the next build
        running = list(_commands) if _cancel_requested.is_set() else []
    for command in running:
        _stop_command(command)


def _stop_command(command: _Command) -> None:
    """Stops the command with its descendants, and ends the wait of run even when some cannot be stopped."""
    process = command.process
    failure = _kill_tree(process)
    # taskkill also fails when the command has just ended by itself
    if failure is not None and process.poll() is None:
        write_log(
            f"taskkill failed, so only the command itself is stopped (PID {process.pid}): {failure}",
            color="yellow",
        )
        try:
            process.kill()
        except OSError as e:
            write_log(f"Cannot stop the command (PID {process.pid}): {e}", color="red")
    if not command.finished.wait(timeout=_OUTPUT_END_SECONDS):
        write_log(
            f"Processes started by the command may still be running (PID {process.pid}): "
            f"{failure or 'the output is still open'}",
            color="yellow",
        )
        command.abandon()


def _kill_tree(process: subprocess.Popen[str]) -> str | None:
    """Ends the process and its descendants. Returns the reason when taskkill fails, and None otherwise."""
    if sys.platform != "win32":
        process.kill()
        return None
    # Popen.kill would leave the processes the command started, such as those of uv
    try:
        result = subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            check=False,
            encoding="oem",
            errors="replace",
            timeout=_TASKKILL_TIMEOUT_SECONDS,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        return str(e)
    if result.returncode == 0:
        return None
    return result.stderr.strip() or f"exit code {result.returncode}"


def _start_command(
    args: list[str], capture: bool, input_text: str | None, env: dict[str, str] | None
) -> _Command:
    """Starts a command that request_cancel can stop. Raises BuildCancelled when already requested."""
    no_input = None if capture else subprocess.DEVNULL
    with _commands_lock:
        check_cancelled()
        process = subprocess.Popen(
            args,
            stdin=no_input if input_text is None else subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE if capture else subprocess.STDOUT,
            encoding="utf-8",
            errors="replace",
            env=env,
        )
        command = _Command(process, capture, input_text)
        _commands.add(command)
    _start_thread(command.read_output, "output")
    return command


def _wait_for(command: _Command) -> None:
    """Waits until the command has finished or is abandoned. Raises the error that ended the reading."""
    try:
        while not command.finished.wait(timeout=_INTERRUPT_POLL_SECONDS):
            pass
    except KeyboardInterrupt:
        # The command gets Ctrl+C too. Let it end by itself first, and do not leave one that ignores it running.
        try:
            command.finished.wait(timeout=_OUTPUT_END_SECONDS)
        finally:
            command.process.kill()
            command.abandon()
        raise
    finally:
        with _commands_lock:
            _commands.discard(command)
    if command.error is not None:
        raise command.error


@overload
def run(
    file_path: str,
    args: list[str],
    capture: Literal[False] = False,
    input_text: str | None = None,
    env: dict[str, str] | None = None,
) -> None: ...


@overload
def run(
    file_path: str,
    args: list[str],
    capture: Literal[True],
    input_text: str | None = None,
    env: dict[str, str] | None = None,
) -> str: ...


def run(
    file_path: str,
    args: list[str],
    capture: bool = False,
    input_text: str | None = None,
    env: dict[str, str] | None = None,
) -> str | None:
    """Runs an external command (without a shell) and writes stdout and stderr to the log.

    Raises BuildError if the exit code is not 0.
    Raises BuildCancelled if cancel is requested before or while it runs, whatever the exit code.
    With capture, returns stdout instead of logging it (stderr is still logged).
    input_text is passed to standard input.
    env is added to the current environment for this call only.
    """
    check_cancelled()
    write_log(f"> {file_path} {' '.join(args)}", color="gray")
    child_env = {**os.environ, **env} if env else None
    # The output of uv, pip (PYTHONIOENCODING=utf-8), and git (core.quotepath=off) is UTF-8
    try:
        command = _start_command([file_path, *args], capture, input_text, child_env)
        _wait_for(command)
    except OSError as e:
        check_cancelled()
        raise BuildError(f"Cannot run the external command: {file_path}\n{e}") from e
    check_cancelled()
    code = command.process.returncode
    if code != 0:
        raise BuildError(
            f"External command failed (exit code {code}): {file_path} {' '.join(args)}"
        )
    return command.stdout
