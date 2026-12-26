"""People management: admin-only, invites, workload, role changes and deactivation."""

from collections.abc import Callable
from datetime import date
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ConflictError
from app.models import Project, Task, User
from app.models.enums import Role, TaskStatus
from app.schemas.users import UserUpdate
from app.services.users import UserService
from tests.factories import make_admin, make_project, make_task, make_user
from tests.fakes import FrozenClock

SignIn = Callable[[User], TestClient]

NEW_EMPLOYEE = {
    "name": "Ravi Kumar",
    "email": "Ravi@Example.com",
    "job_role": "Frontend developer",
    "weekly_capacity_hours": 32,
}


def token_from(url: str) -> str:
    """The token sits in the fragment, which browsers never send to the server."""
    parts = urlparse(url)
    assert parts.path == "/set-password"
    assert "token" not in parts.query, "the token must not be in the query string (access logs)"
    return parse_qs(parts.fragment)["token"][0]


@pytest.fixture()
def admin(db_session: Session) -> User:
    return make_admin(db_session, email="meera@example.com")


@pytest.fixture()
def as_admin(sign_in: SignIn, admin: User) -> TestClient:
    return sign_in(admin)


# access


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/api/users"),
        ("post", "/api/users"),
        ("get", "/api/users/1"),
        ("patch", "/api/users/1"),
        ("post", "/api/users/1/invite"),
    ],
)
def test_employees_get_403_on_every_people_endpoint(
    db_session: Session, sign_in: SignIn, method: str, path: str
) -> None:
    client = sign_in(make_user(db_session))

    response = client.request(method, path, json={})

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"


def test_signed_out_callers_get_401(client: TestClient) -> None:
    assert client.get("/api/users").status_code == 401


# create and invite


def test_admin_adds_a_person_and_gets_a_working_invite_link(as_admin: TestClient) -> None:
    response = as_admin.post("/api/users", json=NEW_EMPLOYEE)

    assert response.status_code == 201
    body = response.json()
    assert body["user"]["email"] == "ravi@example.com"
    assert body["user"]["has_password"] is False
    assert body["expires_at"].startswith("2027-01-14")  # 72 hours after the frozen "now"

    token = token_from(body["invite_url"])
    as_admin.cookies.clear()
    used = as_admin.post(
        "/api/auth/set-password", json={"token": token, "password": "a long password"}
    )
    assert used.status_code == 200
    assert used.json()["email"] == "ravi@example.com"


def test_duplicate_email_is_a_409_ignoring_case(as_admin: TestClient) -> None:
    as_admin.post("/api/users", json=NEW_EMPLOYEE)

    again = as_admin.post("/api/users", json={**NEW_EMPLOYEE, "email": "RAVI@example.com"})

    assert again.status_code == 409


def test_employee_without_a_job_role_is_a_422(as_admin: TestClient) -> None:
    response = as_admin.post("/api/users", json={**NEW_EMPLOYEE, "job_role": None})

    assert response.status_code == 422


def test_admin_needs_no_job_role(as_admin: TestClient) -> None:
    response = as_admin.post(
        "/api/users", json={"name": "Second Admin", "email": "a2@example.com", "role": "admin"}
    )

    assert response.status_code == 201


@pytest.mark.parametrize("field", ["name", "email", "weekly_capacity_hours"])
def test_invalid_fields_are_422(as_admin: TestClient, field: str) -> None:
    bad = {"name": "   ", "email": "not-an-email", "weekly_capacity_hours": 0}

    response = as_admin.post("/api/users", json={**NEW_EMPLOYEE, field: bad[field]})

    assert response.status_code == 422


def test_new_link_replaces_the_old_one(as_admin: TestClient) -> None:
    created = as_admin.post("/api/users", json=NEW_EMPLOYEE).json()
    old_token = token_from(created["invite_url"])

    reissued = as_admin.post(f"/api/users/{created['user']['id']}/invite")
    assert reissued.status_code == 200

    as_admin.cookies.clear()
    stale = as_admin.post(
        "/api/auth/set-password", json={"token": old_token, "password": "a long password"}
    )
    assert stale.status_code == 400


