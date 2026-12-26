"""Building blocks shared by request and response schemas."""

from typing import Annotated

from pydantic import AfterValidator, BaseModel, Field, StringConstraints

MAX_ID = 2_147_483_647  # PostgreSQL integer; larger ids are a 422, not a database error


def no_nul(value: str) -> str:
    """PostgreSQL text can't hold a NUL character; refuse it as input instead of failing at
    the database with a 500."""
    if "\x00" in value:
        raise ValueError("Text can't contain a NUL character.")
    return value


def clean_search(value: str | None) -> str | None:
    """A search box: surrounding spaces don't count and a blank search is no search."""
    if value is None:
        return None
    return no_nul(value).strip() or None


SafeText = AfterValidator(no_nul)  # add to every free-text field a person can type into

Name = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100), SafeText
]
JobRole = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80), SafeText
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
