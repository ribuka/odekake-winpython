"""Command line entry point: packs a uv project into a ZIP bundled with WinPython, for use on offline machines.

See docs/spec.md for design notes.
Settings priority: arguments > config\\settings.local.toml > config\\settings.toml > defaults

Example:
    build-offline.bat --project-root D:\\work\\foo --groups gui --exclude "docs/**" tests
"""

import argparse
import datetime
import io
import os
import shutil
import sys
import traceback
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import NoReturn, ParamSpec, TypeVar

from odekake import (
    BuildCancelled,
    BuildError,
    distinfo,
    gui,
    log,
    project,
    remove_tree,
    scan,
    settings,
    source,
    winpython,
)
from odekake import zip as ziputil

P = ParamSpec("P")
T = TypeVar("T")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# WinPython dot editions. Each row pins one release (see docs/spec.md). Keep the full URL instead of building it from a pattern.
WINPYTHON_TABLE = {
    "3.12": {  # released 2025-03 (the last stable release that has 3.12)
        "url": "https://github.com/winpython/winpython/releases/download/16.6.20250620final/Winpython64-3.12.10.1dot.zip",
        "sha256": "7a1f004aec39615977b2b245423a50115530d16af3418df77977186a555d0a40",
    },
    "3.13": {  # released 2026-03
        "url": "https://github.com/winpython/winpython/releases/download/17.12.20260522/WinPython/WinPython64-3.13.15.0dot.zip",
        "sha256": "28e36408f0140c50b207ea059a599c664564e68a3cbb835f03a71f4601efd8f1",
    },
    "3.14": {  # released 2026-03
        "url": "https://github.com/winpython/winpython/releases/download/17.12.20260522/WinPython/WinPython64-3.14.7.0dot.zip",
        "sha256": "dbabedfb50eeb3c2c63dc43c9cb6239eae4a582c3bfd9a5f2ffd00a09b49a527",
    },
}

# Top-level WinPython items removed by prune_winpython (see docs/spec.md)
PRUNE_TARGETS = [
    "Jupyter Lab.exe",
    "Jupyter Notebook.exe",
    "Spyder.exe",
    "Spyder reset.exe",
    "VS Code.exe",
    "notebooks",
    "wheelhouse",
]

# Setting keys and their types (see settings.SettingType), and the argument name of each key.
# initial_dir and startup_ui are for settings files only and have no argument
# (use --project-root to specify the folder, and --gui to open the window, by argument).
SETTING_TYPES: dict[str, settings.SettingType] = {
    "source": ("worktree", "remote"),
    "remote_ref": "string",
    "python_version": "string",
    "output_dir": "string",
    "include_export_ignored": "bool",
    "groups": "array",
    "extras": "array",
    "exclude": "array",
    "prune_winpython": "bool",
    "import_name": "string",
    "installer": ("uv", "pip"),
    "winpython_archive_format": ("zip", "7z"),
    "virus_scan": "bool",
    "no_popup": "bool",
    "initial_dir": "string",
    "startup_ui": ("folder_dialog", "window"),
}
SETTING_DEFAULTS = {"remote_ref": "origin/main"}
SETTINGS_FILE_ONLY = ("initial_dir", "startup_ui")
OPTION_NAMES = {
    key: "--" + key.replace("_", "-")
    for key in SETTING_TYPES
    if key not in SETTINGS_FILE_ONLY
}

# The index that pip mode can install from (the registry in uv.lock). Dependencies from any other index are an error.
PYPI_INDEX_URL = "https://pypi.org/simple"

PTH_FILE_NAME = "odekake-src.pth"
PTH_CONTENT = "..\\..\\..\\..\\src"

# Environment variables that affect child processes (uv, pip, python). None removes the variable.
ENV_OVERRIDES = {
    "PYTHONPATH": None,
    "PYTHONHOME": None,
    "PYTHONSTARTUP": None,
    "VIRTUAL_ENV": None,
    "PYTHONNOUSERSITE": "1",
    "PYTHONIOENCODING": "utf-8",
    "PYTHONUTF8": "1",
}

