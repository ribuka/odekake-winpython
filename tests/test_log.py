"""Tests for src/odekake/log.py. External commands are run with the Python running the tests."""

import _thread
import os
import re
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from loguru import logger

from odekake import BuildCancelled, BuildError, log

# conftest replaces log.write_log in every test, so keep the real one here
real_write_log = log.write_log


@pytest.fixture
def fresh_log(monkeypatch):
    """Resets the log state and removes the loguru handlers afterwards.

    Tests call log.start() themselves: pytest swaps sys.stderr between the setup and call phases,
    so the console handler must be added during the call to write to the captured stderr.
    """
    monkeypatch.setattr(log, "_path", None)
    monkeypatch.setattr(log, "_buffer", [])
    yield
    logger.remove()


def test_buffers_lines_until_the_log_file_is_opened_and_then_appends_to_it(
    fresh_log, tmp_path, capsys
):
    log.start()
    real_write_log("before")
    real_write_log("red {braces} <tags>", color="red")
    assert log.log_path() is None
    log.open_log_file("my-project", str(tmp_path / "logs"), "20261007T120000")
    real_write_log("after")
    logger.remove()  # closes the file

    path = tmp_path / "logs" / "20261007T120000_my-project.log"
    assert log.log_path() == str(path)
    lines = path.read_text(encoding="utf-8").splitlines()
    assert [re.sub(r"^\d\d:\d\d:\d\d ", "", line) for line in lines] == [
        "before",
        "red {braces} <tags>",
        "after",
    ]
    assert all(re.match(r"^\d\d:\d\d:\d\d ", line) for line in lines)
    assert capsys.readouterr().err.splitlines() == [
        "before",
        "red {braces} <tags>",
        "after",
    ]


def test_names_the_log_file_with_the_timestamp_only_without_a_name(fresh_log, tmp_path):
    log.start()
    log.open_log_file(None, str(tmp_path), "20261007T120000")
    assert log.log_path() == str(tmp_path / "20261007T120000.log")


class TestRun:
    def test_logs_the_command_line_and_the_output(self, logs):
        log.run(
            sys.executable,
            ["-c", "import sys; print('out'); print('err', file=sys.stderr)"],
        )
        assert logs[0].startswith(f"> {sys.executable} -c ")
        assert sorted(logs[1:]) == ["err", "out"]

    def test_returns_stdout_with_capture_and_logs_only_stderr(self, logs):
        out = log.run(
            sys.executable,
            ["-c", "import sys; print('out'); print('err', file=sys.stderr)"],
            capture=True,
        )
        assert out.splitlines() == ["out"]
        assert logs[1:] == ["err"]

    def test_passes_input_and_environment_variables(self):
        code = (
            "import os, sys; print(sys.stdin.read() + os.environ['ODEKAKE_TEST_VALUE'])"
        )
        env = {"ODEKAKE_TEST_VALUE": "!", "PYTHONIOENCODING": "utf-8"}
        out = log.run(
            sys.executable, ["-c", code], capture=True, input_text="日本語\0", env=env
        )
        assert out.rstrip("\r\n") == "日本語\0!"

    def test_fails_on_a_non_zero_exit_code(self):
        with pytest.raises(
            BuildError, match=r"^External command failed \(exit code 3\): "
        ):
            log.run(sys.executable, ["-c", "raise SystemExit(3)"])

    def test_fails_when_the_command_cannot_be_run(self, tmp_path):
        with pytest.raises(BuildError, match="^Cannot run the external command: "):
            log.run(str(tmp_path / "no-such-command"), [])


def is_running(pid: int) -> bool:
    if sys.platform == "win32":
        out = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"],
            capture_output=True,
            check=True,
        ).stdout
        return f'"{pid}"'.encode() in out
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def wait_for_line(path: Path) -> None:
    """Waits until the file has a full line, for 30 seconds at most."""
    wait_until(lambda: path.exists() and path.read_text().endswith("\n"))


def wait_until(condition: Callable[[], bool]) -> bool:
    """Waits until the condition holds, for 30 seconds at most, and returns whether it does."""
    deadline = time.monotonic() + 30
    while not condition():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.01)
    return True


def command_threads() -> list[threading.Thread]:
    return [t for t in threading.enumerate() if t.name.startswith(log.THREAD_PREFIX)]


def stop_if_running(pid: int) -> None:
    if is_running(pid):
        os.kill(pid, signal.SIGTERM)


