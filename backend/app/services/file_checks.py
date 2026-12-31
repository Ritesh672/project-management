"""What an uploaded file must be: a PNG, JPEG, GIF or WebP image or a PDF, by its bytes, with a name
that says the same.

The bytes decide, because a name or the browser's type can say anything. The name must agree, so a
file that is saved again opens as what it was checked to be.
"""

import unicodedata
from pathlib import PurePosixPath

from app.core.errors import BusinessRuleError, UnsupportedFileError
from app.models.attachment import FILENAME_CHARS
from app.models.enums import FileType

FIRST_BYTES = 12  # enough to tell every type
_STARTS = {
    b"\x89PNG\r\n\x1a\n": FileType.PNG,
    b"\xff\xd8\xff": FileType.JPEG,
    b"GIF87a": FileType.GIF,
    b"GIF89a": FileType.GIF,
    b"%PDF-": FileType.PDF,
}
_CALLED = {  # each type in words, and the extensions its name may end in
    FileType.PNG: ("a PNG image", (".png",)),
    FileType.JPEG: ("a JPEG image", (".jpg", ".jpeg")),
    FileType.GIF: ("a GIF image", (".gif",)),
    FileType.WEBP: ("a WebP image", (".webp",)),
    FileType.PDF: ("a PDF", (".pdf",)),
}


def clean_filename(raw: str | None) -> str:
    """The name to show, without spaces around it; 422 for a path, a control character, no name at
    all or one that is too long."""
    name = raw or ""
    if any(c in "/\\" or unicodedata.category(c) == "Cc" for c in name):
        raise BusinessRuleError(
            "A file name can't contain a slash, a backslash or a control character.", field="file"
        )
    name = name.strip()
    if not name:
        raise BusinessRuleError("The file needs a name.", field="file")
    if len(name) > FILENAME_CHARS:
        raise BusinessRuleError(
            f"A file name can be at most {FILENAME_CHARS} characters.", field="file"
        )
    return name


def detect_type(first: bytes) -> FileType | None:
    """The type its first `FIRST_BYTES` bytes show, or None if it isn't one we accept."""
    if first[:4] == b"RIFF" and first[8:12] == b"WEBP":  # the length is in between
        return FileType.WEBP
    return next((kind for start, kind in _STARTS.items() if first.startswith(start)), None)


def ensure_extension(name: str, kind: FileType) -> None:
    """415 unless the name's last extension is one of the type's, whatever its case."""
    words, extensions = _CALLED[kind]
    if PurePosixPath(name).suffix.lower() not in extensions:
        raise UnsupportedFileError(
            f"This file is {words}, so its name must end in {' or '.join(extensions)}."
        )
