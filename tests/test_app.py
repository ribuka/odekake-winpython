"""Tests for src/odekake/app.py: the widgets of the window and how they are wired.

The window is created but kept hidden, dialogs are replaced, and builds are replaced by a fake.
Not covered: the layout as seen, real file dialogs, and real builds.
"""

import dataclasses
import sys
import threading
import time

import pytest
from conftest import write_text
from loguru import logger

from odekake import BuildCancelled, cli, form, log

if sys.platform != "win32":
    pytest.skip("needs tkinter with a display (Windows)", allow_module_level=True)

import msvcrt
import tkinter as tk

from odekake import app

# conftest replaces log.write_log in every test, so keep the real one for the fake build
real_write_log = log.write_log

PYPROJECT = """\
[project]
name = "sample"
dynamic = ["version"]

[project.optional-dependencies]
cuda = ["x"]

[dependency-groups]
dev = ["pytest"]
gui = ["y"]

[tool.uv]
default-groups = ["dev"]
"""


class FakeExecute:
    """Stands in for cli.execute: logs a line, waits until released, and returns the given exit code.

    A cancel request ends it as cancelled, unless ignores_cancel is set (a stage that cannot be stopped).
    """

    def __init__(self):
        self.release = threading.Event()
        self.calls: list[tuple] = []
        self.code = 0
        self.ignores_cancel = False

    def _wait(self) -> None:
        deadline = time.monotonic() + 30
        while not self.release.wait(timeout=0.01) and time.monotonic() < deadline:
            if not self.ignores_cancel:
                log.check_cancelled()

    def __call__(self, args, given):
        self.calls.append((args, given))
        real_write_log("building", color="cyan")
        build = cli.Build(args, given)
        try:
            self._wait()
        except BuildCancelled as e:
            build.cancelled_by_user = True
            build.error_message = str(e)
            return 1, build
        if self.code == 0:
            build.zip_path = "D:\\out\\sample.zip"
            build.sha256 = "ABC123"
            build.result_text = "Output:\nD:\\out\\sample.zip\n\nSHA-256:\nABC123"
        else:
            build.error_message = "boom"
        return self.code, build


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    write_text(root / "pyproject.toml", PYPROJECT)
    write_text(root / "VERSION", "1.0\n")
    write_text(root / ".python-version", "3.13\n")
    return root


@pytest.fixture
def fake():
    return FakeExecute()


@pytest.fixture(scope="module")
def tk_root():
    """One Tk for all the tests: creating Tk again and again in a process can fail in Tcl
    (invalid command name "tcl_findLibrary")."""
    root = tk.Tk()
    root.withdraw()
    yield root
    root.destroy()


@pytest.fixture
def closed():
    """Records the calls that would end the process when the window is closed during a build:
    whether the build thread was still running."""
    return []


@pytest.fixture
def state_path(tmp_path):
    """Where the windows of the test remember the values of the last builds."""
    return tmp_path / "state" / "window-state.json"


@pytest.fixture
def open_window(tmp_path, project, fake, monkeypatch, tk_root, closed, state_path):
    """Opens a hidden window on the project, with groups = ["gui", "missing"] in the settings file.

    Takes more arguments of the command line. Can be called again, to open the window again.
    """
    monkeypatch.setattr(log, "_path", None)
    monkeypatch.setattr(log, "_buffer", [])
    settings_file = tmp_path / "settings.toml"
    write_text(settings_file, 'groups = ["gui", "missing"]\nprune_winpython = true\n')
    windows = []

    def open_one(*argv: str, project_root=project):
        args, given = cli.parse_arguments(
            [
                "--gui",
                "--config-path",
                str(settings_file),
                *(["--project-root", str(project_root)] if project_root else []),
                *argv,
            ]
        )
        root = tk.Toplevel(tk_root)
        root.withdraw()
        window = app.BuildWindow(
            root,
            args,
            given,
            cli.load_settings(args, given),
            str(state_path),
            execute=fake,
            on_close_during_build=lambda: closed.append(is_building(window)),
        )
        windows.append(window)
        return window

    yield open_one
    fake.release.set()
    for window in windows:
        if window.worker is not None:
            window.worker.join(timeout=30)
        if window.root.winfo_exists():
            window.root.destroy()
    logger.remove()


@pytest.fixture
def window(open_window):
    return open_window()


def is_building(window) -> bool:
    return window.worker is not None and window.worker.is_alive()


def wait_until(window, condition, timeout=10.0):
    """Runs the event loop until the condition holds."""
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        window.root.update()