@pytest.mark.parametrize("capture", [True, False])
def test_ctrl_c_ends_the_wait_for_a_command_that_ignores_it(capture, tmp_path):
    """The command would run for 60 seconds; KeyboardInterrupt does not wait for it, and it is not left running."""
    pid_file = tmp_path / "pid.txt"
    code = (
        "import os, sys, time; print(os.getpid(), file=open(sys.argv[1], 'w'), flush=True); "
        "time.sleep(60)"
    )

    def interrupt() -> None:
        wait_for_line(pid_file)
        _thread.interrupt_main()

    thread = threading.Thread(target=interrupt)
    thread.start()
    start = time.monotonic()
    try:
        with pytest.raises(KeyboardInterrupt):
            log.run(sys.executable, ["-c", code, str(pid_file)], capture=capture)
        assert time.monotonic() - start < 10
        assert wait_until(lambda: not is_running(int(pid_file.read_text())))
        assert time.monotonic() - start < 20
    finally:
        thread.join()
        stop_if_running(int(pid_file.read_text()))


def test_reads_large_output_and_input_with_capture(logs):
    """Each is larger than a pipe and than one read, so they must be handled at the same time."""
    code = (
        "import sys; sys.stderr.write('e' * 300_000 + '\\n'); "
        "data = sys.stdin.read(); sys.stdout.write(data + 'end')"
    )
    text = "0123456789" * 30_000
    out = log.run(sys.executable, ["-c", code], capture=True, input_text=text)
    assert out == text + "end"
    assert logs[1:] == ["e" * 300_000]


