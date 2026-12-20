"""Tests for src/odekake/distinfo.py. Wheels are created with zipfile; uv build is not run (it needs the network)."""

import base64
import csv
import hashlib
import importlib.metadata
import os
import zipfile
from pathlib import Path

import pytest

from odekake import BuildError, log
from odekake.distinfo import (
    build_wheel,
    get_dist_info_dir,
    install_dist_info,
    record_hash,
)

METADATA = "Metadata-Version: 2.4\nName: foo-bar\nVersion: 1.2.3\n"
ENTRY_POINTS = "[demo.plugins]\nx = foo_bar:f\n"


def make_wheel(path, entries: dict[str, str]) -> str:
    """Creates a wheel (a zip) at path with the given entry names and text contents."""
    with zipfile.ZipFile(path, "w") as zf:
        for name, text in entries.items():
            zf.writestr(name, text)
    return str(path)


def foo_wheel(tmp_path, **extra: str) -> str:
    """A wheel of foo-bar 1.2.3 with a package file, entry points, a license, and the wheel's own RECORD."""
    entries = {
        "foo_bar/__init__.py": "def f(): pass\n",
        "foo_bar-1.2.3.dist-info/METADATA": METADATA,
        "foo_bar-1.2.3.dist-info/WHEEL": "Wheel-Version: 1.0\n",
        "foo_bar-1.2.3.dist-info/entry_points.txt": ENTRY_POINTS,
        "foo_bar-1.2.3.dist-info/licenses/LICENSE": "MIT\n",
        "foo_bar-1.2.3.dist-info/RECORD": "foo_bar/__init__.py,sha256=x,14\n",
        **extra,
    }
    return make_wheel(tmp_path / "foo_bar-1.2.3-py3-none-any.whl", entries)


def read_record(site_packages) -> list[list[str]]:
    with open(
        os.path.join(site_packages, "foo_bar-1.2.3.dist-info", "RECORD"),
        encoding="utf-8",
        newline="",
    ) as f:
        return list(csv.reader(f))


class TestGetDistInfoDir:
    def test_returns_the_single_dist_info_folder(self):
        names = ["foo/__init__.py", "foo-1.dist-info/METADATA", "foo-1.dist-info/WHEEL"]
        assert get_dist_info_dir(names) == "foo-1.dist-info"

    def test_ignores_dist_info_folders_that_are_not_at_the_top(self):
        names = ["foo/x.dist-info/METADATA", "foo-1.dist-info/METADATA"]
        assert get_dist_info_dir(names) == "foo-1.dist-info"

    @pytest.mark.parametrize(
        "names",
        [
            ["foo/__init__.py"],
            ["a-1.dist-info/METADATA", "b-1.dist-info/METADATA"],
        ],
    )
    def test_fails_unless_there_is_exactly_one(self, names):
        with pytest.raises(BuildError, match="exactly one .dist-info"):
            get_dist_info_dir(names)


def test_record_hash_is_urlsafe_base64_of_sha256_without_padding():
    data = b"hello"
    expected = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode()
    assert record_hash(data) == "sha256=" + expected.rstrip("=")
    assert "=" not in record_hash(data).removeprefix("sha256=")


