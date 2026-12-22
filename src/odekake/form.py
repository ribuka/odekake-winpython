"""The logic of the window (odekake.app) that does not need tkinter.

Reads the summary of the target project, lists the remote branches, turns the values of the form
into the arguments of a build and into the equivalent command line, and remembers the values of the
last build of each project. Tested on any OS.
"""

import argparse
import contextlib
import dataclasses
import json
import os
import sys
import time
import tomllib
from collections.abc import Callable, Collection, Generator
from dataclasses import dataclass, field
from typing import TypeVar

from odekake import BuildError, cli, log, project, settings

T = TypeVar("T")

AUTO = "Auto"

# The settings the form passes to every build, in the order of the command line.
# python_version goes in the arguments instead (see FormValues.python_version), and the window
# does not use no_popup (always on), initial_dir, or startup_ui.
FORM_SETTING_KEYS = (
    "source",
    "remote_ref",
    "output_dir",
    "groups",
    "extras",
    "exclude",
    "include_export_ignored",
    "prune_winpython",
    "import_name",
    "installer",
    "winpython_archive_format",
    "virus_scan",
)

# Characters that make cmd.exe read an argument differently unless it is quoted
_CMD_SPECIAL = set("&|<>^()")
# Characters that quote_argument does not escape, so that the command may give another value
_CMD_NOT_REPRODUCED = '"%'


@dataclass(frozen=True)
class FormValues:
    """The values of the form.

    python_version is None for Auto. groups and extras hold only the names the project has.
    """

    project_root: str
    source: str
    remote_ref: str
    output_dir: str
    groups: tuple[str, ...]
    extras: tuple[str, ...]
    exclude: tuple[str, ...]
    include_export_ignored: bool
    prune_winpython: bool
    import_name: str
    installer: str
    winpython_archive_format: str
    virus_scan: bool
    python_version: str | None


@dataclass(frozen=True)
class ProjectValues:
    """The values of the form that belong to one project, which the window remembers for each project.

    The fields have the names of FormValues and of the settings. groups and extras may name what the
    project does not have (see visible_choices).
    """

    groups: tuple[str, ...]
    extras: tuple[str, ...]
    exclude: tuple[str, ...]
    import_name: str
    python_version: str | None
    source: str
    remote_ref: str


PROJECT_VALUE_KEYS = tuple(f.name for f in dataclasses.fields(ProjectValues))


@dataclass(frozen=True)
class InitialValues:
    """What the window starts with: the form values, the selected groups and extras, and warnings.

    The selections may name groups the project does not have (see visible_choices).
    """

    values: FormValues
    groups: frozenset[str]
    extras: frozenset[str]
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class ProjectSummary:
    """What the window shows about the target project.

    description is a line such as "myproject 1.2.0 · Python 3.13 (.python-version)", with what could be read.
    python is the version Auto uses, such as "3.13 (.python-version)", or "" when it cannot be decided.
    """

    description: str = ""
    python: str = ""
    warnings: tuple[str, ...] = ()
    choices: project.DependencyChoices = field(
        default_factory=lambda: project.DependencyChoices((), (), frozenset())
    )


def _supported_python(
    version: str | None, origin: str
) -> tuple[str | None, tuple[str, ...]]:
    """Returns the minor version the form can select, or None (Auto), with a warning when it is not supported."""
    if not version:
        return None, ()
    minor = project.minor_of(version)
    if minor in cli.WINPYTHON_TABLE:
        return minor, ()
    return None, (f"Python {version} from {origin} is not supported; using {AUTO}",)


