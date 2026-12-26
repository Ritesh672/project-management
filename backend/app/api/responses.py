"""The error body every failure uses, as the OpenAPI document describes it.

FastAPI documents 422 as its own `{"detail": [...]}` shape unless a route declares 422 itself;
declaring it on each router (below) makes the published contract match `app.core.errors`.
"""

from typing import Any

from pydantic import BaseModel


class ErrorBody(BaseModel):
    """What went wrong, in words a person can read, and how to quote it to support."""

    code: str
    message: str
    details: Any = None
    request_id: str | None = None


class ErrorResponse(BaseModel):
    """`{"error": {...}}`: the one shape of every 4xx and 5xx answer."""

    error: ErrorBody


def errors(described: dict[int, str]) -> dict[int | str, dict[str, Any]]:
    """`responses=` entries for the given status codes, each with the error body."""
    return {code: {"model": ErrorResponse, "description": text} for code, text in described.items()}


# Every router whose routes need a session or take input.
SIGNED_IN = errors({401: "Not signed in, or the session expired", 422: "Invalid input"})
ADMIN_ONLY = errors({403: "Admins only"})