class TestCancel:
    @pytest.fixture
    def cancel_when_written(self):
        """Returns a function that requests cancel from another thread once the file has a full line
        and the given condition holds."""
        threads: list[threading.Thread] = []

        def cancel(path: Path, ready: Callable[[], bool]) -> None:
            wait_for_line(path)
            wait_until(ready)
            log.request_cancel()

        def start(path: Path, ready: Callable[[], bool] = lambda: True) -> None:
            thread = threading.Thread(target=cancel, args=(path, ready))
            threads.append(thread)
            thread.start()

        yield start
        for thread in threads:
            thread.join()

    @pytest.mark.parametrize("capture", [True, False])
    def test_stops_the_running_command(self, capture, cancel_when_written, tmp_path):
        """The command would run for 60 seconds; the request ends it and run raises BuildCancelled."""
        pid_file = tmp_path / "pid.txt"
        code = (
            "import os, sys, time; print(os.getpid(), file=open(sys.argv[1], 'w'), flush=True); "
            "time.sleep(60)"
        )
        cancel_when_written(pid_file)
        start = time.monotonic()
        with pytest.raises(BuildCancelled, match=r"^Cancelled by the user\.$"):
            log.run(sys.executable, ["-c", code, str(pid_file)], capture=capture)
        assert time.monotonic() - start < 10
        assert not is_running(int(pid_file.read_text()))

    @pytest.mark.skipif(sys.platform != "win32", reason="taskkill is on Windows only")
    def test_stops_the_descendants_of_the_command(self, cancel_when_written, tmp_path):
        """Uses the base Python: the python.exe of a venv may itself end its children with it."""
        python = os.path.join(sys.base_prefix, "python.exe")
        pid_file = tmp_path / "pid.txt"
        code = (
            "import subprocess, sys; "
            "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], "
            "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); "
            "print(p.pid, file=open(sys.argv[1], 'w'), flush=True); p.wait()"
        )
        cancel_when_written(pid_file)
        with pytest.raises(BuildCancelled):
            log.run(python, ["-c", code, str(pid_file)])
        # run returns when the command has ended, which can be just before its child has
        pid = int(pid_file.read_text())
        deadline = time.monotonic() + 10
        while is_running(pid):
            assert time.monotonic() < deadline, "the descendant is still running"

    @pytest.fixture
    def fake_taskkill(self, monkeypatch):
        """Returns a function that replaces taskkill, given its time limit; other commands still run."""
        real_run = subprocess.run

        def replace(taskkill: Callable[[float], subprocess.CompletedProcess]) -> None:
            def run(command, **kwargs):
                if command[0] == "taskkill":
                    return taskkill(kwargs["timeout"])
                return real_run(command, **kwargs)

            monkeypatch.setattr(log.subprocess, "run", run)

        return replace

    @pytest.mark.skipif(sys.platform != "win32", reason="taskkill is on Windows only")
    def test_stops_the_command_itself_when_taskkill_fails(
        self, cancel_when_written, fake_taskkill, tmp_path, logs
    ):
        """The command is still running after taskkill failed; the reason is logged."""
        fake_taskkill(
            lambda _timeout: subprocess.CompletedProcess(
                [], 1, "", "ERROR: Access is denied."
            )
        )
        pid_file = tmp_path / "pid.txt"
        code = (
            "import os, sys, time; print(os.getpid(), file=open(sys.argv[1], 'w'), flush=True); "
            "time.sleep(60)"
        )
        cancel_when_written(pid_file)
        with pytest.raises(BuildCancelled):
            log.run(
                os.path.join(sys.base_prefix, "python.exe"), ["-c", code, str(pid_file)]
            )
        pid = int(pid_file.read_text())
        assert not is_running(pid)
        assert logs[1:] == [
            (
                f"taskkill failed, so only the command itself is stopped (PID {pid}): "
                "ERROR: Access is denied."
            )
        ]

    @pytest.mark.skipif(sys.platform != "win32", reason="taskkill is on Windows only")
    @pytest.mark.parametrize("capture", [True, False])
    @pytest.mark.parametrize("parent_ends_first", [True, False])
    def test_ends_even_when_a_descendant_keeps_the_output_open(
        self,
        capture,
        parent_ends_first,
        cancel_when_written,
        fake_taskkill,
        tmp_path,
        logs,
    ):
        """A descendant that inherited the output and cannot be stopped does not keep run waiting; the reason is logged.

        Its output is no longer read then: it writes without end here, and would fill the memory.
        """
        fake_taskkill(
            lambda _timeout: subprocess.CompletedProcess(
                [], 1, "", "ERROR: Access is denied."
            )
        )
        pid_file = tmp_path / "pid.txt"
        code = (
            "import os, subprocess, sys; "
            "p = subprocess.Popen([sys.executable, '-c', sys.argv[2]]); "
            "print(os.getpid(), p.pid, file=open(sys.argv[1], 'w'), flush=True); "
            + ("" if parent_ends_first else "p.wait()")
        )
        # Ends by itself after about a minute, or when its output is closed
        descendant = (
            "import time\n"
            "for _ in range(6000): print('x' * 10000, flush=True); time.sleep(0.01)"
        )

        def pids() -> list[int]:
            return [int(pid) for pid in pid_file.read_text().split()]

        cancel_when_written(
            pid_file, lambda: not parent_ends_first or not is_running(pids()[0])
        )
        start = time.monotonic()
        try:
            with pytest.raises(BuildCancelled):
                log.run(
                    os.path.join(sys.base_prefix, "python.exe"),
                    ["-c", code, str(pid_file), descendant],
                    capture=capture,
                )
            assert time.monotonic() - start < 10
            assert wait_until(lambda: not command_threads())
            assert re.match(
                r"Processes started by the command may still be running \(PID \d+\): "
                r"ERROR: Access is denied\.$",
                logs[-1],
            )
        finally:
            stop_if_running(pids()[1])

    @pytest.mark.skipif(sys.platform != "win32", reason="taskkill is on Windows only")
    def test_stops_the_command_within_the_wait_of_the_window_when_taskkill_hangs(
        self, cancel_when_written, fake_taskkill, tmp_path
    ):
        """The time limit given to taskkill leaves time for the other way to stop the command."""
        app = pytest.importorskip("odekake.app")
        timeouts: list[float] = []

        def hang(timeout: float):
            timeouts.append(timeout)
            raise subprocess.TimeoutExpired("taskkill", timeout)

        fake_taskkill(hang)
        started = tmp_path / "started.txt"
        code = (
            "import sys, time; print('started', file=open(sys.argv[1], 'w'), flush=True); "
            "time.sleep(60)"
        )
        cancel_when_written(started)
        start = time.monotonic()
        with pytest.raises(BuildCancelled):
            log.run(
                os.path.join(sys.base_prefix, "python.exe"), ["-c", code, str(started)]
            )
        elapsed = time.monotonic() - start
        assert len(timeouts) == 1
        assert timeouts[0] + elapsed < app.CLOSE_WAIT_SECONDS

    @pytest.mark.skipif(sys.platform != "win32", reason="taskkill is on Windows only")
    def test_a_request_does_not_wait_for_taskkill(self, fake_taskkill, tmp_path):
        """The window makes the request in the thread that draws it."""
        entered, release = threading.Event(), threading.Event()
        finished: list[bool] = []

        def taskkill(_timeout: float):
            entered.set()
            finished.append(release.wait(timeout=30))
            return subprocess.CompletedProcess([], 1, "", "slow")

        fake_taskkill(taskkill)
        requested_while_running: list[bool] = []

        def request() -> None:
            wait_for_line(started)
            log.request_cancel()
            entered.wait(timeout=30)
            requested_while_running.append(finished == [])
            release.set()

        started = tmp_path / "started.txt"
        code = (
            "import sys, time; print('started', file=open(sys.argv[1], 'w'), flush=True); "
            "time.sleep(60)"
        )
        thread = threading.Thread(target=request)
        thread.start()
        with pytest.raises(BuildCancelled):
            log.run(
                os.path.join(sys.base_prefix, "python.exe"), ["-c", code, str(started)]
            )
        thread.join()
        assert requested_while_running == [True]

    def test_stops_logging_the_captured_stderr_when_the_wait_is_given_up(
        self, monkeypatch
    ):
        """Logging a line takes longer than the wait here; the lines after it would go to the next build's log."""
        lines: list[str] = []

        def write_log(message="", color=None):
            lines.append(message)
            if message == "first":
                log.request_cancel()
                stopping = f"{log.THREAD_PREFIX}-stop"
                wait_until(lambda: stopping not in [t.name for t in command_threads()])

        monkeypatch.setattr(log, "write_log", write_log)
        code = "import sys; print('first\\nsecond', file=sys.stderr)"
        with pytest.raises(BuildCancelled):
            log.run(sys.executable, ["-c", code], capture=True)
        assert wait_until(lambda: not command_threads())
        assert "first" in lines
        assert "second" not in lines

    def test_stops_a_command_that_is_still_reading_its_input(
        self, cancel_when_written, tmp_path
    ):
        """The input is larger than the pipe, so writing it fails when the command is stopped."""
        started = tmp_path / "started.txt"
        code = (
            "import sys, time; print('started', file=open(sys.argv[1], 'w'), flush=True); "
            "time.sleep(60)"
        )
        cancel_when_written(started)
        with pytest.raises(BuildCancelled):
            log.run(
                sys.executable,
                ["-c", code, str(started)],
                input_text="x" * 10_000_000,
            )

    @pytest.mark.parametrize("capture", [True, False])
    def test_does_not_start_a_command_after_the_request(self, capture, tmp_path, logs):
        started = tmp_path / "started.txt"
        log.request_cancel()
        with pytest.raises(BuildCancelled):
            log.run(
                sys.executable,
                ["-c", "import sys; open(sys.argv[1], 'w')", str(started)],
                capture=capture,
            )
        assert not started.exists()
        assert logs == []

    def test_runs_commands_again_after_the_reset(self):
        log.request_cancel()
        log.reset_cancel()
        log.check_cancelled()
        out = log.run(sys.executable, ["-c", "print('out')"], capture=True)
        assert out.splitlines() == ["out"]


