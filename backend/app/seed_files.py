"""The two demo attachments, drawn in code so the repository holds no binary files."""

import struct
import zlib
from io import BytesIO

_WIDTH, _HEIGHT = 480, 320
_PAPER, _INK, _GREY, _ACCENT = (255, 255, 255), (55, 65, 81), (209, 213, 219), (37, 99, 235)
_BOXES = (  # left, top, right, bottom, colour; later ones on top
    (0, 0, 480, 36, _INK),  # header
    (24, 72, 224, 92, _INK),  # headline
    (24, 104, 204, 112, _GREY),  # two lines of copy
    (24, 120, 184, 128, _GREY),
    (24, 148, 124, 176, _ACCENT),  # sign-up button
    (256, 64, 456, 192, _GREY),  # hero image
    (24, 224, 152, 296, _GREY),  # three features
    (176, 224, 304, 296, _GREY),
    (328, 224, 456, 296, _GREY),
)


def landing_page_png() -> BytesIO:
    """A rough sketch of a landing page, as a PNG."""
    rows = bytearray()
    for y in range(_HEIGHT):
        row = [_PAPER] * _WIDTH
        for left, top, right, bottom, colour in _BOXES:
            if top <= y < bottom:
                row[left:right] = [colour] * (right - left)
        rows += b"\x00" + bytes(value for pixel in row for value in pixel)  # 0: no row filter

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    header = struct.pack(">IIBBBBB", _WIDTH, _HEIGHT, 8, 2, 0, 0, 0)  # 8 bits a channel, RGB
    return BytesIO(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(bytes(rows)))
        + chunk(b"IEND", b"")
    )


def checklist_pdf() -> BytesIO:
    """A one-page launch checklist, as a PDF."""
    lines = (
        "Launch checklist",
        "",
        "1. The sign-up form works on a phone",
        "2. Password reset emails arrive",
        "3. Old blog links lead to the new pages",
        "4. Every page passes the accessibility check",
    )
    text = "BT /F1 16 Tf 24 TL 72 760 Td " + " ".join(f"({line}) Tj T*" for line in lines) + " ET"
    objects = (
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(text)} >>\nstream\n{text}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    )
    body = "%PDF-1.4\n"
    offsets = []
    for number, content in enumerate(objects, start=1):
        offsets.append(len(body))
        body += f"{number} 0 obj\n{content}\nendobj\n"
    table = "".join(f"{offset:010} 00000 n \n" for offset in offsets)
    size = len(objects) + 1
    end = f"trailer\n<< /Size {size} /Root 1 0 R >>\nstartxref\n{len(body)}\n%%EOF\n"
    return BytesIO(f"{body}xref\n0 {size}\n0000000000 65535 f \n{table}{end}".encode("ascii"))
