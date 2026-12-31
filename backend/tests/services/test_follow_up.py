"""The emails of the 9:00 follow-up, blocked alerts and the Monday report: who gets which, and when.

Tasks here are High priority unless a test says otherwise: only those email a reminder or a
blocked alert. The table of what rings and what emails: test_crucial_rule.py.

The frozen clock starts on Monday 11 January 2027 at 09:00 IST (03:30 UTC).
"""

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import Notification, Project, Task, User, UserNotification
from app.models.enums import (
    NotificationKind,
    NotificationStatus,
    ProjectStatus,
    TaskPriority,
    TaskStatus,
)
from app.repositories.notifications import NotificationRepository
from app.schemas.tasks import TaskUpdate
from app.services.dashboards import DashboardService
from app.services.notifications import STALE, NotificationService
from app.services.projects import ProjectService
from app.services.tasks import TaskService
from tests.factories import make_admin, make_project, make_task, make_user
from tests.fakes import FrozenClock

MAIL = Settings(
    _env_file=None,
    smtp_host="mailpit",
    smtp_port=1025,
    smtp_starttls=False,
    smtp_from="TaskFlow <taskflow@example.com>",
)
IST = ZoneInfo("Asia/Kolkata")
MON, TUE, WED, THU, FRI = (date(2027, 1, d) for d in (11, 12, 13, 14, 15))


def ist(day: date, hour: int = 10) -> datetime:
    return datetime(day.year, day.month, day.day, hour, tzinfo=IST)


@pytest.fixture()
def meera(db_session: Session) -> User:
    return make_admin(db_session, name="Meera Rao", email="meera@example.com")


@pytest.fixture()
def asha(db_session: Session) -> User:
    return make_user(db_session, name="Asha Rao", email="asha@example.com")


@pytest.fixture()
def site(db_session: Session, meera: User) -> Project:
    return make_project(db_session, manager=meera, name="Website relaunch")


def service(
    db_session: Session, clock: FrozenClock, settings: Settings = MAIL
) -> NotificationService:
    return NotificationService(db_session, clock, settings)


def queued(db_session: Session, kind: NotificationKind | None = None) -> list[Notification]:
    db_session.expire_all()
    query = select(Notification).where(Notification.status == NotificationStatus.QUEUED)
    if kind is not None:
        query = query.where(Notification.kind == kind)
    return list(db_session.scalars(query.order_by(Notification.id)))


def follow_ups(db_session: Session) -> list[Notification]:
    """Queued reminders and escalations (on a Monday the run also queues the reports)."""
    return [r for r in queued(db_session) if r.kind != NotificationKind.WEEKLY_REPORT]


def task_ids(rows: list[Notification]) -> set[int | None]:
    return {row.task_id for row in rows}


def due(db_session: Session, site: Project, person: User | None, day: date, **kw: object) -> Task:
    kw.setdefault("priority", TaskPriority.HIGH)
    return make_task(db_session, project=site, assignee=person, due_date=day, **kw)  # type: ignore[arg-type]


# reminders


def test_a_reminder_goes_from_the_second_working_day_before_the_due_date(
    db_session: Session, clock: FrozenClock, site: Project, asha: User
) -> None:
    inside = [due(db_session, site, asha, day, title=f"Due {day}") for day in (MON, TUE, WED)]
    later = due(db_session, site, asha, THU)
    due(db_session, site, None, TUE, title="Nobody has it")

    run = service(db_session, clock).queue_daily()

    rows = queued(db_session, NotificationKind.REMINDER)
    assert task_ids(rows) == {t.id for t in inside}
    assert later.id not in task_ids(rows)
    assert {row.recipient_id for row in rows} == {asha.id}
    assert run.reminders == 3


def test_over_a_weekend_the_window_reaches_monday(
    db_session: Session, clock: FrozenClock, site: Project, asha: User
) -> None:
    clock.advance(days=3)  # Thursday 14 January
    sunday, next_monday, next_tuesday = date(2027, 1, 17), date(2027, 1, 18), date(2027, 1, 19)
    weekend = [due(db_session, site, asha, day) for day in (FRI, sunday, next_monday)]
    due(db_session, site, asha, next_tuesday)

    service(db_session, clock).queue_daily()

    assert task_ids(queued(db_session, NotificationKind.REMINDER)) == {t.id for t in weekend}