# src\odekake\cli.py -> the repository root. Needs the editable install that uv run makes (see docs/spec.md).
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BUILD_DIR = os.path.join(REPO_ROOT, ".build")
WORK_DIR = os.path.join(BUILD_DIR, "work")
LOG_DIR = os.path.join(REPO_ROOT, "logs")


# ---------------------------------------------------------------------------
# Arguments
# ---------------------------------------------------------------------------


class ArgumentsError(Exception):
    """A command line error, with the usage. Raised instead of exiting when there may be no console to print to."""


class _RaisingArgumentParser(argparse.ArgumentParser):
    """An argument parser that raises ArgumentsError instead of printing to stderr and exiting."""

    def error(self, message: str) -> NoReturn:
        raise ArgumentsError(f"{self.format_usage()}{self.prog}: error: {message}")


def parse_arguments(
    argv: list[str], raise_errors: bool = False
) -> tuple[argparse.Namespace, dict[str, object]]:
    """Returns the parsed arguments and, keyed by setting key, the settings given as arguments.

    Parameters
    ----------
    raise_errors
        Raise ArgumentsError for an invalid argument instead of printing it and exiting
        (for the window, which may run under pythonw without a console).
    """
    parser_class = _RaisingArgumentParser if raise_errors else argparse.ArgumentParser
    parser = parser_class(
        prog="build-offline",
        allow_abbrev=False,
        description="Packs a uv project into a ZIP bundled with WinPython, for use on offline machines. "
        "Settings priority: arguments > config\\settings.local.toml > config\\settings.toml > defaults",
    )
    parser.add_argument(
        "--project-root",
        help="the uv project to pack (default: show a folder selection dialog)",
    )
    parser.add_argument(
        "--config-path", help="settings file (default: config\\settings.toml)"
    )
    parser.add_argument(
        "--gui",
        action="store_true",
        help="open the window to choose the folder and the settings before building",
    )
    help_texts = {
        "source": "build from the worktree or a fetched remote branch (default: worktree)",
        "remote_ref": "remote branch used by source remote (default: origin/main)",
        "python_version": "Python version such as 3.13 (takes priority over .python-version)",
        "output_dir": "existing folder to write the ZIP to (default: the Downloads folder)",
        "include_export_ignored": "include the files marked export-ignore in .gitattributes",
        "groups": "dependency groups to include (dev is not included by default)",
        "extras": "extras to include",
        "exclude": "git pathspec (glob) patterns of the files to leave out of the ZIP",
        "prune_winpython": "remove unneeded WinPython launchers and folders",
        "import_name": "package to import in the check (default: name in pyproject.toml)",
        "installer": "how to install the dependencies",
        "winpython_archive_format": "archive format of WinPython in the ZIP",
        "virus_scan": "scan the completed ZIP with Microsoft Defender and save evidence",
        "no_popup": "do not show the popup at the end",
    }
    for key, kind in SETTING_TYPES.items():
        option = OPTION_NAMES.get(key)
        if option is None:
            continue
        if key == "no_popup":
            parser.add_argument(
                option, dest=key, action="store_const", const=True, help=help_texts[key]
            )
        elif kind == "bool":
            parser.add_argument(
                option,
                dest=key,
                action=argparse.BooleanOptionalAction,
                help=help_texts[key],
            )
        elif kind == "array":
            parser.add_argument(
                option,
                dest=key,
                action="extend",
                nargs="+",
                metavar="VALUE",
                help=help_texts[key],
            )
        else:
            # Choices are validated by settings.get_effective_settings, with the same message as the settings file
            metavar = "{" + ",".join(kind) + "}" if isinstance(kind, tuple) else "VALUE"
            parser.add_argument(option, dest=key, metavar=metavar, help=help_texts[key])
    args = parser.parse_args(argv)
    given = {
        key: getattr(args, key)
        for key in OPTION_NAMES
        if getattr(args, key) is not None
    }
    return args, given


# ---------------------------------------------------------------------------
# Build stages
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Target:
    """The project to pack, read from the selected source.

    root is the folder the files come from (the clone for source remote).
    metadata_name is the name in pyproject.toml as written, for importlib.metadata.
    """

    root: str
    provenance: str
    metadata_name: str
    name: str
    version: str
    import_name: str
    python_minor: str


