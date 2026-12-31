"""The admin dashboard: the brief's totals, what needs attention, projects by health, people.

Today is Monday 11 January 2027 (the frozen clock); "this week" is today to a week from today.
"""

from collections.abc import Callable
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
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
    return make_user(db_session, name="Asha", email="asha@example.com", capacity=40)


@pytest.fixture()
def ravi(db_session: Session) -> User:
    return make_user(db_session, name="Ravi", email="ravi@example.com", capacity=20)


@pytest.fixture()
def website(db_session: Session, admin: User) -> Project:
    # 1 to 21 January: half the time has gone
    return make_project(
        db_session,
        manager=admin,
        name="Website",
        start=date(2027, 1, 1),
        deadline=date(2027, 1, 21),
    )


@pytest.fixture()
def mobile(db_session: Session, admin: User) -> Project:
    return make_project(
        db_session,
        manager=admin,
        name="Mobile",
        start=date(2027, 1, 10),
        deadline=date(2027, 3, 31),
    )


@pytest.fixture()
def setup(db_session: Session, website: Project, mobile: Project, asha: User, ravi: User) -> None:
    task = make_task
    # Website: 1 of 4 equal tasks done (25%) at 50% of its time -> at risk
    task(db_session, project=website, assignee=asha, status=TaskStatus.COMPLETED, estimate_hours=8)
    task(db_session, project=website, assignee=asha, estimate_hours=8, due_date=date(2027, 1, 9))
    task(
        db_session,
        project=website,
        assignee=asha,
        status=TaskStatus.IN_PROGRESS,
        estimate_hours=8,
        due_date=date(2027, 1, 18),
    )
    stuck = task(db_session, project=website, estimate_hours=8, due_date=date(2027, 1, 30))
    stuck.blocked_reason = "Waiting for the client"
    # Mobile: just started, on track
    task(db_session, project=mobile, assignee=ravi, estimate_hours=12, due_date=date(2027, 1, 12))
    task(
        db_session,
        project=mobile,
        assignee=ravi,
        estimate_hours=12,
        due_date=date(2027, 1, 15),
        status=TaskStatus.IN_PROGRESS,
    )
    task(db_session, project=mobile, assignee=asha, estimate_hours=5, due_date=date(2027, 1, 19))
    task(db_session, project=mobile, assignee=asha, estimate_hours=3, due_date=None)
    db_session.flush()


def test_the_briefs_totals(sign_in: SignIn, admin: User, setup: None) -> None:
    body = sign_in(admin).get("/api/dashboard").json()

    assert body["today"] == "2027-01-11"
    assert body["totals"] == {
        "projects": 2,
        "tasks": 8,
        "todo": 5,
        "in_progress": 2,
        "review": 0,
        "completed": 1,
    }


def test_what_needs_attention(sign_in: SignIn, admin: User, setup: None) -> None:
    body = sign_in(admin).get("/api/dashboard").json()

    assert body["attention"] == {
        "overdue": 1,  # Asha's task due 9 January
        "blocked": 1,
        "unassigned": 1,
        "over_capacity": 1,  # Ravi: 24 h this week against 20
    }


def test_projects_worst_first_with_health_and_pace(
    sign_in: SignIn, admin: User, setup: None
) -> None:
    projects = sign_in(admin).get("/api/dashboard").json()["projects"]

    assert [(p["name"], p["health"]) for p in projects] == [
        ("Website", "at_risk"),
        ("Mobile", "on_track"),
    ]
    website = projects[0]
    assert website["progress_percent"] == 25
    assert website["time_elapsed_percent"] == 50
    assert (website["open_tasks"], website["overdue"]) == (3, 1)
    assert website["deadline"] == "2027-01-21"


def test_people_with_this_weeks_workload_and_tasks_by_status(
    sign_in: SignIn, admin: User, setup: None
) -> None:
    people = sign_in(admin).get("/api/dashboard").json()["people"]

    by_name = {p["name"]: p for p in people}
    assert set(by_name) == {"Asha", "Ravi"}  # employees only: admins hold no tasks
    asha = by_name["Asha"]
    # this week: overdue 8 h + due 18 Jan 8 h; due 19 Jan and undated are later
    assert (asha["week_hours"], asha["weekly_capacity_hours"]) == (16, 40)
    assert (asha["todo"], asha["in_progress"], asha["completed"], asha["overdue"]) == (3, 1, 1, 1)
    ravi = by_name["Ravi"]
    assert (ravi["week_hours"], ravi["weekly_capacity_hours"]) == (24, 20)
    assert [p["name"] for p in people] == ["Ravi", "Asha"]  # most loaded against capacity first


