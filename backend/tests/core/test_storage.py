"""The folder uploaded files live in."""

import logging
from io import BytesIO
from pathlib import Path

import pytest

from app.core.storage import CHUNK_BYTES, UPLOADS_DIR, FileStorage


def test_the_folder_is_the_one_the_volume_is_mounted_on() -> None:
    assert UPLOADS_DIR.parts[-2:] == ("backend", "uploads")  # /app/uploads in the container


def test_a_file_is_written_found_and_removed(tmp_path: Path) -> None:
    storage = FileStorage(tmp_path / "not" / "there yet")

    assert storage.find("a") is None
    assert storage.write("a", BytesIO(b"hello"), at_most=10) == 5

    path = storage.find("a")
    assert path is not None and path.read_bytes() == b"hello"
    storage.remove("a")
    assert storage.find("a") is None


@pytest.mark.parametrize("size", [0, 1, CHUNK_BYTES - 1, CHUNK_BYTES, CHUNK_BYTES * 2 + 7])
def test_every_byte_arrives_whatever_the_chunks(storage: FileStorage, size: int) -> None:
    content = bytes(n % 251 for n in range(size))

    assert storage.write("a", BytesIO(content), at_most=CHUNK_BYTES * 3) == size
    assert (storage.root / "a").read_bytes() == content


@pytest.mark.parametrize("at_most", [1, CHUNK_BYTES, CHUNK_BYTES + 1])
def test_it_stops_at_the_limit(storage: FileStorage, at_most: int) -> None:
    source = BytesIO(bytes(CHUNK_BYTES * 4))

    assert storage.write("a", source, at_most=at_most) == at_most
    assert (storage.root / "a").stat().st_size == at_most
    assert source.tell() == at_most  # the rest wasn't even read


def test_a_file_is_never_written_over(storage: FileStorage) -> None:
    storage.write("a", BytesIO(b"first"), at_most=10)

    with pytest.raises(FileExistsError):
        storage.write("a", BytesIO(b"second"), at_most=10)
    assert (storage.root / "a").read_bytes() == b"first"


def test_removing_a_file_that_is_gone_is_fine(
    storage: FileStorage, caplog: pytest.LogCaptureFixture
) -> None:
    storage.write("b", BytesIO(b"x"), at_most=1)

    storage.remove("a", "b")
    storage.remove()

    assert storage.find("b") is None
    assert caplog.records == []


def test_a_failed_removal_is_logged_and_the_others_still_go(
    storage: FileStorage, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    for key in ("stuck", "fine"):
        storage.write(key, BytesIO(b"x"), at_most=1)
    unlink = Path.unlink

    def refuse_one(path: Path, missing_ok: bool = False) -> None:
        if path.name == "stuck":
            raise PermissionError(13, "Permission denied", str(path))
        unlink(path, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", refuse_one)
    with caplog.at_level(logging.WARNING):
        storage.remove("stuck", "fine")

    assert storage.find("fine") is None
    [record] = caplog.records
    assert "stuck" in record.getMessage()