@dataclass(frozen=True)
class Stage:
    """The folder where the contents of the ZIP are assembled, with WinPython in it."""

    root: str

    @property
    def winpython(self) -> str:
        return os.path.join(self.root, "winpython")

    @property
    def python_dir(self) -> str:
        return os.path.join(self.winpython, "python")

    @property
    def python(self) -> str:
        return os.path.join(self.python_dir, "python.exe")

    @property
    def site_packages(self) -> str:
        return os.path.join(self.python_dir, "Lib", "site-packages")


def prepare_work_folder() -> None:
    """Replaces the previous work folder when the build needs it."""
    if os.path.exists(WORK_DIR):
        log.write_log(f"Removing the previous work folder: {WORK_DIR}")
        remove_tree(WORK_DIR)
    os.makedirs(WORK_DIR)


def check_target_folder(root: str) -> None:
    """Checks that the target folder exists, is in a git repository, and git and uv are on PATH."""
    log.write_log(f"Target project: {root}")
    if not os.path.isdir(root):
        raise BuildError(f"Target project folder not found: {root}")
    for tool in ("git", "uv"):
        if not shutil.which(tool):
            raise BuildError(f"{tool} not found. Install it and add it to PATH.")
    try:
        inside_git = (
            log.run(
                "git",
                ["-C", root, "rev-parse", "--is-inside-work-tree"],
                capture=True,
            ).strip()
            == "true"
        )
    except BuildCancelled:
        raise
    except BuildError:
        inside_git = False
    if not inside_git:
        raise BuildError(
            "The target project is not a git repository "
            f"(required because .gitignore decides which files go into the ZIP): {root}"
        )


def prepare_source(root: str, cfg: settings.Settings) -> tuple[str, str]:
    """Selects the source (the worktree or a clone of the remote branch).

    Returns the folder the files come from and the provenance text for the result.
    """
    if cfg["source"] == "remote":
        source.assert_remote_project_root(root)
        prepare_work_folder()
        clone_dir = os.path.join(WORK_DIR, "source")
        sha = source.clone_remote_source(root, clone_dir, cfg["remote_ref"])
        root = clone_dir
        provenance = f"Source: remote / Ref: {cfg['remote_ref']} / Commit: {sha}"
        log.write_log(provenance)
    else:
        sha, clean = source.worktree_provenance(root)
        provenance = source.worktree_summary(sha, clean)
    for required in ("pyproject.toml", "uv.lock"):
        if not os.path.isfile(os.path.join(root, required)):
            raise BuildError(f"{required} not found in the target project: {root}")
    if cfg["source"] == "remote":
        source.assert_internal_path_dependencies(root)
    return root, provenance


def resolve_zip_path(target: Target, cfg: settings.Settings, timestamp: str) -> str:
    """Returns the path of the ZIP to write, in an output folder that must exist."""
    out_dir = (
        settings.resolve_full_path(cfg["output_dir"])
        if cfg["output_dir"]
        else gui.get_downloads_folder()
    )
    if not os.path.isdir(out_dir):
        raise BuildError(f"Output folder not found: {out_dir}")
    zip_path = os.path.join(out_dir, f"{target.name}-{target.version}_{timestamp}.zip")
    log.write_log(f"Output: {zip_path}")
    return zip_path


def log_build_settings(cfg: settings.Settings) -> None:
    """Logs the settings that decide the ZIP contents, and the uv version."""
    log.write_log(
        f"groups: [{', '.join(cfg['groups'])}] / extras: [{', '.join(cfg['extras'])}] / "
        f"exclude: [{', '.join(cfg['exclude'])}] / "
        f"include_export_ignored: {cfg['include_export_ignored']} / prune_winpython: {cfg['prune_winpython']} / "
        f"installer: {cfg['installer']} / winpython_archive_format: {cfg['winpython_archive_format']}"
    )
    log.write_log(f"uv: {' '.join(log.run('uv', ['--version'], capture=True).split())}")


