"""Projects: who sees what, validation, progress and deletion."""

from collections.abc import Callable
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import Task, User
from app.models.enums import TaskStatus
from app.repositories.projects import ProjectRepository
from tests.factories import make_admin, make_project, make_task, make_user

SignIn = Callable[[User], TestClient]

NEW_PROJECT = {
    "name": "Website relaunch",
    "description": "New marketing site",
    "start_date": "2027-01-11",
    "deadline": "2027-03-05",
}


@pytest.fixture()
def admin(db_session: Session) -> User:
    return make_admin(db_session)


@pytest.fixture()
def as_admin(sign_in: SignIn, admin: User) -> TestClient:
    return sign_in(admin)


# create


def test_admin_creates_a_project_and_manages_it_by_default(
    as_admin: TestClient, admin: User
) -> None:
    response = as_admin.post("/api/projects", json=NEW_PROJECT)

    assert response.status_code == 201
    body = response.json()
    assert body["manager"] == {"id": admin.id, "name": admin.name}
    assert body["status"] == "active"
    assert body["stats"]["total_tasks"] == 0
    assert body["stats"]["progress_percent"] == 0


def test_another_active_admin_can_be_named_manager(
    as_admin: TestClient, db_session: Session
) -> None:
    other = make_admin(db_session, name="Other Admin")

    response = as_admin.post("/api/projects", json={**NEW_PROJECT, "manager_id": other.id})

    assert response.json()["manager"]["id"] == other.id


def test_manager_must_be_an_active_admin(as_admin: TestClient, db_session: Session) -> None:
    employee = make_user(db_session)

    response = as_admin.post("/api/projects", json={**NEW_PROJECT, "manager_id": employee.id})

    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == "manager_id"


def test_names_are_unique_ignoring_case(as_admin: TestClient) -> None:
    as_admin.post("/api/projects", json=NEW_PROJECT)

    again = as_admin.post("/api/projects", json={**NEW_PROJECT, "name": "WEBSITE RELAUNCH "})

    assert again.status_code == 409


def test_deadline_before_start_is_422(as_admin: TestClient) -> None:
    response = as_admin.post("/api/projects", json={**NEW_PROJECT, "deadline": "2027-01-10"})

    assert response.status_code == 422


@pytest.mark.parametrize(
    ("field", "value"), [("name", "   "), ("name", "x" * 121), ("description", "x" * 2001)]
)
def test_invalid_fields_are_422(as_admin: TestClient, field: str, value: str) -> None:
    assert as_admin.post("/api/projects", json={**NEW_PROJECT, field: value}).status_code == 422


def test_name_at_the_length_limit_is_accepted(as_admin: TestClient) -> None:
    response = as_admin.post("/api/projects", json={**NEW_PROJECT, "name": "x" * 120})

    assert response.status_code == 201


def test_employees_cannot_create_edit_or_delete(db_session: Session, sign_in: SignIn) -> None:
    project = make_project(db_session, manager=make_admin(db_session))
    client = sign_in(make_user(db_session))

    assert client.post("/api/projects", json=NEW_PROJECT).status_code == 403
    assert client.patch(f"/api/projects/{project.id}", json={"name": "X"}).status_code == 403
    assert client.delete(f"/api/projects/{project.id}").status_code == 403


# visibility


def test_employees_see_only_projects_they_have_tasks_in(
    db_session: Session, sign_in: SignIn, admin: User
) -> None:
    employee = make_user(db_session)
    mine = make_project(db_session, manager=admin, name="Mine")
    make_project(db_session, manager=admin, name="Not mine")
    make_task(db_session, project=mine, assignee=employee)
    client = sign_in(employee)

    listed = client.get("/api/projects").json()

    assert [p["name"] for p in listed["items"]] == ["Mine"]
    assert listed["total"] == 1


def test_other_projects_are_404_for_employees(
    db_session: Session, sign_in: SignIn, admin: User
) -> None:
    hidden = make_project(db_session, manager=admin)

    response = sign_in(make_user(db_session)).get(f"/api/projects/{hidden.id}")

    assert response.status_code == 404