def initial_values(args: argparse.Namespace, cfg: settings.Settings) -> InitialValues:
    """Takes the initial form values from the arguments and the effective settings.

    Parameters
    ----------
    args
        The parsed arguments; project_root and python_version are read.
    cfg
        The effective settings (settings files and arguments).
    """
    python_version, warnings = _supported_python(
        args.python_version, "--python-version"
    )
    values = FormValues(
        project_root=args.project_root or "",
        source=cfg["source"],
        remote_ref=cfg["remote_ref"],
        output_dir=cfg["output_dir"] or "",
        groups=(),
        extras=(),
        exclude=tuple(cfg["exclude"]),
        include_export_ignored=cfg["include_export_ignored"],
        prune_winpython=cfg["prune_winpython"],
        import_name=cfg["import_name"] or "",
        installer=cfg["installer"],
        winpython_archive_format=cfg["winpython_archive_format"],
        virus_scan=cfg["virus_scan"],
        python_version=python_version,
    )
    return InitialValues(
        values, frozenset(cfg["groups"]), frozenset(cfg["extras"]), warnings
    )


def visible_choices(
    available: tuple[str, ...], selected: frozenset[str]
) -> tuple[list[tuple[str, bool]], list[str]]:
    """Returns the names to show with whether each is checked, and the selected names the project lacks.

    Only the names the project has are shown and passed to the build; the others are reported.
    """
    shown = [(name, name in selected) for name in available]
    missing = sorted(selected - set(available))
    return shown, missing


def parse_exclude(text: str) -> tuple[str, ...]:
    """Takes one pattern per line, without the surrounding spaces, ignoring empty lines."""
    return tuple(line.strip() for line in text.splitlines() if line.strip())


# ---------------------------------------------------------------------------
# Reading the target project
# ---------------------------------------------------------------------------


def _read_worktree_file(root: str) -> Callable[[str], str | None]:
    def read(name: str) -> str | None:
        path = os.path.join(root, name)
        if not os.path.isfile(path):
            return None
        with open(path, encoding="utf-8-sig") as f:
            return f.read()

    return read


def _ref_reader(root: str, remote_ref: str) -> Callable[[str], str | None]:
    """Returns a reader of the files at the top of refs/remotes/<remote_ref>, as last fetched.

    Raises BuildError (with the reason for the window) when the ref cannot be used.
    """
    try:
        prefix = log.run(
            "git", ["-C", root, "rev-parse", "--show-prefix"], capture=True
        ).strip()
    except BuildError as e:
        raise BuildError(f"cannot read {remote_ref} (not a git repository)") from e
    if prefix:
        raise BuildError("source remote needs the top-level folder of the repository")
    ref = f"refs/remotes/{remote_ref}"
    try:
        names = log.run(
            "git", ["-C", root, "ls-tree", "--name-only", ref], capture=True
        ).splitlines()
    except BuildError as e:
        raise BuildError(
            f"cannot read {remote_ref} (fetch it first, or check the name)"
        ) from e

    def read(name: str) -> str | None:
        if name not in names:
            return None
        text = log.run("git", ["-C", root, "show", f"{ref}:{name}"], capture=True)
        return text.removeprefix("﻿")

    return read


PROJECT_FILES = ("pyproject.toml", "VERSION", ".python-version")


def _read_files(read: Callable[[str], str | None]) -> dict[str, str | None]:
    return {name: read(name) for name in PROJECT_FILES}


def _read_project_files(
    root: str, source: str, remote_ref: str
) -> tuple[dict[str, str | None], str, list[str]]:
    """Reads PROJECT_FILES (None for a missing file) and returns them, the note for the description, and warnings.

    For source remote, reads the last fetched ref. When it cannot be read or has no pyproject.toml,
    reads the working tree instead with the reason as a warning. A missing VERSION or .python-version
    in the ref is not a reason: reading those from the working tree would mix the two sources.
    """
    if source == "remote":
        try:
            files = _read_files(_ref_reader(root, remote_ref))
            if files["pyproject.toml"] is None:
                raise BuildError(f"pyproject.toml not found in {remote_ref}")
            return files, f" (as of the last fetch of {remote_ref})", []
        except BuildError as e:
            warning = f"Showing the working tree: {e}"
            return _read_files(_read_worktree_file(root)), "", [warning]
    return _read_files(_read_worktree_file(root)), "", []


