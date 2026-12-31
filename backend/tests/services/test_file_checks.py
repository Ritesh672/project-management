"""What makes an uploaded file acceptable: its name, its first bytes, and that the two agree."""

import pytest

from app.core.errors import BusinessRuleError, UnsupportedFileError
from app.models.enums import FileType
from app.services.file_checks import clean_filename, detect_type, ensure_extension
from tests.files import ACCEPTED, HTML, SVG

# the type comes from the bytes


@pytest.mark.parametrize("kind", FileType)
def test_each_type_is_known_by_its_first_twelve_bytes(kind: FileType) -> None:
    name, content = ACCEPTED[kind]

    assert detect_type(content[:12]) == kind
    ensure_extension(name, kind)


def test_both_gif_versions_are_gifs() -> None:
    assert detect_type(b"GIF87a" + bytes(6)) == FileType.GIF
    assert detect_type(b"GIF89a" + bytes(6)) == FileType.GIF


@pytest.mark.parametrize(
    "first",
    [
        SVG[:12],
        HTML[:12],
        b"hello",
        b"",
        b"MZ\x90\x00",  # a Windows program
        b"PK\x03\x04",  # a zip, so an Office document too
        b"\x89PNG",  # cut short
        b"GIF90a" + bytes(6),
        b"RIFF\x1a\x00\x00\x00WAVE",  # a sound: RIFF holds more than WebP
        b" %PDF-1.4",
    ],
)
def test_anything_else_has_no_type(first: bytes) -> None:
    assert detect_type(first) is None


# the last extension must say the same


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("Screenshot 10.36.57.png", FileType.PNG),
        ("photo.exe.png", FileType.PNG),
        ("PHOTO.PNG", FileType.PNG),
        ("photo.jpeg", FileType.JPEG),
        ("photo.JPG", FileType.JPEG),
        ("योजना.pdf", FileType.PDF),
    ],
)
def test_a_name_ending_in_its_type_is_fine(name: str, kind: FileType) -> None:
    ensure_extension(name, kind)


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("plan.png", FileType.PDF),
        ("photo.pdf", FileType.PNG),
        ("photo.jpg", FileType.PNG),
        ("photo.png.exe", FileType.PNG),
        ("photo.png.", FileType.PNG),
        ("photo", FileType.PNG),
        (".png", FileType.PNG),  # a hidden file without an extension
    ],
)
def test_a_name_that_says_something_else_is_refused(name: str, kind: FileType) -> None:
    with pytest.raises(UnsupportedFileError):
        ensure_extension(name, kind)


def test_the_refusal_says_how_the_name_should_end() -> None:
    with pytest.raises(UnsupportedFileError, match=r"JPEG image.*\.jpg or \.jpeg"):
        ensure_extension("photo.png", FileType.JPEG)


# the name


def test_a_name_loses_only_the_spaces_around_it() -> None:
    assert clean_filename("  Plan (final) v1.2 é.pdf ") == "Plan (final) v1.2 é.pdf"


@pytest.mark.parametrize(
    "raw",
    [
        "../x.png",
        "..\\x.png",
        "/etc/x.png",
        "a/b.png",
        "a\x00.png",
        "a\n.png",
        "a.png\r\n",  # not trimmed away: it would be a header of its own
        "a\x7f.png",
        "a\x85.png",
    ],
)
def test_a_path_or_a_control_character_is_refused(raw: str) -> None:
    with pytest.raises(BusinessRuleError, match="slash"):
        clean_filename(raw)


@pytest.mark.parametrize("raw", [None, "", "   "])
def test_a_file_needs_a_name(raw: str | None) -> None:
    with pytest.raises(BusinessRuleError, match="name"):
        clean_filename(raw)


def test_a_name_is_at_most_255_characters() -> None:
    longest = "é" * 251 + ".png"

    assert clean_filename(f" {longest} ") == longest
    with pytest.raises(BusinessRuleError, match="255"):
        clean_filename("é" + longest)
