"""Tests for src/odekake/gui.py. No dialogs are shown; only the start folder resolution (resolve_initial_dir) is tested."""

import os
import sys

import pytest

from odekake import BuildError
from odekake.gui import _expand_environment_variables, resolve_initial_dir

# These tests pass real folders, and resolve_initial_dir accepts only Windows absolute paths
windows_only = pytest.mark.skipif(sys.platform != "win32", reason="needs Windows paths")


@pytest.mark.parametrize("value", [None, ""], ids=["None", "empty string"])
def test_returns_none_when_not_set(value, logs):
    assert resolve_initial_dir(value) is None
    assert logs == []


@windows_only
def test_returns_an_existing_folder_as_it_is(tmp_path):
    folder = tmp_path / "exists"
    folder.mkdir()
    assert resolve_initial_dir(str(folder)) == str(folder)


@windows_only
def test_normalizes_paths_that_contain_dots(tmp_path):
    folder = tmp_path / "norm"
    (folder / "sub").mkdir(parents=True)
    assert resolve_initial_dir(os.path.join(str(folder), "sub", "..", ".")) == str(
        folder
    )


@windows_only
def test_expands_environment_variables(tmp_path, monkeypatch):
    (tmp_path / "env").mkdir()
    monkeypatch.setenv("ODEKAKE_TEST_INITIAL_DIR", str(tmp_path))
    assert resolve_initial_dir(r"%ODEKAKE_TEST_INITIAL_DIR%\env") == str(
        tmp_path / "env"
    )


@windows_only
def test_warns_and_returns_none_for_a_missing_folder(tmp_path, logs):
    folder = str(tmp_path / "missing")
    assert resolve_initial_dir(folder) is None
    assert len(logs) == 1
    assert "initial_dir" in logs[0] and folder in logs[0]


@windows_only
def test_warns_and_returns_none_when_the_path_is_a_file(tmp_path, logs):
    file = tmp_path / "file.txt"
    file.write_text("x")
    assert resolve_initial_dir(str(file)) is None
    assert len(logs) == 1


@pytest.mark.parametrize(
    "value",
    ["repos", r".\repos", r"\repos", "C:repos", r"%ODEKAKE_UNDEFINED_VAR%\repos"],
)
def test_fails_on_a_relative_path(value, monkeypatch):
    monkeypatch.delenv("ODEKAKE_UNDEFINED_VAR", raising=False)
    with pytest.raises(
        BuildError, match="Setting 'initial_dir' must be an absolute path"
    ):
        resolve_initial_dir(value)


@windows_only
def test_does_not_expand_dollar_names(tmp_path, monkeypatch):
    # An administrative share such as \\server\c$ must stay as it is
    monkeypatch.setenv("ODEKAKE_TEST_DOLLAR", "expanded")
    folder = tmp_path / "$ODEKAKE_TEST_DOLLAR"
    folder.mkdir()
    assert resolve_initial_dir(str(folder)) == str(folder)


def test_expands_only_defined_percent_variables(monkeypatch):
    monkeypatch.setenv("ODEKAKE_TEST_A", "C:/a")
    monkeypatch.delenv("ODEKAKE_UNDEFINED_VAR", raising=False)
    monkeypatch.setenv("ODEKAKE_TEST_DOLLAR", "expanded")
    assert _expand_environment_variables("%ODEKAKE_TEST_A%/b") == "C:/a/b"
    assert (
        _expand_environment_variables("%ODEKAKE_UNDEFINED_VAR%/b")
        == "%ODEKAKE_UNDEFINED_VAR%/b"
    )
    assert (
        _expand_environment_variables("//server/c$/$ODEKAKE_TEST_DOLLAR")
        == "//server/c$/$ODEKAKE_TEST_DOLLAR"
    )
