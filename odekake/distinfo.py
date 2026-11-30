"""Placing the target project's metadata (dist-info) into WinPython.

The project's code itself is not installed (src\\ is read through the .pth file), so only the
dist-info of its wheel is placed, for importlib.metadata.
"""

import base64
import csv
import glob
import hashlib
import io
import os
import posixpath
import zipfile

from odekake import BuildError, log

INSTALLER_NAME = "odekake-winpython"

# Files of the wheel's dist-info that are not placed as they are.
# RECORD lists the package files that are not placed, so it is written again.
# The signatures of RECORD would no longer match it. INSTALLER is written by us.
REPLACED_FILES = {"RECORD", "RECORD.jws", "RECORD.p7s", "INSTALLER"}


def build_wheel(source_dir: str, out_dir: str, python: str) -> str:
    """Builds the wheel of the project in source_dir with uv build into out_dir and returns its path.

    Run in source_dir, a copy of the project files: some build backends (such as setuptools)
    write build\\ and *.egg-info into the folder they build.
    """
    os.makedirs(out_dir, exist_ok=True)
    log.run(
        "uv",
        [
            "build",
            "--directory",
            source_dir,
            "--wheel",
            "--out-dir",
            out_dir,
            "--python",
            python,
        ],
    )
    wheels = glob.glob(os.path.join(glob.escape(out_dir), "*.whl"))
    if len(wheels) != 1:
        raise BuildError(
            f"uv build did not produce exactly one wheel in {out_dir}: {len(wheels)} found"
        )
    return wheels[0]


def get_dist_info_dir(names: list[str]) -> str:
    """Returns the name of the single top-level *.dist-info folder among the entry names of a wheel."""
    dirs = sorted(
        {
            name.split("/", 1)[0]
            for name in names
            if "/" in name and name.split("/", 1)[0].endswith(".dist-info")
        }
    )
    if len(dirs) != 1:
        raise BuildError(
            f"The wheel must have exactly one .dist-info folder: {', '.join(dirs) or 'none'}"
        )
    return dirs[0]


def record_hash(data: bytes) -> str:
    """Returns the hash of a file in the format of RECORD (sha256=<urlsafe base64 without padding>)."""
    digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest())
    return "sha256=" + digest.rstrip(b"=").decode("ascii")


def install_dist_info(wheel: str, site_packages: str) -> str:
    """Places only the dist-info of the wheel into site_packages and returns its folder name.

    The files of the dist-info are placed as they are, except that RECORD is written again to list
    only the placed files, and INSTALLER is written as odekake-winpython.
    """
    with zipfile.ZipFile(wheel) as zf:
        dist_info = get_dist_info_dir(zf.namelist())
        destination = os.path.join(site_packages, dist_info)
        if os.path.exists(destination):
            raise BuildError(
                f"The dist-info already exists in WinPython: {destination}"
            )

        files: dict[str, bytes] = {}
        for info in zf.infolist():
            name = info.filename
            if info.is_dir() or not name.startswith(dist_info + "/"):
                continue
            inner = name[len(dist_info) + 1 :]
            parts = inner.split("/")
            if any(c in inner for c in ("\\", ":")) or "" in parts or ".." in parts:
                raise BuildError(f"Unsafe entry name in the wheel: {name}")
            if inner in REPLACED_FILES:
                continue
            files[inner] = zf.read(info)
    files["INSTALLER"] = (INSTALLER_NAME + "\n").encode("utf-8")

    rows = []
    for inner, data in sorted(files.items()):
        path = os.path.join(destination, *inner.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
        rows.append(
            (posixpath.join(dist_info, inner), record_hash(data), str(len(data)))
        )
        log.write_log(f"  {dist_info}/{inner}")
    rows.append((f"{dist_info}/RECORD", "", ""))
    buffer = io.StringIO()
    csv.writer(buffer, lineterminator="\n").writerows(rows)
    with open(
        os.path.join(destination, "RECORD"), "w", encoding="utf-8", newline=""
    ) as f:
        f.write(buffer.getvalue())
    log.write_log(f"  {dist_info}/RECORD")
    return dist_info