def test_deactivating_cancels_an_unused_link(as_admin: TestClient) -> None:
    """Reactivating someone later must not bring an old invite or reset link back to life."""
    created = as_admin.post("/api/users", json=NEW_EMPLOYEE).json()
    person_id = created["user"]["id"]
    old_token = token_from(created["invite_url"])

    as_admin.patch(f"/api/users/{person_id}", json={"is_active": False})
    as_admin.patch(f"/api/users/{person_id}", json={"is_active": True})

    as_admin.cookies.clear()
    stale = as_admin.post(
        "/api/auth/set-password", json={"token": old_token, "password": "a long password"}
    )
    assert stale.status_code == 400


def test_no_link_for_a_deactivated_person(as_admin: TestClient, db_session: Session) -> None:
    gone = make_user(db_session, active=False)

    assert as_admin.post(f"/api/users/{gone.id}/invite").status_code == 409


def test_ids_beyond_the_database_range_are_422(as_admin: TestClient) -> None:
    assert as_admin.get(f"/api/users/{2**31}").status_code == 422
    assert as_admin.patch(f"/api/users/{2**31}", json={"name": "X"}).status_code == 422


def test_email_race_is_still_a_409(
    as_admin: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two requests can both pass the friendly check; the unique constraint still answers 409."""
    make_user(db_session, email="ravi@example.com")
    other = make_user(db_session, email="other@example.com")
    monkeypatch.setattr(UserService, "_ensure_email_free", lambda *_args, **_kw: None)
    db_session.commit()  # the race rolls back the request; keep the setup, as in real life

    created = as_admin.post("/api/users", json=NEW_EMPLOYEE)
    changed = as_admin.patch(f"/api/users/{other.id}", json={"email": "RAVI@example.com"})

    assert (created.status_code, changed.status_code) == (409, 409)
    assert created.json()["error"]["details"][0]["field"] == "email"


def test_missing_person_is_404(as_admin: TestClient) -> None:
    assert as_admin.get("/api/users/999999").status_code == 404
    assert as_admin.patch("/api/users/999999", json={"name": "X"}).status_code == 404
    assert as_admin.post("/api/users/999999/invite").status_code == 404


# listing and workload


def test_workload_counts_only_open_tasks(
    as_admin: TestClient, db_session: Session, admin: User
) -> None:
    worker = make_user(db_session, name="Asha")
    project = make_project(db_session, manager=admin)
    make_task(db_session, project=project, assignee=worker, estimate_hours=4)
    make_task(
        db_session, project=project, assignee=worker, estimate_hours=6, due_date=date(2027, 1, 8)
    )
    make_task(
        db_session,
        project=project,
        assignee=worker,
        estimate_hours=20,
        status=TaskStatus.COMPLETED,
        due_date=date(2027, 1, 1),
    )

    person = as_admin.get(f"/api/users/{worker.id}").json()

    assert person["open_tasks"] == 2
    assert person["open_hours"] == 10
    assert person["overdue_tasks"] == 1


def test_someone_with_no_tasks_shows_zero_workload(
    as_admin: TestClient, db_session: Session
) -> None:
    idle = make_user(db_session)

    person = as_admin.get(f"/api/users/{idle.id}").json()

    assert (person["open_tasks"], person["open_hours"], person["overdue_tasks"]) == (0, 0, 0)


def test_list_searches_name_and_email_and_filters_role(
    as_admin: TestClient, db_session: Session
) -> None:
    make_user(db_session, name="Asha Rao", email="asha@example.com")
    make_user(db_session, name="Ravi Kumar", email="ravi@example.com")

    by_name = as_admin.get("/api/users", params={"q": "asha"}).json()
    by_email = as_admin.get("/api/users", params={"q": "ravi@"}).json()
    admins = as_admin.get("/api/users", params={"role": "admin"}).json()

    assert [p["name"] for p in by_name["items"]] == ["Asha Rao"]
    assert [p["name"] for p in by_email["items"]] == ["Ravi Kumar"]
    assert {p["role"] for p in admins["items"]} == {"admin"}


def test_search_treats_percent_as_a_plain_character(
    as_admin: TestClient, db_session: Session
) -> None:
    make_user(db_session, name="Asha Rao")

    assert as_admin.get("/api/users", params={"q": "%"}).json()["total"] == 0


def test_inactive_people_are_hidden_unless_asked_for(
    as_admin: TestClient, db_session: Session
) -> None:
    make_user(db_session, name="Former Colleague", active=False)

    default = as_admin.get("/api/users").json()
    everyone = as_admin.get("/api/users", params={"include_inactive": True}).json()

    assert "Former Colleague" not in [p["name"] for p in default["items"]]
    assert "Former Colleague" in [p["name"] for p in everyone["items"]]


def test_list_is_paged_with_a_total(as_admin: TestClient, db_session: Session) -> None:
    for i in range(3):
        make_user(db_session, name=f"Person {i}")

    page = as_admin.get("/api/users", params={"limit": 2, "offset": 0}).json()

    assert len(page["items"]) == 2
    assert page["total"] == 4  # three people plus the admin


@pytest.mark.parametrize(
    "params", [{"limit": 0}, {"limit": 101}, {"offset": -1}, {"offset": 2**63}]
)
def test_out_of_range_paging_is_422(as_admin: TestClient, params: dict[str, int]) -> None:
    assert as_admin.get("/api/users", params=params).status_code == 422


# editing


def test_admin_edits_name_and_capacity(as_admin: TestClient, db_session: Session) -> None:
    person = make_user(db_session)

    response = as_admin.patch(
        f"/api/users/{person.id}", json={"name": "Asha R.", "weekly_capacity_hours": 20}
    )

    assert response.status_code == 200
    assert (response.json()["name"], response.json()["weekly_capacity_hours"]) == ("Asha R.", 20)


def test_changing_email_to_a_taken_one_is_409(as_admin: TestClient, db_session: Session) -> None:
    make_user(db_session, email="taken@example.com")
    person = make_user(db_session)

    response = as_admin.patch(f"/api/users/{person.id}", json={"email": "TAKEN@example.com"})

    assert response.status_code == 409


def test_admin_cannot_deactivate_or_demote_themselves(as_admin: TestClient, admin: User) -> None:
    deactivate = as_admin.patch(f"/api/users/{admin.id}", json={"is_active": False})
    demote = as_admin.patch(
        f"/api/users/{admin.id}", json={"role": "employee", "job_role": "QA engineer"}
    )

    assert deactivate.status_code == 409
    assert demote.status_code == 409


def test_demoting_an_admin_needs_a_job_role(as_admin: TestClient, db_session: Session) -> None:
    other = make_admin(db_session)

    without = as_admin.patch(f"/api/users/{other.id}", json={"role": "employee"})
    with_role = as_admin.patch(
        f"/api/users/{other.id}", json={"role": "employee", "job_role": "QA engineer"}
    )

    assert without.status_code == 422
    assert with_role.status_code == 200
    assert with_role.json()["role"] == Role.EMPLOYEE


def test_clearing_an_employees_job_role_is_422(as_admin: TestClient, db_session: Session) -> None:
    person = make_user(db_session)

    assert as_admin.patch(f"/api/users/{person.id}", json={"job_role": None}).status_code == 422


def test_deactivating_unassigns_open_tasks_but_keeps_finished_ones(
    as_admin: TestClient, db_session: Session, admin: User
) -> None:
    leaving = make_user(db_session)
    project = make_project(db_session, manager=admin)
    open_task = make_task(db_session, project=project, assignee=leaving)
    done_task = make_task(
        db_session, project=project, assignee=leaving, status=TaskStatus.COMPLETED
    )

    response = as_admin.patch(f"/api/users/{leaving.id}", json={"is_active": False})

    assert response.status_code == 200
    db_session.expire_all()
    assert db_session.get(Task, open_task.id).assignee_id is None
    assert db_session.get(Task, done_task.id).assignee_id == leaving.id


@pytest.mark.parametrize("field", ["name", "email", "role", "weekly_capacity_hours", "is_active"])
def test_null_for_a_required_field_is_422(
    as_admin: TestClient, db_session: Session, field: str
) -> None:
    person = make_user(db_session)

    response = as_admin.patch(f"/api/users/{person.id}", json={field: None})

    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == f"body.{field}"


def test_promoting_an_employee_unassigns_their_open_tasks(
    as_admin: TestClient, db_session: Session, admin: User
) -> None:
    """Only employees hold tasks, so a new admin's unfinished work goes back to the pool."""
    promoted = make_user(db_session)
    project = make_project(db_session, manager=admin)
    open_task = make_task(db_session, project=project, assignee=promoted)
    done_task = make_task(
        db_session, project=project, assignee=promoted, status=TaskStatus.COMPLETED
    )

    response = as_admin.patch(f"/api/users/{promoted.id}", json={"role": "admin"})

    assert response.status_code == 200
    db_session.expire_all()
    assert db_session.get(Task, open_task.id).assignee_id is None
    assert db_session.get(Task, done_task.id).assignee_id == promoted.id


@pytest.mark.parametrize(
    "change",
    [{"role": "employee", "job_role": "QA engineer"}, {"is_active": False}],
    ids=["demote", "deactivate"],
)
def test_an_admin_who_manages_projects_keeps_their_role_until_handed_over(
    as_admin: TestClient, db_session: Session, admin: User, change: dict[str, object]
) -> None:
    other = make_admin(db_session, name="Other Admin")
    make_project(db_session, manager=other, name="Website")
    make_project(db_session, manager=other, name="App")

    blocked = as_admin.patch(f"/api/users/{other.id}", json=change)

    assert blocked.status_code == 409
    assert blocked.json()["error"]["details"] == {"projects": ["App", "Website"]}

    for managed in db_session.scalars(select(Project).where(Project.manager_id == other.id)):
        as_admin.patch(f"/api/projects/{managed.id}", json={"manager_id": admin.id})
    assert as_admin.patch(f"/api/users/{other.id}", json=change).status_code == 200


def test_a_demoted_admins_next_request_is_refused_at_the_door(
    db_session: Session, sign_in: SignIn, admin: User
) -> None:
    """Every request reloads the user, so a demotion takes effect on the very next call.
    (The race inside one request is covered by the service-level test below.)"""
    other = make_admin(db_session, name="Other Admin")
    client = sign_in(other)
    # Meera has just demoted Other; Other's request was already on its way.
    other.role, other.job_role = Role.EMPLOYEE, "QA engineer"
    db_session.flush()

    response = client.patch(f"/api/users/{admin.id}", json={"is_active": False})

    assert response.status_code == 403
    db_session.expire_all()
    assert db_session.get(User, admin.id).is_active


def test_the_last_check_sees_the_database_not_the_request(
    db_session: Session, admin: User, clock: FrozenClock
) -> None:
    """Service level: the acting admin was demoted after their request loaded them."""
    other = make_admin(db_session, name="Other Admin")
    stale_actor = db_session.get(User, other.id)
    db_session.execute(
        update(User).where(User.id == other.id).values(role=Role.EMPLOYEE, job_role="QA")
    )

    service = UserService(db_session, clock, get_settings())
    with pytest.raises(ConflictError, match="Reload"):
        service.update(stale_actor, admin.id, UserUpdate(is_active=False))
