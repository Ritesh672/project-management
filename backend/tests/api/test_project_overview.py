"""A project's own dashboard: health, people, completed work over time and what's due soon.

Today is Monday 11 January 2027 in the team's time zone (Asia/Kolkata).
"""

from collections.abc import Callable
from datetime import UTC, date, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import Project, User
from app.models.enums import TaskStatus
from tests.factories import make_admin, make_project, make_task, make_user

SignIn = Callable[[User], TestClient]


@pytest.fixture()
def admin(db_session: Session) -> User:
    return make_admin(db_session)


@pytest.fixture()
def asha(db_session: Session) -> User:
    return make_user(db_session, name="Asha", email="asha@example.com")


@pytest.fixture()
def ravi(db_session: Session) -> User:
    return make_user(db_session, name="Ravi", email="ravi@example.com")


@pytest.fixture()
def project(db_session: Session, admin: User) -> Project:
    return make_project(
        db_session,
        manager=admin,
        name="Website",
        start=date(2027, 1, 7),
        deadline=date(2027, 1, 31),
    )


def at(day: int, hour: int = 6) -> datetime:
    """A moment on `day` January 2027, in UTC (06:00 UTC is 11:30 in India, the same day)."""
    return datetime(2027, 1, day, hour, tzinfo=UTC)


def finish(task, when: datetime) -> None:  # type: ignore[no-untyped-def]
    task.status = TaskStatus.COMPLETED
    task.completed_at = when


def test_burnup_counts_scope_and_completed_hours_day_by_day(
    sign_in: SignIn, admin: User, db_session: Session, project: Project, asha: User
) -> None:
    early = make_task(
        db_session, project=project, assignee=asha, estimate_hours=4, created_at=at(1)
    )
    later = make_task(
        db_session, project=project, assignee=asha, estimate_hours=6, created_at=at(9)
    )
    make_task(db_session, project=project, estimate_hours=2, created_at=at(10))
    finish(early, at(8))
    finish(later, datetime(2027, 1, 9, 20, tzinfo=UTC))  # 01:30 on the 10th in India
    db_session.flush()

    burnup = sign_in(admin).get(f"/api/projects/{project.id}/overview").json()["burnup"]

    assert burnup == [
        {"date": "2027-01-07", "scope_hours": 4.0, "completed_hours": 0.0},  # created before start
        {"date": "2027-01-08", "scope_hours": 4.0, "completed_hours": 4.0},
        {"date": "2027-01-09", "scope_hours": 10.0, "completed_hours": 4.0},
        {"date": "2027-01-10", "scope_hours": 12.0, "completed_hours": 10.0},  # the team's date
        {"date": "2027-01-11", "scope_hours": 12.0, "completed_hours": 10.0},  # runs to today
    ]


def test_burnup_is_empty_before_the_project_starts(
    sign_in: SignIn, admin: User, db_session: Session
) -> None:
    future = make_project(
        db_session, manager=admin, start=date(2027, 2, 1), deadline=date(2027, 3, 1)
    )
    make_task(db_session, project=future)

    body = sign_in(admin).get(f"/api/projects/{future.id}/overview").json()

    assert body["burnup"] == []


def test_people_on_the_project_by_status_with_unassigned(
    sign_in: SignIn, admin: User, db_session: Session, project: Project, asha: User, ravi: User
) -> None:
    make_task(db_session, project=project, assignee=asha, due_date=date(2027, 1, 8))
    make_task(db_session, project=project, assignee=asha, status=TaskStatus.COMPLETED)
    make_task(db_session, project=project, assignee=ravi, status=TaskStatus.IN_PROGRESS)
    make_task(db_session, project=project)

    body = sign_in(admin).get(f"/api/projects/{project.id}/overview").json()

    assert body["people"] == [
        {
            "id": asha.id,
            "name": "Asha",
            "todo": 1,
            "in_progress": 0,
            "review": 0,
            "completed": 1,
            "overdue": 1,
        },
        {
            "id": ravi.id,
            "name": "Ravi",
            "todo": 0,
            "in_progress": 1,
            "review": 0,
            "completed": 0,
            "overdue": 0,
        },
    ]
    assert body["unassigned"] == {"todo": 1, "in_progress": 0, "review": 0, "completed": 0}


def test_due_soon_lists_open_tasks_due_in_the_next_7_days(
    sign_in: SignIn, admin: User, db_session: Session, project: Project, asha: User
) -> None:
    make_task(db_session, project=project, title="Late", due_date=date(2027, 1, 9))
    make_task(db_session, project=project, title="In a week", due_date=date(2027, 1, 18))
    make_task(db_session, project=project, title="Today", due_date=date(2027, 1, 11))
    make_task(db_session, project=project, title="Too far", due_date=date(2027, 1, 19))
    make_task(
        db_session,
        project=project,
        title="Done",
        due_date=date(2027, 1, 12),
        status=TaskStatus.COMPLETED,
    )

    body = sign_in(admin).get(f"/api/projects/{project.id}/overview").json()

    assert [t["title"] for t in body["due_soon"]] == ["Today", "In a week"]


def test_the_overview_carries_the_project_with_health(
    sign_in: SignIn, admin: User, project: Project
) -> None:
    body = sign_in(admin).get(f"/api/projects/{project.id}/overview").json()

    assert body["project"]["name"] == "Website"
    assert body["project"]["health"] in {"on_track", "at_risk", "off_track"}
    assert body["project"]["time_elapsed_percent"] == 16  # 4 of 24 days


def test_employees_see_only_their_own_part(
    sign_in: SignIn, db_session: Session, project: Project, asha: User, ravi: User
) -> None:
    mine = make_task(db_session, project=project, assignee=asha, estimate_hours=4, created_at=at(1))
    make_task(db_session, project=project, assignee=ravi, estimate_hours=6, created_at=at(1))
    make_task(
        db_session, project=project, title="Theirs, soon", assignee=ravi, due_date=date(2027, 1, 12)
    )
    finish(mine, at(8))
    db_session.flush()

    body = sign_in(asha).get(f"/api/projects/{project.id}/overview").json()

    assert [p["name"] for p in body["people"]] == ["Asha"]
    assert body["unassigned"] == {"todo": 0, "in_progress": 0, "review": 0, "completed": 0}
    assert body["burnup"][-1] == {"date": "2027-01-11", "scope_hours": 4.0, "completed_hours": 4.0}
    assert body["due_soon"] == []


def test_an_employee_off_the_project_gets_404(
    sign_in: SignIn, project: Project, ravi: User
) -> None:
    assert sign_in(ravi).get(f"/api/projects/{project.id}/overview").status_code == 404


def test_due_soon_says_how_many_there_are_in_all(
    sign_in: SignIn, admin: User, db_session: Session, project: Project
) -> None:
    for n in range(12):
        make_task(db_session, project=project, title=f"Soon {n}", due_date=date(2027, 1, 12))

    body = sign_in(admin).get(f"/api/projects/{project.id}/overview").json()

    assert (len(body["due_soon"]), body["due_soon_total"]) == (10, 12)


def test_a_missing_project_has_no_overview(sign_in: SignIn, admin: User) -> None:
    assert sign_in(admin).get("/api/projects/999999/overview").status_code == 404
