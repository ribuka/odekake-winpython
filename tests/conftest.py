import os
import subprocess
import threading

import pytest

from odekake import log


@pytest.fixture(autouse=True)
def logs(monkeypatch):
    """Replaces log.write_log and returns the list of logged messages. Nothing is printed or written to a file."""
    messages: list[str] = []
    monkeypatch.setattr(
        log, "write_log", lambda message="", color=None: messages.append(message)
    )
    return messages


@pytest.fixture(autouse=True)
def no_cancel_request():
    """Withdraws a cancel request the test made: it is shared by the process and would stop later tests' commands."""
    yield
    for thread in threading.enumerate():
        if thread.name.startswith(log.THREAD_PREFIX):
            thread.join(timeout=30)
    log.reset_cancel()


@pytest.fixture
def isolated_git(tmp_path, monkeypatch):
    """Keeps the user's git settings out (such as a global excludes file) and sets an author for commits."""
    config = tmp_path / "gitconfig"
    config.write_text("[core]\n    autocrlf = false\n", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_AUTHOR_NAME", "Test")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "test@example.invalid")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "Test")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "test@example.invalid")


def write_text(path, text: str) -> None:
    """Writes UTF-8 text (no BOM, newlines as they are), creating the parent folders."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def git(root, *args) -> str:
    """Runs git in the folder root and returns its standard output without surrounding whitespace.

    A failing command raises subprocess.CalledProcessError.
    """
    # git writes paths in UTF-8, which the default encoding on Windows cannot always decode
    return subprocess.run(
        ["git", "-C", str(root), *args],
        check=True,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    ).stdout.strip()