def test_paused_and_completed_projects_and_completed_tasks_get_no_follow_up(
    db_session: Session, clock: FrozenClock, meera: User, asha: User, site: Project
) -> None:
    for status in (ProjectStatus.PAUSED, ProjectStatus.COMPLETED):
        quiet = make_project(db_session, manager=meera, status=status)
        due(db_session, quiet, asha, TUE)
        due(db_session, quiet, None, date(2027, 1, 4))
    due(db_session, site, asha, TUE, status=TaskStatus.COMPLETED)

    service(db_session, clock).queue_daily()

    assert follow_ups(db_session) == []


def archive(db_session: Session, project: Project, by: User) -> None:
    project.archived_at, project.archived_by_id = datetime(2027, 1, 8, tzinfo=UTC), by.id
    db_session.flush()


def test_archived_projects_get_no_follow_up(
    db_session: Session, clock: FrozenClock, meera: User, asha: User, site: Project
) -> None:
    due(db_session, site, asha, TUE)
    due(db_session, site, None, date(2027, 1, 4))
    due(db_session, site, asha, date(2027, 1, 4), created_at=datetime(2027, 1, 1, tzinfo=UTC))
    archive(db_session, site, meera)

    run = service(db_session, clock).queue_daily()

    assert follow_ups(db_session) == []
    assert (run.reminders, run.escalations) == (0, 0)


def test_after_a_restore_a_late_task_waits_two_working_days_before_escalating(
    db_session: Session, clock: FrozenClock, meera: User, asha: User, site: Project
) -> None:
    late = due(
        db_session, site, asha, date(2027, 1, 4), created_at=datetime(2027, 1, 1, tzinfo=UTC)
    )
    archive(db_session, site, meera)
    ProjectService(db_session, clock).restore(meera, site.id)

    clock.advance(days=1)  # Tuesday
    service(db_session, clock).queue_daily()
    assert queued(db_session, NotificationKind.ESCALATION) == []

    clock.advance(days=2)  # Thursday: untouched since before Tuesday
    service(db_session, clock).queue_daily()
    assert task_ids(queued(db_session, NotificationKind.ESCALATION)) == {late.id}


def test_running_twice_the_same_day_queues_nothing_new(
    db_session: Session, clock: FrozenClock, site: Project, asha: User
) -> None:
    due(db_session, site, asha, TUE)
    due(db_session, site, None, date(2027, 1, 4))

    first = service(db_session, clock).queue_daily()
    second = service(db_session, clock).queue_daily()

    assert (first.reminders, first.escalations) == (1, 1)
    assert (second.reminders, second.escalations) == (0, 0)


def test_one_follow_up_per_person_per_day_the_rest_comes_tomorrow(
    db_session: Session, clock: FrozenClock, site: Project, asha: User
) -> None:
    due(db_session, site, asha, WED)
    service(db_session, clock).queue_daily()
    rows = follow_ups(db_session)
    NotificationRepository(db_session).record_sent([r.id for r in rows], "<m@x>", clock.now())
    late_comer = due(db_session, site, asha, TUE, title="Made after 9:00")

    clock.advance(hours=6)  # a restart at 15:00 runs the job again
    assert service(db_session, clock).queue_daily().reminders == 0

    clock.advance(hours=18)  # Tuesday 09:00
    service(db_session, clock).queue_daily()
    assert task_ids(queued(db_session, NotificationKind.REMINDER)) == {late_comer.id}


def remind_on_monday(db_session: Session, clock: FrozenClock, task: Task) -> None:
    """Monday's run queues the reminder and it goes out; the clock moves to Tuesday 09:00."""
    service(db_session, clock).queue_daily()
    rows = follow_ups(db_session)
    assert task_ids(rows) == {task.id}
    NotificationRepository(db_session).record_sent([r.id for r in rows], "<m@x>", clock.now())
    clock.advance(days=1)


def test_a_task_already_reminded_for_its_date_is_not_reminded_again(
    db_session: Session, clock: FrozenClock, site: Project, asha: User
) -> None:
    task = due(db_session, site, asha, WED)
    remind_on_monday(db_session, clock, task)

    assert service(db_session, clock).queue_daily().reminders == 0


