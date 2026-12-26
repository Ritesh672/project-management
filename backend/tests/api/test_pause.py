"""Pause, resume, complete and reopen a project (M7).

"Today" is Monday 11 January 2027, 09:00 in the team's time zone (Asia/Kolkata). PAUSED_AT, the
pause time a factory-made paused project gets, is Friday 8 January, 11:30 there.
"""

from collections.abc import Callable
from datetime import UTC, date, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import AIPlan, Project, Task, User
from app.models.enums import PlanStatus, ProjectStatus, TaskStatus
from app.repositories.tasks import TaskRepository
from tests.factories import make_admin, make_plan, make_project, make_task, make_user
from tests.fakes import FrozenClock

SignIn = Callable[[User], TestClient]


@pytest.fixture()
def admin(db_session: Session) -> User:
    return make_admin(db_session)


@pytest.fixture()
def asha(db_session: Session) -> User:
    return make_user(db_session, name="Asha", email="asha@example.com")


@pytest.fixture()
def as_admin(sign_in: SignIn, admin: User) -> TestClient:
    return sign_in(admin)


def project(db_session: Session, admin: User, status: ProjectStatus, **kw) -> Project:  # noqa: ANN003
    return make_project(db_session, manager=admin, status=status, **kw)


def act(client: TestClient, p: Project, action: str):  # noqa: ANN201
    return client.post(f"/api/projects/{p.id}/{action}")


# the four actions


def test_pausing_an_active_project_records_when(
    as_admin: TestClient, db_session: Session, admin: User, clock: FrozenClock
) -> None:
    p = project(db_session, admin, ProjectStatus.ACTIVE)

    body = act(as_admin, p, "pause").json()

    assert body["status"] == "paused"
    assert datetime.fromisoformat(body["paused_at"]) == clock.now()


def test_a_project_still_in_planning_can_be_paused(
    as_admin: TestClient, db_session: Session, admin: User
) -> None:
    p = project(db_session, admin, ProjectStatus.PLANNING)

    assert act(as_admin, p, "pause").json()["status"] == "paused"


def test_completing_keeps_open_tasks_and_moves_nothing(
    as_admin: TestClient, db_session: Session, admin: User, asha: User
) -> None:
    p = project(db_session, admin, ProjectStatus.PAUSED)
    task = make_task(db_session, project=p, assignee=asha, due_date=date(2027, 1, 12))

    body = act(as_admin, p, "complete").json()

    assert (body["status"], body["paused_at"], body["deadline"]) == (
        "completed",
        None,
        "2027-02-26",
    )
    db_session.refresh(task)
    assert (task.status, task.due_date) == (TaskStatus.TODO, date(2027, 1, 12))


def test_an_active_project_can_be_completed_and_reopened(
    as_admin: TestClient, db_session: Session, admin: User
) -> None:
    p = project(db_session, admin, ProjectStatus.ACTIVE)

    assert act(as_admin, p, "complete").json()["status"] == "completed"
    assert act(as_admin, p, "reopen").json()["status"] == "active"


@pytest.mark.parametrize(
    ("status", "action", "message"),
    [
        (ProjectStatus.PAUSED, "pause", "This project is already paused."),
        (ProjectStatus.COMPLETED, "pause", "This project is completed. Reopen it first."),
        (ProjectStatus.ACTIVE, "resume", "This project isn't paused."),
        (ProjectStatus.COMPLETED, "resume", "This project is completed. Reopen it first."),
        (ProjectStatus.COMPLETED, "complete", "This project is already completed."),
        (ProjectStatus.ACTIVE, "reopen", "This project isn't completed."),
        (ProjectStatus.PAUSED, "reopen", "This project isn't completed."),
    ],
)
def test_a_move_the_state_doesnt_allow_is_refused_with_what_to_do(
    as_admin: TestClient,
    db_session: Session,
    admin: User,
    status: ProjectStatus,
    action: str,
    message: str,
) -> None:
    p = project(db_session, admin, status)

    response = act(as_admin, p, action)

    assert response.status_code == 409
    assert response.json()["error"]["message"] == message
    db_session.refresh(p)
    assert p.status == status


@pytest.mark.parametrize("action", ["pause", "resume", "complete", "reopen"])
def test_employees_cant_change_a_projects_state(
    sign_in: SignIn, db_session: Session, admin: User, asha: User, action: str
) -> None:
    p = project(db_session, admin, ProjectStatus.ACTIVE)
    make_task(db_session, project=p, assignee=asha)

    assert act(sign_in(asha), p, action).status_code == 403