def _parse_toml(text: str) -> dict:
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise BuildError(f"Cannot read pyproject.toml as TOML: {e}") from e


def read_project_summary(
    root: str, source: str, remote_ref: str, python_setting: str | None
) -> ProjectSummary:
    """Reads what the window shows about the project, from the working tree or the last fetched remote branch.

    Parameters
    ----------
    root
        The target project folder ("" when not chosen yet).
    source, remote_ref
        As the settings. For "remote", the files are read from refs/remotes/<remote_ref> as last fetched;
        when that cannot be read or has no pyproject.toml, from the working tree with a warning.
    python_setting
        python_version of the settings files, used when there is no .python-version (same as the build).
    """
    if not root:
        return ProjectSummary()
    if not os.path.isdir(root):
        return ProjectSummary(warnings=(f"Folder not found: {root}",))
    files, note, warnings = _read_project_files(root, source, remote_ref)
    pyproject_text = files["pyproject.toml"]
    if pyproject_text is None:
        return ProjectSummary(warnings=(*warnings, "pyproject.toml not found"))
    try:
        data = _parse_toml(pyproject_text)
    except BuildError as e:
        return ProjectSummary(warnings=(*warnings, str(e)))

    pyproject = project.parse_pyproject(data)
    parts = []
    if pyproject["name"]:
        parts.append(pyproject["name"])
    else:
        warnings.append("pyproject.toml has no name in [project].")
    try:
        parts.append(
            project.decide_project_version(pyproject, files["VERSION"], "VERSION")
        )
    except BuildError as e:
        warnings.append(str(e))
    python = ""
    python_version_text = files[".python-version"]
    try:
        minor, source_name, _raw = project.decide_python_minor(
            None,
            project.first_python_version(python_version_text or ""),
            python_setting,
        )
        python = f"{minor} ({source_name})"
        parts.append(f"Python {python}")
    except BuildError as e:
        warnings.append(str(e))
    description = " · ".join(parts) + note if parts else ""
    return ProjectSummary(
        description, python, tuple(warnings), project.get_dependency_choices(data)
    )


def list_remote_branches(root: str) -> list[str]:
    """Lists the remote-tracking branches (such as origin/main) as last fetched, without */HEAD.

    Returns an empty list when the folder is not a git repository.
    """
    if not root or not os.path.isdir(root):
        return []
    try:
        out = log.run(
            "git",
            ["-C", root, "for-each-ref", "--format=%(refname)", "refs/remotes"],
            capture=True,
        )
    except BuildError:
        return []
    names = [
        line.removeprefix("refs/remotes/")
        for line in out.splitlines()
        if line.startswith("refs/remotes/")
    ]
    return [name for name in names if not name.endswith("/HEAD")]


# ---------------------------------------------------------------------------
# The values of the last build of each project
# ---------------------------------------------------------------------------

STATE_VERSION = 1
# Longest wait for another window that is changing the state file, which takes only a moment
LOCK_WAIT_SECONDS = 2.0
# Longest wait for the state file itself: while a program has it open, Windows may refuse to open or replace it
IN_USE_WAIT_SECONDS = 0.5
_RETRY_SECONDS = 0.02


@dataclass(frozen=True)
class WindowState:
    """The remembered values, keyed by project_key.

    When the file cannot be used, projects is empty and problem says why. exists tells a file that
    cannot be used from one that is not there yet, which is not worth a warning. readable is False when
    the file could not be read (such as while in use), so that it may have values that are not in projects.
    """

    projects: dict[str, ProjectValues]
    problem: str = ""
    exists: bool = True
    readable: bool = True

    @property
    def warning(self) -> str:
        """The warning the window shows, or ""."""
        if not self.problem or not self.exists:
            return ""
        return f"Ignored .build\\window-state.json: {self.problem}"