def test_moving_the_due_date_re_arms_its_reminder(
    db_session: Session, clock: FrozenClock, site: Project, asha: User
) -> None:
    task = due(db_session, site, asha, WED)
    remind_on_monday(db_session, clock, task)
    task.due_date = THU
    db_session.flush()

    assert service(db_session, clock).queue_daily().reminders == 1


def test_reassigning_reminds_the_new_assignee(
    db_session: Session, clock: FrozenClock, site: Project, asha: User
) -> None:
    ravi = make_user(db_session, name="Ravi Kumar", email="ravi@example.com")
    task = due(db_session, site, asha, WED)
    remind_on_monday(db_session, clock, task)
    task.assignee_id = ravi.id
    db_session.flush()

    service(db_session, clock).queue_daily()

    assert [r.recipient_id for r in queued(db_session, NotificationKind.REMINDER)] == [ravi.id]


def test_a_follow_up_left_queued_overnight_lapses_and_is_decided_again(
    db_session: Session, clock: FrozenClock, site: Project, asha: User
) -> None:
    task = due(db_session, site, asha, WED)
    service(db_session, clock).queue_daily()
    [monday] = follow_ups(db_session)

    clock.advance(days=1)  # the worker was down from 9:01 Monday to Tuesday 9:00
    service(db_session, clock).queue_daily()

    db_session.expire_all()
    lapsed = db_session.get(Notification, monday.id)
    assert lapsed is not None and (lapsed.status, lapsed.error) == (
        NotificationStatus.SKIPPED,
        STALE,
    )
    [tuesday] = follow_ups(db_session)
    assert (tuesday.task_id, tuesday.id != monday.id) == (task.id, True)


def test_no_follow_up_email_on_weekends_or_with_email_off(
    db_session: Session, clock: FrozenClock, site: Project, asha: User
) -> None:
    due(db_session, site, asha, TUE)

    assert service(db_session, clock, Settings(_env_file=None)).queue_daily().reminders == 0
    clock.advance(days=5)  # Saturday
    assert service(db_session, clock).queue_daily().reminders == 0
    assert queued(db_session) == []