@pytest.mark.parametrize("action", ["pause", "resume", "complete", "reopen"])
def test_a_missing_project_is_404(as_admin: TestClient, action: str) -> None:
    assert as_admin.post(f"/api/projects/999999/{action}").status_code == 404


# resume moves dates by the working days the project was paused


def test_resume_moves_open_dates_and_the_deadline_by_the_days_paused(
    as_admin: TestClient, db_session: Session, admin: User, asha: User
) -> None:
    p = project(db_session, admin, ProjectStatus.PAUSED)  # paused on Friday 8 January
    late = make_task(db_session, project=p, assignee=asha, due_date=date(2027, 1, 7))
    soon = make_task(db_session, project=p, assignee=asha, due_date=date(2027, 1, 15))
    done = make_task(
        db_session, project=p, assignee=asha, due_date=date(2027, 1, 7), status=TaskStatus.COMPLETED
    )
    undated = make_task(db_session, project=p, assignee=asha, due_date=None)

    body = act(as_admin, p, "resume").json()

    # Friday was lost; today, Monday, is a working day again
    assert (body["moved_working_days"], body["moved_tasks"]) == (1, 2)
    assert body["project"]["status"] == "active" and body["project"]["paused_at"] is None
    assert body["project"]["deadline"] == "2027-03-01"  # Fri 26 Feb + 1 working day
    assert body["project"]["start_date"] == "2027-01-04"
    for task in (late, soon, done, undated):
        db_session.refresh(task)
    assert (late.due_date, soon.due_date) == (date(2027, 1, 8), date(2027, 1, 18))
    assert (done.due_date, undated.due_date) == (date(2027, 1, 7), None)


def test_paused_and_resumed_the_same_day_moves_nothing(
    as_admin: TestClient, db_session: Session, admin: User, asha: User
) -> None:
    p = project(db_session, admin, ProjectStatus.ACTIVE)
    task = make_task(db_session, project=p, assignee=asha, due_date=date(2027, 1, 12))

    act(as_admin, p, "pause")
    body = act(as_admin, p, "resume").json()

    assert body["moved_working_days"] == 0
    db_session.refresh(task)
    assert task.due_date == date(2027, 1, 12)


def test_a_two_week_pause_moves_ten_working_days(
    sign_in: SignIn, db_session: Session, admin: User, asha: User, clock: FrozenClock
) -> None:
    p = project(db_session, admin, ProjectStatus.ACTIVE)
    task = make_task(db_session, project=p, assignee=asha, due_date=date(2027, 1, 12))

    act(sign_in(admin), p, "pause")
    clock.advance(days=14)  # Monday 25 January
    body = act(sign_in(admin), p, "resume").json()  # signed in again: sessions last 12 hours

    assert body["moved_working_days"] == 10
    db_session.refresh(task)
    assert task.due_date == date(2027, 1, 26)


def test_the_pause_day_is_the_teams_date_not_utcs(
    as_admin: TestClient, db_session: Session, admin: User
) -> None:
    # 20:00 UTC on Friday is 01:30 on Saturday in Kolkata: paused at the weekend, nothing lost
    p = project(db_session, admin, ProjectStatus.PAUSED)
    p.paused_at = datetime(2027, 1, 8, 20, 0, tzinfo=UTC)
    db_session.flush()

    assert act(as_admin, p, "resume").json()["moved_working_days"] == 0


def test_resuming_twice_moves_dates_once(
    as_admin: TestClient, db_session: Session, admin: User, asha: User
) -> None:
    p = project(db_session, admin, ProjectStatus.PAUSED)
    task = make_task(db_session, project=p, assignee=asha, due_date=date(2027, 1, 12))

    first = act(as_admin, p, "resume")
    second = act(as_admin, p, "resume")

    assert (first.status_code, second.status_code) == (200, 409)
    db_session.refresh(task)
    assert task.due_date == date(2027, 1, 13)


# frozen for employees while paused or completed


