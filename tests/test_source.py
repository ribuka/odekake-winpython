"""Exercises remote sources using local repositories without network access."""

import subprocess
import zipfile
from dataclasses import dataclass
from pathlib import Path

import pytest

from odekake import BuildError, cli, log
from odekake.project import get_project_files
from odekake.source import (
    assert_internal_path_dependencies,
    clone_remote_source,
    worktree_provenance,
)


def git(root, *args):
    return subprocess.run(
        ["git", "-C", str(root), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture
def repository(tmp_path, monkeypatch):
    config = tmp_path / "gitconfig"
    config.write_text("[core]\n    autocrlf = false\n", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_AUTHOR_NAME", "Test")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "test@example.invalid")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "Test")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "test@example.invalid")
    root = tmp_path / "project"
    root.mkdir()
    git(root, "init", "-b", "main")
    (root / "pyproject.toml").write_text(
        '[project]\nname = "sample"\nversion = "1.0"\n', encoding="utf-8"
    )
    (root / "uv.lock").write_text("version = 1\n", encoding="utf-8")
    (root / ".python-version").write_text("3.13\n", encoding="utf-8")
    (root / "code.py").write_bytes(b"committed\n")
    (root / ".gitattributes").write_text("hidden export-ignore\n", encoding="utf-8")
    (root / "hidden").write_text("hidden\n", encoding="utf-8")
    git(root, "add", ".")
    git(root, "commit", "-m", "Initial")
    bare = tmp_path / "remote.git"
    subprocess.run(
        ["git", "clone", "--bare", str(root), str(bare)],
        check=True,
        capture_output=True,
    )
    git(root, "remote", "add", "origin", str(bare))
    return root, bare


def test_remote_ahead_excludes_worktree_changes_and_preserves_attributes(
    repository, tmp_path
):
    root, bare = repository
    upstream = tmp_path / "upstream"
    subprocess.run(
        ["git", "clone", str(bare), str(upstream)], check=True, capture_output=True
    )
    (upstream / "code.py").write_text("remote\n", encoding="utf-8")
    git(upstream, "commit", "-am", "Advance")
    git(upstream, "push", "origin", "main")
    expected = git(upstream, "rev-parse", "HEAD")
    (root / "code.py").write_text("dirty\n", encoding="utf-8")
    (root / "untracked").write_text("extra", encoding="utf-8")
    (root / ".gitattributes").write_text("", encoding="utf-8")
    clone = tmp_path / "clone"
    assert clone_remote_source(str(root), str(clone), "origin/main") == expected
    assert git(root, "rev-parse", "HEAD") != expected
    assert (root / "code.py").read_text() == "dirty\n"
    assert (clone / "code.py").read_text() == "remote\n"
    files = get_project_files(str(clone), [])
    assert "untracked" not in files
    assert "hidden" not in files
    assert "hidden" in get_project_files(str(clone), [], True)
    assert "code.py" not in get_project_files(str(clone), ["*.py"])


@pytest.mark.parametrize(
    "ref", ["origin/missing", "main", "v1.0", "origin/HEAD", "origin/main~1", ""]
)
def test_rejects_non_remote_or_missing_refs(repository, tmp_path, ref):
    root, _ = repository
    git(root, "tag", "v1.0")
    with pytest.raises(BuildError):
        clone_remote_source(str(root), str(tmp_path / "clone"), ref)


def test_fetch_failure_does_not_use_cached_ref(repository, tmp_path):
    root, _ = repository
    git(root, "fetch", "origin")
    git(root, "remote", "set-url", "origin", str(tmp_path / "missing.git"))
    with pytest.raises(BuildError, match="External command failed"):
        clone_remote_source(str(root), str(tmp_path / "clone"), "origin/main")
    assert not (tmp_path / "clone").exists()


def test_remote_subfolder_is_rejected_before_fetch(repository, tmp_path, monkeypatch):
    root, _ = repository
    subfolder = root / "app"
    subfolder.mkdir()
    git(root, "remote", "set-url", "origin", str(tmp_path / "missing.git"))
    refs_before = git(root, "for-each-ref", "refs/remotes")
    with pytest.raises(BuildError, match="repository top level"):
        clone_remote_source(str(subfolder), str(tmp_path / "clone"), "origin/main")
    assert git(root, "for-each-ref", "refs/remotes") == refs_before
    assert not (tmp_path / "clone").exists()
    work = tmp_path / "work"
    work.mkdir()
    marker = work / "previous-failure"
    marker.write_text("keep", encoding="utf-8")
    monkeypatch.setattr(cli, "WORK_DIR", str(work))
    args, given = cli.parse_arguments(
        ["--project-root", str(subfolder), "--source", "remote"]
    )
    with pytest.raises(BuildError, match="repository top level"):
        cli.Build(args, given).run()
    assert marker.read_text() == "keep"


def test_deleted_remote_branch_does_not_use_cached_ref(repository, tmp_path):
    root, _bare = repository
    git(root, "branch", "removed")
    git(root, "push", "origin", "removed")
    git(root, "push", "origin", "--delete", "removed")
    git(root, "update-ref", "refs/remotes/origin/removed", "HEAD")
    with pytest.raises(BuildError, match="External command failed"):
        clone_remote_source(str(root), str(tmp_path / "clone"), "origin/removed")


def test_fetches_remote_with_slashes_and_branch_outside_default_refspec(
    repository, tmp_path
):
    root, bare = repository
    git(root, "remote", "add", "team/upstream", str(bare))
    git(
        root,
        "config",
        "remote.team/upstream.fetch",
        "+refs/heads/other:refs/remotes/team/upstream/other",
    )
    assert clone_remote_source(
        str(root), str(tmp_path / "clone"), "team/upstream/main"
    ) == git(root, "rev-parse", "HEAD")


@pytest.mark.parametrize("kind", ["path", "directory", "editable", "virtual"])
@pytest.mark.parametrize(
    "value",
    ["../outside", "nested/../../outside", "C:/outside", "/outside", "..\\outside"],
)
def test_rejects_external_lock_paths(tmp_path, kind, value):
    (tmp_path / "uv.lock").write_text(
        f"[[package]]\nname = \"dep\"\nsource = {{ {kind} = '{value}' }}\n",
        encoding="utf-8",
    )
    with pytest.raises(BuildError, match="outside the repository"):
        assert_internal_path_dependencies(str(tmp_path))


def test_accepts_internal_workspace_and_registry_sources(tmp_path):
    (tmp_path / "packages/member").mkdir(parents=True)
    (tmp_path / "uv.lock").write_text(
        '[[package]]\nsource = { editable = "." }\n'
        '[[package]]\nsource = { directory = "packages/member" }\n'
        '[[package]]\nsource = { registry = "https://example.invalid/simple" }\n',
        encoding="utf-8",
    )
    assert_internal_path_dependencies(str(tmp_path))


def test_rejects_internal_dependency_missing_from_clone(tmp_path):
    (tmp_path / "uv.lock").write_text(
        '[[package]]\nname = "dep"\nsource = { path = "wheels/dep.whl" }\n',
        encoding="utf-8",
    )
    with pytest.raises(BuildError, match="missing from the clone"):
        assert_internal_path_dependencies(str(tmp_path))


def test_worktree_clean_dirty_and_ignored_files(repository, logs):
    root, _ = repository
    sha, clean = worktree_provenance(str(root))
    assert clean and sha == git(root, "rev-parse", "HEAD")
    (root / ".gitignore").write_text("ignored\n", encoding="utf-8")
    git(root, "add", ".gitignore")
    git(root, "commit", "-m", "Ignore")
    (root / "ignored").write_text("ignored", encoding="utf-8")
    assert worktree_provenance(str(root))[1]
    (root / "new").write_text("new", encoding="utf-8")
    with pytest.raises(BuildError, match="Changed files: 1"):
        worktree_provenance(str(root))
    assert not any("Warning:" in message for message in logs)
    (root / "new").unlink()
    (root / "code.py").write_text("dirty", encoding="utf-8")
    with pytest.raises(BuildError, match="Changed files: 1"):
        worktree_provenance(str(root))


def test_worktree_without_commits(repository, tmp_path, logs):
    root = tmp_path / "unborn"
    root.mkdir()
    git(root, "init", "-b", "main")
    assert worktree_provenance(str(root)) == ("(no commits)", True)
    assert any("(no commits)" in message for message in logs)


class FakeCommands:
    """Replaces log.run: runs git, fakes uv and WinPython's python, and records what uv received."""

    def __init__(self):
        self.run_git = log.run
        self.uv_roots = []
        self.wheel_sources = []

    def __call__(self, command, args, **kwargs):
        if command == "git":
            return self.run_git(command, args, **kwargs)
        if command == "uv":
            return self.uv(args)
        if "import importlib.metadata" in args[-1]:
            return "1.0\n"
        return ""

    def uv(self, args):
        if args == ["--version"]:
            return "uv test"
        if args[0] == "build":
            self.build_wheel(args)
            return ""
        self.uv_roots.append(args[args.index("--project") + 1])
        if args[0] == "export":
            Path(args[args.index("--output-file") + 1]).write_text("", encoding="utf-8")
        return ""

    def build_wheel(self, args):
        source_dir = Path(args[args.index("--directory") + 1])
        self.wheel_sources.append(
            sorted(
                p.relative_to(source_dir).as_posix()
                for p in source_dir.rglob("*")
                if p.is_file()
            )
        )
        out_dir = Path(args[args.index("--out-dir") + 1])
        with zipfile.ZipFile(out_dir / "sample-1.0-py3-none-any.whl", "w") as w:
            w.writestr("sample-1.0.dist-info/METADATA", "Version: 1.0\n")


def fake_expand_winpython(archive, destination, work_dir):
    destination = Path(destination)
    (destination / "python/Lib/site-packages").mkdir(parents=True)
    (destination / "python/python.exe").write_bytes(b"test")


def change_target_outside_source(root, mode):
    """Changes the target so that only a build from the selected source gives the expected ZIP.

    Returns the commit the build should record.
    """
    if mode == "remote":
        (root / "pyproject.toml").unlink()
        (root / "uv.lock").unlink()
        (root / ".python-version").write_text("3.99", encoding="utf-8")
        (root / "code.py").write_text("dirty", encoding="utf-8")
        (root / "extra").write_text("extra", encoding="utf-8")
        return git(root, "rev-parse", "HEAD")
    (root / ".gitignore").write_text("ignored\n", encoding="utf-8")
    git(root, "add", ".gitignore")
    git(root, "commit", "-m", "Ignore")
    (root / "ignored").write_text("ignored", encoding="utf-8")
    return git(root, "rev-parse", "HEAD")


@dataclass
class FinishedBuild:
    mode: str
    root: Path
    expected_commit: str
    work: Path
    commands: FakeCommands
    build: cli.Build
    zip_path: Path


@pytest.fixture(params=["remote", "worktree"])
def finished_build(request, repository, tmp_path, monkeypatch):
    """Runs a build from the remote or the worktree with WinPython and uv faked."""
    mode = request.param
    root, _ = repository
    expected_commit = change_target_outside_source(root, mode)
    work = tmp_path / "work"
    monkeypatch.setattr(cli, "WORK_DIR", str(work))
    monkeypatch.setattr(log, "open_log_file", lambda *args: None)
    commands = FakeCommands()
    monkeypatch.setattr(log, "run", commands)
    monkeypatch.setattr(cli.winpython, "get_winpython_archive", lambda *args: "unused")
    monkeypatch.setattr(cli.winpython, "expand_winpython", fake_expand_winpython)
    monkeypatch.setattr(cli.ziputil, "get_system_tar_path", lambda: "unused")
    args, given = cli.parse_arguments(
        [
            "--project-root",
            str(root),
            "--source",
            mode,
            "--output-dir",
            str(tmp_path),
            "--no-popup",
        ]
    )
    build = cli.Build(args, given)
    build.run()
    zip_path = next(tmp_path.glob("sample-1.0_*.zip"))
    return FinishedBuild(mode, root, expected_commit, work, commands, build, zip_path)


def test_build_runs_uv_on_selected_source(finished_build):
    source_root = (
        str(finished_build.work / "source")
        if finished_build.mode == "remote"
        else str(finished_build.root)
    )
    assert finished_build.commands.uv_roots == [source_root, source_root]


def test_build_zip_holds_committed_files_of_selected_source(finished_build):
    with zipfile.ZipFile(finished_build.zip_path) as archive:
        assert archive.read("code.py") == b"committed\n"
        assert "extra" not in archive.namelist()
        assert "hidden" not in archive.namelist()


def test_build_builds_wheel_from_copy_of_zip_files(finished_build):
    # The wheel is built from a copy of the files in the ZIP, not in the target project
    with zipfile.ZipFile(finished_build.zip_path) as archive:
        assert finished_build.commands.wheel_sources == [
            sorted(name for name in archive.namelist() if name != "winpython.zip")
        ]


def test_build_places_project_metadata_in_winpython(finished_build, logs):
    with (
        zipfile.ZipFile(finished_build.zip_path) as archive,
        archive.open("winpython.zip") as inner,
        zipfile.ZipFile(inner) as wp,
    ):
        assert "python/Lib/site-packages/sample-1.0.dist-info/METADATA" in (
            wp.namelist()
        )
    assert not any("differs" in message for message in logs)


def test_build_result_records_selected_source(finished_build):
    result_text = finished_build.build.result_text
    assert f"Source: {finished_build.mode}" in result_text
    if finished_build.mode == "remote":
        assert "origin/main" in result_text
    else:
        assert "Worktree: clean" in result_text
    assert finished_build.expected_commit in result_text


def test_build_removes_work_folder(finished_build):
    assert not finished_build.work.exists()


@pytest.mark.parametrize("subfolder", [False, True])
def test_worktree_validation_failure_preserves_previous_work(
    repository, tmp_path, monkeypatch, subfolder
):
    root, _ = repository
    if subfolder:
        app = root / "app"
        app.mkdir()
        for name in ("pyproject.toml", "uv.lock", ".python-version"):
            (app / name).write_bytes((root / name).read_bytes())
        git(root, "add", ".")
        git(root, "commit", "-m", "Add subproject")
        root = app
    work = tmp_path / "work"
    work.mkdir()
    marker = work / "previous-failure"
    marker.write_text("keep", encoding="utf-8")
    monkeypatch.setattr(cli, "WORK_DIR", str(work))
    monkeypatch.setattr(log, "open_log_file", lambda *args: None)
    args, given = cli.parse_arguments(
        [
            "--project-root",
            str(root),
            "--source",
            "worktree",
            "--output-dir",
            str(tmp_path / "missing"),
        ]
    )
    with pytest.raises(BuildError, match="Output folder not found"):
        cli.Build(args, given).run()
    assert marker.read_text() == "keep"


@pytest.mark.parametrize("staged", [False, True])
def test_unborn_project_is_dirty(repository, tmp_path, staged):
    root = tmp_path / "unborn-project"
    root.mkdir()
    git(root, "init", "-b", "main")
    for name in ("pyproject.toml", "uv.lock"):
        (root / name).write_text("", encoding="utf-8")
    if staged:
        git(root, "add", ".")
    with pytest.raises(BuildError, match="Changed files: 2"):
        worktree_provenance(str(root))


def test_counts_rename_and_untracked_files_without_exposing_paths(repository, logs):
    root, _ = repository
    git(root, "mv", "code.py", "private renamed file.py")
    (root / "hidden").unlink()
    (root / "private folder").mkdir()
    for name in ("a file.txt", "日本語.txt"):
        (root / "private folder" / name).write_text("extra", encoding="utf-8")
    git(root, "config", "status.showUntrackedFiles", "no")
    with pytest.raises(BuildError, match="Changed files: 4") as error:
        worktree_provenance(str(root))
    output = "\n".join(logs) + str(error.value)
    for name in ("code.py", "hidden", "private", "日本語", "a file.txt"):
        assert name not in output


@pytest.mark.parametrize(
    "kind", ["modified", "staged", "untracked", "deleted", "outside"]
)
def test_dirty_build_stops_before_preparation(repository, tmp_path, monkeypatch, kind):
    root, _ = repository
    target = root
    if kind == "untracked":
        (root / "extra").write_text("new", encoding="utf-8")
    elif kind == "deleted":
        (root / "code.py").unlink()
    elif kind == "outside":
        target = root / "app"
        target.mkdir()
        for name in ("pyproject.toml", "uv.lock"):
            (target / name).write_bytes((root / name).read_bytes())
        git(root, "add", ".")
        git(root, "commit", "-m", "Add app")
        (root / "code.py").write_text("modified", encoding="utf-8")
    else:
        (root / "code.py").write_text("modified", encoding="utf-8")
        if kind == "staged":
            git(root, "add", "code.py")

    def unexpected(*args, **kwargs):
        pytest.fail("Dirty worktree reached build preparation")

    monkeypatch.setattr(cli, "prepare_work_folder", unexpected)
    monkeypatch.setattr(cli.winpython, "get_winpython_archive", unexpected)
    args, given = cli.parse_arguments(["--project-root", str(target)])
    with pytest.raises(BuildError, match="Changed files: 1"):
        cli.Build(args, given).run()
