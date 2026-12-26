"""Two sessions claiming at once never get the same plan.

Uses two real database sessions with committed rows (removed afterwards), like
tests/services/test_locking.py: the first claim holds its row lock while the second looks.
"""

from collections.abc import Iterator
from uuid import uuid4

import pytest
from sqlalchemy import Engine, delete, text
from sqlalchemy.orm import Session

from app.models import AIPlan, Project, User
from app.repositories.ai_plans import AIPlanRepository
from tests.factories import make_admin, make_plan, make_project


@pytest.fixture()
def two_queued_plans(engine: Engine) -> Iterator[list[int]]:
    tag = uuid4().hex[:8]
    with Session(engine) as session:
        admin = make_admin(session, email=f"queue-{tag}@example.com")
        projects = [make_project(session, manager=admin, name=f"Queue {tag} {n}") for n in (1, 2)]
        plans = [make_plan(session, project=p, requested_by=admin) for p in projects]
        session.commit()
        ids = {
            "admin": admin.id,
            "projects": [p.id for p in projects],
            "plans": [p.id for p in plans],
        }
    yield ids["plans"]
    with engine.begin() as connection:
        connection.execute(delete(AIPlan).where(AIPlan.id.in_(ids["plans"])))
        connection.execute(delete(Project).where(Project.id.in_(ids["projects"])))
        connection.execute(delete(User).where(User.id == ids["admin"]))


def test_a_plan_being_claimed_is_skipped_not_waited_for(
    engine: Engine, two_queued_plans: list[int]
) -> None:
    with Session(engine) as first, Session(engine) as second, Session(engine) as third:
        claimed_first = AIPlanRepository(first).claim_next()  # holds the row lock, not committed
        # Without SKIP LOCKED the second claim would wait; fail fast instead of hanging.
        second.execute(text("SET LOCAL lock_timeout = '2s'"))
        claimed_second = AIPlanRepository(second).claim_next()
        nothing_left = AIPlanRepository(third).claim_next()

    assert claimed_first is not None and claimed_second is not None
    assert {claimed_first.id, claimed_second.id} == set(two_queued_plans)
    assert nothing_left is None or nothing_left.id not in two_queued_plans