class _InvalidStateError(Exception):
    """The content of the state file is wrong. The message is the reason."""


def project_key(root: str) -> str:
    """Returns the key of the project folder: the same for every way to write its path."""
    return os.path.normcase(os.path.abspath(root))


def project_values(values: FormValues) -> ProjectValues:
    """Takes the values to remember from the form."""
    return ProjectValues(**{key: getattr(values, key) for key in PROJECT_VALUE_KEYS})


def initial_project_values(initial: InitialValues) -> ProjectValues:
    """Takes the values of a project that come from the settings files and the arguments."""
    return dataclasses.replace(
        project_values(initial.values),
        groups=tuple(sorted(initial.groups)),
        extras=tuple(sorted(initial.extras)),
    )


def apply_project_values(values: FormValues, applied: ProjectValues) -> FormValues:
    """Returns the form with the values of a project, and the other values as they are.

    groups and extras may then name what the project does not have, until the form shows its choices.
    """
    changes = {key: getattr(applied, key) for key in PROJECT_VALUE_KEYS}
    return dataclasses.replace(values, **changes)


def values_to_restore(
    remembered: ProjectValues, initial: ProjectValues, given: Collection[str]
) -> tuple[ProjectValues, tuple[str, ...]]:
    """Returns the remembered values to put in the form, and warnings.

    Parameters
    ----------
    remembered
        The values of the last build of the project.
    initial
        See initial_project_values.
    given
        The setting keys whose initial value takes priority (those given as arguments).
    """
    python_version, warnings = _supported_python(
        remembered.python_version, "the last build"
    )
    if "python_version" in given:
        warnings = ()
    changes: dict[str, object] = {"python_version": python_version}
    changes.update(
        {key: getattr(initial, key) for key in PROJECT_VALUE_KEYS if key in given}
    )
    return dataclasses.replace(remembered, **changes), warnings


def _string_entry(name: str, entry: dict, key: str) -> str:
    value = entry[key]
    if not isinstance(value, str):
        raise _InvalidStateError(f"'{key}' of {name} is not a string")
    return value


def _strings_entry(name: str, entry: dict, key: str) -> tuple[str, ...]:
    value = entry[key]
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise _InvalidStateError(f"'{key}' of {name} is not an array of strings")
    return tuple(value)


def _parse_project_values(name: str, entry: object) -> ProjectValues:
    """Checks one project in the state file. Raises _InvalidStateError with the reason."""
    if not isinstance(entry, dict):
        raise _InvalidStateError(f"the values of {name} are not an object")
    for key in PROJECT_VALUE_KEYS:
        if key not in entry:
            raise _InvalidStateError(f"'{key}' of {name} is missing")
    if entry["source"] not in ("worktree", "remote"):
        raise _InvalidStateError(f"'source' of {name} is not worktree or remote")
    is_auto = entry["python_version"] is None
    return ProjectValues(
        groups=_strings_entry(name, entry, "groups"),
        extras=_strings_entry(name, entry, "extras"),
        exclude=_strings_entry(name, entry, "exclude"),
        import_name=_string_entry(name, entry, "import_name"),
        python_version=None
        if is_auto
        else _string_entry(name, entry, "python_version"),
        source=_string_entry(name, entry, "source"),
        remote_ref=_string_entry(name, entry, "remote_ref"),
    )


def _retry_while_in_use(action: Callable[[], T], seconds: float) -> T:
    """Runs the action again for up to the given time while it raises PermissionError."""
    deadline = time.monotonic() + seconds
    while True:
        try:
            return action()
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(_RETRY_SECONDS)


def _lock(fd: int) -> None:
    """Waits for the lock on the open file. Raises OSError when another process keeps it.

    The lock goes away with the file handle, also when the process is ended. Only Windows, where the
    window runs, has it.
    """
    if sys.platform != "win32":
        return
    import msvcrt

    try:
        _retry_while_in_use(
            lambda: msvcrt.locking(fd, msvcrt.LK_NBLCK, 1), LOCK_WAIT_SECONDS
        )
    except PermissionError as e:
        raise OSError("another window is using window-state.json") from e


