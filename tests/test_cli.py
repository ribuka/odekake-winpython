"""Tests for the entry point in src/odekake/cli.py: choosing between the build, the folder dialog, and the window.

The build and the window are replaced; nothing is built and no window or popup is shown.
"""

import os
import sys

import pytest
from conftest import write_text
from loguru import logger

import odekake
from odekake import BuildCancelled, BuildError, cli, log


@pytest.fixture
def popups(monkeypatch):
    """Replaces the popup and returns the list of (text, is_error) it was called with."""
    calls: list[tuple[str, bool]] = []
    monkeypatch.setattr(
        cli.gui, "show_popup", lambda text, is_error: calls.append((text, is_error))
    )
    return calls


@pytest.fixture
def entry(tmp_path, monkeypatch, popups):
    """Replaces the build and the window, and keeps the log in a temporary folder.

    Returns the list of calls: ("build", args, given, cfg) or ("window", args, given, cfg).
    """
    calls: list[tuple] = []
    monkeypatch.setattr(log, "_path", None)
    monkeypatch.setattr(log, "_buffer", [])
    monkeypatch.setattr(cli, "LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setattr(
        cli,
        "execute",
        lambda args, given, cfg=None: (
            calls.append(("build", args, given, cfg)),
            (0, None),
        )[1],
    )
    monkeypatch.setattr(
        cli,
        "open_window",
        lambda args, given, cfg: calls.append(("window", args, given, cfg)),
    )
    yield calls
    logger.remove()


def settings_file(tmp_path, text: str) -> str:
    path = tmp_path / "config" / "settings.toml"
    write_text(path, text)
    return str(path)


@pytest.mark.parametrize(
    ("startup_ui", "argv", "expected"),
    [
        ("folder_dialog", [], ("build", None)),
        ("window", [], ("window", None)),
        ("folder_dialog", ["--project-root", "D:\\p"], ("build", "D:\\p")),
        ("window", ["--project-root", "D:\\p"], ("build", "D:\\p")),
        ("folder_dialog", ["--gui"], ("window", None)),
        ("window", ["--gui"], ("window", None)),
    ],
    ids=[
        "no arguments, folder dialog",
        "no arguments, window",
        "project root, folder dialog",
        "project root, window",
        "gui, folder dialog",
        "gui, window",
    ],
)
def test_chooses_the_build_or_the_window(startup_ui, argv, expected, entry, tmp_path):
    """Without --project-root the build shows the folder dialog; --project-root alone never opens the window."""
    config = settings_file(tmp_path, f'startup_ui = "{startup_ui}"\n')
    assert cli.main([*argv, "--config-path", config]) == 0
    assert [(kind, args.project_root) for kind, args, _given, _cfg in entry] == [
        expected
    ]


def test_the_window_starts_with_the_arguments(entry, tmp_path):
    config = settings_file(tmp_path, 'groups = ["docs"]\n')
    cli.main(
        [
            "--gui",
            "--project-root",
            "D:\\p",
            "--groups",
            "gui",
            "--python-version",
            "3.12",
            "--config-path",
            config,
        ]
    )
    [(kind, args, given, cfg)] = entry
    assert kind == "window"
    assert args.project_root == "D:\\p"
    assert args.python_version == "3.12"
    assert given == {"groups": ["gui"], "python_version": "3.12"}
    assert cfg["groups"] == ["gui"]


def test_the_folder_dialog_build_reuses_the_settings_already_read(entry, tmp_path):
    config = settings_file(tmp_path, 'groups = ["docs"]\n')
    cli.main(["--config-path", config])
    [(_kind, _args, _given, cfg)] = entry
    assert cfg is not None
    assert cfg["groups"] == ["docs"]


class TestStartupFailures:
    def test_shows_invalid_settings_in_a_popup_and_the_log_with_gui(
        self, entry, popups, tmp_path, logs
    ):
        config = settings_file(tmp_path, 'installer = "conda"\n')
        assert cli.main(["--gui", "--config-path", config]) == 1
        assert entry == []
        [(text, is_error)] = popups
        assert is_error is True
        assert "Setting 'installer' must be one of" in text
        assert len(os.listdir(tmp_path / "logs")) == 1
        assert any(
            line.startswith("Failed: Setting 'installer' must be one of")
            for line in logs
        )

    def test_shows_an_invalid_argument_in_a_popup_with_gui(self, entry, popups):
        assert cli.main(["--gui", "--no-such-option"]) == 2
        assert entry == []
        [(text, is_error)] = popups
        assert is_error is True
        assert "unrecognized arguments: --no-such-option" in text
        assert "usage: build-offline" in text

    def test_shows_a_window_that_cannot_open_in_a_popup(
        self, entry, popups, monkeypatch, tmp_path
    ):
        def fail(args, given, cfg):
            raise BuildError("no window")

        monkeypatch.setattr(cli, "open_window", fail)
        config = settings_file(tmp_path, "")
        assert cli.main(["--gui", "--config-path", config]) == 1
        assert [text.split("\n")[0] for text, _ in popups] == ["no window"]

    def test_invalid_settings_without_gui_fail_as_a_build_does(
        self, entry, popups, tmp_path
    ):
        config = settings_file(tmp_path, 'installer = "conda"\n')
        assert cli.main(["--config-path", config, "--no-popup"]) == 1
        assert entry == []
        assert popups == []