def prepare_tar(archive_format: str) -> str:
    """Returns the system tar.exe, checking that it can create 7z when archive_format is 7z."""
    # If this PC cannot create 7z, stop before downloading WinPython (no fallback to zip; see docs/spec.md)
    tar = ziputil.get_system_tar_path()
    if archive_format == "7z":
        ziputil.assert_seven_zip_writable(tar, WORK_DIR)
        log.write_log(
            f"tar: {' '.join(log.run(tar, ['--version'], capture=True).split())}"
        )
    return tar


def dependency_selection_args(cfg: settings.Settings) -> list[str]:
    """Returns the uv arguments that select the dependency groups and extras."""
    select_args = ["--no-default-groups"]
    for g in cfg["groups"]:
        select_args += ["--group", g]
    for e in cfg["extras"]:
        select_args += ["--extra", e]
    return select_args


def export_dependencies(root: str, select_args: list[str]) -> str:
    """Exports the locked dependencies to requirements.txt in the work folder, logs them, and returns its path."""
    # Done in uv mode too: to catch lock problems before downloading WinPython, and to log the dependencies to install.
    log.write_step("Exporting dependencies (uv export)")
    requirements = os.path.join(WORK_DIR, "requirements.txt")
    log.run(
        "uv",
        [
            "export",
            "--project",
            root,
            "--frozen",
            "--no-emit-project",
            *select_args,
            "--format",
            "requirements-txt",
            "--output-file",
            requirements,
            "--quiet",
        ],
    )
    with open(requirements, encoding="utf-8") as f:
        for line in f.read().splitlines():
            # Skip the hash lines because they are long
            if not line.strip() or line.lstrip().startswith(("#", "--hash")):
                continue
            log.write_log("  " + line.rstrip(" \\"))
    return requirements


def assert_pip_installable(root: str, requirements: str) -> None:
    """Stops when a dependency comes from an index that installer pip cannot install from."""
    non_pypi = project.get_non_pypi_requirements(
        os.path.join(root, "uv.lock"), requirements, PYPI_INDEX_URL
    )
    if non_pypi:
        raise BuildError(
            "Some dependencies come from an index other than PyPI, which installer pip cannot install. "
            "Set installer to uv:\n" + "\n".join(f"  {r}" for r in non_pypi)
        )


def prepare_winpython(python_minor: str, stage: Stage) -> None:
    """Downloads (or reuses) WinPython and expands it into the stage folder."""
    log.write_step(f"Preparing WinPython (Python {python_minor})")
    archive = winpython.get_winpython_archive(WINPYTHON_TABLE[python_minor], BUILD_DIR)
    winpython.expand_winpython(archive, stage.winpython, WORK_DIR)
    if not os.path.isfile(stage.python):
        raise BuildError(f"python\\python.exe not found in WinPython: {stage.python}")


