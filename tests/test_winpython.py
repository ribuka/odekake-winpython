"""Tests for src/odekake/winpython.py. The download is replaced by an in-memory stream."""

import hashlib
import io
import os

import pytest

from odekake import BuildCancelled, log, winpython

CONTENT = b"0123456789"


class FakeResponse(io.BytesIO):
    """The stream of a download. Requests cancel when the given read (1 = the first) starts."""

    def __init__(self, cancel_at_read: int | None = None):
        super().__init__(CONTENT)
        self.reads = 0
        self.cancel_at_read = cancel_at_read

    def read(self, size=-1):
        self.reads += 1
        if self.reads == self.cancel_at_read:
            log.request_cancel()
        return super().read(size)


@pytest.fixture
def download(tmp_path, monkeypatch):
    """Returns a function that downloads CONTENT in chunks of the given size from the response."""

    def run(response: FakeResponse, chunk: int) -> str:
        monkeypatch.setattr(winpython, "DOWNLOAD_CHUNK_BYTES", chunk)
        monkeypatch.setattr(winpython.urllib.request, "urlopen", lambda url: response)
        entry = {
            "url": "https://example.invalid/WinPython.zip",
            "sha256": hashlib.sha256(CONTENT).hexdigest(),
        }
        return winpython.get_winpython_archive(entry, str(tmp_path))

    return run


@pytest.mark.parametrize("chunk", [3, 5, 10, 11])
def test_downloads_all_the_chunks(download, tmp_path, chunk):
    """Covers a last chunk that is partial, that ends exactly at the end, and a single chunk."""
    path = download(FakeResponse(), chunk)
    assert path == str(tmp_path / "downloads" / "WinPython.zip")
    with open(path, "rb") as f:
        assert f.read() == CONTENT
    assert os.listdir(tmp_path / "downloads") == ["WinPython.zip"]


@pytest.mark.parametrize(
    ("cancel_at_read", "chunk"),
    [(2, 3), (3, 5)],
    ids=["between chunks", "in the read that finds the end"],
)
def test_cancel_stops_the_download_and_removes_the_partial_file(
    download, tmp_path, cancel_at_read, chunk
):
    response = FakeResponse(cancel_at_read)
    with pytest.raises(BuildCancelled):
        download(response, chunk)
    assert response.reads == cancel_at_read
    assert os.listdir(tmp_path / "downloads") == []