def test_open_window_explains_that_tkinter_is_missing(monkeypatch):
    monkeypatch.delitem(sys.modules, "odekake.app", raising=False)
    monkeypatch.delattr(odekake, "app", raising=False)
    monkeypatch.setitem(sys.modules, "tkinter", None)
    args, given = cli.parse_arguments([])
    cfg = cli.load_settings(args, given)
    with pytest.raises(BuildError, match="tkinter is not available in this Python"):
        cli.open_window(args, given, cfg)


def test_open_window_reports_that_tk_cannot_start(monkeypatch):
    tkinter = pytest.importorskip("tkinter")
    from odekake import app

    def fail(args, given, cfg):
        raise tkinter.TclError("Can't find a usable init.tcl")

    monkeypatch.setattr(app, "run", fail)
    args, given = cli.parse_arguments([])
    with pytest.raises(
        BuildError, match="Cannot open the window: Can't find a usable init.tcl"
    ):
        cli.open_window(args, given, cli.load_settings(args, given))


class TestExecute:
    @pytest.fixture
    def environment(self, monkeypatch):
        monkeypatch.setenv("PYTHONPATH", "D:\\elsewhere")
        monkeypatch.setattr(log, "_path", None)
        monkeypatch.setattr(log, "_buffer", [])
        seen: list[str | None] = []
        return seen

    def test_applies_the_environment_only_during_the_build(
        self, environment, monkeypatch
    ):
        monkeypatch.setattr(
            cli.Build,
            "run",
            lambda self: environment.append(os.environ.get("PYTHONPATH")),
        )
        args, given = cli.parse_arguments(["--no-popup"])
        code, build = cli.execute(args, given)
        assert (code, environment) == (0, [None])
        assert os.environ["PYTHONPATH"] == "D:\\elsewhere"
        assert isinstance(build, cli.Build)

    def test_restores_the_environment_and_reports_a_failed_build(
        self, environment, monkeypatch, tmp_path
    ):
        def fail(self):
            raise BuildError("broken")

        monkeypatch.setattr(cli.Build, "run", fail)
        monkeypatch.setattr(cli, "LOG_DIR", str(tmp_path / "logs"))
        args, given = cli.parse_arguments(["--no-popup"])
        code, build = cli.execute(args, given)
        assert code == 1
        assert build.error_message == "broken"
        assert os.environ["PYTHONPATH"] == "D:\\elsewhere"
        logger.remove()

    def test_reports_a_cancelled_build_apart_from_a_failure(
        self, environment, monkeypatch, tmp_path, logs
    ):
        """The log says that the user cancelled and where the work folder is, without a traceback."""

        def cancel(self):
            raise BuildCancelled

        work = tmp_path / "work"
        work.mkdir()
        monkeypatch.setattr(cli.Build, "run", cancel)
        monkeypatch.setattr(cli, "LOG_DIR", str(tmp_path / "logs"))
        monkeypatch.setattr(cli, "WORK_DIR", str(work))
        args, given = cli.parse_arguments(["--no-popup"])
        code, build = cli.execute(args, given)
        logger.remove()
        assert code == 1
        assert build.cancelled_by_user is True
        assert build.cancelled is False
        assert logs == [
            "",
            "Cancelled by the user.",
            f"The work folder is kept for investigation: {work}",
            f"Log: {log.log_path()}",
        ]


class TestCancel:
    @pytest.fixture
    def stages(self, monkeypatch):
        """Replaces the first stages of the build and returns the list of those that ran."""
        ran: list[str] = []
        load_settings = cli.load_settings

        def load(args, given):
            ran.append("load_settings")
            return load_settings(args, given)

        monkeypatch.setattr(cli, "load_settings", load)
        monkeypatch.setattr(
            cli, "check_target_folder", lambda root: ran.append("check_target_folder")
        )
        monkeypatch.setattr(
            cli, "prepare_source", lambda root, cfg: ran.append("prepare_source")
        )
        return ran

    @pytest.fixture
    def build(self, tmp_path):
        config = settings_file(tmp_path, "")
        return cli.Build(
            *cli.parse_arguments(
                ["--project-root", str(tmp_path), "--config-path", config]
            )
        )

    def test_a_request_before_the_build_runs_no_stage(self, stages, build):
        log.request_cancel()
        with pytest.raises(BuildCancelled):
            build.run()
        assert stages == []

    def test_a_request_during_a_stage_stops_before_the_next_one(
        self, stages, build, monkeypatch
    ):
        monkeypatch.setattr(
            cli, "check_target_folder", lambda root: log.request_cancel()
        )
        with pytest.raises(BuildCancelled):
            build.run()
        assert stages == ["load_settings"]

    def test_cancelling_the_repository_check_is_not_reported_as_no_repository(
        self, monkeypatch, tmp_path
    ):
        monkeypatch.setattr(cli.shutil, "which", lambda tool: tool)
        log.request_cancel()
        with pytest.raises(BuildCancelled):
            cli.check_target_folder(str(tmp_path))
