"""A broken rule names its field in one shape, whether it's caught on create or on update.

Create checks run while the body is validated (a 422 `validation_error`); update checks need
the stored record, so the service makes them (a 422 `business_rule_violation`); a taken name is
a 409 `conflict`. All list `[{"field", "message"}]`. Validation errors give the field's path
(`body.deadline`), service errors its name (`deadline`): clients match on the last segment.
"""

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import Project, User
from tests.factories import make_admin, make_project, make_user

JOB_ROLE_RULE = "Employees need a job role, such as 'Backend developer'."
DATE_RULE = "The deadline can't be before the start date."


@pytest.fixture()
def admin(db_session: Session) -> User:
    return make_admin(db_session)


@pytest.fixture()
def as_admin(sign_in: Callable[[User], TestClient], admin: User) -> TestClient:
    return sign_in(admin)


@pytest.fixture()
def project(db_session: Session, admin: User) -> Project:
    return make_project(db_session, manager=admin, name="Website")


def details(response) -> list[dict[str, str]]:  # noqa: ANN001
    assert response.status_code == 422, response.text
    return response.json()["error"]["details"]


def test_create_names_the_deadline(as_admin: TestClient) -> None:
    body = {"name": "Late", "start_date": "2027-02-01", "deadline": "2027-01-01"}

    assert details(as_admin.post("/api/projects", json=body)) == [
        {"field": "body.deadline", "message": DATE_RULE}
    ]


def test_update_names_the_deadline_in_the_same_shape(
    as_admin: TestClient, project: Project
) -> None:
    response = as_admin.patch(f"/api/projects/{project.id}", json={"deadline": "2026-01-01"})

    assert response.json()["error"]["code"] == "business_rule_violation"
    assert details(response) == [{"field": "deadline", "message": DATE_RULE}]


def test_create_names_the_job_role(as_admin: TestClient) -> None:
    body = {"name": "Kiran", "email": "kiran@example.com", "role": "employee"}

    assert details(as_admin.post("/api/users", json=body)) == [
        {"field": "body.job_role", "message": JOB_ROLE_RULE}
    ]


def test_update_names_the_job_role_in_the_same_shape(
    as_admin: TestClient, db_session: Session
) -> None:
    person = make_user(db_session)

    response = as_admin.patch(f"/api/users/{person.id}", json={"job_role": None})

    assert details(response) == [{"field": "job_role", "message": JOB_ROLE_RULE}]


def test_an_unusable_manager_is_named(as_admin: TestClient, db_session: Session) -> None:
    employee = make_user(db_session)
    body = {
        "name": "Handover",
        "start_date": "2027-01-04",
        "deadline": "2027-02-26",
        "manager_id": employee.id,
    }

    assert details(as_admin.post("/api/projects", json=body)) == [
        {"field": "manager_id", "message": "The manager must be an active admin."}
    ]


def test_an_unusable_assignee_is_named(
    as_admin: TestClient, db_session: Session, project: Project
) -> None:
    gone = make_user(db_session, active=False)

    response = as_admin.post(
        f"/api/projects/{project.id}/tasks", json={"title": "X", "assignee_id": gone.id}
    )

    [problem] = details(response)
    assert problem["field"] == "assignee_id"
    assert "not an active employee" in problem["message"]


def test_create_with_role_left_out_still_needs_a_job_role(as_admin: TestClient) -> None:
    """role defaults to employee, and the rule runs on the default job_role too."""
    body = {"name": "Kiran", "email": "kiran@example.com"}

    assert details(as_admin.post("/api/users", json=body)) == [
        {"field": "body.job_role", "message": JOB_ROLE_RULE}
    ]


def test_an_invalid_start_date_reports_only_itself(as_admin: TestClient) -> None:
    body = {"name": "X", "start_date": "not a date", "deadline": "2027-01-01"}

    assert [d["field"] for d in details(as_admin.post("/api/projects", json=body))] == [
        "body.start_date"
    ]


def test_a_taken_name_is_named_too(as_admin: TestClient, project: Project) -> None:
    body = {"name": project.name, "start_date": "2027-01-04", "deadline": "2027-02-26"}
    response = as_admin.post("/api/projects", json=body)

    assert response.status_code == 409
    assert response.json()["error"]["details"] == [
        {"field": "name", "message": f"A project called '{project.name}' already exists."}
    ]


# Messages for people, not Pydantic's wording


def test_text_left_blank_says_so(as_admin: TestClient, project: Project) -> None:
    response = as_admin.post(f"/api/projects/{project.id}/tasks", json={"title": "   "})

    assert details(response) == [{"field": "body.title", "message": "This can't be blank."}]


def test_text_under_a_longer_minimum_says_how_long(
    as_admin: TestClient, db_session: Session
) -> None:
    person = make_user(db_session, name="Neha Gupta", email="neha@example.com")

    response = as_admin.patch(f"/api/users/{person.id}", json={"name": ""})
    short = as_admin.post("/api/auth/set-password", json={"token": "t" * 32, "password": "short"})

    assert details(response) == [{"field": "body.name", "message": "This can't be blank."}]
    assert details(short) == [{"field": "body.password", "message": "At least 10 characters."}]


def test_text_too_long_says_the_limit_with_thousands_separated(
    as_admin: TestClient, project: Project
) -> None:
    response = as_admin.post(
        f"/api/projects/{project.id}/tasks",
        json={"title": "t" * 201, "description": "d" * 5001},
    )

    assert details(response) == [
        {"field": "body.title", "message": "At most 200 characters."},
        {"field": "body.description", "message": "At most 5,000 characters."},
    ]
