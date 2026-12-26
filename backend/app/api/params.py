"""Query parameters shared by list endpoints."""

from typing import Annotated

from fastapi import Path, Query
from pydantic import AfterValidator, StringConstraints

from app.schemas.common import MAX_ID, clean_search

Limit = Annotated[int, Query(ge=1, le=100, description="Page size, 1–100")]
Offset = Annotated[int, Query(ge=0, le=MAX_ID, description="How many items to skip")]
PathId = Annotated[int, Path(ge=1, le=MAX_ID, description="Record id")]

# Search boxes: trimmed (then measured), blank means no search, NUL refused (a 422, not a
# database error).
Search = Annotated[
    str | None,
    Query(description="Part of the name"),
    StringConstraints(strip_whitespace=True, max_length=120),
    AfterValidator(clean_search),
]
PeopleSearch = Annotated[
    str | None,
    Query(description="Name or email"),
    StringConstraints(strip_whitespace=True, max_length=100),
    AfterValidator(clean_search),
]
