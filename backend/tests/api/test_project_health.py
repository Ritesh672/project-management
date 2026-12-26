"""Project responses carry health and how much of their time has gone (today: 11 Jan 2027)."""

from collections.abc import Callable
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import User
from app.models.enums import TaskStatus
from tests.factories import make_admin, make_project, make_task, make_user


@pytest.fixture()
def admin(db_session: Session) -> User:
    return make_admin(db_session)


@pytest.fixture()
def as_admin(sign_in: Callable[[User], TestClient], admin: User) -> TestClient:
    return sign_in(admin)


def test_projects_carry_health_and_time_elapsed(
    as_admin: TestClient, db_session: Session, admin: User
) -> None:
    # 1 to 21 January: half the time has gone; 1 of 4 equal tasks done is 25%, 25 points behind
    project = make_project(
        db_session,
        manager=admin,
        name="Halfway",
        start=date(2027, 1, 1),
        deadline=date(2027, 1, 21),
    )
    make_task(db_session, project=project, status=TaskStatus.COMPLETED)
    for _ in range(3):
        make_task(db_session, project=project)

    body = as_admin.get(f"/api/projects/{project.id}").json()

    assert body["time_elapsed_percent"] == 50
    assert body["stats"]["progress_percent"] == 25
    assert body["health"] == "at_risk"
    listed = as_admin.get("/api/projects", params={"q": "Halfway"}).json()["items"][0]
    assert (listed["health"], listed["time_elapsed_percent"]) == ("at_risk", 50)


def test_a_project_past_its_deadline_with_open_work_is_off_track(
    as_admin: TestClient, db_session: Session, admin: User
) -> None:
    project = make_project(
        db_session, manager=admin, start=date(2026, 12, 1), deadline=date(2027, 1, 10)
    )
    make_task(db_session, project=project)

    body = as_admin.get(f"/api/projects/{project.id}").json()

    assert (body["health"], body["time_elapsed_percent"]) == ("off_track", 100)


def test_an_open_task_due_after_the_deadline_puts_a_project_at_risk(
    as_admin: TestClient, db_session: Session, admin: User
) -> None:
    # ahead of the calendar, but one task is planned for after the deadline
    project = make_project(
        db_session, manager=admin, start=date(2027, 1, 11), deadline=date(2027, 1, 22)
    )
    make_task(db_session, project=project, due_date=date(2027, 1, 20))
    late = make_task(db_session, project=project, due_date=date(2027, 2, 1))

    assert as_admin.get(f"/api/projects/{project.id}").json()["health"] == "at_risk"
    late.status = TaskStatus.COMPLETED  # done: nothing open runs past the deadline any more
    late.completed_at = late.created_at
    db_session.flush()
    assert as_admin.get(f"/api/projects/{project.id}").json()["health"] == "on_track"


def test_an_employee_sees_the_risk_only_when_their_own_task_runs_late(
    sign_in: Callable[[User], TestClient], db_session: Session, admin: User
) -> None:
    asha, ravi = make_user(db_session, name="Asha Rao"), make_user(db_session, name="Ravi Kumar")
    project = make_project(
        db_session, manager=admin, start=date(2027, 1, 11), deadline=date(2027, 1, 22)
    )
    make_task(db_session, project=project, assignee=asha, due_date=date(2027, 1, 20))
    make_task(db_session, project=project, assignee=ravi, due_date=date(2027, 2, 1))

    assert sign_in(asha).get(f"/api/projects/{project.id}").json()["health"] == "on_track"
    assert sign_in(ravi).get(f"/api/projects/{project.id}").json()["health"] == "at_risk"