def text_of(widget) -> str:
    return widget.get("1.0", "end").rstrip("\n")


def build_once(window, fake, code=0):
    fake.code = code
    window.start_build()
    fake.release.set()
    wait_until(window, lambda: not window.building)
    fake.release.clear()


def test_describes_the_project(window):
    assert (
        window.summary_label.cget("text")
        == "sample · 1.0 · Python 3.13 (.python-version)"
    )


def test_lists_the_groups_with_the_default_marker_and_checks_the_selected_ones(window):
    buttons = window.choice_buttons["groups"]
    assert {name: b.cget("text") for name, b in buttons.items()} == {
        "dev": "dev (default)",
        "gui": "gui",
    }
    variables = window.choice_variables["groups"]
    assert variables["gui"].get() is True
    assert variables["dev"].get() is False
    assert list(window.choice_buttons["extras"]) == ["cuda"]


def test_reports_the_selected_groups_the_project_lacks(window):
    assert window.missing_label.cget("text") == "Not in the project (not used): missing"


def test_the_command_follows_the_form(window):
    assert "--prune-winpython" in window.command_var.get()
    window.prune_var.set(False)
    assert "--no-prune-winpython" in window.command_var.get()
    window.choice_buttons["groups"]["dev"].invoke()
    assert "--groups dev gui" in window.command_var.get()


def test_the_command_warning_follows_the_import_name(window):
    label = window.command_warning_label
    assert label.cget("text") == ""
    window.import_var.set('a"b')
    assert (
        label.cget("text")
        == 'The command may not reproduce values with " or %: --import-name'
    )
    window.import_var.set("")
    assert label.cget("text") == ""


def test_the_exclude_warning_and_the_command_follow_the_patterns(window):
    label = window.exclude_warning_label
    assert label.cget("text") == ""
    window.exclude_text.insert("1.0", "docs/**\na,b")
    wait_until(window, lambda: label.cget("text"))
    assert (
        label.cget("text")
        == "A comma splits a pattern in two (same as --exclude a,b): a,b"
    )
    assert "--exclude docs/** a,b" in window.command_var.get()
    window.exclude_text.delete("2.0", "end")
    wait_until(window, lambda: not label.cget("text"))
    assert "--exclude docs/** --no-" in window.command_var.get()


def test_build_is_disabled_without_a_project_folder(window):
    window.project_var.set("")
    assert window.build_button.cget("state") == "disabled"


def test_disables_the_inputs_during_a_build_and_shows_its_log(window, fake):
    window.start_build()
    wait_until(window, lambda: "building" in text_of(window.log_text))
    assert window.build_button.cget("state") == "disabled"
    assert all(str(widget["state"]) == "disabled" for widget, _ in window.inputs)
    assert window.choice_buttons["groups"]["gui"].cget("state") == "disabled"
    fake.release.set()
    wait_until(window, lambda: not window.building)
    assert window.build_button.cget("state") == "normal"
    assert all(str(widget["state"]) == state for widget, state in window.inputs)


def test_builds_with_the_form_values_and_without_popups(window, fake, project):
    build_once(window, fake)
    args, given = fake.calls[0]
    assert args.project_root == str(project)
    assert args.python_version is None
    assert given["groups"] == ["gui"]
    assert given["prune_winpython"] is True
    assert given["no_popup"] is True


def test_shows_the_result_of_a_successful_build(window, fake):
    build_once(window, fake)
    assert text_of(window.result_text) == (
        "Output:\nD:\\out\\sample.zip\n\nSHA-256:\nABC123"
    )
    assert window.open_folder_button.winfo_manager() == "pack"
    assert window.copy_sha_button.winfo_manager() == "pack"
    assert window.open_log_button.winfo_manager() == ""


def test_copies_the_sha256(window, fake):
    build_once(window, fake)
    window.copy_sha_button.invoke()
    assert window.root.clipboard_get() == "ABC123"


def test_shows_the_error_of_a_failed_build(window, fake):
    build_once(window, fake, code=1)
    assert text_of(window.result_text).startswith("Failed: boom")
    assert window.open_folder_button.winfo_manager() == ""


def test_can_build_again_in_the_same_window(window, fake):
    build_once(window, fake, code=1)
    build_once(window, fake)
    assert len(fake.calls) == 2
    assert text_of(window.log_text) == "building"
    assert text_of(window.result_text).startswith("Output:")


