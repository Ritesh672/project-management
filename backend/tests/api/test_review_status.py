"""Review is a task status like the others, and it is open work: counted, late, blocked and busy
like Todo and In progress, and never completed.

Today is Monday 11 January 2027 (the frozen clock).
"""

from collections.abc import Callable
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import Project, Task, User
from app.models.enums import ProjectStatus, TaskStatus
from tests.factories import PAUSED_AT, make_admin, make_project, make_task, make_user

SignIn = Callable[[User], TestClient]
LATE = date(2027, 1, 8)
ONE_OF_EACH = {status.value: 1 for status in TaskStatus}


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
def in_review(db_session: Session, project: Project, asha: User) -> Task:
    """Asha's late task, waiting for review."""
    return make_task(
        db_session,
        project=project,
        assignee=asha,
        title="Check the copy",
        status=TaskStatus.REVIEW,
        estimate_hours=6,
        due_date=LATE,
    )


def by_status(counts: dict) -> dict:
    return {status.value: counts[status.value] for status in TaskStatus}


# moving a task into and out of review


def test_an_employee_sends_their_task_to_review_and_back(
    sign_in: SignIn, db_session: Session, project: Project, asha: User
) -> None:
    task = make_task(db_session, project=project, assignee=asha, status=TaskStatus.IN_PROGRESS)
    client = sign_in(asha)

    sent = client.patch(f"/api/tasks/{task.id}", json={"status": "review"})
    back = client.patch(f"/api/tasks/{task.id}", json={"status": "in_progress"})

    assert (sent.status_code, sent.json()["status"]) == (200, "review")
    assert sent.json()["completed_at"] is None  # not done until someone says so
    assert (back.status_code, back.json()["status"]) == (200, "in_progress")


def test_sending_a_finished_task_back_to_review_reopens_it(
    sign_in: SignIn, admin: User, db_session: Session, project: Project
) -> None:
    done = make_task(db_session, project=project, status=TaskStatus.COMPLETED)

    response = sign_in(admin).patch(f"/api/tasks/{done.id}", json={"status": "review"})

    assert (response.json()["status"], response.json()["completed_at"]) == ("review", None)


def test_a_task_can_be_created_in_review(sign_in: SignIn, admin: User, project: Project) -> None:
    body = {"title": "Proofread", "status": "review"}

    response = sign_in(admin).post(f"/api/projects/{project.id}/tasks", json=body)

    assert (response.status_code, response.json()["status"]) == (201, "review")


def test_a_task_in_review_can_be_blocked_and_moving_there_keeps_the_flag(
    sign_in: SignIn, asha: User, db_session: Session, project: Project
) -> None:
    """Only completing clears the flag: a reviewer can be stuck too."""
    task = make_task(db_session, project=project, assignee=asha, status=TaskStatus.IN_PROGRESS)
    client = sign_in(asha)
    client.patch(f"/api/tasks/{task.id}", json={"blocked_reason": "Waiting for legal"})

    moved = client.patch(f"/api/tasks/{task.id}", json={"status": "review"}).json()
    reflagged = client.patch(f"/api/tasks/{task.id}", json={"blocked_reason": "Still waiting"})

    assert moved["blocked_reason"] == "Waiting for legal"
    assert (reflagged.status_code, reflagged.json()["blocked_reason"]) == (200, "Still waiting")


# counted in its own column, everywhere tasks are counted by status


@pytest.fixture()
def one_of_each(db_session: Session, project: Project, asha: User) -> None:
    """One task in every status, for Asha and for nobody: a status added later fails these tests
    until each count knows it."""
    for status in TaskStatus:
        make_task(db_session, project=project, assignee=asha, status=status)
        make_task(db_session, project=project, status=status)


def test_home_counts_every_status(sign_in: SignIn, admin: User, one_of_each: None) -> None:
    body = sign_in(admin).get("/api/dashboard").json()

    assert by_status(body["totals"]) == {status: 2 for status in ONE_OF_EACH}
    assert sum(by_status(body["totals"]).values()) == body["totals"]["tasks"]
    assert [by_status(person) for person in body["people"]] == [ONE_OF_EACH]
    assert body["unassigned"] == ONE_OF_EACH


def test_a_projects_stats_and_overview_count_every_status(
    sign_in: SignIn, admin: User, project: Project, one_of_each: None
) -> None:
    client = sign_in(admin)
    stats = client.get(f"/api/projects/{project.id}").json()["stats"]
    overview = client.get(f"/api/projects/{project.id}/overview").json()

    assert sum(by_status(stats).values()) == stats["total_tasks"] == 8
    assert [by_status(person) for person in overview["people"]] == [ONE_OF_EACH]
    assert overview["unassigned"] == ONE_OF_EACH


# open work: progress, health, workload, attention


