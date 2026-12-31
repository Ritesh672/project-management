"""Building blocks shared by request and response schemas."""

import unicodedata
from typing import Annotated

from pydantic import AfterValidator, BaseModel, Field, StringConstraints

MAX_ID = 2_147_483_647  # PostgreSQL integer; larger ids are a 422, not a database error


def no_nul(value: str) -> str:
    """PostgreSQL text can't hold a NUL character; refuse it as input instead of failing at
    the database with a 500."""
    if "\x00" in value:
        raise ValueError("Text can't contain a NUL character.")
    return value


# Shown as nothing, though Unicode doesn't class them as spaces or format characters: a grapheme
# joiner, Hangul fillers, the empty Braille pattern and variation selectors.
BLANKS = {"\u034f", "\u115f", "\u1160", "\u2800", "\u3164", "\uffa0"} | {
    chr(code) for code in range(0xFE00, 0xFE10)
}


def visible(value: str) -> str:
    """Refuse text in which nothing shows, such as a lone zero-width space, as blank. Text with
    something to see is kept as written: joined emoji, Hindi and Persian need such characters."""
    if all(unicodedata.category(c) in ("Cc", "Cf", "Zs", "Zl", "Zp") or c in BLANKS for c in value):
        raise ValueError("This can't be blank.")
    return value


def clean_search(value: str | None) -> str | None:
    """A search box: surrounding spaces don't count and a blank search is no search."""
    if value is None:
        return None
    return no_nul(value).strip() or None


SafeText = AfterValidator(no_nul)  # add to every free-text field a person can type into
VisibleText = AfterValidator(visible)  # and this to every one that must be filled in

Name = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
    SafeText,
    VisibleText,
]
JobRole = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=80),
    SafeText,
    VisibleText,
]
PASSWORD_MIN_LENGTH = 10
Password = Annotated[str, StringConstraints(min_length=PASSWORD_MIN_LENGTH, max_length=200)]
Id = Annotated[int, Field(ge=1, le=MAX_ID)]


def reject_null(value: object) -> object:
    """For PATCH bodies: leaving a field out keeps it, but `null` can't clear a required field."""
    if value is None:
        raise ValueError("can't be null; leave the field out to keep its value")
    return value


class Page[ItemT](BaseModel):
    """One page of a list, with the total so the UI can page through it."""

    items: list[ItemT]
    total: int
    limit: int
    offset: int