def test_start_forgets_the_log_file_and_lines_of_the_previous_run(fresh_log, tmp_path):
    log.start()
    real_write_log("first run")
    log.open_log_file("first", str(tmp_path), "20261220T100000")
    log.start()
    assert log.log_path() is None
    real_write_log("second run")
    log.open_log_file("second", str(tmp_path), "20261220T100100")
    logger.remove()  # closes the files
    first = (tmp_path / "20261220T100000_first.log").read_text(encoding="utf-8")
    second = (tmp_path / "20261220T100100_second.log").read_text(encoding="utf-8")
    assert "second run" not in first
    assert "first run" not in second
    assert "second run" in second


def test_start_works_without_a_console(fresh_log, monkeypatch, tmp_path):
    """Under pythonw, sys.stderr is None."""
    monkeypatch.setattr(sys, "stderr", None)
    log.start()
    real_write_log("no console")
    log.open_log_file(None, str(tmp_path), "20261220T100000")
    logger.remove()
    assert "no console" in (tmp_path / "20261220T100000.log").read_text(
        encoding="utf-8"
    )


def test_start_passes_each_line_and_its_color_to_the_callback(fresh_log):
    lines: list[tuple[str, str | None]] = []
    log.start(on_line=lambda message, color: lines.append((message, color)))
    real_write_log("plain")
    real_write_log("red {braces} <tags>", color="red")
    assert lines == [("plain", None), ("red {braces} <tags>", "red")]
