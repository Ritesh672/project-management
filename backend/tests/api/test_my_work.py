"""My work: one person's tasks across projects, grouped by when they need doing.

"Today" is Monday 11 January 2027 in the team's time zone (the frozen clock).
"""

from collections.abc import Callable
from datetime import UTC, date, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import Project, Task, User
from app.models.enums import TaskPriority, TaskStatus
from app.services import my_work
from tests.factories import make_admin, make_project, make_task, make_user

SignIn = Callable[[User], TestClient]


@pytest.fixture()
def admin(db_session: Session) -> User:
    return make_admin(db_session)


@pytest.fixture()
def asha(db_session: Session) -> User:
    return make_user(db_session, name="Asha", email="asha@example.com")


@pytest.fixture()
def website(db_session: Session, admin: User) -> Project:
    return make_project(db_session, manager=admin, name="Website")


@pytest.fixture()
def mobile(db_session: Session, admin: User) -> Project:
    return make_project(db_session, manager=admin, name="Mobile app")


def task(session: Session, project: Project, who: User, title: str, **kwargs: object) -> Task:
    return make_task(session, project=project, assignee=who, title=title, **kwargs)


def finished(session: Session, project: Project, who: User, title: str, at: datetime) -> Task:
    done = task(session, project, who, title, status=TaskStatus.COMPLETED)
    done.completed_at = at
    session.flush()
    return done


def group(summary: dict, name: str) -> list[str]:
    return [t["title"] for t in summary["groups"][name]["items"]]


def test_tasks_are_grouped_by_when_they_are_due(
    db_session: Session, sign_in: SignIn, asha: User, website: Project, mobile: Project
) -> None:
    task(db_session, website, asha, "Late", due_date=date(2027, 1, 9))
    task(db_session, mobile, asha, "Due today", due_date=date(2027, 1, 11))
    task(db_session, website, asha, "Tomorrow", due_date=date(2027, 1, 12))
    task(db_session, website, asha, "A week out", due_date=date(2027, 1, 18))
    task(db_session, website, asha, "Eight days out", due_date=date(2027, 1, 19))
    task(db_session, mobile, asha, "Someday", due_date=None)
    finished(db_session, website, asha, "Done yesterday", datetime(2027, 1, 10, 6, tzinfo=UTC))
    task(db_session, website, make_user(db_session), "Not mine", due_date=date(2027, 1, 9))

    response = sign_in(asha).get("/api/me/summary")

    assert response.status_code == 200, response.text
    summary = response.json()
    assert summary["today"] == "2027-01-11"
    assert group(summary, "overdue") == ["Late"]
    assert group(summary, "today") == ["Due today"]
    assert group(summary, "next_7_days") == ["Tomorrow", "A week out"]
    assert group(summary, "later") == ["Eight days out", "Someday"]  # no date comes last
    assert group(summary, "recently_done") == ["Done yesterday"]
    assert summary["counts"] == {"overdue": 1, "due_today": 1, "due_next_7_days": 2, "blocked": 0}
    late = summary["groups"]["overdue"]["items"][0]
    assert late["project"]["name"] == "Website"
    assert (late["is_overdue"], late["due_in_days"]) == (True, -2)


def test_a_late_task_shows_as_overdue_even_once_it_is_in_progress(
    db_session: Session, sign_in: SignIn, asha: User, website: Project
) -> None:
    task(db_session, website, asha, "Started late", due_date=date(2027, 1, 4), status="in_progress")

    summary = sign_in(asha).get("/api/me/summary").json()

    assert group(summary, "overdue") == ["Started late"]


def test_most_overdue_first_then_highest_priority(
    db_session: Session, sign_in: SignIn, asha: User, website: Project
) -> None:
    task(db_session, website, asha, "Late, low", due_date=date(2027, 1, 8), priority="low")
    task(db_session, website, asha, "Later, high", due_date=date(2027, 1, 10), priority="high")
    task(db_session, website, asha, "Late, high", due_date=date(2027, 1, 8), priority="high")

    summary = sign_in(asha).get("/api/me/summary").json()

    assert group(summary, "overdue") == ["Late, high", "Late, low", "Later, high"]


def test_today_is_ordered_by_priority(
    db_session: Session, sign_in: SignIn, asha: User, website: Project
) -> None:
    today = date(2027, 1, 11)
    task(db_session, website, asha, "Low", due_date=today, priority=TaskPriority.LOW)
    task(db_session, website, asha, "High", due_date=today, priority=TaskPriority.HIGH)

    summary = sign_in(asha).get("/api/me/summary").json()

    assert group(summary, "today") == ["High", "Low"]


def test_recently_done_covers_the_last_seven_days_newest_first(
    db_session: Session, sign_in: SignIn, asha: User, website: Project
) -> None:
    # Seven days counting today start at 00:00 IST on Tuesday 5 January (18:30 UTC on the 4th).
    finished(db_session, website, asha, "Just in", datetime(2027, 1, 4, 18, 30, tzinfo=UTC))
    finished(db_session, website, asha, "Just out", datetime(2027, 1, 4, 18, 29, tzinfo=UTC))
    finished(db_session, website, asha, "This morning", datetime(2027, 1, 11, 3, tzinfo=UTC))

    summary = sign_in(asha).get("/api/me/summary").json()

    assert group(summary, "recently_done") == ["This morning", "Just in"]


def test_blocked_counts_only_open_tasks(
    db_session: Session, sign_in: SignIn, asha: User, website: Project
) -> None:
    stuck = task(db_session, website, asha, "Stuck", due_date=date(2027, 1, 12))
    stuck.blocked_reason = "Waiting for the API keys"
    db_session.flush()

    summary = sign_in(asha).get("/api/me/summary").json()

    assert summary["counts"]["blocked"] == 1
    assert (
        summary["groups"]["next_7_days"]["items"][0]["blocked_reason"] == "Waiting for the API keys"
    )


def test_each_group_is_capped_but_reports_its_total(
    db_session: Session,
    sign_in: SignIn,
    asha: User,
    website: Project,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(my_work, "GROUP_LIMIT", 2)
    for n in range(3):
        task(db_session, website, asha, f"Late {n}", due_date=date(2027, 1, 1 + n))

    summary = sign_in(asha).get("/api/me/summary").json()

    assert summary["groups"]["overdue"]["total"] == 3
    assert group(summary, "overdue") == ["Late 0", "Late 1"]
    assert summary["counts"]["overdue"] == 3  # the strip counts everything, not the page


def test_nothing_to_do_is_an_empty_summary(sign_in: SignIn, asha: User) -> None:
    summary = sign_in(asha).get("/api/me/summary").json()

    assert summary["counts"] == {"overdue": 0, "due_today": 0, "due_next_7_days": 0, "blocked": 0}
    assert all(g == {"items": [], "total": 0} for g in summary["groups"].values())


def test_admins_hold_no_tasks_so_theirs_is_empty(sign_in: SignIn, admin: User) -> None:
    response = sign_in(admin).get("/api/me/summary")

    assert response.status_code == 200
    assert response.json()["counts"]["overdue"] == 0


def test_my_work_needs_a_sign_in(client: TestClient) -> None:
    assert client.get("/api/me/summary").status_code == 401
