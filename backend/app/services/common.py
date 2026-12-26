"""Small helpers shared by services."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import ConflictError


@contextmanager
def unique_or_conflict(
    session: Session, constraint: str, error: ConflictError | Callable[[], ConflictError]
) -> Iterator[None]:
    """Turn a violation of one named unique constraint into `error` (a 409). `error` may be a
    function, called after the rollback, so its message can read the state that won the race.

    Services check uniqueness first for a friendly message; this covers the race where two
    requests pass that check at the same time. Any other integrity error is a bug and is
    re-raised unchanged.
    """
    try:
        yield
    except IntegrityError as exc:
        diag = getattr(exc.orig, "diag", None)
        if getattr(diag, "constraint_name", None) != constraint:
            raise
        session.rollback()
        raise (error() if callable(error) else error) from exc