def test_signed_out_callers_get_401(client: TestClient) -> None:
    assert client.get("/api/projects").status_code == 401


def test_employee_counts_cover_only_their_own_tasks(
    db_session: Session, sign_in: SignIn, admin: User
) -> None:
    """The stat cards an employee clicks filter their own tasks, so the numbers must match."""
    employee = make_user(db_session)
    project = make_project(db_session, manager=admin)
    make_task(db_session, project=project, assignee=employee, due_date=date(2027, 1, 4))
    make_task(db_session, project=project, due_date=date(2027, 1, 4))  # someone else's
    make_task(db_session, project=project, assignee=employee, status=TaskStatus.COMPLETED)

    mine = sign_in(employee).get(f"/api/projects/{project.id}").json()["stats"]
    whole = sign_in(admin).get(f"/api/projects/{project.id}").json()["stats"]

    assert (mine["total_tasks"], mine["overdue"], mine["completed"]) == (2, 1, 1)
    assert (whole["total_tasks"], whole["overdue"], whole["completed"]) == (3, 2, 1)


def test_ids_beyond_the_database_range_are_422(as_admin: TestClient) -> None:
    assert as_admin.get(f"/api/projects/{2**31}").status_code == 422
    assert (
        as_admin.post("/api/projects", json={**NEW_PROJECT, "manager_id": 2**31}).status_code == 422
    )


def test_missing_project_is_404(as_admin: TestClient) -> None:
    assert as_admin.get("/api/projects/999999").status_code == 404
    assert as_admin.patch("/api/projects/999999", json={"name": "X"}).status_code == 404
    assert as_admin.delete("/api/projects/999999").status_code == 404


def test_list_searches_by_name_and_is_newest_first(
    as_admin: TestClient, db_session: Session, admin: User
) -> None:
    make_project(db_session, manager=admin, name="Mobile app")
    make_project(db_session, manager=admin, name="Website")
    make_project(db_session, manager=admin, name="Web shop")

    found = as_admin.get("/api/projects", params={"q": "web"}).json()

    assert [p["name"] for p in found["items"]] == ["Web shop", "Website"]


@pytest.mark.parametrize(
    "params", [{"limit": 0}, {"limit": 101}, {"offset": -1}, {"offset": 2**63}]
)
def test_out_of_range_paging_is_422(as_admin: TestClient, params: dict[str, int]) -> None:
    assert as_admin.get("/api/projects", params=params).status_code == 422


def test_paging_past_the_end_is_an_empty_page_with_the_total(
    as_admin: TestClient, db_session: Session, admin: User
) -> None:
    make_project(db_session, manager=admin)

    page = as_admin.get("/api/projects", params={"limit": 10, "offset": 10}).json()

    assert (page["items"], page["total"]) == ([], 1)


def test_empty_list_is_fine(as_admin: TestClient) -> None:
    assert as_admin.get("/api/projects").json() == {
        "items": [],
        "total": 0,
        "limit": 50,
        "offset": 0,
    }


# stats


def test_progress_is_weighted_by_estimated_hours(
    as_admin: TestClient, db_session: Session, admin: User
) -> None:
    project = make_project(db_session, manager=admin)
    make_task(db_session, project=project, estimate_hours=30, status=TaskStatus.COMPLETED)
    make_task(db_session, project=project, estimate_hours=10, status=TaskStatus.IN_PROGRESS)
    make_task(db_session, project=project, estimate_hours=10, due_date=date(2027, 1, 8))

    stats = as_admin.get(f"/api/projects/{project.id}").json()["stats"]

    assert stats == {
        "total_tasks": 3,
        "todo": 1,
        "in_progress": 1,
        "review": 0,
        "completed": 1,
        "overdue": 1,
        "progress_percent": 60,
    }


def test_project_with_no_tasks_has_zero_counts(
    as_admin: TestClient, db_session: Session, admin: User
) -> None:
    project = make_project(db_session, manager=admin)

    stats = as_admin.get(f"/api/projects/{project.id}").json()["stats"]

    assert stats["total_tasks"] == 0
    assert stats["progress_percent"] == 0


