"""The helper that turns a unique-index race into a 409, and nothing else."""

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import ConflictError
from app.models import User
from app.services.common import unique_or_conflict
from tests.factories import make_user


def test_named_unique_violation_becomes_the_given_conflict(db_session: Session) -> None:
    make_user(db_session, email="taken@example.com")
    conflict = ConflictError("taken")

    with (
        pytest.raises(ConflictError) as raised,
        unique_or_conflict(db_session, "uq_users_email", conflict),
    ):
        db_session.add(User(name="Dup", email="taken@example.com", role="admin"))
        db_session.flush()

    assert raised.value is conflict


def test_other_integrity_errors_are_not_disguised_as_conflicts(db_session: Session) -> None:
    with (
        pytest.raises(IntegrityError),
        unique_or_conflict(db_session, "uq_users_email", ConflictError("taken")),
    ):
        make_user(db_session, capacity=0)  # breaks a CHECK, not the unique email