def collect_project_files(root: str, stage: Stage, cfg: settings.Settings) -> list[str]:
    """Copies the target project files into the stage folder and returns their relative paths."""
    log.write_step("Collecting the target project files")
    files = project.get_project_files(
        root, cfg["exclude"], cfg["include_export_ignored"]
    )
    for rel in files:
        dst = os.path.join(stage.root, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(os.path.join(root, rel), dst)
        log.write_log(f"  {rel}")
    log.write_log(f"{len(files)} files")
    return files


def install_with_uv(root: str, select_args: list[str], stage: Stage) -> None:
    """Installs the dependencies into WinPython with uv sync."""
    # uv sync into WinPython's python folder as the project environment.
    # --inexact: keep packages not in the lock (pip, wppm, etc. bundled with WinPython).
    # --link-mode copy: no hard links to the uv cache.
    # --no-editable: path dependencies must not refer to paths on the build machine.
    log.write_step("Installing dependencies (uv sync)")
    log.run(
        "uv",
        [
            "sync",
            "--project",
            root,
            "--frozen",
            "--inexact",
            "--no-install-project",
            *select_args,
            "--python",
            stage.python,
            "--link-mode",
            "copy",
            "--no-editable",
        ],
        env={"UV_PROJECT_ENVIRONMENT": stage.python_dir},
    )


def install_with_pip(stage: Stage, requirements: str) -> None:
    """Installs the exported dependencies into WinPython with pip install."""
    log.write_step("Installing dependencies (pip install)")
    log.run(
        stage.python,
        [
            "-X",
            "utf8",
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            "--no-warn-script-location",
            "-r",
            requirements,
        ],
    )


def write_pth_file(stage: Stage) -> None:
    """Writes the .pth file that puts the project's src folder on sys.path."""
    pth_path = os.path.join(stage.site_packages, PTH_FILE_NAME)
    with open(pth_path, "w", encoding="utf-8", newline="") as f:
        f.write(PTH_CONTENT + "\r\n")
    log.write_log(f"Created {PTH_FILE_NAME}: {PTH_CONTENT}")


def place_project_metadata(files: list[str], stage: Stage) -> None:
    """Places the dist-info of the project's wheel in WinPython's site-packages."""
    # Only the dist-info of the project's wheel is placed, so that importlib.metadata finds the project
    # while its code is still read from src\ (see docs/spec.md). The wheel is built from a copy of the
    # collected files, because some build backends write into the folder they build.
    log.write_step("Placing the project metadata (dist-info)")
    wheel_source = os.path.join(WORK_DIR, "wheel-source")
    for rel in files:
        dst = os.path.join(wheel_source, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(os.path.join(stage.root, rel), dst)
    wheel = distinfo.build_wheel(
        wheel_source, os.path.join(WORK_DIR, "wheel"), stage.python
    )
    distinfo.install_dist_info(wheel, stage.site_packages)


def verify(stage: Stage, target: Target) -> None:
    """Checks the dependencies, the import of the project, and the version in its metadata."""
    log.write_step("Verifying")
    python = stage.python
    log.run(python, ["--version"])
    log.run(python, ["-X", "utf8", "-m", "pip", "check", "--disable-pip-version-check"])
    # -I: keep the current folder out of sys.path, to make sure the import works through the .pth file.
    import_name = target.import_name
    log.run(
        python,
        [
            "-I",
            "-X",
            "utf8",
            "-c",
            f"import {import_name}; print('import OK:', {import_name}.__file__)",
        ],
    )
    metadata_version = log.run(
        python,
        [
            "-I",
            "-X",
            "utf8",
            "-c",
            f"import importlib.metadata as m; print(m.version({target.metadata_name!r}))",
        ],
        capture=True,
    ).strip()
    log.write_log(f"Version in the project metadata: {metadata_version}")
    if metadata_version != target.version:
        # The build backend may normalize the version (such as 1.0-RC1 -> 1.0rc1)
        log.write_log(
            f"The version in the project metadata differs from the version in the ZIP name: {target.version}",
            color="yellow",
        )


def prune_winpython(wp_dir: str) -> None:
    """Removes the WinPython launchers and folders in PRUNE_TARGETS."""
    log.write_step("Removing unneeded WinPython launchers and folders")
    for target in PRUNE_TARGETS:
        path = os.path.join(wp_dir, target)
        if os.path.isdir(path):
            remove_tree(path)
            log.write_log(f"  Removed: {target}")
        elif os.path.exists(path):
            os.remove(path)
            log.write_log(f"  Removed: {target}")
        else:
            log.write_log(f"  (not found): {target}")


def create_zip(
    zip_path: str, files: list[str], stage: Stage, archive_format: str, tar: str
) -> None:
    """Archives WinPython, then writes the outer ZIP with that archive and the project files."""
    log.write_step("Creating the ZIP")
    archive_name = f"winpython.{archive_format}"
    winpython_archive = os.path.join(WORK_DIR, archive_name)
    log.write_log(f"Creating {archive_name}...")
    if archive_format == "7z":
        ziputil.new_seven_zip_from_directory(winpython_archive, stage.winpython, tar)
    else:
        ziputil.new_zip_from_directory(winpython_archive, stage.winpython)
    log.write_log(
        f"{archive_name}: {os.path.getsize(winpython_archive) / 2**20:,.1f} MB"
    )
    log.write_log("Creating the outer ZIP...")
    # winpython.zip / winpython.7z is already compressed, so the outer ZIP stores it without compression
    outer_entries = [ziputil.ZipEntry(archive_name, winpython_archive, store=True)]
    outer_entries += [
        ziputil.ZipEntry(rel, os.path.join(stage.root, rel)) for rel in files
    ]
    ziputil.new_zip_file(zip_path, outer_entries)


def clean_up() -> None:
    """Removes the work folder after a successful build."""
    log.write_step("Cleaning up")
    remove_tree(WORK_DIR)
    log.write_log(f"Removed the work folder: {WORK_DIR}")


def scan_output(zip_path: str, scanner: str) -> str:
    """Scans the ZIP with Microsoft Defender and returns the path of the scan record."""
    log.write_step("Scanning with Microsoft Defender")
    scan_record = scan.scan_zip(zip_path, scanner)
    log.write_log(f"Scan record: {scan_record}")
    return scan_record


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def load_settings(
    args: argparse.Namespace, given: dict[str, object]
) -> settings.Settings:
    """Reads the effective settings: defaults < settings files (args.config_path) < given."""
    return settings.get_effective_settings(
        given,
        args.config_path,
        SETTING_TYPES,
        OPTION_NAMES,
        REPO_ROOT,
        SETTING_DEFAULTS,
    )


def run_stage(stage_function: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    """Runs one stage of the build and returns its result. Raises BuildCancelled instead when cancel is requested."""
    log.check_cancelled()
    return stage_function(*args, **kwargs)


class Build:
    """One run of the build, from the settings to the finished ZIP."""

    def __init__(
        self,
        args: argparse.Namespace,
        given: dict[str, object],
        cfg: settings.Settings | None = None,
    ):
        """Prepares a build.

        Parameters
        ----------
        args
            The parsed arguments; project_root, config_path, and python_version are read.
        given
            The settings given as arguments, keyed by setting key.
        cfg
            The effective settings when the caller has already read them; read in run otherwise.
        """
        self.args = args
        self.given = given
        self.cfg = cfg
        self.start_time = datetime.datetime.now().astimezone()
        self.timestamp = self.start_time.strftime("%Y%m%dT%H%M%S")
        self.no_popup = bool(given.get("no_popup"))
        # No folder was selected in the folder dialog.
        self.cancelled = False
        # Set by report_failure when the user cancelled the running build (log.request_cancel).
        self.cancelled_by_user = False
        # Set at the end of run; read only after run succeeds.
        self.result_text = ""
        self.zip_path = ""
        self.sha256 = ""
        # Set by report_failure when the build fails or is cancelled by the user.
        self.error_message = ""

    def run(self) -> None:
        """Runs the build stages in order. Sets cancelled when no folder is selected.

        Raises BuildCancelled at the next stage when the user cancels (see log.request_cancel).
        """
        log.write_log(
            f"odekake-winpython build started: {self.start_time:%Y-%m-%d %H:%M:%S}"
        )
        log.write_log(f"Python {sys.version.split()[0]} ({sys.executable})")

        cfg = run_stage(self._load_settings)
        scanner = run_stage(scan.check_defender) if cfg["virus_scan"] else None
        root = run_stage(self._select_project_root, cfg)
        if root is None:
            self.cancelled = True
            return
        run_stage(check_target_folder, root)
        root, provenance = run_stage(prepare_source, root, cfg)
        target = run_stage(self._read_target, root, provenance, cfg)
        zip_path = run_stage(resolve_zip_path, target, cfg, self.timestamp)
        run_stage(log_build_settings, cfg)

        if cfg["source"] == "worktree":
            run_stage(prepare_work_folder)
        stage = Stage(os.path.join(WORK_DIR, "stage"))
        os.makedirs(stage.root)
        tar = run_stage(prepare_tar, cfg["winpython_archive_format"])

        select_args = dependency_selection_args(cfg)
        requirements = run_stage(export_dependencies, target.root, select_args)
        if cfg["installer"] == "pip":
            run_stage(assert_pip_installable, target.root, requirements)
        run_stage(prepare_winpython, target.python_minor, stage)
        files = run_stage(collect_project_files, target.root, stage, cfg)
        if cfg["installer"] == "uv":
            run_stage(install_with_uv, target.root, select_args, stage)
        else:
            run_stage(install_with_pip, stage, requirements)
        run_stage(write_pth_file, stage)
        run_stage(place_project_metadata, files, stage)
        run_stage(verify, stage, target)
        if cfg["prune_winpython"]:
            run_stage(prune_winpython, stage.winpython)

        archive_format = cfg["winpython_archive_format"]
        run_stage(create_zip, zip_path, files, stage, archive_format, tar)
        sha256 = run_stage(winpython.get_sha256, zip_path)
        size = os.path.getsize(zip_path)
        run_stage(clean_up)
        scan_record = (
            run_stage(scan_output, zip_path, scanner) if scanner is not None else None
        )
        run_stage(self._finish, zip_path, sha256, size, provenance, scan_record)

    def _load_settings(self) -> settings.Settings:
        """Reads the effective settings (unless given to __init__) and applies no_popup from them."""
        cfg = self.cfg if self.cfg is not None else load_settings(self.args, self.given)
        self.no_popup = cfg["no_popup"]
        return cfg

    def _select_project_root(self, cfg: settings.Settings) -> str | None:
        """Returns the target folder from --project-root or a dialog; None when the dialog is cancelled."""
        if self.args.project_root is not None:
            return settings.resolve_full_path(self.args.project_root)
        selected = gui.select_project_folder(
            gui.resolve_initial_dir(cfg["initial_dir"])
        )
        if not selected:
            print("No folder was selected. Exiting without doing anything.")
            return None
        return selected

    def _read_target(
        self, root: str, provenance: str, cfg: settings.Settings
    ) -> Target:
        """Reads the name and version, opens the log file, and decides the Python version."""
        py = project.read_pyproject(os.path.join(root, "pyproject.toml"))
        if not py["name"]:
            raise BuildError("pyproject.toml has no name in [project].")
        name = py["name"].replace("_", "-")
        log.open_log_file(name, LOG_DIR, self.timestamp)
        version = project.get_project_version(root, py)
        import_name = cfg["import_name"] or py["name"].replace("-", "_")
        log.write_log(
            f"name: {name} / version: {version} / import check: {import_name}"
        )
        minor = project.get_python_minor(
            root, self.args.python_version, cfg["python_version"]
        )
        if minor not in WINPYTHON_TABLE:
            raise BuildError(
                f"No WinPython is registered for Python {minor}. Supported: {', '.join(sorted(WINPYTHON_TABLE))}"
            )
        return Target(root, provenance, py["name"], name, version, import_name, minor)

    def _finish(
        self,
        zip_path: str,
        sha256: str,
        size: int,
        provenance: str,
        scan_record: str | None,
    ) -> None:
        """Logs the result and sets result_text for the popup."""
        elapsed = int(
            (datetime.datetime.now().astimezone() - self.start_time).total_seconds()
        )
        log.write_log()
        log.write_log("Done.", color="green")
        log.write_log(f"Output: {zip_path}", color="green")
        log.write_log(f"Size: {size:,} bytes ({size / 2**20:,.1f} MB)", color="green")
        log.write_log(f"SHA-256: {sha256}", color="green")
        log.write_log(f"Elapsed: {elapsed // 60 % 60:02}:{elapsed % 60:02}")
        log.write_log(f"Log: {log.log_path()}")

        self.zip_path = zip_path
        self.sha256 = sha256
        self.result_text = f"Output:\n{zip_path}\n\nSHA-256:\n{sha256}\n\n{provenance}"
        if scan_record:
            self.result_text += f"\n\nScan record:\n{scan_record}"


def configure_console() -> None:
    """Makes console output never fail on characters the console cannot show (such as when redirected)."""
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="backslashreplace")


def set_environment(values: Mapping[str, str | None]) -> None:
    """Sets environment variables; None removes the variable."""
    for key, value in values.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


def show_result_popup(build: Build) -> None:
    """Shows the result of a finished build, unless it was cancelled or popups are off."""
    if not build.cancelled and not build.no_popup:
        gui.show_popup(build.result_text, False)


def report_failure(build: Build, error: BaseException) -> None:
    """Logs a failed or cancelled build and shows the reason in a popup unless popups are off."""
    message = str(error) or type(error).__name__
    build.error_message = message
    if not log.log_path():
        log.open_log_file(None, LOG_DIR, build.timestamp)
    log.write_log()
    if isinstance(error, BuildCancelled):
        build.cancelled_by_user = True
        log.write_log(message, color="yellow")
    else:
        log.write_log(f"Failed: {message}", color="red")
        log.write_log(traceback.format_exc().rstrip(), color="gray")
    if os.path.exists(WORK_DIR):
        log.write_log(f"The work folder is kept for investigation: {WORK_DIR}")
    log.write_log(f"Log: {log.log_path()}")
    if not build.no_popup:
        gui.show_popup(f"{message}\n\nLog:\n{log.log_path()}", True)


def run_build(build: Build) -> int:
    """Runs the build and shows the result. Returns the exit code."""
    try:
        build.run()
        show_result_popup(build)
    # Any error stops the build and is reported to the user
    except (Exception, KeyboardInterrupt) as e:  # noqa: BLE001
        report_failure(build, e)
        return 1
    return 0


def report_startup_failure(message: str, with_traceback: bool) -> None:
    """Logs an error that keeps the window from opening and shows it in a popup.

    The popup is always shown: under pythonw there is no console to read the error in.
    """
    if not log.log_path():
        timestamp = datetime.datetime.now().astimezone().strftime("%Y%m%dT%H%M%S")
        log.open_log_file(None, LOG_DIR, timestamp)
    log.write_log()
    log.write_log(f"Failed: {message}", color="red")
    if with_traceback:
        log.write_log(traceback.format_exc().rstrip(), color="gray")
    log.write_log(f"Log: {log.log_path()}")
    gui.show_popup(f"{message}\n\nLog:\n{log.log_path()}", True)


def execute(
    args: argparse.Namespace,
    given: dict[str, object],
    cfg: settings.Settings | None = None,
) -> tuple[int, Build]:
    """Runs one build with ENV_OVERRIDES applied, and restores the environment afterwards.

    Parameters
    ----------
    args, given, cfg
        See Build.

    Returns
    -------
    tuple
        The exit code (0 on success, 1 on failure) and the finished build.
    """
    build = Build(args, given, cfg)
    saved_env = {key: os.environ.get(key) for key in ENV_OVERRIDES}
    set_environment(ENV_OVERRIDES)
    try:
        return run_build(build), build
    finally:
        set_environment(saved_env)


def open_window(
    args: argparse.Namespace, given: dict[str, object], cfg: settings.Settings
) -> None:
    """Opens the window (odekake.app) and returns when it is closed."""
    try:
        # Imported here, so that tkinter is loaded only when the window is used
        from odekake import app
    except ImportError as e:
        if e.name not in ("tkinter", "_tkinter"):
            raise
        raise BuildError(
            "tkinter is not available in this Python, so the window cannot be shown. "
            "Specify the folder with --project-root."
        ) from e
    try:
        app.run(args, given, cfg)
    except app.tk.TclError as e:
        # Such as when Tk cannot start (its library is missing). Errors in the callbacks of an open
        # window do not get here: the window shows them itself (app.BuildWindow.report_callback_exception).
        raise BuildError(f"Cannot open the window: {e}") from e


def run_window(
    args: argparse.Namespace, given: dict[str, object], cfg: settings.Settings
) -> int:
    """Opens the window and returns the exit code: 1 when it cannot be opened."""
    try:
        open_window(args, given, cfg)
    except BuildError as e:
        report_startup_failure(str(e), with_traceback=True)
        return 1
    return 0


def main(argv: list[str]) -> int:
    """Runs a build, or opens the window, with the given arguments and returns the exit code.

    Without --project-root, startup_ui in the settings decides between the folder selection dialog
    and the window; --gui always opens the window, with the arguments as its initial values.
    """
    configure_console()
    log.start()
    window_requested = "--gui" in argv
    try:
        args, given = parse_arguments(argv, raise_errors=window_requested)
    except ArgumentsError as e:
        report_startup_failure(str(e), with_traceback=False)
        return 2
    if args.project_root is not None and not args.gui:
        return execute(args, given)[0]
    try:
        cfg = load_settings(args, given)
    except BuildError as e:
        if args.gui:
            report_startup_failure(str(e), with_traceback=True)
        else:
            report_failure(Build(args, given), e)
        return 1
    if args.gui or cfg["startup_ui"] == "window":
        return run_window(args, given, cfg)
    return execute(args, given, cfg)[0]