def test_completed_task_past_its_due_date_is_not_overdue(
    as_admin: TestClient, db_session: Session, admin: User
) -> None:
    project = make_project(db_session, manager=admin)
    make_task(db_session, project=project, status=TaskStatus.COMPLETED, due_date=date(2027, 1, 1))

    assert as_admin.get(f"/api/projects/{project.id}").json()["stats"]["overdue"] == 0


# update and delete


def test_admin_edits_a_project(as_admin: TestClient, db_session: Session, admin: User) -> None:
    project = make_project(db_session, manager=admin)

    response = as_admin.patch(
        f"/api/projects/{project.id}", json={"name": "Renamed", "deadline": "2027-04-30"}
    )

    assert response.status_code == 200
    assert (response.json()["name"], response.json()["deadline"]) == ("Renamed", "2027-04-30")


def test_edit_checks_dates_against_the_stored_ones(
    as_admin: TestClient, db_session: Session, admin: User
) -> None:
    project = make_project(db_session, manager=admin, start=date(2027, 2, 1))

    response = as_admin.patch(f"/api/projects/{project.id}", json={"deadline": "2027-01-31"})

    assert response.status_code == 422


def test_rename_to_a_taken_name_is_409(
    as_admin: TestClient, db_session: Session, admin: User
) -> None:
    make_project(db_session, manager=admin, name="Taken")
    project = make_project(db_session, manager=admin)

    assert as_admin.patch(f"/api/projects/{project.id}", json={"name": "taken"}).status_code == 409


def test_name_race_on_create_and_rename_is_still_a_409(
    as_admin: TestClient, db_session: Session, admin: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two requests can both pass the friendly check; the unique index still answers 409."""
    make_project(db_session, manager=admin, name="Website relaunch")
    other = make_project(db_session, manager=admin, name="Other")
    monkeypatch.setattr(ProjectRepository, "name_taken", lambda *_args, **_kw: False)
    db_session.commit()  # the race rolls back the request; keep the setup, as in real life

    created = as_admin.post("/api/projects", json={**NEW_PROJECT, "name": "WEBSITE relaunch"})
    renamed = as_admin.patch(f"/api/projects/{other.id}", json={"name": "website relaunch"})

    assert (created.status_code, renamed.status_code) == (409, 409)
    assert created.json()["error"]["details"][0]["field"] == "name"


@pytest.mark.parametrize("field", ["name", "start_date", "deadline", "manager_id"])
def test_null_for_a_required_field_is_422(
    as_admin: TestClient, db_session: Session, admin: User, field: str
) -> None:
    project = make_project(db_session, manager=admin)

    response = as_admin.patch(f"/api/projects/{project.id}", json={field: None})

    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == f"body.{field}"


def test_admin_hands_a_project_to_another_admin(
    as_admin: TestClient, db_session: Session, admin: User
) -> None:
    project = make_project(db_session, manager=admin)
    other = make_admin(db_session, name="Other Admin")
    retired = make_admin(db_session, name="Retired Admin", active=False)

    moved = as_admin.patch(f"/api/projects/{project.id}", json={"manager_id": other.id})
    to_inactive = as_admin.patch(f"/api/projects/{project.id}", json={"manager_id": retired.id})

    assert moved.json()["manager"]["id"] == other.id
    assert to_inactive.status_code == 422


def test_keeping_the_same_name_is_not_a_conflict(
    as_admin: TestClient, db_session: Session, admin: User
) -> None:
    project = make_project(db_session, manager=admin, name="Same")

    assert as_admin.patch(f"/api/projects/{project.id}", json={"name": "Same"}).status_code == 200


def test_delete_removes_the_project_and_its_tasks(
    as_admin: TestClient, db_session: Session, admin: User
) -> None:
    project = make_project(db_session, manager=admin)
    task_id = make_task(db_session, project=project).id

    response = as_admin.delete(f"/api/projects/{project.id}")

    assert response.status_code == 204
    assert as_admin.get(f"/api/projects/{project.id}").status_code == 404
    db_session.expunge_all()
    assert db_session.get(Task, task_id) is None
