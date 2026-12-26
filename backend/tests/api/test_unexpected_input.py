"""Unexpected input is a clear 4xx, never a 500, and searches forgive stray spaces."""

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import Project, User
from tests.factories import make_admin, make_project, make_task, make_user

NUL = "a\x00b"


@pytest.fixture()
def admin(db_session: Session) -> User:
    return make_admin(db_session)


@pytest.fixture()
def as_admin(sign_in: Callable[[User], TestClient], admin: User) -> TestClient:
    return sign_in(admin)


@pytest.fixture()
def project(db_session: Session, admin: User) -> Project:
    return make_project(db_session, manager=admin, name="Website")


@pytest.mark.parametrize("path", ["/api/tasks", "/api/projects", "/api/users"])
def test_a_nul_character_in_a_search_is_a_422(as_admin: TestClient, path: str) -> None:
    # PostgreSQL text can't hold NUL; without a check this reaches the database as a 500.
    response = as_admin.get(path, params={"q": NUL})

    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == "query.q"


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/api/projects", {"name": NUL, "start_date": "2027-01-04", "deadline": "2027-02-26"}),
        (
            "/api/projects",
            {
                "name": "Ok",
                "description": NUL,
                "start_date": "2027-01-04",
                "deadline": "2027-02-26",
            },
        ),
        ("/api/users", {"name": NUL, "email": "nul@example.com", "job_role": "QA"}),
        ("/api/users", {"name": "Ok", "email": "nul@example.com", "job_role": NUL}),
    ],
)
def test_a_nul_character_in_a_text_field_is_a_422(
    as_admin: TestClient, path: str, body: dict[str, str]
) -> None:
    response = as_admin.post(path, json=body)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


@pytest.mark.parametrize("field", ["title", "description"])
def test_a_nul_character_in_a_task_is_a_422(
    as_admin: TestClient, project: Project, field: str
) -> None:
    body = {"title": "Ok", field: NUL}
    response = as_admin.post(f"/api/projects/{project.id}/tasks", json=body)

    assert response.status_code == 422


def test_project_search_ignores_surrounding_spaces(
    as_admin: TestClient, db_session: Session, admin: User
) -> None:
    make_project(db_session, manager=admin, name="Alpha launch")

    found = as_admin.get("/api/projects", params={"q": "  Alpha "}).json()
    everything = as_admin.get("/api/projects", params={"q": "   "}).json()

    assert [p["name"] for p in found["items"]] == ["Alpha launch"]
    assert everything["total"] >= 1  # a blank search is no search


def test_people_search_ignores_surrounding_spaces(
    as_admin: TestClient, db_session: Session
) -> None:
    make_user(db_session, name="Kiran Shah", email="kiran@example.com")

    found = as_admin.get("/api/users", params={"q": " kiran  "}).json()

    assert [p["name"] for p in found["items"]] == ["Kiran Shah"]


def test_task_search_matches_every_word_anywhere(
    as_admin: TestClient, db_session: Session, project: Project
) -> None:
    make_task(
        db_session, project=project, title="Fix signup bug", description="Returns 500 on submit"
    )
    make_task(db_session, project=project, title="Signup page copy")

    def titles(q: str) -> list[str]:
        response = as_admin.get(f"/api/projects/{project.id}/tasks", params={"q": q})
        return [t["title"] for t in response.json()["items"]]

    assert titles("bug signup") == ["Fix signup bug"]  # words in any order
    assert titles("signup 500") == ["Fix signup bug"]  # one in the title, one in the description
    assert sorted(titles("signup")) == ["Fix signup bug", "Signup page copy"]


@pytest.mark.parametrize(
    ("path", "limit"), [("/api/tasks", 100), ("/api/projects", 120), ("/api/users", 100)]
)
def test_a_padded_search_is_trimmed_before_its_length_is_checked(
    as_admin: TestClient, path: str, limit: int
) -> None:
    padded = " " * 20 + "x" * limit + " " * 20  # exactly the limit once trimmed

    assert as_admin.get(path, params={"q": padded}).status_code == 200
    assert as_admin.get(path, params={"q": "x" * (limit + 1)}).status_code == 422