@pytest.mark.parametrize(
    ("status", "message"),
    [
        (
            ProjectStatus.PAUSED,
            "This project is paused, so its tasks can't change until an admin resumes it.",
        ),
        (
            ProjectStatus.COMPLETED,
            "This project is completed, so its tasks can't change unless an admin reopens it.",
        ),
    ],
)
@pytest.mark.parametrize(
    "change", [{"status": "in_progress"}, {"blocked_reason": "Waiting for keys"}]
)
def test_an_employee_cant_change_tasks_of_a_project_on_hold(
    sign_in: SignIn,
    db_session: Session,
    admin: User,
    asha: User,
    status: ProjectStatus,
    message: str,
    change: dict[str, str],
) -> None:
    task = make_task(db_session, project=project(db_session, admin, status), assignee=asha)

    response = sign_in(asha).patch(f"/api/tasks/{task.id}", json=change)

    assert response.status_code == 409
    assert response.json()["error"]["message"] == message
    db_session.refresh(task)
    assert (task.status, task.blocked_reason) == (TaskStatus.TODO, None)


@pytest.mark.parametrize("status", [ProjectStatus.PAUSED, ProjectStatus.COMPLETED])
def test_an_admin_can_still_change_tasks_of_a_project_on_hold(
    as_admin: TestClient, db_session: Session, admin: User, asha: User, status: ProjectStatus
) -> None:
    p = project(db_session, admin, status)
    task = make_task(db_session, project=p, assignee=asha)

    assert (
        as_admin.patch(f"/api/tasks/{task.id}", json={"status": "in_progress"}).status_code == 200
    )
    assert (
        as_admin.post(f"/api/projects/{p.id}/tasks", json={"title": "One more"}).status_code == 201
    )


# only ongoing work counts as late, as this week's work, or for attention


@pytest.fixture()
def on_hold(db_session: Session, admin: User, asha: User) -> Task:
    """An overdue, blocked task of Asha's in a paused project: 31 h, so with the ongoing task's
    10 h it would put her over her 40 h week if it counted."""
    p = project(db_session, admin, ProjectStatus.PAUSED, name="Paused one")
    task = make_task(
        db_session, project=p, assignee=asha, due_date=date(2027, 1, 5), estimate_hours=31
    )
    task.blocked_reason = "Waiting"
    db_session.flush()
    return task


@pytest.fixture()
def ongoing(db_session: Session, admin: User, asha: User) -> Task:
    """An overdue task of Asha's in an ongoing project."""
    p = project(db_session, admin, ProjectStatus.ACTIVE, name="Ongoing one")
    return make_task(
        db_session, project=p, assignee=asha, due_date=date(2027, 1, 6), estimate_hours=10
    )


def test_a_task_on_hold_is_never_late_and_says_its_projects_state(
    as_admin: TestClient, on_hold: Task, ongoing: Task
) -> None:
    held = as_admin.get(f"/api/tasks/{on_hold.id}").json()
    going = as_admin.get(f"/api/tasks/{ongoing.id}").json()

    assert (held["is_overdue"], held["project"]["status"]) == (False, "paused")
    assert (going["is_overdue"], going["project"]["status"]) == (True, "active")


def test_a_paused_project_counts_nothing_overdue_and_shows_when_it_paused(
    as_admin: TestClient, on_hold: Task
) -> None:
    body = as_admin.get(f"/api/projects/{on_hold.project_id}").json()

    assert body["stats"]["overdue"] == 0
    assert body["paused_at"] is not None


def test_the_overdue_filter_leaves_out_tasks_on_hold(
    as_admin: TestClient, on_hold: Task, ongoing: Task
) -> None:
    items = as_admin.get("/api/tasks", params={"overdue": "true"}).json()["items"]

    assert [t["id"] for t in items] == [ongoing.id]


def test_home_counts_only_ongoing_work(
    as_admin: TestClient, db_session: Session, admin: User, on_hold: Task, ongoing: Task
) -> None:
    make_task(db_session, project=on_hold.project, assignee=None)  # unassigned, on hold

    body = as_admin.get("/api/dashboard").json()

    assert body["attention"] == {"overdue": 1, "blocked": 0, "unassigned": 0, "over_capacity": 0}
    [asha] = [p for p in body["people"] if p["name"] == "Asha"]
    assert (asha["overdue"], asha["week_hours"]) == (1, 10)
    assert asha["todo"] == 2  # counts by status still count every task
    rows = {row["name"]: row for row in body["projects"]}
    assert rows["Paused one"]["status"] == "paused" and rows["Paused one"]["overdue"] == 0


