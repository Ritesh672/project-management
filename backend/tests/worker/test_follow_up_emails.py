"""The follow-up emails as sent: what each says, and what the check at send time stops.

Tasks here are High priority unless a test says otherwise: only those email a reminder or a
blocked alert.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, timedelta

import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.mail.mailer import Mailer
from app.models import Notification, Project, Task, User
from app.models.enums import (
    NotificationKind,
    NotificationStatus,
    ProjectStatus,
    TaskPriority,
    TaskStatus,
)
from app.repositories.notifications import NotificationRepository
from app.schemas.tasks import TaskUpdate
from app.services.notifications import NOT_SENT_IN_A_DAY, STALE, NotificationService
from app.services.tasks import TaskService
from app.worker.sender import MailSender
from tests import factories
from tests.factories import make_admin, make_project, make_user
from tests.fakes import FakeMailServer, FrozenClock

MAIL = Settings(
    _env_file=None,
    smtp_host="mailpit",
    smtp_port=1025,
    smtp_starttls=False,
    smtp_from="TaskFlow <taskflow@example.com>",
    app_base_url="https://taskflow.lab",
)
MON, TUE, WED = date(2027, 1, 11), date(2027, 1, 12), date(2027, 1, 13)
QUIET = "The project is paused, completed or archived."


def make_task(db_session: Session, **kw: object) -> Task:
    kw.setdefault("priority", TaskPriority.HIGH)
    return factories.make_task(db_session, **kw)  # type: ignore[arg-type]


@pytest.fixture()
def server() -> FakeMailServer:
    return FakeMailServer()


@pytest.fixture()
def sender(db_session: Session, clock: FrozenClock, server: FakeMailServer) -> MailSender:
    @contextmanager
    def sessions() -> Iterator[Session]:
        yield db_session

    return MailSender(sessions, clock, MAIL, Mailer(MAIL, server))


@pytest.fixture()
def meera(db_session: Session) -> User:
    return make_admin(db_session, name="Meera Rao", email="meera@example.com")


@pytest.fixture()
def asha(db_session: Session) -> User:
    return make_user(db_session, name="Asha Rao", email="asha@example.com")


@pytest.fixture()
def site(db_session: Session, meera: User) -> Project:
    return make_project(db_session, manager=meera, name="Website relaunch")


def queue_daily(db_session: Session, clock: FrozenClock) -> None:
    NotificationService(db_session, clock, MAIL).queue_daily()


def parts(message: object) -> tuple[str, str]:
    plain = message.get_body(("plain",)).get_content()  # type: ignore[attr-defined]
    html = message.get_body(("html",)).get_content()  # type: ignore[attr-defined]
    return plain, html


def to(server: FakeMailServer, address: str) -> list[object]:
    return [m for m in server.inbox if address in str(m["To"])]


def row_of(db_session: Session, task: Task, kind: NotificationKind) -> Notification:
    db_session.expire_all()
    return db_session.scalars(
        select(Notification).where(Notification.task_id == task.id, Notification.kind == kind)
    ).one()


def test_one_task_due_soon_makes_a_short_reminder(
    db_session: Session,
    clock: FrozenClock,
    sender: MailSender,
    server: FakeMailServer,
    site: Project,
    asha: User,
) -> None:
    make_task(db_session, project=site, assignee=asha, title="Ship the pricing page", due_date=TUE)
    queue_daily(db_session, clock)

    sender.run_pass()

    [message] = to(server, "asha@example.com")
    assert message["Subject"] == "Due tomorrow: Ship the pricing page"  # type: ignore[index]
    plain, html = parts(message)
    for part in (plain, html):
        assert "Ship the pricing page" in part and "Website relaunch, due tomorrow" in part
        assert "https://taskflow.lab/my-work" in part
        assert "tasks in Website relaunch are assigned to you" in part


def test_several_tasks_go_in_one_reminder(
    db_session: Session,
    clock: FrozenClock,
    sender: MailSender,
    server: FakeMailServer,
    site: Project,
    asha: User,
) -> None:
    for title, day in (("Today's task", MON), ("Wednesday's task", WED)):
        make_task(db_session, project=site, assignee=asha, title=title, due_date=day)
    queue_daily(db_session, clock)

    sender.run_pass()

    [message] = to(server, "asha@example.com")
    assert message["Subject"] == "2 tasks due by Wed 13 Jan"  # type: ignore[index]
    plain, _ = parts(message)
    assert "due today" in plain and "due Wed 13 Jan" in plain


def test_an_overdue_task_says_so(
    db_session: Session,
    clock: FrozenClock,
    sender: MailSender,
    server: FakeMailServer,
    site: Project,
    asha: User,
) -> None:
    make_task(
        db_session,
        project=site,
        assignee=asha,
        title="Fix the login",
        due_date=date(2027, 1, 8),
    )
    queue_daily(db_session, clock)

    sender.run_pass()

    [message] = to(server, "asha@example.com")
    assert message["Subject"] == "Overdue: Fix the login"  # type: ignore[index]
    for part in parts(message):
        assert "This is overdue:" in part
        assert "Website relaunch, was due Fri 8 Jan (3 days late)" in part
        assert "due soon" not in part


def test_several_overdue_tasks_are_counted_in_the_subject(
    db_session: Session,
    clock: FrozenClock,
    sender: MailSender,
    server: FakeMailServer,
    site: Project,
    asha: User,
) -> None:
    for day in (date(2027, 1, 7), date(2027, 1, 10)):
        make_task(db_session, project=site, assignee=asha, title=f"Due {day}", due_date=day)
    queue_daily(db_session, clock)

    sender.run_pass()

    [message] = to(server, "asha@example.com")
    assert message["Subject"] == "2 tasks are overdue"  # type: ignore[index]
    plain, _ = parts(message)
    assert "These are overdue:" in plain and "(1 day late)" in plain


def test_overdue_and_due_soon_share_one_email_each_under_its_own_words(
    db_session: Session,
    clock: FrozenClock,
    sender: MailSender,
    server: FakeMailServer,
    site: Project,
    asha: User,
) -> None:
    make_task(db_session, project=site, assignee=asha, title="Soon one", due_date=TUE)
    make_task(db_session, project=site, assignee=asha, title="Soon two", due_date=WED)
    make_task(db_session, project=site, assignee=asha, title="Late one", due_date=date(2027, 1, 8))
    queue_daily(db_session, clock)

    sender.run_pass()

    [message] = to(server, "asha@example.com")
    assert message["Subject"] == "3 tasks need you: 1 overdue, 2 due soon"  # type: ignore[index]
    for part in parts(message):
        order = [part.index(w) for w in ("is overdue:", "Late one", "are due soon:", "Soon one")]
        assert order == sorted(order)
        assert "was due Fri 8 Jan" in part and "due tomorrow" in part


def test_a_task_lowered_from_high_before_the_email_goes_is_skipped(
    db_session: Session,
    clock: FrozenClock,
    sender: MailSender,
    server: FakeMailServer,
    site: Project,
    asha: User,
) -> None:
    soon = make_task(db_session, project=site, assignee=asha, due_date=TUE)
    late = make_task(db_session, project=site, assignee=asha, due_date=date(2027, 1, 8))
    stuck = make_task(db_session, project=site, assignee=asha, due_date=date(2027, 1, 29))
    nobodys = make_task(db_session, project=site, due_date=date(2027, 1, 8))
    TaskService(db_session, clock, MAIL).update(
        asha, stuck.id, TaskUpdate(blocked_reason="Vendor late")
    )
    queue_daily(db_session, clock)
    for task in (soon, late, stuck, nobodys):
        task.priority = TaskPriority.MEDIUM
    db_session.flush()

    sender.run_pass()

    for task, kind in (
        (soon, NotificationKind.REMINDER),
        (late, NotificationKind.REMINDER),
        (stuck, NotificationKind.BLOCKED_ALERT),
    ):
        row = row_of(db_session, task, kind)
        assert (row.status, row.error) == (
            NotificationStatus.SKIPPED,
            "The task is no longer High priority.",
        )
    # late with nobody moving it is crucial at any priority
    assert row_of(db_session, nobodys, NotificationKind.ESCALATION).status == "sent"
    assert to(server, "asha@example.com") == []


def test_a_reminder_for_a_task_done_reassigned_or_moved_meanwhile_is_skipped(
    db_session: Session,
    clock: FrozenClock,
    sender: MailSender,
    server: FakeMailServer,
    site: Project,
    asha: User,
) -> None:
    ravi = make_user(db_session, name="Ravi Kumar", email="ravi@example.com")
    done = make_task(db_session, project=site, assignee=asha, title="Done meanwhile", due_date=TUE)
    handed = make_task(db_session, project=site, assignee=asha, title="Handed over", due_date=TUE)
    pushed = make_task(db_session, project=site, assignee=asha, title="Pushed out", due_date=TUE)
    queue_daily(db_session, clock)
    done.status, done.completed_at = TaskStatus.COMPLETED, clock.now()
    handed.assignee_id = ravi.id
    pushed.due_date = date(2027, 1, 29)
    db_session.flush()

    sender.run_pass()

    assert to(server, "asha@example.com") == []
    reasons = {
        t.title: row_of(db_session, t, NotificationKind.REMINDER).error
        for t in (done, handed, pushed)
    }
    assert reasons == {
        "Done meanwhile": "The task was completed.",
        "Handed over": "The task was reassigned.",
        "Pushed out": "The due date moved.",
    }


def test_a_reminder_not_sent_on_its_day_is_skipped_at_send_time(
    db_session: Session,
    clock: FrozenClock,
    sender: MailSender,
    server: FakeMailServer,
    site: Project,
    asha: User,
) -> None:
    task = make_task(db_session, project=site, assignee=asha, due_date=WED)
    queue_daily(db_session, clock)
    clock.advance(days=1)  # the sender only got to it on Tuesday

    sender.run_pass()

    assert to(server, "asha@example.com") == []
    assert row_of(db_session, task, NotificationKind.REMINDER).error == STALE


def test_an_escalation_says_who_has_it_and_since_when_it_hasnt_moved(
    db_session: Session,
    clock: FrozenClock,
    sender: MailSender,
    server: FakeMailServer,
    site: Project,
    asha: User,
) -> None:
    late = make_task(
        db_session,
        project=site,
        assignee=asha,
        title="Fix the Safari login",
        due_date=date(2027, 1, 7),
    )
    late.last_activity_at = clock.now() - timedelta(days=6)  # Tuesday 5 January
    make_task(db_session, project=site, title="Write the launch post", due_date=date(2027, 1, 8))
    db_session.flush()
    queue_daily(db_session, clock)

    sender.run_pass()

    [message] = to(server, "meera@example.com")[:1]
    assert message["Subject"] == "2 late tasks need you"  # type: ignore[index]
    plain, html = parts(message)
    assert "these tasks are late and nobody is moving them" in plain
    assert "Asha Rao has it; untouched since Tue 5 Jan." in plain
    assert "due Thu 7 Jan (4 days late)" in plain
    assert "Nobody is assigned." in plain
    assert f"https://taskflow.lab/projects/{site.id}?view=table&amp;overdue=true" in html
    assert "you manage Website relaunch" in plain


def test_an_escalation_for_a_task_its_assignee_moved_meanwhile_is_skipped(
    db_session: Session,
    clock: FrozenClock,
    sender: MailSender,
    server: FakeMailServer,
    site: Project,
    asha: User,
) -> None:
    late = make_task(db_session, project=site, assignee=asha, due_date=date(2027, 1, 7))
    late.last_activity_at = clock.now() - timedelta(days=6)
    db_session.flush()
    queue_daily(db_session, clock)
    TaskService(db_session, clock, MAIL).update(
        asha, late.id, TaskUpdate(status=TaskStatus.IN_PROGRESS)
    )

    sender.run_pass()

    assert row_of(db_session, late, NotificationKind.ESCALATION).error == "The task moved."


def test_a_blocked_alert_quotes_the_reason_and_who_flagged_it(
    db_session: Session,
    clock: FrozenClock,
    sender: MailSender,
    server: FakeMailServer,
    site: Project,
    asha: User,
) -> None:
    task = make_task(
        db_session, project=site, assignee=asha, title="Connect the payment API", due_date=WED
    )
    TaskService(db_session, clock, MAIL).update(
        asha, task.id, TaskUpdate(blocked_reason="Waiting for the API keys")
    )

    sender.run_pass()

    [message] = to(server, "meera@example.com")
    assert message["Subject"] == "Blocked: Connect the payment API"  # type: ignore[index]
    plain, html = parts(message)
    assert 'Website relaunch. Asha Rao has it. Why: "Waiting for the API keys"' in plain
    assert f"/projects/{site.id}?view=table&amp;blocked=true" in html


def test_a_task_unblocked_before_its_alert_goes_is_skipped_and_an_old_alert_fails(
    db_session: Session,
    clock: FrozenClock,
    sender: MailSender,
    server: FakeMailServer,
    site: Project,
    asha: User,
) -> None:
    tasks = TaskService(db_session, clock, MAIL)
    quick = make_task(db_session, project=site, assignee=asha, title="Sorted quickly", due_date=WED)
    tasks.update(asha, quick.id, TaskUpdate(blocked_reason="Need a review"))
    tasks.update(asha, quick.id, TaskUpdate(blocked_reason=None))

    sender.run_pass()

    assert (
        row_of(db_session, quick, NotificationKind.BLOCKED_ALERT).error
        == "The task is no longer blocked."
    )
    old = make_task(
        db_session, project=site, assignee=asha, title="Stuck for a while", due_date=WED
    )
    tasks.update(asha, old.id, TaskUpdate(blocked_reason="Vendor late"))
    clock.advance(hours=25)
    sender.run_pass()
    assert row_of(db_session, old, NotificationKind.BLOCKED_ALERT).error == NOT_SENT_IN_A_DAY
    assert server.inbox == []


def test_the_monday_report_lists_each_project_with_its_numbers(
    db_session: Session,
    clock: FrozenClock,
    sender: MailSender,
    server: FakeMailServer,
    site: Project,
    meera: User,
    asha: User,
) -> None:
    make_task(db_session, project=site, assignee=asha, due_date=date(2027, 1, 7))
    portal = make_project(
        db_session,
        manager=meera,
        name="Customer portal",
        start=date(2026, 11, 1),
        deadline=date(2027, 1, 8),
    )
    make_task(db_session, project=portal, assignee=asha, due_date=date(2027, 1, 5))
    make_project(db_session, manager=meera, name="Mobile app beta", status=ProjectStatus.PAUSED)
    queue_daily(db_session, clock)

    sender.run_pass()

    [report] = [m for m in to(server, "meera@example.com") if "Weekly report" in str(m["Subject"])]  # type: ignore[index]
    # Website relaunch is at risk; the paused project is shown as paused, not counted
    assert report["Subject"] == "Weekly report: 3 projects, 1 off track"  # type: ignore[index]
    plain, html = parts(report)
    assert "Customer portal: Off track" in plain and "Mobile app beta: Paused" in plain
    assert "Now: 1 overdue, 0 blocked, 0 due in the next 7 days." in plain
    assert f"https://taskflow.lab/projects/{portal.id}" in html
    assert "every Monday because you manage these projects" in plain


def test_a_blocked_task_with_no_due_date_still_alerts_its_manager(
    db_session: Session,
    clock: FrozenClock,
    sender: MailSender,
    server: FakeMailServer,
    site: Project,
    asha: User,
) -> None:
    undated = make_task(db_session, project=site, assignee=asha, title="Set up CI")
    TaskService(db_session, clock, MAIL).update(
        asha, undated.id, TaskUpdate(blocked_reason="No runner yet")
    )

    sender.run_pass()

    [message] = to(server, "meera@example.com")
    assert message["Subject"] == "Blocked: Set up CI"  # type: ignore[index]
    assert (
        row_of(db_session, undated, NotificationKind.BLOCKED_ALERT).status
        == NotificationStatus.SENT
    )


def test_another_admins_flag_names_who_has_the_task_not_who_flagged_it(
    db_session: Session,
    clock: FrozenClock,
    sender: MailSender,
    server: FakeMailServer,
    site: Project,
    asha: User,
) -> None:
    lead = make_admin(db_session, name="Dev Lead", email="lead@example.com")
    task = make_task(
        db_session, project=site, assignee=asha, title="Order the domains", due_date=WED
    )
    TaskService(db_session, clock, MAIL).update(
        lead, task.id, TaskUpdate(blocked_reason="Vendor late")
    )

    sender.run_pass()

    plain, _ = parts(to(server, "meera@example.com")[0])
    assert "Asha Rao has it." in plain and "Dev Lead" not in plain


def test_an_alert_for_a_task_raised_to_high_names_who_has_it_not_who_raised_it(
    db_session: Session,
    clock: FrozenClock,
    sender: MailSender,
    server: FakeMailServer,
    site: Project,
    asha: User,
) -> None:
    lead = make_admin(db_session, name="Dev Lead", email="lead@example.com")
    task = make_task(
        db_session,
        project=site,
        assignee=asha,
        title="Order the domains",
        priority=TaskPriority.MEDIUM,
    )
    tasks = TaskService(db_session, clock, MAIL)
    tasks.update(asha, task.id, TaskUpdate(blocked_reason="Vendor late"))
    tasks.update(lead, task.id, TaskUpdate(priority=TaskPriority.HIGH))

    sender.run_pass()

    [message] = to(server, "meera@example.com")
    assert message["Subject"] == "Blocked: Order the domains"  # type: ignore[index]
    for part in parts(message):
        assert "a task in your project is blocked:" in part
        assert "Asha Rao has it." in part and "Dev Lead" not in part
    assert 'Why: "Vendor late"' in parts(message)[0]


def test_a_follow_up_whose_project_was_paused_meanwhile_is_skipped(
    db_session: Session,
    clock: FrozenClock,
    sender: MailSender,
    server: FakeMailServer,
    site: Project,
    asha: User,
) -> None:
    soon = make_task(db_session, project=site, assignee=asha, due_date=TUE)
    late = make_task(db_session, project=site, due_date=date(2027, 1, 7))
    queue_daily(db_session, clock)
    site.status, site.paused_at = ProjectStatus.PAUSED, clock.now()
    db_session.flush()

    sender.run_pass()

    for task, kind in ((soon, NotificationKind.REMINDER), (late, NotificationKind.ESCALATION)):
        assert row_of(db_session, task, kind).error == QUIET
    assert [m for m in server.inbox if "Weekly" not in str(m["Subject"])] == []


def test_emails_about_a_project_archived_meanwhile_are_skipped(
    db_session: Session,
    clock: FrozenClock,
    sender: MailSender,
    server: FakeMailServer,
    site: Project,
    asha: User,
    meera: User,
) -> None:
    soon = make_task(db_session, project=site, assignee=asha, due_date=TUE)
    late = make_task(db_session, project=site, due_date=date(2027, 1, 7))
    blocked = make_task(db_session, project=site, assignee=asha, due_date=WED)
    TaskService(db_session, clock, MAIL).update(
        asha, blocked.id, TaskUpdate(blocked_reason="Waiting for the copy")
    )
    queue_daily(db_session, clock)
    site.archived_at, site.archived_by_id = clock.now(), meera.id
    db_session.flush()

    sender.run_pass()

    for task, kind in (
        (soon, NotificationKind.REMINDER),
        (late, NotificationKind.ESCALATION),
        (blocked, NotificationKind.BLOCKED_ALERT),
    ):
        assert row_of(db_session, task, kind).error == QUIET
    [report] = report_rows(db_session)
    assert report.error == "No projects to report on."
    assert server.inbox == []


def test_a_follow_up_to_someone_deactivated_meanwhile_is_skipped(
    db_session: Session,
    clock: FrozenClock,
    sender: MailSender,
    server: FakeMailServer,
    site: Project,
    asha: User,
) -> None:
    task = make_task(db_session, project=site, assignee=asha, due_date=TUE)
    queue_daily(db_session, clock)
    asha.is_active = False
    db_session.flush()

    sender.run_pass()

    assert (
        row_of(db_session, task, NotificationKind.REMINDER).error == "The person was deactivated."
    )
    assert to(server, "asha@example.com") == []


def test_alerts_and_escalations_for_a_project_handed_to_a_new_manager_are_skipped(
    db_session: Session,
    clock: FrozenClock,
    sender: MailSender,
    server: FakeMailServer,
    site: Project,
    asha: User,
) -> None:
    lead = make_admin(db_session, name="Dev Lead", email="lead@example.com")
    late = make_task(db_session, project=site, due_date=date(2027, 1, 7))
    stuck = make_task(db_session, project=site, assignee=asha, due_date=WED)
    queue_daily(db_session, clock)
    TaskService(db_session, clock, MAIL).update(
        asha, stuck.id, TaskUpdate(blocked_reason="Waiting")
    )
    site.manager_id = lead.id
    db_session.flush()

    sender.run_pass()

    assert (
        row_of(db_session, late, NotificationKind.ESCALATION).error
        == "The project has a new manager."
    )
    assert (
        row_of(db_session, stuck, NotificationKind.BLOCKED_ALERT).error
        == "The project has a new manager."
    )


def report_rows(db_session: Session) -> list[Notification]:
    db_session.expire_all()
    query = select(Notification).where(Notification.kind == NotificationKind.WEEKLY_REPORT)
    return list(db_session.scalars(query.order_by(Notification.id)))


def test_a_report_with_nothing_left_to_report_is_skipped_and_an_old_one_fails(
    db_session: Session,
    clock: FrozenClock,
    sender: MailSender,
    server: FakeMailServer,
    site: Project,
    meera: User,
) -> None:
    queue_daily(db_session, clock)
    site.status = ProjectStatus.COMPLETED
    db_session.flush()

    sender.run_pass()

    [skipped] = report_rows(db_session)
    assert (skipped.status, skipped.error) == (
        NotificationStatus.SKIPPED,
        "No projects to report on.",
    )
    site.status = ProjectStatus.ACTIVE
    db_session.flush()
    clock.advance(days=7)  # next Monday's report, left unsent for a day
    queue_daily(db_session, clock)
    clock.advance(hours=25)
    sender.run_pass()
    assert report_rows(db_session)[-1].error == NOT_SENT_IN_A_DAY


def test_two_reports_queued_for_one_manager_go_one_per_email(
    db_session: Session,
    clock: FrozenClock,
    sender: MailSender,
    server: FakeMailServer,
    site: Project,
    meera: User,
) -> None:
    repo = NotificationRepository(db_session)
    for week in (
        "2027-W01",
        "2027-W02",
    ):  # say a restart queued last week's late, beside this one's
        repo.queue(
            NotificationKind.WEEKLY_REPORT, meera.id, f"weekly:user:{meera.id}:{week}", clock.now()
        )

    sender.run_pass()

    assert [r.status for r in report_rows(db_session)] == [
        NotificationStatus.SENT,
        NotificationStatus.SENT,
    ]
    assert len([m for m in server.inbox if "Weekly report" in str(m["Subject"])]) == 2


def test_one_email_for_many_late_tasks_takes_a_handful_of_queries(
    db_session: Session,
    clock: FrozenClock,
    sender: MailSender,
    site: Project,
    asha: User,
    meera: User,
) -> None:
    for n in range(40):
        make_task(
            db_session,
            project=site,
            assignee=asha if n % 2 else None,
            title=f"Late {n}",
            due_date=date(2027, 1, 7),
        )
    queue_daily(db_session, clock)
    [escalation_ids] = [
        [r.id for r in rows]
        for rows in [
            list(
                db_session.scalars(
                    select(Notification).where(Notification.kind == NotificationKind.ESCALATION)
                )
            )
        ]
    ]
    statements: list[str] = []
    listen = lambda *args: statements.append(args[2])  # noqa: E731
    event.listen(db_session.bind, "before_cursor_execute", listen)
    try:
        composed = NotificationService(db_session, clock, MAIL).compose(
            NotificationKind.ESCALATION, escalation_ids
        )
    finally:
        event.remove(db_session.bind, "before_cursor_execute", listen)

    assert composed.email is not None and len(composed.email.row_ids) == 40
    assert len(statements) <= 8