class TestInstallDistInfo:
    def test_places_only_the_dist_info(self, tmp_path):
        site = tmp_path / "site-packages"
        site.mkdir()
        assert install_dist_info(foo_wheel(tmp_path), str(site)) == (
            "foo_bar-1.2.3.dist-info"
        )
        assert sorted(os.listdir(site)) == ["foo_bar-1.2.3.dist-info"]
        placed = site / "foo_bar-1.2.3.dist-info"
        assert sorted(os.listdir(placed)) == [
            "INSTALLER",
            "METADATA",
            "RECORD",
            "WHEEL",
            "entry_points.txt",
            "licenses",
        ]
        assert (placed / "METADATA").read_text(encoding="utf-8") == METADATA
        assert (placed / "licenses" / "LICENSE").read_text(encoding="utf-8") == "MIT\n"
        assert (placed / "INSTALLER").read_text(
            encoding="utf-8"
        ) == "odekake-winpython\n"

    def test_importlib_metadata_finds_the_version_and_entry_points(self, tmp_path):
        site = tmp_path / "site-packages"
        site.mkdir()
        install_dist_info(foo_wheel(tmp_path), str(site))
        dist = importlib.metadata.Distribution.at(site / "foo_bar-1.2.3.dist-info")
        assert dist.version == "1.2.3"
        assert [ep.value for ep in dist.entry_points] == ["foo_bar:f"]
        found = list(importlib.metadata.distributions(name="foo-bar", path=[str(site)]))
        assert [d.version for d in found] == ["1.2.3"]

    def test_record_lists_only_the_placed_files_with_hashes(self, tmp_path):
        site = tmp_path / "site-packages"
        site.mkdir()
        install_dist_info(foo_wheel(tmp_path), str(site))
        rows = read_record(site)
        assert [row[0] for row in rows] == [
            "foo_bar-1.2.3.dist-info/INSTALLER",
            "foo_bar-1.2.3.dist-info/METADATA",
            "foo_bar-1.2.3.dist-info/WHEEL",
            "foo_bar-1.2.3.dist-info/entry_points.txt",
            "foo_bar-1.2.3.dist-info/licenses/LICENSE",
            "foo_bar-1.2.3.dist-info/RECORD",
        ]
        assert rows[-1] == ["foo_bar-1.2.3.dist-info/RECORD", "", ""]
        for path, digest, size in rows[:-1]:
            with open(site / path, "rb") as f:
                data = f.read()
            assert (digest, size) == (record_hash(data), str(len(data)))

    def test_record_works_for_importlib_metadata_files(self, tmp_path):
        site = tmp_path / "site-packages"
        site.mkdir()
        install_dist_info(foo_wheel(tmp_path), str(site))
        dist = importlib.metadata.Distribution.at(site / "foo_bar-1.2.3.dist-info")
        files = dist.files
        assert files is not None
        assert all(Path(f.locate()).is_file() for f in files)

    def test_replaces_the_installer_and_drops_record_signatures(self, tmp_path):
        wheel = foo_wheel(
            tmp_path,
            **{
                "foo_bar-1.2.3.dist-info/INSTALLER": "pip\n",
                "foo_bar-1.2.3.dist-info/RECORD.jws": "{}",
                "foo_bar-1.2.3.dist-info/RECORD.p7s": "x",
            },
        )
        site = tmp_path / "site-packages"
        site.mkdir()
        install_dist_info(wheel, str(site))
        placed = site / "foo_bar-1.2.3.dist-info"
        assert not (placed / "RECORD.jws").exists()
        assert not (placed / "RECORD.p7s").exists()
        assert (placed / "INSTALLER").read_text(
            encoding="utf-8"
        ) == "odekake-winpython\n"

    def test_logs_the_placed_files(self, tmp_path, logs):
        site = tmp_path / "site-packages"
        site.mkdir()
        install_dist_info(foo_wheel(tmp_path), str(site))
        assert "  foo_bar-1.2.3.dist-info/METADATA" in logs
        assert logs[-1] == "  foo_bar-1.2.3.dist-info/RECORD"

    def test_fails_when_the_dist_info_already_exists(self, tmp_path):
        site = tmp_path / "site-packages"
        (site / "foo_bar-1.2.3.dist-info").mkdir(parents=True)
        with pytest.raises(BuildError, match="already exists"):
            install_dist_info(foo_wheel(tmp_path), str(site))

    @pytest.mark.parametrize(
        "name",
        [
            "foo_bar-1.2.3.dist-info/../evil.pth",
            "foo_bar-1.2.3.dist-info//evil",
            "foo_bar-1.2.3.dist-info/a\\..\\..\\evil",
            "foo_bar-1.2.3.dist-info/C:evil",
        ],
    )
    def test_rejects_unsafe_entry_names(self, tmp_path, name):
        site = tmp_path / "site-packages"
        site.mkdir()
        with pytest.raises(BuildError, match="Unsafe entry name"):
            install_dist_info(foo_wheel(tmp_path, **{name: "x"}), str(site))
        assert os.listdir(site) == []


class TestBuildWheel:
    def test_runs_uv_build_in_the_source_folder_and_returns_the_wheel(
        self, tmp_path, monkeypatch
    ):
        calls = []

        def fake_run(file_path, args, **kwargs):
            calls.append((file_path, args))
            out_dir = args[args.index("--out-dir") + 1]
            make_wheel(os.path.join(out_dir, "foo-1-py3-none-any.whl"), {})

        monkeypatch.setattr(log, "run", fake_run)
        out_dir = str(tmp_path / "out[1]")
        wheel = build_wheel("SRC", out_dir, "PY")
        assert wheel == os.path.join(out_dir, "foo-1-py3-none-any.whl")
        assert calls == [
            (
                "uv",
                [
                    "build",
                    "--directory",
                    "SRC",
                    "--wheel",
                    "--out-dir",
                    out_dir,
                    "--python",
                    "PY",
                ],
            )
        ]

    def test_fails_when_no_wheel_is_built(self, tmp_path, monkeypatch):
        monkeypatch.setattr(log, "run", lambda *args, **kwargs: None)
        with pytest.raises(BuildError, match="0 found"):
            build_wheel("SRC", str(tmp_path / "out"), "PY")