def test_people_counts_only_ongoing_work_as_this_weeks(
    as_admin: TestClient, asha: User, on_hold: Task, ongoing: Task
) -> None:
    body = as_admin.get(f"/api/users/{asha.id}").json()

    assert (body["overdue_tasks"], body["week_hours"]) == (1, 10)
    assert body["open_tasks"] == 2  # still her open tasks


def test_my_work_puts_tasks_on_hold_in_their_own_group(
    sign_in: SignIn, asha: User, on_hold: Task, ongoing: Task
) -> None:
    body = sign_in(asha).get("/api/me/summary").json()

    assert body["counts"] == {"overdue": 1, "due_today": 0, "due_next_7_days": 0, "blocked": 0}
    assert [t["id"] for t in body["groups"]["overdue"]["items"]] == [ongoing.id]
    assert [t["id"] for t in body["groups"]["on_hold"]["items"]] == [on_hold.id]
    assert body["groups"]["on_hold"]["total"] == 1


def test_my_work_holds_open_tasks_of_a_completed_project_too(
    sign_in: SignIn, db_session: Session, admin: User, asha: User
) -> None:
    p = project(db_session, admin, ProjectStatus.COMPLETED)
    task = make_task(db_session, project=p, assignee=asha, due_date=date(2027, 1, 20))

    body = sign_in(asha).get("/api/me/summary").json()

    assert [t["id"] for t in body["groups"]["on_hold"]["items"]] == [task.id]
    assert body["groups"]["next_7_days"]["total"] == 0 and body["groups"]["later"]["total"] == 0


def test_the_overview_of_a_paused_project_shows_no_one_overdue(
    as_admin: TestClient, on_hold: Task
) -> None:
    body = as_admin.get(f"/api/projects/{on_hold.project_id}/overview").json()

    assert body["people"]  # Asha is listed, with her overdue task not counted
    assert all(person["overdue"] == 0 for person in body["people"])


def test_health_stops_while_paused(
    sign_in: SignIn, db_session: Session, admin: User, asha: User, clock: FrozenClock
) -> None:
    # 4 to 14 January, paused on the 8th: 4 of 10 days gone, and 60% of the hours done
    p = project(
        db_session, admin, ProjectStatus.PAUSED, start=date(2027, 1, 4), deadline=date(2027, 1, 14)
    )
    make_task(db_session, project=p, assignee=asha, estimate_hours=6, status=TaskStatus.COMPLETED)
    make_task(db_session, project=p, assignee=asha, estimate_hours=4)
    clock.advance(days=10)  # 21 January: past the deadline, which would be off track if ongoing

    body = sign_in(admin).get(f"/api/projects/{p.id}").json()

    assert (body["time_elapsed_percent"], body["health"]) == (40, "on_track")


# the day it paused, the grace after a freeze, and plans


def test_a_project_says_the_teams_date_it_paused_on(
    as_admin: TestClient, db_session: Session, admin: User
) -> None:
    friday = project(db_session, admin, ProjectStatus.PAUSED)
    saturday = project(db_session, admin, ProjectStatus.PAUSED)
    saturday.paused_at = datetime(2027, 1, 8, 20, 0, tzinfo=UTC)  # 01:30 Saturday in Kolkata
    ongoing = project(db_session, admin, ProjectStatus.ACTIVE)
    db_session.flush()

    days = [
        as_admin.get(f"/api/projects/{p.id}").json()["paused_on"]
        for p in (friday, saturday, ongoing)
    ]

    assert days == ["2027-01-08", "2027-01-09", None]


@pytest.mark.parametrize(
    ("start", "action"), [(ProjectStatus.PAUSED, "resume"), (ProjectStatus.COMPLETED, "reopen")]
)
def test_resume_and_reopen_restart_the_grace_before_an_escalation(
    as_admin: TestClient,
    db_session: Session,
    admin: User,
    asha: User,
    clock: FrozenClock,
    start: ProjectStatus,
    action: str,
) -> None:
    p = project(db_session, admin, start)
    stale = datetime(2027, 1, 1, tzinfo=UTC)
    open_task = make_task(db_session, project=p, assignee=asha, due_date=date(2027, 1, 7))
    done = make_task(db_session, project=p, assignee=asha, status=TaskStatus.COMPLETED)
    pool = make_task(db_session, project=p, assignee=None, due_date=date(2027, 1, 7))
    for task in (open_task, done, pool):
        task.last_activity_at = stale
    db_session.flush()

    assert act(as_admin, p, action).status_code == 200

    for task in (open_task, done, pool):
        db_session.refresh(task)
    assert open_task.last_activity_at == clock.now()
    assert (done.last_activity_at, pool.last_activity_at) == (stale, stale)


