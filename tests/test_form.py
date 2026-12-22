"""Tests for src/odekake/form.py. git runs on local repositories only; no window is shown."""

import argparse
import dataclasses
import json
import os
import subprocess
import sys
import threading

import pytest
from conftest import write_text

from odekake import cli, form
from odekake.project import DependencyChoices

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


def git(root, *args):
    return subprocess.run(
        ["git", "-C", str(root), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture
def git_env(tmp_path, monkeypatch):
    """Keeps the user's git settings out and sets an author for commits."""
    config = tmp_path / "gitconfig"
    config.write_text("[core]\n    autocrlf = false\n", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_AUTHOR_NAME", "Test")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "test@example.invalid")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "Test")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "test@example.invalid")


@pytest.fixture
def fetched_project(tmp_path, git_env):
    """A project whose origin/main (as fetched) has the group 'remote-only' and version 2.0,
    while the working tree has the groups dev and gui and version 1.0."""
    upstream = tmp_path / "upstream"
    upstream.mkdir()
    git(upstream, "init", "-b", "main")
    write_text(
        upstream / "pyproject.toml",
        '[project]\nname = "sample"\ndynamic = ["version"]\n\n'
        '[dependency-groups]\nremote-only = ["z"]\n',
    )
    write_text(upstream / "VERSION", "2.0\n")
    write_text(upstream / ".python-version", "3.12\n")
    git(upstream, "add", ".")
    git(upstream, "commit", "-m", "Remote")
    root = tmp_path / "project"
    subprocess.run(
        ["git", "clone", str(upstream), str(root)], check=True, capture_output=True
    )
    write_text(root / "pyproject.toml", PYPROJECT)
    write_text(root / "VERSION", "1.0\n")
    write_text(root / ".python-version", "3.13\n")
    return root


def form_values(**changes) -> form.FormValues:
    values = form.FormValues(
        project_root="D:\\work\\sample",
        source="worktree",
        remote_ref="origin/main",
        output_dir="",
        groups=("gui",),
        extras=(),
        exclude=("docs/**",),
        include_export_ignored=False,
        prune_winpython=True,
        import_name="",
        installer="uv",
        winpython_archive_format="zip",
        virus_scan=False,
        python_version=None,
    )
    return dataclasses.replace(values, **changes)


class TestInitialValues:
    @staticmethod
    def initial(tmp_path, argv):
        args, given = cli.parse_arguments(
            [*argv, "--config-path", str(tmp_path / "settings.toml")]
        )
        return form.initial_values(args, cli.load_settings(args, given))

    @pytest.fixture
    def settings_file(self, tmp_path):
        write_text(
            tmp_path / "settings.toml",
            'groups = ["gui", "docs"]\nextras = ["cuda"]\nprune_winpython = true\n',
        )

    def test_takes_the_settings_and_the_arguments(self, tmp_path, settings_file):
        initial = self.initial(
            tmp_path, ["--project-root", "D:\\work\\sample", "--installer", "pip"]
        )
        assert initial.values.project_root == "D:\\work\\sample"
        assert initial.values.installer == "pip"
        assert initial.values.prune_winpython is True
        assert initial.values.output_dir == ""
        assert initial.groups == {"gui", "docs"}
        assert initial.extras == {"cuda"}
        assert initial.warnings == ()

    def test_python_is_auto_without_the_argument(self, tmp_path, settings_file):
        assert self.initial(tmp_path, []).values.python_version is None

    def test_selects_a_supported_python_from_the_argument(
        self, tmp_path, settings_file
    ):
        assert (
            self.initial(tmp_path, ["--python-version", "3.13.2"]).values.python_version
            == "3.13"
        )

    def test_uses_auto_with_a_warning_for_an_unsupported_python(
        self, tmp_path, settings_file
    ):
        initial = self.initial(tmp_path, ["--python-version", "3.10"])
        assert initial.values.python_version is None
        assert initial.warnings == (
            "Python 3.10 from --python-version is not supported; using Auto",
        )


class TestVisibleChoices:
    def test_no_groups(self):
        assert form.visible_choices((), frozenset()) == ([], [])

    def test_checks_the_selected_names_the_project_has(self):
        assert form.visible_choices(("dev", "gui"), frozenset({"gui"})) == (
            [("dev", False), ("gui", True)],
            [],
        )

    def test_reports_the_selected_names_the_project_lacks_in_order(self):
        assert form.visible_choices(("gui",), frozenset({"zeta", "gui", "alpha"})) == (
            [("gui", True)],
            ["alpha", "zeta"],
        )


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", ()),
        ("docs/**", ("docs/**",)),
        ("  docs/**  \n\n tests\r\n", ("docs/**", "tests")),
    ],
    ids=["empty", "one", "blank lines and spaces"],
)
def test_takes_one_exclude_pattern_per_line(text, expected):
    assert form.parse_exclude(text) == expected


class TestReadProjectSummaryFromTheWorkingTree:
    def test_is_empty_without_a_folder(self):
        assert form.read_project_summary("", "worktree", "origin/main", None) == (
            form.ProjectSummary()
        )

    def test_warns_about_a_missing_folder(self, tmp_path):
        missing = str(tmp_path / "missing")
        summary = form.read_project_summary(missing, "worktree", "origin/main", None)
        assert summary.warnings == (f"Folder not found: {missing}",)

    def test_describes_the_project(self, tmp_path):
        write_text(tmp_path / "pyproject.toml", PYPROJECT)
        write_text(tmp_path / "VERSION", "1.0\n")
        write_text(tmp_path / ".python-version", "3.13\n")
        summary = form.read_project_summary(
            str(tmp_path), "worktree", "origin/main", "3.12"
        )
        assert summary.description == "sample · 1.0 · Python 3.13 (.python-version)"
        assert summary.python == "3.13 (.python-version)"
        assert summary.warnings == ()
        assert summary.choices == DependencyChoices(
            ("dev", "gui"), ("cuda",), frozenset({"dev"})
        )

    def test_uses_the_python_version_setting_without_a_python_version_file(
        self, tmp_path
    ):
        write_text(
            tmp_path / "pyproject.toml", '[project]\nname = "a"\nversion = "1"\n'
        )
        summary = form.read_project_summary(
            str(tmp_path), "worktree", "origin/main", "3.12"
        )
        assert summary.python == "3.12 (python_version in the settings file)"

    def test_warns_about_what_it_cannot_read(self, tmp_path):
        write_text(tmp_path / "pyproject.toml", '[project]\ndynamic = ["version"]\n')
        summary = form.read_project_summary(
            str(tmp_path), "worktree", "origin/main", None
        )
        assert summary.description == ""
        assert summary.warnings == (
            "pyproject.toml has no name in [project].",
            "version in pyproject.toml is dynamic, but there is no VERSION file: VERSION",
            (
                ".python-version not found. Specify the version with python_version "
                "(--python-version), such as 3.13."
            ),
        )

    def test_warns_without_pyproject(self, tmp_path):
        summary = form.read_project_summary(
            str(tmp_path), "worktree", "origin/main", None
        )
        assert summary.warnings == ("pyproject.toml not found",)

    def test_warns_about_invalid_toml(self, tmp_path):
        write_text(tmp_path / "pyproject.toml", "[project\n")
        summary = form.read_project_summary(
            str(tmp_path), "worktree", "origin/main", None
        )
        assert len(summary.warnings) == 1
        assert summary.warnings[0].startswith("Cannot read pyproject.toml as TOML")


class TestReadProjectSummaryFromTheRemoteBranch:
    def test_reads_the_last_fetched_remote_branch(self, fetched_project):
        summary = form.read_project_summary(
            str(fetched_project), "remote", "origin/main", None
        )
        assert summary.description == (
            "sample · 2.0 · Python 3.12 (.python-version)"
            " (as of the last fetch of origin/main)"
        )
        assert summary.choices.groups == ("remote-only",)
        assert summary.warnings == ()

    def test_falls_back_to_the_working_tree_for_an_unknown_ref(self, fetched_project):
        summary = form.read_project_summary(
            str(fetched_project), "remote", "origin/nothing", None
        )
        assert summary.choices.groups == ("dev", "gui")
        assert summary.warnings == (
            (
                "Showing the working tree: cannot read origin/nothing "
                "(fetch it first, or check the name)"
            ),
        )

    def test_falls_back_to_the_working_tree_when_the_ref_has_no_pyproject(
        self, fetched_project
    ):
        empty_tree = git(fetched_project, "mktree")
        commit = git(fetched_project, "commit-tree", empty_tree, "-m", "Empty")
        git(fetched_project, "update-ref", "refs/remotes/origin/empty", commit)
        summary = form.read_project_summary(
            str(fetched_project), "remote", "origin/empty", None
        )
        assert summary.choices.groups == ("dev", "gui")
        assert summary.description == "sample · 1.0 · Python 3.13 (.python-version)"
        assert summary.warnings == (
            "Showing the working tree: pyproject.toml not found in origin/empty",
        )

    def test_falls_back_to_the_working_tree_in_a_subfolder(self, fetched_project):
        sub = fetched_project / "sub"
        write_text(sub / "pyproject.toml", '[project]\nname = "sub"\nversion = "3"\n')
        write_text(sub / ".python-version", "3.14\n")
        summary = form.read_project_summary(str(sub), "remote", "origin/main", None)
        assert summary.description == "sub · 3 · Python 3.14 (.python-version)"
        assert summary.warnings == (
            "Showing the working tree: source remote needs the top-level folder of the repository",
        )


class TestListRemoteBranches:
    def test_lists_the_remote_tracking_branches_without_head(self, fetched_project):
        git(fetched_project, "update-ref", "refs/remotes/origin/feature/x", "HEAD")
        git(fetched_project, "remote", "set-head", "origin", "main")
        assert form.list_remote_branches(str(fetched_project)) == [
            "origin/feature/x",
            "origin/main",
        ]

    def test_is_empty_outside_a_git_repository(self, tmp_path, git_env, monkeypatch):
        # Keep git from finding a repository above the temporary folder
        monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
        folder = tmp_path / "plain"
        folder.mkdir()
        assert form.list_remote_branches(str(folder)) == []

    def test_is_empty_for_a_missing_folder(self, tmp_path):
        assert form.list_remote_branches(str(tmp_path / "missing")) == []

    def test_is_empty_without_a_folder(self):
        assert form.list_remote_branches("") == []


class TestBuildInput:
    def test_gives_every_form_setting_and_turns_popups_off(self):
        args, given = form.build_input(form_values(), "D:\\config\\settings.toml")
        assert given == {
            "source": "worktree",
            "remote_ref": "origin/main",
            "output_dir": "",
            "groups": ["gui"],
            "extras": [],
            "exclude": ["docs/**"],
            "include_export_ignored": False,
            "prune_winpython": True,
            "import_name": "",
            "installer": "uv",
            "winpython_archive_format": "zip",
            "virus_scan": False,
            "no_popup": True,
        }
        assert args.project_root == "D:\\work\\sample"
        assert args.config_path == "D:\\config\\settings.toml"
        assert args.python_version is None

    def test_passes_a_selected_python_as_the_argument(self):
        args, given = form.build_input(form_values(python_version="3.12"), None)
        assert args.python_version == "3.12"
        assert "python_version" not in given


class TestCommandArguments:
    @pytest.fixture
    def other_settings(self, tmp_path):
        """Settings files that differ from every value of the form."""
        write_text(
            tmp_path / "settings.toml",
            'source = "remote"\nremote_ref = "upstream/dev"\noutput_dir = \'D:\\x\'\n'
            'groups = ["docs"]\nextras = ["cuda"]\nexclude = ["tests"]\n'
            "include_export_ignored = true\nprune_winpython = false\n"
            'import_name = "other"\ninstaller = "pip"\n'
            'winpython_archive_format = "7z"\nvirus_scan = true\n',
        )
        return str(tmp_path / "settings.toml")

    @pytest.mark.parametrize(
        "changes",
        [
            {},
            {"groups": (), "exclude": (), "extras": ("cuda", "gpu")},
            {
                "source": "remote",
                "remote_ref": "origin/release",
                "output_dir": "D:\\out dir",
                "include_export_ignored": True,
                "prune_winpython": False,
                "import_name": "pkg",
                "installer": "pip",
                "winpython_archive_format": "7z",
                "virus_scan": True,
                "python_version": "3.14",
            },
            {"exclude": ("docs/**", "-foo"), "import_name": "-pkg"},
            {"exclude": ("-a b", "docs/**", "tests", "--foo", "x"), "groups": ("-g",)},
            {"project_root": "-sample", "output_dir": "-out", "remote_ref": "-ref"},
        ],
        ids=[
            "defaults",
            "empty lists",
            "every value changed",
            "leading hyphen",
            "leading hyphens between other values",
            "leading hyphens in paths and the ref",
        ],
    )
    def test_gives_the_same_settings_as_the_window_with_other_settings_files(
        self, changes, other_settings
    ):
        values = form_values(**changes)
        window_args, given = form.build_input(values, other_settings)
        command_args, command_given = cli.parse_arguments(
            [*form.command_arguments(values), "--config-path", other_settings]
        )
        window_cfg = dict(cli.load_settings(window_args, given))
        command_cfg = dict(cli.load_settings(command_args, command_given))
        window_cfg.pop("no_popup")
        command_cfg.pop("no_popup")
        assert command_cfg == window_cfg
        assert command_args.project_root == window_args.project_root
        assert command_args.python_version == window_args.python_version

    def test_leaves_out_the_python_version_for_auto(self):
        assert "--python-version" not in form.command_arguments(form_values())

    def test_writes_every_setting(self):
        assert form.command_arguments(form_values()) == [
            "--project-root",
            "D:\\work\\sample",
            "--source",
            "worktree",
            "--remote-ref",
            "origin/main",
            "--output-dir",
            "",
            "--groups",
            "gui",
            "--extras",
            "",
            "--exclude",
            "docs/**",
            "--no-include-export-ignored",
            "--prune-winpython",
            "--import-name",
            "",
            "--installer",
            "uv",
            "--winpython-archive-format",
            "zip",
            "--no-virus-scan",
        ]

    def test_joins_only_the_values_with_a_leading_hyphen_to_the_option(self):
        argv = form.command_arguments(
            form_values(exclude=("docs/**", "-foo"), import_name="-pkg")
        )
        start = argv.index("--exclude")
        assert argv[start : start + 3] == ["--exclude", "docs/**", "--exclude=-foo"]
        assert "--import-name=-pkg" in argv
        assert "--import-name" not in argv

    def test_leaves_out_the_project_root_when_empty(self):
        assert "--project-root" not in form.command_arguments(
            form_values(project_root="")
        )


@pytest.mark.parametrize(
    ("changes", "options"),
    [
        ({"import_name": 'a"b'}, "--import-name"),
        ({"output_dir": "D:\\100%"}, "--output-dir"),
        (
            {"import_name": 'a"b', "output_dir": "D:\\100%"},
            "--output-dir, --import-name",
        ),
        ({"exclude": ("%a%", "docs/**", '-"b"')}, "--exclude"),
        ({"project_root": "D:\\100%"}, "--project-root"),
    ],
    ids=["quote", "percent", "both", "several in one list", "project folder"],
)
def test_warns_about_the_options_with_a_quote_or_a_percent_sign(changes, options):
    assert (
        form.command_warning(form_values(**changes))
        == f'The command may not reproduce values with " or %: {options}'
    )


def test_gives_no_command_warning_without_a_quote_or_a_percent_sign():
    assert form.command_warning(form_values()) == ""


@pytest.mark.parametrize(
    ("patterns", "expected"),
    [
        ((), ""),
        (("docs/**", "tests"), ""),
        (
            ("docs/**", "a,b"),
            "A comma splits a pattern in two (same as --exclude a,b): a,b",
        ),
        (
            ("c,d", "docs/**", "a,b"),
            "A comma splits a pattern in two (same as --exclude a,b): c,d, a,b",
        ),
    ],
    ids=["no patterns", "no commas", "one", "several"],
)
def test_warns_about_the_exclude_patterns_with_a_comma(patterns, expected):
    assert form.exclude_warning(patterns) == expected


@pytest.mark.parametrize(
    ("argument", "expected"),
    [
        ("", '""'),
        ("--exclude=-foo", "--exclude=-foo"),
        ("--exclude=-a b", '"--exclude=-a b"'),
        ("D:\\my work\\sample", '"D:\\my work\\sample"'),
        ("a&b", '"a&b"'),
        ("C:\\build projects\\", '"C:\\build projects\\\\"'),
        ("C:\\a b\\\\", '"C:\\a b\\\\\\\\"'),
        ("docs/**", "docs/**"),
        ("origin/main", "origin/main"),
    ],
    ids=[
        "empty",
        "option with a value",
        "option with a value that has a space",
        "space",
        "ampersand",
        "trailing backslash",
        "two trailing backslashes",
        "glob",
        "plain",
    ],
)
def test_quotes_only_the_arguments_that_need_it(argument, expected):
    assert form.quote_argument(argument) == expected


@pytest.mark.skipif(sys.platform != "win32", reason="Windows argument parsing")
def test_a_windows_program_reads_the_quoted_arguments_back():
    """The arguments after a quoted path that ends with a backslash stay separate."""
    argv = [
        "--project-root",
        "C:\\build projects\\",
        "--groups",
        "",
        "--exclude",
        "a&b",
        "--exclude=-a b",
    ]
    command = (
        f'"{sys.executable}" -c "import json, sys; print(json.dumps(sys.argv[1:]))" '
        + " ".join(form.quote_argument(a) for a in argv)
    )
    result = subprocess.run(command, capture_output=True, text=True, check=True)
    assert json.loads(result.stdout) == argv


def test_formats_the_command_line():
    assert (
        form.format_command(["--project-root", "D:\\a b", "--groups", ""])
        == 'build-offline.bat --project-root "D:\\a b" --groups ""'
    )


def test_build_input_args_has_what_build_reads():
    """cli.Build reads project_root, config_path, and python_version from the arguments."""
    args, _given = form.build_input(form_values(), None)
    assert isinstance(args, argparse.Namespace)
    assert {"project_root", "config_path", "python_version"} <= set(vars(args))


def project_values(**changes) -> form.ProjectValues:
    values = form.ProjectValues(
        groups=("gui",),
        extras=("cuda",),
        exclude=("docs/**", "日本語"),
        import_name="sample",
        python_version="3.13",
        source="remote",
        remote_ref="origin/main",
    )
    return dataclasses.replace(values, **changes)


STATE_ENTRY = {
    "groups": ["gui"],
    "extras": [],
    "exclude": [],
    "import_name": "",
    "python_version": None,
    "source": "worktree",
    "remote_ref": "origin/main",
}


class TestWindowState:
    @pytest.fixture
    def path(self, tmp_path) -> str:
        """The state file, in a folder that does not exist yet."""
        return str(tmp_path / "build" / "window-state.json")

    @pytest.fixture
    def root(self, tmp_path) -> str:
        return str(tmp_path / "日本語 project")

    @staticmethod
    def remembered(path, root) -> form.ProjectValues | None:
        return form.read_window_state(path).projects.get(form.project_key(root))

    @staticmethod
    def files_beside(path) -> list[str]:
        """The files in the folder of the state file, without the lock file, which stays."""
        names = os.listdir(os.path.dirname(path))
        return [name for name in names if not name.endswith(".lock")]

    @pytest.mark.parametrize(
        "values",
        [
            project_values(),
            project_values(
                groups=(), extras=(), exclude=(), import_name="", python_version=None
            ),
            project_values(groups=("a", "b", "c"), source="worktree"),
        ],
        ids=["one of each", "empty", "many groups"],
    )
    def test_reads_back_what_was_written(self, path, root, values):
        form.remember_project(path, root, values)
        assert self.remembered(path, root) == values
        assert form.read_window_state(path).warning == ""

    def test_writes_the_documented_format(self, path, root):
        values = project_values(
            extras=(),
            exclude=(),
            import_name="",
            python_version=None,
            source="worktree",
        )
        form.remember_project(path, root, values)
        with open(path, encoding="utf-8") as f:
            assert json.load(f) == {
                "version": 1,
                "projects": {form.project_key(root): STATE_ENTRY},
            }
        assert self.files_beside(path) == ["window-state.json"]

    def test_keeps_the_other_projects(self, path, root, tmp_path):
        other = str(tmp_path / "other")
        form.remember_project(path, other, project_values(import_name="other"))
        form.remember_project(path, root, project_values(import_name="old"))
        form.remember_project(path, root, project_values(import_name="new"))
        assert self.remembered(path, other) == project_values(import_name="other")
        assert self.remembered(path, root) == project_values(import_name="new")

    def test_forgets_only_the_given_project(self, path, root, tmp_path):
        other = str(tmp_path / "other")
        form.remember_project(path, other, project_values())
        form.remember_project(path, root, project_values())
        form.forget_project(path, root)
        assert self.remembered(path, root) is None
        assert self.remembered(path, other) == project_values()

    def test_forgetting_an_unknown_project_writes_nothing(self, path, root):
        form.forget_project(path, root)
        assert not os.path.exists(path)

    @pytest.mark.skipif(sys.platform != "win32", reason="Windows paths")
    def test_the_case_and_the_separators_do_not_make_another_project(self, path):
        form.remember_project(path, "D:\\Work\\Sample", project_values())
        assert self.remembered(path, "d:/work/sample/") == project_values()
        assert list(form.read_window_state(path).projects) == ["d:\\work\\sample"]

    def test_a_missing_file_gives_no_values_and_a_reason_but_no_warning(self, path):
        """Before the first build there is nothing wrong to warn about."""
        state = form.read_window_state(path)
        assert state.projects == {}
        assert state.problem == "the file does not exist"
        assert state.warning == ""

    @pytest.mark.parametrize(
        ("text", "reason"),
        [
            ("", "not valid JSON"),
            ("{", "not valid JSON"),
            ("[]", "not an object"),
            ('{"projects": {}}', "version is not 1"),
            ('{"version": 2, "projects": {}}', "version is not 1"),
            ('{"version": true, "projects": {}}', "version is not 1"),
            ('{"version": 1.0, "projects": {}}', "version is not 1"),
            ('{"version": 1}', "projects is not an object"),
            ('{"version": 1, "projects": {"p": []}}', "the values of p are not"),
            ('{"version": 1, "projects": {"p": {}}}', "'groups' of p is missing"),
        ],
    )
    def test_a_file_with_the_wrong_content_is_ignored_with_the_reason(
        self, path, text, reason
    ):
        write_text(path, text)
        state = form.read_window_state(path)
        assert state.projects == {}
        assert state.problem.startswith(reason)
        assert state.warning == f"Ignored .build\\window-state.json: {state.problem}"

    @pytest.mark.parametrize(
        ("key", "value", "reason"),
        [
            ("groups", "gui", "'groups' of p is not an array of strings"),
            ("exclude", [1], "'exclude' of p is not an array of strings"),
            ("import_name", None, "'import_name' of p is not a string"),
            ("python_version", 3.13, "'python_version' of p is not a string"),
            ("source", "other", "'source' of p is not worktree or remote"),
        ],
    )
    def test_a_value_of_the_wrong_type_is_ignored_with_the_reason(
        self, path, key, value, reason
    ):
        projects = {"p": {**STATE_ENTRY, key: value}}
        write_text(path, json.dumps({"version": 1, "projects": projects}))
        state = form.read_window_state(path)
        assert state.projects == {}
        assert state.problem == reason

    def test_a_file_that_is_not_utf8_is_ignored(self, path):
        os.makedirs(os.path.dirname(path))
        with open(path, "wb") as f:
            f.write(b"\xff\xfe{")
        assert form.read_window_state(path).problem.startswith("not valid JSON")

    def test_the_next_write_replaces_a_broken_file(self, path, root):
        write_text(path, "{")
        form.remember_project(path, root, project_values())
        assert self.remembered(path, root) == project_values()

    def test_a_file_that_cannot_be_replaced_is_an_error_and_leaves_nothing_behind(
        self, path, root
    ):
        os.makedirs(path)
        assert form.read_window_state(path).problem
        with pytest.raises(OSError, match="window-state"):
            form.remember_project(path, root, project_values())
        assert self.files_beside(path) == ["window-state.json"]

    @pytest.mark.skipif(sys.platform != "win32", reason="locks only on Windows")
    def test_writing_at_the_same_time_keeps_every_project(self, path, tmp_path):
        """Two windows can build at the same moment; each lock belongs to a file handle, as between processes."""
        roots = [str(tmp_path / f"project{i}") for i in range(8)]
        start = threading.Barrier(len(roots))
        errors = []

        def write(root):
            start.wait(timeout=30)
            try:
                for _ in range(5):
                    form.remember_project(path, root, project_values())
            except OSError as e:
                errors.append(e)

        threads = [threading.Thread(target=write, args=(root,)) for root in roots]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)
        assert errors == []
        assert set(form.read_window_state(path).projects) == {
            form.project_key(root) for root in roots
        }

    def test_reading_leaves_no_file_behind(self, path, root):
        """Reading must work also where the user cannot write."""
        text = json.dumps({"version": 1, "projects": {}})
        write_text(path, text)
        assert form.read_window_state(path) == form.WindowState({})
        assert os.listdir(os.path.dirname(path)) == ["window-state.json"]

    @pytest.mark.skipif(sys.platform != "win32", reason="locks only on Windows")
    def test_gives_up_when_another_window_keeps_the_file(self, path, root, monkeypatch):
        import msvcrt

        form.remember_project(path, root, project_values())
        monkeypatch.setattr(form, "LOCK_WAIT_SECONDS", 0.05)
        with open(f"{path}.lock", "r+b") as f:
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            with pytest.raises(OSError, match="another window is using"):
                form.remember_project(path, root, project_values(import_name="new"))
            assert self.remembered(path, root) == project_values()