def test_the_job_is_one_transaction(
    db_session: Session,
    clock: FrozenClock,
    site: Project,
    asha: User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    due(db_session, site, asha, TUE)
    notifications = service(db_session, clock)

    def broken(*_: object) -> list[Project]:
        raise RuntimeError("database went away")

    monkeypatch.setattr(notifications.projects, "reported", broken)  # the job's last step
    with pytest.raises(RuntimeError):
        notifications.queue_daily()
    db_session.rollback()

    assert queued(db_session) == []  # the reminders queued before the failure went too
    assert db_session.scalars(select(UserNotification)).all() == []  # and the bells


# overdue: the assignee's email


def test_a_high_task_emails_its_assignee_once_when_overdue_beside_what_is_due_soon(
    db_session: Session, clock: FrozenClock, site: Project, asha: User
) -> None:
    late = due(db_session, site, asha, date(2027, 1, 8))
    soon = due(db_session, site, asha, TUE)
    due(db_session, site, asha, date(2027, 1, 8), priority=TaskPriority.MEDIUM)

    assert service(db_session, clock).queue_daily().reminders == 2
    rows = queued(db_session, NotificationKind.REMINDER)
    assert {r.dedupe_key for r in rows} == {
        f"overdue:task:{late.id}:2027-01-08:{asha.id}",
        f"reminder:task:{soon.id}:2027-01-12:{asha.id}",
    }
    NotificationRepository(db_session).record_sent([r.id for r in rows], "<m@x>", clock.now())

    clock.advance(days=1)
    assert service(db_session, clock).queue_daily().reminders == 0
    clock.advance(days=1)  # Tuesday's task is late now: its own event
    assert service(db_session, clock).queue_daily().reminders == 1
    assert task_ids(queued(db_session, NotificationKind.REMINDER)) == {soon.id}


def test_someone_with_both_kinds_of_follow_up_gets_the_manager_one_the_next_day(
    db_session: Session, clock: FrozenClock, site: Project, meera: User
) -> None:
    """Managers are admins and assignees employees, so the app never makes such a person; the
    one-email-a-day rule holds for them all the same."""
    mine = due(db_session, site, meera, TUE)
    late = due(db_session, site, None, date(2027, 1, 8))

    monday = service(db_session, clock).queue_daily()
    rows = follow_ups(db_session)
    assert (monday.reminders, monday.escalations, task_ids(rows)) == (1, 0, {mine.id})
    assert monday.bells == 2  # both bells rang on Monday
    NotificationRepository(db_session).record_sent([r.id for r in rows], "<m@x>", clock.now())

    clock.advance(days=1)
    service(db_session, clock).queue_daily()
    assert task_ids(follow_ups(db_session)) == {late.id}


# escalations


def test_a_late_task_escalates_once_untouched_for_two_working_days(
    db_session: Session, clock: FrozenClock, site: Project, asha: User, meera: User
) -> None:
    friday_before = date(2027, 1, 8)
    stale = due(db_session, site, asha, friday_before, title="Untouched since Wednesday")
    stale.last_activity_at = ist(date(2027, 1, 6))
    fresh = due(db_session, site, asha, friday_before, title="Moved on Thursday")
    fresh.last_activity_at = ist(date(2027, 1, 7), hour=0)  # the start of Thursday counts
    never = due(
        db_session,
        site,
        asha,
        friday_before,
        title="Never touched",
        created_at=datetime(2027, 1, 1, tzinfo=UTC),
    )
    nobody = due(db_session, site, None, date(2027, 1, 10), title="Nobody has it")
    db_session.flush()

    service(db_session, clock).queue_daily()

    rows = queued(db_session, NotificationKind.ESCALATION)
    assert task_ids(rows) == {stale.id, never.id, nobody.id}
    assert {row.recipient_id for row in rows} == {meera.id}


def test_a_late_task_handed_to_someone_new_waits_two_working_days_from_then(
    db_session: Session, clock: FrozenClock, site: Project, asha: User, meera: User
) -> None:
    ravi = make_user(db_session, name="Ravi Kumar", email="ravi@example.com")
    late = due(
        db_session, site, asha, date(2027, 1, 8), created_at=datetime(2027, 1, 1, tzinfo=UTC)
    )

    TaskService(db_session, clock, MAIL).update(meera, late.id, TaskUpdate(assignee_id=ravi.id))
    service(db_session, clock).queue_daily()

    assert queued(db_session, NotificationKind.ESCALATION) == []


# blocked alerts


def test_flagging_a_task_alerts_its_manager_once(
    db_session: Session, clock: FrozenClock, site: Project, asha: User, meera: User
) -> None:
    task = due(db_session, site, asha, FRI)
    tasks = TaskService(db_session, clock, MAIL)

    tasks.update(asha, task.id, TaskUpdate(blocked_reason="Waiting for the API keys"))
    tasks.update(asha, task.id, TaskUpdate(blocked_reason="Still waiting for the keys"))

    [alert] = queued(db_session, NotificationKind.BLOCKED_ALERT)
    assert (alert.recipient_id, alert.task_id) == (meera.id, task.id)
    tasks.update(asha, task.id, TaskUpdate(blocked_reason=None))
    tasks.update(asha, task.id, TaskUpdate(blocked_reason="Blocked again"))
    [newest] = queued(db_session, NotificationKind.BLOCKED_ALERT)  # replaces the unsent one
    assert newest.id > alert.id


def test_no_alert_for_the_managers_own_flag_a_paused_project_or_email_off(
    db_session: Session, clock: FrozenClock, site: Project, asha: User, meera: User
) -> None:
    mine = due(db_session, site, asha, FRI)
    paused = make_project(db_session, manager=meera, status=ProjectStatus.PAUSED)
    frozen = due(db_session, paused, asha, FRI)
    quiet = due(db_session, site, asha, FRI)

    TaskService(db_session, clock, MAIL).update(
        meera, mine.id, TaskUpdate(blocked_reason="I'll chase it")
    )
    other = make_admin(db_session, name="Dev Lead", email="lead@example.com")
    # an employee can't flag a paused project's task at all (M7), but an admin can: no alert
    TaskService(db_session, clock, MAIL).update(other, frozen.id, TaskUpdate(blocked_reason="x"))
    TaskService(db_session, clock, Settings(_env_file=None)).update(
        asha, quiet.id, TaskUpdate(blocked_reason="x")
    )

    assert queued(db_session) == []


def test_another_admin_flagging_alerts_the_manager(
    db_session: Session, clock: FrozenClock, site: Project, asha: User, meera: User
) -> None:
    other = make_admin(db_session, name="Dev Lead", email="lead@example.com")
    task = due(db_session, site, asha, FRI)

    TaskService(db_session, clock, MAIL).update(
        other, task.id, TaskUpdate(blocked_reason="Vendor late")
    )

    assert [r.recipient_id for r in queued(db_session)] == [meera.id]


def test_a_refused_change_queues_no_alert(
    db_session: Session, clock: FrozenClock, site: Project, asha: User
) -> None:
    done = due(db_session, site, asha, FRI, status=TaskStatus.COMPLETED)

    with pytest.raises(Exception, match="completed task can't be blocked"):
        TaskService(db_session, clock, MAIL).update(asha, done.id, TaskUpdate(blocked_reason="x"))

    assert queued(db_session) == []


# the Monday report


def test_mondays_queue_one_report_per_manager_with_a_project_to_report(
    db_session: Session, clock: FrozenClock, site: Project, meera: User
) -> None:
    lead = make_admin(db_session, name="Dev Lead", email="lead@example.com")
    make_project(db_session, manager=lead, status=ProjectStatus.COMPLETED)
    make_project(db_session, manager=meera, status=ProjectStatus.PAUSED)
    make_admin(db_session, name="No Projects", email="none@example.com")

    run = service(db_session, clock).queue_daily()
    clock.advance(days=1)
    tuesday = service(db_session, clock).queue_daily()

    rows = queued(db_session, NotificationKind.WEEKLY_REPORT)
    assert [r.recipient_id for r in rows] == [meera.id]
    assert rows[0].dedupe_key == f"weekly:user:{meera.id}:2027-W02"
    assert (run.reports, tuesday.reports) == (1, 0)


def test_the_monday_report_leaves_archived_projects_out(
    db_session: Session, clock: FrozenClock, site: Project, meera: User
) -> None:
    lead = make_admin(db_session, name="Dev Lead", email="lead@example.com")
    archive(db_session, make_project(db_session, manager=lead), lead)
    shelved = make_project(db_session, manager=meera, name="Shelved")
    archive(db_session, shelved, lead)

    service(db_session, clock).queue_daily()

    rows = queued(db_session, NotificationKind.WEEKLY_REPORT)
    assert [r.recipient_id for r in rows] == [meera.id]  # the lead's only project is archived
    assert [line["id"] for line in service(db_session, clock).report_lines(meera.id)] == [site.id]


def test_the_reports_numbers_match_the_dashboards(
    db_session: Session, clock: FrozenClock, site: Project, asha: User, meera: User
) -> None:
    due(db_session, site, asha, date(2027, 1, 8))
    due(db_session, site, asha, TUE)
    blocked = due(db_session, site, asha, THU)
    blocked.blocked_reason = "Waiting"
    done = due(db_session, site, asha, MON, status=TaskStatus.COMPLETED)
    done.completed_at = clock.now()
    db_session.flush()

    [line] = service(db_session, clock).report_lines(meera.id)
    dashboard = DashboardService(db_session, clock)
    home = dashboard.home()
    [row] = [p for p in home.projects if p.id == site.id]
    overview = dashboard.project_overview(meera, site.id)

    assert (line["progress"], line["elapsed"], line["overdue"]) == (
        row.progress_percent,
        row.time_elapsed_percent,
        row.overdue,
    )
    assert line["due_next_week"] == overview.due_soon_total  # the overview's "due this week"
    assert line["blocked"] == home.attention.blocked  # the only project, so the same count
    assert (
        line["health"]
        == {"on_track": "On track", "at_risk": "At risk", "off_track": "Off track"}[row.health]
    )
    assert (line["completed_last_week"], line["blocked"], line["due_next_week"]) == (1, 1, 2)