def test_cancel_is_enabled_only_during_a_build(window, fake):
    assert window.cancel_button.cget("state") == "disabled"
    window.start_build()
    assert window.cancel_button.cget("state") == "normal"
    fake.release.set()
    wait_until(window, lambda: not window.building)
    assert window.cancel_button.cget("state") == "disabled"


def test_cancel_ends_the_build_as_cancelled(window, monkeypatch):
    """The result names the log and is not shown in red as a failure is."""
    window.start_build()
    monkeypatch.setattr(log, "_path", "D:\\logs\\sample.log")
    window.cancel_button.invoke()
    assert window.cancel_button.cget("text") == "Cancelling..."
    assert window.cancel_button.cget("state") == "disabled"
    wait_until(window, lambda: not window.building)
    assert text_of(window.result_text) == "Cancelled.\n\nLog:\nD:\\logs\\sample.log"
    assert window.result_text.tag_ranges("red") == ()
    assert window.open_log_button.winfo_manager() == "pack"
    assert window.cancel_button.cget("text") == "Cancel"
    assert window.cancel_button.cget("state") == "disabled"
    assert window.build_button.cget("state") == "normal"


def test_can_build_and_read_the_project_after_a_cancelled_build(window, fake, project):
    """The cancel request must not outlast its build: reading the project runs git commands."""
    window.start_build()
    window.cancel_button.invoke()
    wait_until(window, lambda: not window.building)
    log.check_cancelled()
    write_text(project / "VERSION", "2.0\n")
    window.refresh_project(force=True)
    assert "2.0" in window.summary_label.cget("text")
    build_once(window, fake)
    assert text_of(window.result_text).startswith("Output:")


def test_reads_a_project_changed_during_a_build_when_the_build_ends(window, tmp_path):
    """The folder field can still report an edit after Build is pressed; a cancel request must not reach its git commands."""
    other = tmp_path / "other"
    write_text(other / "pyproject.toml", '[project]\nname = "other"\nversion = "3.0"\n')
    window.start_build()
    window.project_var.set(str(other))
    window.cancel_button.invoke()
    window.refresh_project()
    assert window.summary_label.cget("text").startswith("sample")
    wait_until(window, lambda: not window.building)
    assert window.summary_label.cget("text").startswith("other · 3.0")


def test_asks_before_closing_during_a_build(window, closed, monkeypatch):
    """Closing cancels the build and ends the process only after the build thread has ended."""
    answers = iter([False, True])
    monkeypatch.setattr(app.messagebox, "askokcancel", lambda *a, **k: next(answers))
    window.start_build()
    window.close()
    assert closed == []
    log.check_cancelled()
    window.close()
    assert closed == [False]
    with pytest.raises(BuildCancelled):
        log.check_cancelled()


def test_closes_even_when_the_build_does_not_stop(window, fake, closed, monkeypatch):
    monkeypatch.setattr(app.messagebox, "askokcancel", lambda *a, **k: True)
    monkeypatch.setattr(app, "CLOSE_WAIT_SECONDS", 0.05)
    fake.ignores_cancel = True
    window.start_build()
    window.close()
    assert closed == [True]


def test_closes_without_asking_when_no_build_is_running(window, monkeypatch):
    def fail(*_args, **_kwargs):
        raise AssertionError("asked")

    monkeypatch.setattr(app.messagebox, "askokcancel", fail)
    window.close()
    assert not window.root.winfo_exists()


def project_values(**changes) -> form.ProjectValues:
    """Values of a last build that differ from the settings file in every key."""
    values = form.ProjectValues(
        groups=("dev",),
        extras=("cuda",),
        exclude=("docs/**", "tests"),
        import_name="other_name",
        python_version="3.12",
        source="remote",
        remote_ref="origin/develop",
    )
    return dataclasses.replace(values, **changes)


SETTINGS_VALUES = form.ProjectValues(
    groups=("gui",),
    extras=(),
    exclude=(),
    import_name="",
    python_version=None,
    source="worktree",
    remote_ref="origin/main",
)


def shown_values(window) -> form.ProjectValues:
    return form.project_values(window.form_values())


def is_restored(window) -> bool:
    """Whether the window says that it uses the values from the last build, with the button to reset them."""
    return window.restored_frame.winfo_manager() == "grid"


def choose_folder(window, folder) -> None:
    window.project_var.set(str(folder))
    window.refresh_project()


@pytest.fixture
def other(tmp_path):
    """Another project with the same groups and extras."""
    root = tmp_path / "other"
    write_text(root / "pyproject.toml", PYPROJECT)
    write_text(root / "VERSION", "3.0\n")
    write_text(root / ".python-version", "3.13\n")
    return root