class TestProjectValues:
    def test_only_the_values_of_the_project_are_remembered(self, tmp_path):
        """The other values stay those of the form they are applied to (the settings files)."""
        path = str(tmp_path / "window-state.json")
        built = form_values(
            groups=("dev",),
            extras=("cuda",),
            exclude=("a",),
            import_name="name",
            python_version="3.12",
            source="remote",
            remote_ref="origin/develop",
            installer="pip",
            output_dir="D:\\out",
            winpython_archive_format="7z",
            prune_winpython=False,
            virus_scan=True,
            include_export_ignored=True,
        )
        form.remember_project(path, built.project_root, form.project_values(built))
        [values] = form.read_window_state(path).projects.values()
        assert form.apply_project_values(form_values(), values) == form_values(
            groups=("dev",),
            extras=("cuda",),
            exclude=("a",),
            import_name="name",
            python_version="3.12",
            source="remote",
            remote_ref="origin/develop",
        )

    def test_the_arguments_take_priority_over_the_remembered_values(self):
        remembered = project_values()
        initial = project_values(groups=(), exclude=(), import_name="initial")
        assert form.values_to_restore(
            remembered, initial, ["groups", "import_name", "installer"]
        ) == (project_values(groups=(), import_name="initial"), ())

    def test_uses_auto_with_a_warning_for_a_python_no_longer_supported(self):
        remembered = project_values(python_version="3.10")
        assert form.values_to_restore(remembered, project_values(), []) == (
            project_values(python_version=None),
            ("Python 3.10 from the last build is not supported; using Auto",),
        )

    def test_gives_no_python_warning_when_the_argument_takes_priority(self):
        remembered = project_values(python_version="3.10")
        assert form.values_to_restore(
            remembered, project_values(), ["python_version"]
        ) == (project_values(), ())