@contextlib.contextmanager
def _exclusive(path: str) -> Generator[None, None, None]:
    """Keeps other windows from changing the state file meanwhile.

    Without it, two windows that read, change, and replace the file at the same time would lose the
    change of one. Locks another file (<path>.lock, which stays), because the state file itself is
    replaced. Only reading needs no lock: the file is replaced at once, so it is always complete.
    """
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(f"{path}.lock", os.O_RDWR | os.O_CREAT)
    try:
        _lock(fd)
        yield
    finally:
        os.close(fd)


def _load_projects(path: str) -> dict[str, ProjectValues]:
    """Reads the state file. Raises OSError when it cannot be read, and _InvalidStateError when its content is wrong."""

    def read() -> object:
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    try:
        data = _retry_while_in_use(read, IN_USE_WAIT_SECONDS)
    except ValueError as e:
        raise _InvalidStateError(f"not valid JSON ({e})") from e
    if not isinstance(data, dict):
        raise _InvalidStateError("not an object")
    version = data.get("version")
    # true and 1.0 are equal to 1 in Python
    if type(version) is not int or version != STATE_VERSION:
        raise _InvalidStateError(f"version is not {STATE_VERSION}")
    projects = data.get("projects")
    if not isinstance(projects, dict):
        raise _InvalidStateError("projects is not an object")
    return {name: _parse_project_values(name, e) for name, e in projects.items()}


def read_window_state(path: str) -> WindowState:
    """Reads the remembered values. A file that cannot be used gives no values, with the reason."""
    try:
        return WindowState(_load_projects(path))
    except FileNotFoundError:
        return WindowState({}, "the file does not exist", exists=False)
    except _InvalidStateError as e:
        return WindowState({}, str(e))
    except OSError as e:
        return WindowState({}, str(e), readable=False)


def _projects_to_update(path: str) -> dict[str, ProjectValues]:
    """Returns the projects to keep when writing: none when the file is missing or its content is wrong.

    Raises OSError when the file cannot be read, so that a file in use does not lose the other projects.
    """
    try:
        return _load_projects(path)
    except (FileNotFoundError, _InvalidStateError):
        return {}


def _write_projects(path: str, projects: dict[str, ProjectValues]) -> None:
    """Replaces the state file at once, so that a failure on the way leaves the previous one."""
    data = {
        "version": STATE_VERSION,
        "projects": {
            name: dataclasses.asdict(values) for name, values in projects.items()
        },
    }
    temporary = f"{path}.{os.getpid()}.tmp"
    try:
        with open(temporary, "w", encoding="utf-8", newline="\n") as f:
            # Non-ASCII characters are escaped: a path may have a character that UTF-8 cannot encode
            json.dump(data, f, indent=2)
        _retry_while_in_use(lambda: os.replace(temporary, path), IN_USE_WAIT_SECONDS)
    except OSError:
        with contextlib.suppress(OSError):
            os.remove(temporary)
        raise


def remember_project(path: str, root: str, values: ProjectValues) -> None:
    """Writes the values of the project to the state file, keeping the other projects.

    Raises OSError when the file cannot be read or written.
    """
    with _exclusive(path):
        projects = _projects_to_update(path)
        projects[project_key(root)] = values
        _write_projects(path, projects)


def forget_project(path: str, root: str) -> None:
    """Removes the values of the project from the state file, if there are any.

    Raises OSError when the file cannot be read or written.
    """
    with _exclusive(path):
        projects = _projects_to_update(path)
        if projects.pop(project_key(root), None) is not None:
            _write_projects(path, projects)


# ---------------------------------------------------------------------------
# Build arguments and the equivalent command
# ---------------------------------------------------------------------------