class TestRememberedValues:
    def test_a_window_opened_again_has_the_values_of_the_last_build(
        self, open_window, fake
    ):
        first = open_window()
        assert not is_restored(first)
        first.choice_buttons["groups"]["dev"].invoke()
        first.choice_buttons["groups"]["gui"].invoke()
        first.choice_buttons["extras"]["cuda"].invoke()
        first.exclude_text.insert("1.0", "docs/**\ntests")
        first.import_var.set("other_name")
        first.python_var.set("3.12")
        first.remote_ref_var.set("origin/develop")
        first.source_var.set("remote")
        first.prune_var.set(False)
        build_once(first, fake)
        first.close()

        second = open_window()
        assert shown_values(second) == project_values()
        assert second.choice_variables["groups"]["dev"].get() is True
        assert second.choice_variables["groups"]["gui"].get() is False
        assert "--groups dev --extras cuda" in second.command_var.get()
        assert str(second.remote_combo["state"]) == "normal"
        assert is_restored(second)
        labels = [
            child.cget("text")
            for child in second.restored_frame.winfo_children()
            if isinstance(child, tk.Label)
        ]
        assert labels == ["Using the values from the last build of this project."]
        # Not a value of one project, so it comes from the settings file
        assert second.prune_var.get() is True

    def test_reset_returns_to_the_settings_and_forgets_the_values(
        self, open_window, project, other, state_path
    ):
        form.remember_project(str(state_path), str(project), project_values())
        form.remember_project(str(state_path), str(other), project_values())
        window = open_window()
        window.reset_button.invoke()
        assert shown_values(window) == SETTINGS_VALUES
        assert window.missing_label.cget("text").endswith("(not used): missing")
        assert not is_restored(window)
        state = form.read_window_state(str(state_path))
        assert list(state.projects) == [form.project_key(str(other))]
        assert shown_values(open_window()) == SETTINGS_VALUES

    def test_reset_returns_to_the_arguments_too(self, open_window, project, state_path):
        form.remember_project(str(state_path), str(project), project_values())
        window = open_window("--exclude", "a")
        window.exclude_text.delete("1.0", "end")
        window.reset_button.invoke()
        assert window.form_values().exclude == ("a",)
        assert window.form_values().groups == ("gui",)

    def test_the_arguments_take_priority_only_for_the_first_project(
        self, open_window, project, other, state_path
    ):
        form.remember_project(str(state_path), str(project), project_values())
        form.remember_project(str(state_path), str(other), project_values())
        window = open_window("--groups", "gui", "--python-version", "3.13")
        assert shown_values(window) == project_values(
            groups=("gui",), python_version="3.13"
        )
        choose_folder(window, other)
        assert shown_values(window) == project_values()

    def test_a_project_without_remembered_values_gets_the_initial_values(
        self, open_window, project, other, state_path
    ):
        """The values of the previous project must not get into another one."""
        form.remember_project(str(state_path), str(project), project_values())
        window = open_window()
        window.prune_var.set(False)
        choose_folder(window, other)
        assert shown_values(window) == SETTINGS_VALUES
        assert not is_restored(window)
        assert window.prune_var.get() is False
        choose_folder(window, project)
        assert shown_values(window) == project_values()
        assert is_restored(window)

    def test_the_first_folder_chosen_keeps_what_was_entered_before(
        self, open_window, project
    ):
        window = open_window(project_root=None)
        window.import_var.set("typed")
        choose_folder(window, project)
        assert window.import_var.get() == "typed"

    def test_a_folder_that_does_not_exist_keeps_what_was_entered(
        self, open_window, project, tmp_path, state_path
    ):
        form.remember_project(str(state_path), str(project), project_values())
        window = open_window()
        window.import_var.set("typed")
        choose_folder(window, tmp_path / "proj")
        assert window.import_var.get() == "typed"
        assert not is_restored(window)
        choose_folder(window, project)
        assert window.import_var.get() == "typed"
        assert is_restored(window)

    def test_build_reads_an_edited_folder_before_it_remembers_the_values(
        self, open_window, fake, project, other, state_path
    ):
        """Clicking Build does not take the focus from the folder field, so the edit was not read yet."""
        form.remember_project(str(state_path), str(other), project_values())
        window = open_window()
        window.project_var.set(str(other))
        build_once(window, fake)
        [(_args, given)] = fake.calls
        assert given["groups"] == ["dev"]
        state = form.read_window_state(str(state_path))
        assert state.projects == {form.project_key(str(other)): project_values()}

    def test_a_build_of_a_folder_that_does_not_exist_keeps_its_last_values(
        self, open_window, fake, tmp_path, state_path
    ):
        """Such as a project on a drive that is not connected: the form has the values of another project."""
        moved = tmp_path / "moved"
        form.remember_project(str(state_path), str(moved), project_values())
        window = open_window()
        window.project_var.set(str(moved))
        build_once(window, fake)
        state = form.read_window_state(str(state_path))
        assert state.projects == {form.project_key(str(moved)): project_values()}

    def test_reset_after_editing_the_folder_reads_it_and_forgets_nothing(
        self, open_window, project, other, state_path
    ):
        """Clicking the button does not take the focus from the folder field, so the edit was not read yet."""
        form.remember_project(str(state_path), str(project), project_values())
        form.remember_project(
            str(state_path), str(other), project_values(import_name="other")
        )
        window = open_window()
        window.project_var.set(str(other))
        window.reset_button.invoke()
        assert window.import_var.get() == "other"
        state = form.read_window_state(str(state_path))
        assert set(state.projects) == {
            form.project_key(str(project)),
            form.project_key(str(other)),
        }

    def test_a_cancelled_build_keeps_its_values(self, open_window, project, state_path):
        window = open_window()
        window.start_build()
        window.cancel_button.invoke()
        wait_until(window, lambda: not window.building)
        state = form.read_window_state(str(state_path))
        assert state.projects == {form.project_key(str(project)): SETTINGS_VALUES}

    def test_reports_the_remembered_groups_the_project_lacks(
        self, open_window, project, state_path
    ):
        values = project_values(groups=("dev", "removed"))
        form.remember_project(str(state_path), str(project), values)
        window = open_window()
        assert (
            window.missing_label.cget("text")
            == "Not in the project (not used): removed"
        )

    def test_warns_about_a_broken_state_file_until_a_build_replaces_it(
        self, open_window, fake, project, state_path
    ):
        write_text(state_path, '{"version": 2}')
        window = open_window()
        warning = "Ignored .build\\window-state.json: version is not 1"
        assert window.warning_label.cget("text") == warning
        assert shown_values(window) == SETTINGS_VALUES
        build_once(window, fake)
        assert window.warning_label.cget("text") == ""
        state = form.read_window_state(str(state_path))
        assert list(state.projects) == [form.project_key(str(project))]

    def test_gives_no_warning_before_the_first_build(self, window):
        assert window.warning_label.cget("text") == ""

    @pytest.mark.parametrize("since_opening", [True, False])
    def test_builds_even_when_the_values_cannot_be_written(
        self, open_window, fake, state_path, since_opening
    ):
        """A folder with the name of the state file cannot be replaced, there from the start or not."""
        if since_opening:
            state_path.mkdir(parents=True)
        window = open_window()
        state_path.mkdir(parents=True, exist_ok=True)
        build_once(window, fake)
        assert len(fake.calls) == 1
        line = text_of(window.log_text).split("\n")[0]
        assert line.startswith("Could not remember the values for this project: ")
        assert "yellow" in window.log_text.tag_names("1.0")

    def test_a_build_keeps_the_values_that_could_not_be_read(
        self, open_window, fake, project, state_path, monkeypatch
    ):
        """The form has the initial values then, which must not replace those of the last build."""
        monkeypatch.setattr(form, "IN_USE_WAIT_SECONDS", 0.05)
        form.remember_project(str(state_path), str(project), project_values())
        with open(state_path, "r+b") as f:
            # Windows refuses to read a locked part of a file
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            window = open_window()
        assert "Ignored .build\\window-state.json" in window.warning_label.cget("text")
        assert shown_values(window) == SETTINGS_VALUES
        build_once(window, fake)
        assert len(fake.calls) == 1
        assert "Could not remember the values" in text_of(window.log_text)
        state = form.read_window_state(str(state_path))
        assert state.projects == {form.project_key(str(project)): project_values()}

    def test_reset_works_even_when_the_values_cannot_be_forgotten(
        self, open_window, project, state_path
    ):
        form.remember_project(str(state_path), str(project), project_values())
        window = open_window()
        state_path.unlink()
        state_path.mkdir()
        window.reset_button.invoke()
        assert shown_values(window) == SETTINGS_VALUES
        assert text_of(window.log_text).startswith(
            "Could not forget the values for this project: "
        )
