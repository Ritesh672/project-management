"""The blocked flag: an assignee says why a task is stuck, and finishing it clears the flag."""

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import Project, Task, User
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
def project(db_session: Session, admin: User) -> Project:
    return make_project(db_session, manager=admin, name="Website")


@pytest.fixture()
def task(db_session: Session, project: Project, asha: User) -> Task:
    return make_task(db_session, project=project, assignee=asha, status=TaskStatus.IN_PROGRESS)


def test_assignee_flags_their_task_as_blocked(
    sign_in: SignIn, task: Task, db_session: Session
) -> None:
    response = sign_in(task.assignee).patch(
        f"/api/tasks/{task.id}", json={"blocked_reason": "  Waiting for the API keys  "}
    )

    assert response.status_code == 200, response.text
    assert response.json()["blocked_reason"] == "Waiting for the API keys"
    db_session.refresh(task)
    assert task.last_activity_at is not None  # saying you're stuck is still activity


def test_assignee_clears_the_flag(sign_in: SignIn, task: Task, db_session: Session) -> None:
    task.blocked_reason = "Waiting for the API keys"
    db_session.flush()

    response = sign_in(task.assignee).patch(f"/api/tasks/{task.id}", json={"blocked_reason": None})

    assert response.status_code == 200
    assert response.json()["blocked_reason"] is None


@pytest.mark.parametrize("reason", ["", "   ", "x" * 201, "bad\x00byte"])
def test_a_flag_needs_a_short_readable_reason(sign_in: SignIn, task: Task, reason: str) -> None:
    response = sign_in(task.assignee).patch(
        f"/api/tasks/{task.id}", json={"blocked_reason": reason}
    )

    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == "body.blocked_reason"


def test_completing_a_task_clears_its_flag(
    sign_in: SignIn, task: Task, db_session: Session
) -> None:
    task.blocked_reason = "Waiting for the API keys"
    db_session.flush()

    response = sign_in(task.assignee).patch(f"/api/tasks/{task.id}", json={"status": "completed"})

    assert response.status_code == 200
    assert response.json()["blocked_reason"] is None


def test_a_completed_task_cannot_be_flagged(
    sign_in: SignIn, db_session: Session, project: Project, asha: User
) -> None:
    done = make_task(db_session, project=project, assignee=asha, status=TaskStatus.COMPLETED)

    response = sign_in(asha).patch(f"/api/tasks/{done.id}", json={"blocked_reason": "Stuck"})

    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == "blocked_reason"


def test_flagging_and_completing_at_once_is_refused(sign_in: SignIn, task: Task) -> None:
    response = sign_in(task.assignee).patch(
        f"/api/tasks/{task.id}", json={"status": "completed", "blocked_reason": "Stuck"}
    )

    assert response.status_code == 422


def test_reopening_and_flagging_at_once_works(
    sign_in: SignIn, db_session: Session, project: Project, asha: User
) -> None:
    done = make_task(db_session, project=project, assignee=asha, status=TaskStatus.COMPLETED)

    response = sign_in(asha).patch(
        f"/api/tasks/{done.id}", json={"status": "in_progress", "blocked_reason": "Bug came back"}
    )

    assert response.status_code == 200
    assert response.json()["blocked_reason"] == "Bug came back"


def test_employee_cannot_flag_someone_elses_task(
    sign_in: SignIn, db_session: Session, project: Project, asha: User
) -> None:
    theirs = make_task(db_session, project=project, assignee=make_user(db_session))

    response = sign_in(asha).patch(f"/api/tasks/{theirs.id}", json={"blocked_reason": "Stuck"})

    assert response.status_code == 404


def test_employee_still_cannot_edit_other_fields(sign_in: SignIn, task: Task) -> None:
    response = sign_in(task.assignee).patch(
        f"/api/tasks/{task.id}", json={"blocked_reason": "Stuck", "title": "Renamed"}
    )

    assert response.status_code == 403
    assert "blocked" in response.json()["error"]["message"]


def test_admin_can_clear_a_flag(
    sign_in: SignIn, admin: User, task: Task, db_session: Session
) -> None:
    task.blocked_reason = "Waiting for the API keys"
    db_session.flush()

    response = sign_in(admin).patch(f"/api/tasks/{task.id}", json={"blocked_reason": None})

    assert response.status_code == 200
    assert response.json()["blocked_reason"] is None
    db_session.refresh(task)
    assert task.last_activity_at is None  # an admin's change is not the assignee's activity


def test_clearing_a_flag_that_isnt_set_is_not_activity(
    sign_in: SignIn, task: Task, db_session: Session
) -> None:
    response = sign_in(task.assignee).patch(f"/api/tasks/{task.id}", json={"blocked_reason": None})

    assert response.status_code == 200
    db_session.refresh(task)
    assert task.last_activity_at is None  # nothing changed, so nothing happened