def _setting_value(values: FormValues, key: str) -> object:
    value = getattr(values, key)
    return list(value) if isinstance(value, tuple) else value


def build_input(
    values: FormValues, config_path: str | None
) -> tuple[argparse.Namespace, dict[str, object]]:
    """Returns the arguments and the given settings for cli.execute (see cli.Build).

    Every setting of the form is given, so that the build uses what the window shows;
    no_popup is on because the window shows the result itself.
    """
    given: dict[str, object] = {
        key: _setting_value(values, key) for key in FORM_SETTING_KEYS
    }
    given["no_popup"] = True
    args = argparse.Namespace(
        project_root=values.project_root or None,
        config_path=config_path,
        python_version=values.python_version,
        gui=False,
    )
    return args, given


def _option_arguments(option: str, option_values: tuple[str, ...]) -> list[str]:
    """Returns the arguments that give the values to the option, keeping their order.

    A value that starts with - is written as --option=value, because argparse would read it as an option.
    """
    argv: list[str] = []
    can_continue = False
    for value in option_values:
        if value.startswith("-"):
            argv.append(f"{option}={value}")
            can_continue = False
        elif can_continue:
            argv.append(value)
        else:
            argv += [option, value]
            can_continue = True
    return argv


def _arguments_by_option(values: FormValues) -> dict[str, list[str]]:
    """Returns the arguments of the command, keyed by option in the order of the command line."""
    arguments: dict[str, list[str]] = {}
    if values.project_root:
        option = "--project-root"
        arguments[option] = _option_arguments(option, (values.project_root,))
    for key in FORM_SETTING_KEYS:
        option = cli.OPTION_NAMES[key]
        kind = cli.SETTING_TYPES[key]
        value = getattr(values, key)
        if kind == "bool":
            arguments[option] = [
                option if value else "--no-" + option.removeprefix("--")
            ]
        elif kind == "array":
            arguments[option] = _option_arguments(option, value or ("",))
        else:
            arguments[option] = _option_arguments(option, (value,))
    if values.python_version:
        arguments["--python-version"] = ["--python-version", values.python_version]
    return arguments


def command_arguments(values: FormValues) -> list[str]:
    """Returns the arguments of build-offline.bat for the same build as the form.

    Every setting is written out, so that the command gives the same result with other settings files.
    An empty string is written as "", and an empty list as a single "" (which the settings read as empty).
    --python-version is written only when it is not Auto.
    """
    return [
        argument
        for arguments in _arguments_by_option(values).values()
        for argument in arguments
    ]


def command_warning(values: FormValues) -> str:
    """Returns a warning that names the options whose values cmd.exe may change, or ""."""
    options = [
        option
        for option, arguments in _arguments_by_option(values).items()
        if any(c in argument for argument in arguments for c in _CMD_NOT_REPRODUCED)
    ]
    if not options:
        return ""
    return f'The command may not reproduce values with " or %: {", ".join(options)}'


def exclude_warning(patterns: tuple[str, ...]) -> str:
    """Returns a warning that lists the exclude patterns the settings split at a comma, or ""."""
    split = [pattern for pattern in patterns if "," in pattern]
    if not split:
        return ""
    return (
        f"A comma splits a pattern in two (same as --exclude a,b): {', '.join(split)}"
    )


def quote_argument(argument: str) -> str:
    r"""Quotes an argument for cmd.exe when it is empty, or has a space or a character such as &.

    Backslashes at the end are doubled inside the quotes: Windows programs read \" as an escaped quote,
    so "C:\a b\" would take in the arguments after it.
    """
    if not argument or any(c.isspace() or c in _CMD_SPECIAL for c in argument):
        trailing = len(argument) - len(argument.rstrip("\\"))
        return '"' + argument + "\\" * trailing + '"'
    return argument


def format_command(argv: list[str]) -> str:
    """Returns the build-offline.bat command line for the arguments."""
    return " ".join(["build-offline.bat", *(quote_argument(a) for a in argv)])