def test_review_work_isnt_progress_until_it_is_completed(
    sign_in: SignIn, admin: User, db_session: Session, project: Project, in_review: Task
) -> None:
    make_task(db_session, project=project, estimate_hours=2, status=TaskStatus.COMPLETED)

    stats = sign_in(admin).get(f"/api/projects/{project.id}").json()["stats"]

    assert (stats["review"], stats["completed"]) == (1, 1)
    assert stats["progress_percent"] == 25  # 2 of 8 hours
    assert stats["overdue"] == 1


def test_a_project_past_its_deadline_with_work_in_review_is_off_track(
    sign_in: SignIn, admin: User, db_session: Session
) -> None:
    late = make_project(
        db_session, manager=admin, start=date(2026, 12, 1), deadline=date(2027, 1, 8)
    )
    make_task(db_session, project=late, estimate_hours=0.5, status=TaskStatus.REVIEW)
    make_task(db_session, project=late, estimate_hours=80, status=TaskStatus.COMPLETED)

    [row] = sign_in(admin).get("/api/dashboard").json()["projects"]

    assert (row["health"], row["open_tasks"]) == ("off_track", 1)


def test_a_late_blocked_task_in_review_needs_attention_and_fills_the_week(
    sign_in: SignIn, admin: User, db_session: Session, asha: User, in_review: Task
) -> None:
    in_review.blocked_reason = "Waiting for legal"
    db_session.flush()
    client = sign_in(admin)

    home = client.get("/api/dashboard").json()
    person = client.get(f"/api/users/{asha.id}").json()

    assert (home["attention"]["overdue"], home["attention"]["blocked"]) == (1, 1)
    assert (home["people"][0]["week_hours"], home["people"][0]["overdue"]) == (6, 1)
    assert (person["open_tasks"], person["open_hours"], person["week_hours"]) == (1, 6, 6)


def test_an_unassigned_task_in_review_is_open_and_unassigned(
    sign_in: SignIn, admin: User, db_session: Session, project: Project
) -> None:
    make_task(db_session, project=project, status=TaskStatus.REVIEW, due_date=date(2027, 1, 12))
    client = sign_in(admin)

    assert client.get("/api/dashboard").json()["attention"]["unassigned"] == 1
    due_soon = client.get(f"/api/projects/{project.id}/overview").json()["due_soon"]
    assert [t["status"] for t in due_soon] == ["review"]


# lists


def test_the_task_list_filters_by_review_and_shows_it_late(
    sign_in: SignIn, admin: User, db_session: Session, project: Project, in_review: Task
) -> None:
    make_task(db_session, project=project, title="Other")
    client = sign_in(admin)

    for params in ({"status": "review"}, {"overdue": True}):
        [found] = client.get("/api/tasks", params=params).json()["items"]
        assert (found["id"], found["is_overdue"]) == (in_review.id, True)


def test_needs_attention_first_puts_review_with_the_open_work(
    sign_in: SignIn, admin: User, db_session: Session, project: Project, in_review: Task
) -> None:
    make_task(
        db_session,
        project=project,
        title="Done earlier",
        status=TaskStatus.COMPLETED,
        due_date=date(2027, 1, 1),
    )
    make_task(db_session, project=project, title="Todo later", due_date=date(2027, 1, 20))

    listed = sign_in(admin).get("/api/tasks", params={"sort": "attention"}).json()["items"]

    assert [t["title"] for t in listed] == ["Check the copy", "Todo later", "Done earlier"]


def test_my_work_keeps_a_task_in_review_in_its_due_group(
    sign_in: SignIn, asha: User, in_review: Task
) -> None:
    body = sign_in(asha).get("/api/me/summary").json()

    assert body["counts"]["overdue"] == 1
    assert [t["id"] for t in body["groups"]["overdue"]["items"]] == [in_review.id]
    assert body["groups"]["recently_done"]["total"] == 0


# open work goes back to the pool, and moves on resume


def test_deactivating_someone_unassigns_what_they_have_in_review(
    sign_in: SignIn, admin: User, asha: User, in_review: Task
) -> None:
    client = sign_in(admin)

    assert client.patch(f"/api/users/{asha.id}", json={"is_active": False}).status_code == 200

    assert client.get(f"/api/tasks/{in_review.id}").json()["assignee"] is None


def test_resuming_a_project_moves_the_due_date_of_a_task_in_review(
    sign_in: SignIn, admin: User, db_session: Session, project: Project, in_review: Task
) -> None:
    project.status, project.paused_at = ProjectStatus.PAUSED, PAUSED_AT  # Friday 8 January
    db_session.flush()
    client = sign_in(admin)

    resumed = client.post(f"/api/projects/{project.id}/resume").json()

    assert (resumed["moved_working_days"], resumed["moved_tasks"]) == (1, 1)
    assert client.get(f"/api/tasks/{in_review.id}").json()["due_date"] == "2027-01-11"
