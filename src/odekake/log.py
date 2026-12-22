"""Logging (loguru) and running external commands, which a cancel request stops."""

import os
import subprocess
import sys
import threading
from collections.abc import Callable
from typing import Literal, overload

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

# Name of the thread that stops the running commands after request_cancel
STOP_THREAD_NAME = "stop-commands"
# Longest wait for taskkill before stopping only the command itself
_STOP_TIMEOUT_SECONDS = 10
_cancel_requested = threading.Event()
# Held while starting a command, so that a cancel request either prevents the start or sees the process
_processes_lock = threading.Lock()
_processes: set[subprocess.Popen[str]] = set()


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
    threading.Thread(
        target=_stop_running_processes, name=STOP_THREAD_NAME, daemon=True
    ).start()


def reset_cancel() -> None:
    """Withdraws the cancel request, so that commands can run again."""
    _cancel_requested.clear()


def check_cancelled() -> None:
    """Raises BuildCancelled when cancel has been requested."""
    if _cancel_requested.is_set():
        raise BuildCancelled


def _stop_running_processes() -> None:
    with _processes_lock:
        # After reset_cancel, the processes are those of the next build
        running = list(_processes) if _cancel_requested.is_set() else []
    for process in running:
        try:
            _stop_process_tree(process)
        except OSError as e:
            write_log(
                f"Cannot stop the running command (PID {process.pid}): {e}", color="red"
            )


def _stop_process_tree(process: subprocess.Popen[str]) -> None:
    if sys.platform != "win32":
        process.kill()
        return
    # Popen.kill would leave the processes the command started, such as those of uv
    failure = _run_taskkill(process.pid)
    if failure is None:
        return
    try:
        # taskkill also fails when the command has just ended by itself
        process.wait(timeout=1)
    except subprocess.TimeoutExpired:
        write_log(
            f"taskkill failed, so only the command itself is stopped (PID {process.pid}): {failure}",
            color="yellow",
        )
        process.kill()


def _run_taskkill(pid: int) -> str | None:
    """Ends the process and its descendants. Returns the reason when taskkill fails, and None otherwise."""
    try:
        result = subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            check=False,
            encoding="oem",
            errors="replace",
            timeout=_STOP_TIMEOUT_SECONDS,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        return str(e)
    if result.returncode == 0:
        return None
    return result.stderr.strip() or f"exit code {result.returncode}"


def _start_process(
    command: list[str], capture: bool, has_input: bool, env: dict[str, str] | None
) -> subprocess.Popen[str]:
    """Starts a command that request_cancel can stop. Raises BuildCancelled when already requested."""
    no_input = None if capture else subprocess.DEVNULL
    with _processes_lock:
        check_cancelled()
        process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE if has_input else no_input,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE if capture else subprocess.STDOUT,
            encoding="utf-8",
            errors="replace",
            env=env,
        )
        _processes.add(process)
    return process


def _capture_output(process: subprocess.Popen[str], input_text: str | None) -> str:
    """Waits for the process, logs its stderr, and returns its stdout."""
    try:
        stdout, stderr = process.communicate(input_text)
    except BaseException:
        # Such as Ctrl+C: do not leave the command running (same as subprocess.run)
        process.kill()
        raise
    for line in stderr.splitlines():
        write_log(line)
    return stdout


def _log_output(process: subprocess.Popen[str], input_text: str | None) -> None:
    """Logs the output of the process line by line until it ends."""
    # _start_process makes stdout a PIPE, and stdin too when there is an input, so they are not None.
    if input_text is not None:
        assert process.stdin is not None
        process.stdin.write(input_text)
        process.stdin.close()
    assert process.stdout is not None
    for line in process.stdout:
        write_log(line.rstrip("\r\n"))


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
    stdout = None
    # The output of uv, pip (PYTHONIOENCODING=utf-8), and git (core.quotepath=off) is UTF-8
    try:
        with _start_process(
            [file_path, *args], capture, input_text is not None, child_env
        ) as process:
            try:
                if capture:
                    stdout = _capture_output(process, input_text)
                else:
                    _log_output(process, input_text)
                code = process.wait()
            finally:
                with _processes_lock:
                    _processes.discard(process)
    except OSError as e:
        # Stopping a command that is still reading its input breaks the pipe
        check_cancelled()
        raise BuildError(f"Cannot run the external command: {file_path}\n{e}") from e
    check_cancelled()
    if code != 0:
        raise BuildError(
            f"External command failed (exit code {code}): {file_path} {' '.join(args)}"
        )
    return stdout