def test_unassigned_tasks_have_their_own_row(sign_in: SignIn, admin: User, setup: None) -> None:
    body = sign_in(admin).get("/api/dashboard").json()

    assert body["unassigned"] == {"todo": 1, "in_progress": 0, "review": 0, "completed": 0}


def test_inactive_people_without_tasks_are_left_out(
    sign_in: SignIn, admin: User, db_session: Session, setup: None
) -> None:
    make_user(db_session, name="Gone", email="gone@example.com", active=False)

    people = sign_in(admin).get("/api/dashboard").json()["people"]

    assert "Gone" not in {p["name"] for p in people}


def test_an_empty_team_gets_zeros(sign_in: SignIn, admin: User) -> None:
    body = sign_in(admin).get("/api/dashboard").json()

    assert body["totals"] == {
        "projects": 0,
        "tasks": 0,
        "todo": 0,
        "in_progress": 0,
        "review": 0,
        "completed": 0,
    }
    assert body["projects"] == [] and body["people"] == []


def test_the_numbers_come_from_a_few_grouped_queries(
    sign_in: SignIn, admin: User, db_session: Session, setup: None, website: Project
) -> None:
    # Ten more projects, managers and people must not mean more queries (no row-by-row loading).
    for n in range(10):
        person = make_user(db_session, name=f"Extra {n}", email=f"extra{n}@example.com")
        manager = make_admin(db_session, email=f"manager{n}@example.com")
        project = make_project(db_session, manager=manager, name=f"Extra project {n}")
        make_task(db_session, project=project, assignee=person, due_date=date(2027, 1, 12))
    client = sign_in(admin)
    client.get("/api/dashboard")  # warm up the session lookup
    statements: list[str] = []
    engine = db_session.get_bind()

    def count(*args: object) -> None:
        statements.append(str(args[2]))

    event.listen(engine, "before_cursor_execute", count)
    try:
        assert client.get("/api/dashboard").status_code == 200
    finally:
        event.remove(engine, "before_cursor_execute", count)
    assert len(statements) <= 10


def test_employees_cannot_see_the_dashboard(sign_in: SignIn, asha: User) -> None:
    response = sign_in(asha).get("/api/dashboard")

    assert response.status_code == 403


def test_the_dashboard_needs_a_sign_in(client: TestClient) -> None:
    assert client.get("/api/dashboard").status_code == 401


def test_every_task_is_in_a_row_even_a_former_team_members(
    sign_in: SignIn, admin: User, db_session: Session, setup: None, website: Project
) -> None:
    gone = make_user(db_session, name="Gone", email="gone@example.com", active=False)
    make_task(db_session, project=website, assignee=gone, status=TaskStatus.COMPLETED)

    body = sign_in(admin).get("/api/dashboard").json()

    rows = [*body["people"], body["unassigned"]]
    assert (
        sum(r["todo"] + r["in_progress"] + r["review"] + r["completed"] for r in rows)
        == body["totals"]["tasks"]
    )
    former = next(p for p in body["people"] if p["name"] == "Gone")
    assert (former["is_active"], former["completed"]) == (False, 1)
    assert body["attention"]["over_capacity"] == 1  # only active employees carry a workload


def test_the_worst_projects_are_listed_first_and_the_rest_counted(
    sign_in: SignIn, admin: User, db_session: Session
) -> None:
    for n in range(55):
        make_project(db_session, manager=admin, name=f"Bulk {n}")  # on track: not started
    late = make_project(
        db_session, manager=admin, name="Late", start=date(2026, 12, 1), deadline=date(2027, 1, 10)
    )
    make_task(db_session, project=late)

    body = sign_in(admin).get("/api/dashboard").json()

    assert (len(body["projects"]), body["projects_total"]) == (50, 56)
    assert body["projects"][0]["name"] == "Late"  # sorted in full, then cut
