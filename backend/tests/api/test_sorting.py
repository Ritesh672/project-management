"""The brief's sorts, checked against data where creation time and id disagree.

Inside one test transaction every row gets the same now(), so without explicit times a
"newest first" test only exercises the id tie-breaker. Here the newer row has the lower id.
"""

from collections.abc import Callable
from datetime import UTC, date, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import Project, User
from app.models.enums import TaskPriority, TaskStatus
from tests.factories import make_admin, make_project, make_task

EARLY = datetime(2027, 1, 1, 9, tzinfo=UTC)
LATE = datetime(2027, 1, 5, 9, tzinfo=UTC)


@pytest.fixture()
def admin(db_session: Session) -> User:
    return make_admin(db_session)


@pytest.fixture()
def as_admin(sign_in: Callable[[User], TestClient], admin: User) -> TestClient:
    return sign_in(admin)


@pytest.fixture()
def project(db_session: Session, admin: User) -> Project:
    project = make_project(db_session, manager=admin, name="Website")
    # inserted first (lower id) but created later
    make_task(db_session, project=project, title="Newer", created_at=LATE, due_date=None)
    make_task(
        db_session, project=project, title="Older", created_at=EARLY, due_date=date(2027, 1, 9)
    )
    make_task(
        db_session,
        project=project,
        title="Middle",
        created_at=datetime(2027, 1, 3, tzinfo=UTC),
        due_date=date(2027, 1, 20),
    )
    return project


def titles(client: TestClient, project: Project, **params: str) -> list[str]:
    response = client.get(f"/api/projects/{project.id}/tasks", params=params)
    assert response.status_code == 200, response.text
    return [t["title"] for t in response.json()["items"]]


def test_tasks_are_newest_first_by_creation_time(as_admin: TestClient, project: Project) -> None:
    assert titles(as_admin, project) == ["Newer", "Middle", "Older"]


def test_tasks_can_be_oldest_first(as_admin: TestClient, project: Project) -> None:
    assert titles(as_admin, project, sort="created_at", order="asc") == ["Older", "Middle", "Newer"]


def test_due_date_soonest_first_with_undated_last(as_admin: TestClient, project: Project) -> None:
    assert titles(as_admin, project, sort="due_date") == ["Older", "Middle", "Newer"]


def test_due_date_latest_first_still_puts_undated_last(
    as_admin: TestClient, project: Project
) -> None:
    assert titles(as_admin, project, sort="due_date", order="desc") == ["Middle", "Older", "Newer"]


def test_projects_are_newest_first_by_creation_time(
    as_admin: TestClient, db_session: Session, admin: User
) -> None:
    make_project(db_session, manager=admin, name="Created later", created_at=LATE)
    make_project(db_session, manager=admin, name="Created earlier", created_at=EARLY)

    names = [
        p["name"] for p in as_admin.get("/api/projects", params={"q": "created"}).json()["items"]
    ]

    assert names == ["Created later", "Created earlier"]


def test_attention_puts_open_work_first_by_due_date(
    as_admin: TestClient, db_session: Session, admin: User
) -> None:
    project = make_project(db_session, manager=admin, name="Attention")
    make_task(
        db_session,
        project=project,
        title="Done, was due early",
        due_date=date(2027, 1, 1),
        status=TaskStatus.COMPLETED,
    )
    make_task(
        db_session,
        project=project,
        title="No date, high",
        due_date=None,
        priority=TaskPriority.HIGH,
    )
    make_task(db_session, project=project, title="Due soon", due_date=date(2027, 1, 12))
    make_task(db_session, project=project, title="Overdue", due_date=date(2027, 1, 4))
    make_task(
        db_session,
        project=project,
        title="Overdue, high",
        due_date=date(2027, 1, 4),
        priority=TaskPriority.HIGH,
    )
    make_task(
        db_session, project=project, title="No date, low", due_date=None, priority=TaskPriority.LOW
    )

    assert titles(as_admin, project, sort="attention") == [
        "Overdue, high",
        "Overdue",
        "Due soon",
        "No date, high",
        "No date, low",
        "Done, was due early",
    ]


def test_attention_has_one_fixed_order(as_admin: TestClient, project: Project) -> None:
    response = as_admin.get(
        f"/api/projects/{project.id}/tasks", params={"sort": "attention", "order": "asc"}
    )

    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == "query.order"


def test_each_task_says_how_many_days_until_it_is_due(
    as_admin: TestClient, project: Project
) -> None:
    response = as_admin.get(f"/api/projects/{project.id}/tasks", params={"sort": "due_date"})

    days = {t["title"]: t["due_in_days"] for t in response.json()["items"]}
    assert days == {"Older": -2, "Middle": 9, "Newer": None}  # today is 11 January
