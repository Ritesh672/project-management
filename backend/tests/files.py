"""Tiny files of every kind people may attach, and some they may not."""

import struct
import zlib
from base64 import b64decode

from app.models.enums import FileType


def _png() -> bytes:
    """One grey pixel."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    header = struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0)
    pixels = zlib.compress(b"\x00\x80")
    return (
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", pixels) + chunk(b"IEND", b"")
    )


PNG = _png()
JPEG = b64decode(
    "/9j/2wBDAAMCAgICAgMCAgIDAwMDBAYEBAQEBAgGBgUGCQgKCgkICQkKDA8MCgsOCwkJDRENDg8QEBEQCgwSExIQEw8Q"
    "EBD/yQALCAABAAEBAREA/8wABgAQEAX/2gAIAQEAAD8A0s8g/9k="
)
GIF = b64decode("R0lGODlhAQABAAAAACw=")
WEBP = b64decode("UklGRhoAAABXRUJQVlA4TA0AAAAvAAAAEAcQERGIiP4HAA==")
PDF = b"%PDF-1.4\ntrailer<</Root<</Pages<</Kids[<</MediaBox[0 0 3 3]>>]>>>>>>"

# one of each accepted type: a name for it, and its bytes
ACCEPTED: dict[FileType, tuple[str, bytes]] = {
    FileType.PNG: ("photo.png", PNG),
    FileType.JPEG: ("photo.jpg", JPEG),
    FileType.GIF: ("photo.gif", GIF),
    FileType.WEBP: ("photo.webp", WEBP),
    FileType.PDF: ("plan.pdf", PDF),
}
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
HTML = b"<!doctype html><script>alert(1)</script>"


def png_of(size: int) -> bytes:
    """A PNG padded to exactly `size` bytes (what follows the image is ignored by readers)."""
    return PNG + bytes(size - len(PNG))