@pytest.mark.parametrize("action", ["pause", "complete"])
@pytest.mark.parametrize("status", [PlanStatus.QUEUED, PlanStatus.RUNNING, PlanStatus.READY])
def test_pausing_or_completing_discards_an_open_plan(
    as_admin: TestClient,
    db_session: Session,
    admin: User,
    action: str,
    status: PlanStatus,
) -> None:
    p = project(db_session, admin, ProjectStatus.ACTIVE)
    plan = make_plan(db_session, project=p, requested_by=admin, status=status)
    applied = make_plan(db_session, project=p, requested_by=admin, status=PlanStatus.APPLIED)
    plan_id, applied_id = plan.id, applied.id

    assert act(as_admin, p, action).status_code == 200

    db_session.expire_all()
    assert db_session.get(AIPlan, plan_id) is None
    assert db_session.get(AIPlan, applied_id) is not None  # its tasks exist; it stays


# every number opens the tasks behind it


def test_the_task_list_can_leave_out_work_on_hold(
    as_admin: TestClient, on_hold: Task, ongoing: Task
) -> None:
    items = as_admin.get("/api/tasks", params={"ongoing": "true"}).json()["items"]

    assert [t["id"] for t in items] == [ongoing.id]


def test_homes_counts_match_the_lists_they_open(
    as_admin: TestClient, db_session: Session, admin: User, asha: User, on_hold: Task, ongoing: Task
) -> None:
    ongoing.blocked_reason = "Waiting"
    make_task(db_session, project=ongoing.project, assignee=None)
    make_task(db_session, project=on_hold.project, assignee=None)
    db_session.flush()
    home = as_admin.get("/api/dashboard").json()
    open_ = [("status", "todo"), ("status", "in_progress")]

    def total(params: list[tuple[str, str]]) -> int:
        return as_admin.get("/api/tasks", params=[*params, ("ongoing", "true")]).json()["total"]

    week_end = date(2027, 1, 18).isoformat()
    mine = as_admin.get(
        "/api/tasks",
        params=[*open_, ("assignee_id", str(asha.id)), ("due_by", week_end), ("ongoing", "true")],
    ).json()["items"]
    [her] = [p for p in home["people"] if p["name"] == "Asha"]
    assert home["attention"]["blocked"] == total([("blocked", "true")]) == 1
    assert home["attention"]["unassigned"] == total([*open_, ("unassigned", "true")]) == 1
    assert her["week_hours"] == sum(t["estimate_hours"] for t in mine) == 10


def test_home_lists_paused_projects_after_ongoing_ones(
    as_admin: TestClient, db_session: Session, admin: User, asha: User
) -> None:
    # the paused one is further behind, but it is on hold
    paused = project(db_session, admin, ProjectStatus.PAUSED, name="Held", start=date(2027, 1, 4))
    make_task(db_session, project=paused, assignee=asha)
    project(db_session, admin, ProjectStatus.ACTIVE, name="Going", start=date(2027, 1, 11))

    names = [row["name"] for row in as_admin.get("/api/dashboard").json()["projects"]]

    assert names.index("Going") < names.index("Held")


def test_needs_attention_first_puts_ongoing_work_before_work_on_hold(
    as_admin: TestClient, on_hold: Task, ongoing: Task
) -> None:
    items = as_admin.get("/api/tasks", params={"sort": "attention"}).json()["items"]

    # on_hold is due a day earlier, but it waits for the project to resume
    assert [t["id"] for t in items] == [ongoing.id, on_hold.id]


def test_the_monday_report_counts_only_ongoing_work_as_blocked_or_due(
    db_session: Session, admin: User, asha: User
) -> None:
    paused = project(db_session, admin, ProjectStatus.PAUSED)
    task = make_task(db_session, project=paused, assignee=asha, due_date=date(2027, 1, 12))
    task.blocked_reason = "Waiting"
    db_session.flush()

    week = TaskRepository(db_session).week_counts(
        [paused.id], date(2027, 1, 11), datetime(2027, 1, 4, tzinfo=UTC)
    )

    assert (week[paused.id].blocked, week[paused.id].due_next_week) == (0, 0)
