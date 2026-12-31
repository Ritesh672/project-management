"""Uploaded files on disk: one folder, one file per key. In production it is a Docker volume.

A key is a random id made by the app, never anything a person typed, so it can't lead out of the
folder. Who may read or delete a file is the service's business (`app/services/attachments.py`).
"""

import logging
from pathlib import Path
from typing import BinaryIO

from app.core.config import BACKEND_DIR

logger = logging.getLogger("taskflow.storage")

UPLOADS_DIR = BACKEND_DIR / "uploads"
CHUNK_BYTES = 64 * 1024


class FileStorage:
    """The files under one folder."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def write(self, key: str, source: BinaryIO, *, at_most: int) -> int:
        """Copy `source` into a new file, a chunk at a time, stopping at `at_most` bytes; how many
        were written. If it fails halfway the caller removes what is there."""
        self.root.mkdir(parents=True, exist_ok=True)
        written = 0
        with (self.root / key).open("xb") as target:
            while chunk := source.read(min(CHUNK_BYTES, at_most - written)):
                target.write(chunk)
                written += len(chunk)
        return written

    def find(self, key: str) -> Path | None:
        """Where the file is, or None if it isn't there."""
        path = self.root / key
        return path if path.is_file() else None

    def remove(self, *keys: str) -> None:
        """Delete these files. One that is already gone is fine, and one that can't be deleted is
        only logged: its row is gone by now, so nobody can reach it."""
        for key in keys:
            try:
                (self.root / key).unlink(missing_ok=True)
            except OSError as error:
                logger.warning("Could not delete uploaded file %s: %s", key, error.strerror)
