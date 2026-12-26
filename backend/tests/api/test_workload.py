"""This week's workload on the People page, and the blocked filter on task lists.

Today is Monday 11 January 2027; "this week" is open work due by 18 January, overdue included.
"""

from collections.abc import Callable
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import User
from app.models.enums import TaskStatus
from tests.factories import make_admin, make_project, make_task, make_user

SignIn = Callable[[User], TestClient]


@pytest.fixture()
def admin(db_session: Session) -> User:
    return make_admin(db_session)


def test_people_carry_this_weeks_hours(sign_in: SignIn, admin: User, db_session: Session) -> None:
    asha = make_user(db_session, name="Asha", email="asha@example.com")
    project = make_project(db_session, manager=admin)
    make_task(
        db_session, project=project, assignee=asha, estimate_hours=8, due_date=date(2027, 1, 4)
    )
    make_task(
        db_session, project=project, assignee=asha, estimate_hours=6, due_date=date(2027, 1, 18)
    )
    make_task(
        db_session, project=project, assignee=asha, estimate_hours=5, due_date=date(2027, 1, 19)
    )
    make_task(db_session, project=project, assignee=asha, estimate_hours=3)
    make_task(
        db_session,
        project=project,
        assignee=asha,
        estimate_hours=9,
        due_date=date(2027, 1, 12),
        status=TaskStatus.COMPLETED,
    )

    person = sign_in(admin).get(f"/api/users/{asha.id}").json()

    assert person["week_hours"] == 14
    assert person["open_hours"] == 22


def test_people_over_capacity_this_week_come_first(
    sign_in: SignIn, admin: User, db_session: Session
) -> None:
    project = make_project(db_session, manager=admin)
    for name, capacity, hours in [("Anil", 40, 10), ("Bea", 10, 12), ("Chen", 40, 0)]:
        person = make_user(
            db_session, name=name, email=f"{name.lower()}@example.com", capacity=capacity
        )
        if hours:
            make_task(
                db_session,
                project=project,
                assignee=person,
                estimate_hours=hours,
                due_date=date(2027, 1, 13),
            )

    names = [
        p["name"]
        for p in sign_in(admin).get("/api/users", params={"role": "employee"}).json()["items"]
    ]

    assert names == ["Bea", "Anil", "Chen"]  # Bea is over; the rest by name


def test_the_blocked_filter_finds_open_blocked_tasks(
    sign_in: SignIn, admin: User, db_session: Session
) -> None:
    project = make_project(db_session, manager=admin)
    stuck = make_task(db_session, project=project, title="Stuck")
    stuck.blocked_reason = "Waiting"
    make_task(db_session, project=project, title="Free")
    db_session.flush()

    client = sign_in(admin)
    across = client.get("/api/tasks", params={"blocked": "true"}).json()
    within = client.get(f"/api/projects/{project.id}/tasks", params={"blocked": "true"}).json()

    assert [t["title"] for t in across["items"]] == ["Stuck"]
    assert [t["title"] for t in within["items"]] == ["Stuck"]


def test_the_due_by_filter_finds_open_work_due_by_a_date(
    sign_in: SignIn, admin: User, db_session: Session
) -> None:
    project = make_project(db_session, manager=admin)
    make_task(db_session, project=project, title="Late", due_date=date(2027, 1, 4))
    make_task(db_session, project=project, title="On the day", due_date=date(2027, 1, 18))
    make_task(db_session, project=project, title="After", due_date=date(2027, 1, 19))
    make_task(db_session, project=project, title="Undated")

    response = sign_in(admin).get("/api/tasks", params={"due_by": "2027-01-18", "sort": "due_date"})

    assert [t["title"] for t in response.json()["items"]] == ["Late", "On the day"]
