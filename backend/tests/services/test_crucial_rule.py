"""The design's table, "Which events ring the bell, and which also email", row by row, and the
bells of the 9:00 job. (Who gets which follow-up email, day by day: test_follow_up.py.)

The frozen clock starts on Monday 11 January 2027 at 09:00 IST.
"""

from datetime import UTC, date, datetime

import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import Notification, Project, Task, User, UserNotification
from app.models.enums import (
    NotificationKind,
    NotificationStatus,
    ProjectStatus,
    TaskPriority,
    TaskStatus,
    UserNotificationKind,
)
from app.schemas.tasks import TaskCreate, TaskUpdate
from app.services.notifications import NotificationService, is_crucial
from app.services.tasks import TaskService
from tests.factories import make_admin, make_project, make_task, make_user
from tests.fakes import FrozenClock

MAIL = Settings(
    _env_file=None,
    smtp_host="mailpit",
    smtp_starttls=False,
    smtp_from="TaskFlow <taskflow@example.com>",
)
NO_MAIL = Settings(_env_file=None)
LONG_AGO = datetime(2027, 1, 1, tzinfo=UTC)
JUST_NOW = datetime(2027, 1, 11, 3, tzinfo=UTC)  # a late task made now isn't "untouched" yet
LAST_THURSDAY, FRI_BEFORE = date(2027, 1, 7), date(2027, 1, 8)
MON, TUE, WED, THU = (date(2027, 1, d) for d in (11, 12, 13, 14))
LOW, MEDIUM, HIGH = TaskPriority.LOW, TaskPriority.MEDIUM, TaskPriority.HIGH
Kind = UserNotificationKind
Email = NotificationKind

each_priority = pytest.mark.parametrize("priority", list(TaskPriority))
email_on_and_off = pytest.mark.parametrize("settings", [MAIL, NO_MAIL], ids=["email-on", "off"])


@pytest.fixture()
def meera(db_session: Session) -> User:
    return make_admin(db_session, name="Meera Rao")


@pytest.fixture()
def asha(db_session: Session) -> User:
    return make_user(db_session, name="Asha Rao")


@pytest.fixture()
def site(db_session: Session, meera: User) -> Project:
    return make_project(db_session, manager=meera, name="Website relaunch")


def run(db_session: Session, clock: FrozenClock, settings: Settings = MAIL) -> int:
    """One 9:00 run; how many bells it rang."""
    return NotificationService(db_session, clock, settings).queue_daily().bells


def bells(db_session: Session) -> list[UserNotification]:
    db_session.expire_all()
    return list(db_session.scalars(select(UserNotification).order_by(UserNotification.id)))


def rung(db_session: Session) -> list[tuple[int, Kind]]:
    return sorted((b.recipient_id, b.kind) for b in bells(db_session))


def emails(db_session: Session) -> list[tuple[int, Email]]:
    """(who, what) for every email but Monday's report, which the table leaves unchanged."""
    query = select(Notification).where(Notification.kind != Email.WEEKLY_REPORT)
    return sorted((n.recipient_id, n.kind) for n in db_session.scalars(query))


# the table


def test_only_high_priority_is_crucial() -> None:
    assert [p for p in TaskPriority if is_crucial(Task(priority=p))] == [HIGH]


@each_priority
@email_on_and_off
def test_assigned_and_moved_ring_and_never_email(
    db_session: Session,
    clock: FrozenClock,
    site: Project,
    meera: User,
    asha: User,
    priority: TaskPriority,
    settings: Settings,
) -> None:
    tasks = TaskService(db_session, clock, settings)
    task = tasks.create(
        meera, site.id, TaskCreate(title="Ship", assignee_id=asha.id, priority=priority)
    )
    tasks.update(asha, task.id, TaskUpdate(status=TaskStatus.IN_PROGRESS))

    assert rung(db_session) == sorted(
        [(asha.id, Kind.TASK_ASSIGNED), (meera.id, Kind.STATUS_CHANGED)]
    )
    assert emails(db_session) == []


@each_priority
@email_on_and_off
def test_due_soon_rings_the_assignee_and_emails_only_when_high(
    db_session: Session,
    clock: FrozenClock,
    site: Project,
    asha: User,
    priority: TaskPriority,
    settings: Settings,
) -> None:
    task = make_task(
        db_session, project=site, assignee=asha, title="Ship", due_date=TUE, priority=priority
    )

    run(db_session, clock, settings)

    [bell] = bells(db_session)
    assert (bell.recipient_id, bell.kind, bell.actor_id) == (asha.id, Kind.DUE_SOON, None)
    assert (bell.project_id, bell.task_id) == (site.id, task.id)
    assert bell.text == '"Ship" in Website relaunch is due Tue 12 Jan'
    crucial = settings is MAIL and priority == HIGH
    assert emails(db_session) == ([(asha.id, Email.REMINDER)] if crucial else [])


@each_priority
@email_on_and_off
def test_overdue_rings_the_assignee_and_emails_only_when_high(
    db_session: Session,
    clock: FrozenClock,
    site: Project,
    asha: User,
    priority: TaskPriority,
    settings: Settings,
) -> None:
    make_task(
        db_session,
        project=site,
        assignee=asha,
        title="Ship",
        due_date=FRI_BEFORE,
        priority=priority,
        created_at=JUST_NOW,
    )

    run(db_session, clock, settings)

    [bell] = bells(db_session)
    assert (bell.recipient_id, bell.kind) == (asha.id, Kind.OVERDUE)
    assert bell.text == '"Ship" in Website relaunch is overdue: it was due Fri 8 Jan'
    crucial = settings is MAIL and priority == HIGH
    assert emails(db_session) == ([(asha.id, Email.REMINDER)] if crucial else [])


@each_priority
@email_on_and_off
def test_late_and_untouched_rings_and_emails_the_manager_at_any_priority(
    db_session: Session,
    clock: FrozenClock,
    site: Project,
    meera: User,
    priority: TaskPriority,
    settings: Settings,
) -> None:
    make_task(db_session, project=site, title="Ship", due_date=FRI_BEFORE, priority=priority)

    run(db_session, clock, settings)

    [bell] = bells(db_session)  # nobody has the task, so there is nobody to call overdue
    assert (bell.recipient_id, bell.kind) == (meera.id, Kind.LATE_UNTOUCHED)
    assert bell.text == '"Ship" in Website relaunch was due Fri 8 Jan and nobody is moving it'
    assert emails(db_session) == ([(meera.id, Email.ESCALATION)] if settings is MAIL else [])


@each_priority
@email_on_and_off
def test_a_blocked_task_rings_its_manager_and_emails_only_when_high(
    db_session: Session,
    clock: FrozenClock,
    site: Project,
    asha: User,
    meera: User,
    priority: TaskPriority,
    settings: Settings,
) -> None:
    task = make_task(db_session, project=site, assignee=asha, title="Ship", priority=priority)

    TaskService(db_session, clock, settings).update(
        asha, task.id, TaskUpdate(blocked_reason="Waiting for keys")
    )

    [bell] = bells(db_session)
    assert (bell.recipient_id, bell.kind, bell.actor_id) == (meera.id, Kind.TASK_BLOCKED, asha.id)
    assert bell.text == 'Asha Rao flagged "Ship" in Website relaunch as blocked'
    crucial = settings is MAIL and priority == HIGH
    assert emails(db_session) == ([(meera.id, Email.BLOCKED_ALERT)] if crucial else [])


def test_a_blocked_flag_rings_nobody_when_the_manager_set_it_or_the_project_is_on_hold(
    db_session: Session, clock: FrozenClock, site: Project, asha: User, meera: User
) -> None:
    lead = make_admin(db_session, name="Dev Lead")
    tasks = TaskService(db_session, clock, MAIL)
    own = make_task(db_session, project=site, assignee=asha)
    tasks.update(meera, own.id, TaskUpdate(blocked_reason="I'll chase it"))
    for status in (ProjectStatus.PAUSED, ProjectStatus.COMPLETED):
        held = make_project(db_session, manager=meera, status=status)
        task = make_task(db_session, project=held, assignee=asha)
        tasks.update(lead, task.id, TaskUpdate(blocked_reason="x"))

    assert bells(db_session) == []


def test_a_new_reason_for_the_same_block_rings_once_and_a_new_block_again(
    db_session: Session, clock: FrozenClock, site: Project, asha: User
) -> None:
    task = make_task(db_session, project=site, assignee=asha)
    tasks = TaskService(db_session, clock, MAIL)

    for reason in ("Waiting", "Still waiting", None, "Blocked again"):
        tasks.update(asha, task.id, TaskUpdate(blocked_reason=reason))

    assert [b.kind for b in bells(db_session)] == [Kind.TASK_BLOCKED] * 2


# the 9:00 job's bells: once per task, person and due date


@email_on_and_off
def test_running_twice_and_every_day_after_rings_nothing_new(
    db_session: Session, clock: FrozenClock, site: Project, asha: User, settings: Settings
) -> None:
    make_task(db_session, project=site, assignee=asha, due_date=MON, created_at=LONG_AGO)
    make_task(db_session, project=site, assignee=asha, due_date=FRI_BEFORE, created_at=LONG_AGO)

    assert run(db_session, clock, settings) == 3  # due soon, overdue, and late to the manager
    assert run(db_session, clock, settings) == 0
    clock.advance(days=1)
    assert run(db_session, clock, settings) == 2  # Monday's task is now overdue, and late too
    for _ in range(3):
        clock.advance(days=1)
        assert run(db_session, clock, settings) == 0


def test_someone_followed_up_today_still_hears_every_bell(
    db_session: Session, clock: FrozenClock, site: Project, asha: User
) -> None:
    make_task(db_session, project=site, assignee=asha, due_date=TUE, priority=HIGH)
    run(db_session, clock)
    make_task(db_session, project=site, assignee=asha, due_date=WED, priority=HIGH)

    clock.advance(hours=6)  # a restart runs today's job again

    assert run(db_session, clock) == 1  # the bell rings...
    assert len(emails(db_session)) == 1  # ...and the second email of the day waits


def test_moving_the_date_or_reassigning_rings_again(
    db_session: Session, clock: FrozenClock, site: Project, asha: User
) -> None:
    ravi = make_user(db_session, name="Ravi Kumar")
    soon = make_task(db_session, project=site, assignee=asha, due_date=TUE)
    late = make_task(
        db_session, project=site, assignee=asha, due_date=FRI_BEFORE, created_at=JUST_NOW
    )
    assert run(db_session, clock) == 2

    soon.due_date, late.due_date = WED, LAST_THURSDAY
    db_session.flush()
    assert run(db_session, clock) == 2

    soon.assignee_id = late.assignee_id = ravi.id
    db_session.flush()
    assert run(db_session, clock) == 2
    assert [b.recipient_id for b in bells(db_session)][-2:] == [ravi.id, ravi.id]


def test_a_new_manager_hears_of_a_late_task_the_old_one_was_told_about(
    db_session: Session, clock: FrozenClock, site: Project, meera: User
) -> None:
    lead = make_admin(db_session, name="Dev Lead")
    make_task(db_session, project=site, due_date=FRI_BEFORE)
    run(db_session, clock)
    site.manager_id = lead.id
    db_session.flush()

    assert run(db_session, clock) == 1
    assert [b.recipient_id for b in bells(db_session)] == [meera.id, lead.id]
    assert emails(db_session) == sorted([(meera.id, Email.ESCALATION), (lead.id, Email.ESCALATION)])
    assert run(db_session, clock) == 0  # and each only once
    assert len(emails(db_session)) == 2


@email_on_and_off
def test_nothing_rings_on_a_weekend(
    db_session: Session, clock: FrozenClock, site: Project, asha: User, settings: Settings
) -> None:
    make_task(db_session, project=site, assignee=asha, due_date=FRI_BEFORE)
    clock.advance(days=5)  # Saturday

    assert run(db_session, clock, settings) == 0
    assert bells(db_session) == []


@pytest.mark.parametrize("state", ["paused", "completed", "archived"])
def test_a_project_on_hold_or_archived_rings_nothing(
    db_session: Session, clock: FrozenClock, meera: User, asha: User, state: str
) -> None:
    status = ProjectStatus.ACTIVE if state == "archived" else ProjectStatus(state)
    quiet = make_project(db_session, manager=meera, status=status)
    if state == "archived":
        quiet.archived_at, quiet.archived_by_id = LONG_AGO, meera.id
    make_task(db_session, project=quiet, assignee=asha, due_date=TUE, priority=HIGH)
    make_task(db_session, project=quiet, assignee=asha, due_date=FRI_BEFORE, created_at=LONG_AGO)

    assert run(db_session, clock) == 0
    assert (bells(db_session), emails(db_session)) == ([], [])


def test_finished_undated_and_later_tasks_ring_nothing(
    db_session: Session, clock: FrozenClock, site: Project, asha: User
) -> None:
    make_task(
        db_session, project=site, assignee=asha, due_date=FRI_BEFORE, status=TaskStatus.COMPLETED
    )
    make_task(db_session, project=site, assignee=asha)
    make_task(db_session, project=site, assignee=asha, due_date=THU)
    make_task(db_session, project=site, due_date=TUE)  # nobody has it

    assert run(db_session, clock) == 0


def test_an_inactive_person_hears_nothing(
    db_session: Session, clock: FrozenClock, site: Project
) -> None:
    left = make_user(db_session, active=False)  # can't happen through the app
    make_task(db_session, project=site, assignee=left, due_date=TUE)

    assert run(db_session, clock) == 0


def test_the_longest_names_and_titles_fit(
    db_session: Session, clock: FrozenClock, asha: User
) -> None:
    boss = make_admin(db_session, name="N" * 100)
    project = make_project(db_session, manager=boss, name="P" * 120)
    lead = make_admin(db_session, name="L" * 100)
    soon = make_task(db_session, project=project, assignee=asha, title="T" * 200, due_date=WED)
    make_task(
        db_session,
        project=project,
        assignee=asha,
        title="U" * 200,
        due_date=FRI_BEFORE,
        created_at=LONG_AGO,
    )

    assert run(db_session, clock) == 3
    TaskService(db_session, clock, MAIL).update(lead, soon.id, TaskUpdate(blocked_reason="r" * 200))
    assert len(bells(db_session)) == 4


@pytest.mark.parametrize("settings", [MAIL, NO_MAIL], ids=["email-on", "off"])
def test_ringing_for_many_tasks_costs_the_same_queries_as_for_a_few(
    db_session: Session, clock: FrozenClock, meera: User, settings: Settings
) -> None:
    def add(count: int) -> None:
        for _ in range(count):
            project = make_project(db_session, manager=meera)
            person = make_user(db_session)
            make_task(db_session, project=project, assignee=person, due_date=TUE)
            late = {"due_date": FRI_BEFORE, "created_at": JUST_NOW}
            make_task(db_session, project=project, assignee=person, **late)

    def statements() -> int:
        db_session.expire_all()
        seen: list[str] = []
        listen = lambda *args: seen.append(args[2])  # noqa: E731
        event.listen(db_session.bind, "before_cursor_execute", listen)
        try:
            run(db_session, clock, settings)
        finally:
            event.remove(db_session.bind, "before_cursor_execute", listen)
        return len(seen)

    add(1)
    few = statements()
    add(30)

    assert statements() == few
    assert len(bells(db_session)) == 62


# priority raised


def test_a_task_raised_to_high_after_its_bell_emails_at_the_next_run(
    db_session: Session, clock: FrozenClock, site: Project, asha: User
) -> None:
    soon = make_task(db_session, project=site, assignee=asha, due_date=WED)
    late = make_task(
        db_session, project=site, assignee=asha, due_date=FRI_BEFORE, created_at=JUST_NOW
    )
    run(db_session, clock)
    assert (len(bells(db_session)), emails(db_session)) == (2, [])
    soon.priority = late.priority = HIGH
    db_session.flush()

    clock.advance(days=1)

    assert run(db_session, clock) == 0  # no second bell
    assert emails(db_session) == [(asha.id, Email.REMINDER)] * 2  # rows of one email


@pytest.fixture()
def blocked(db_session: Session, clock: FrozenClock, site: Project, asha: User) -> Task:
    """A Medium task its assignee flagged: the manager's bell rang, and no email went."""
    task = make_task(db_session, project=site, assignee=asha, title="Ship")
    TaskService(db_session, clock, MAIL).update(
        asha, task.id, TaskUpdate(blocked_reason="Waiting for keys")
    )
    assert (len(bells(db_session)), emails(db_session)) == (1, [])
    return task


def unsent(db_session: Session, task: Task) -> int:
    query = select(Notification).where(
        Notification.task_id == task.id, Notification.status == NotificationStatus.QUEUED
    )
    return len(db_session.scalars(query).all())


def test_a_blocked_task_raised_to_high_emails_its_manager_without_a_second_bell(
    db_session: Session, clock: FrozenClock, blocked: Task, meera: User
) -> None:
    lead = make_admin(db_session, name="Dev Lead")

    TaskService(db_session, clock, MAIL).update(lead, blocked.id, TaskUpdate(priority=HIGH))

    assert emails(db_session) == [(meera.id, Email.BLOCKED_ALERT)]
    assert len(bells(db_session)) == 1


@pytest.mark.parametrize("how", ["raised again", "flagged again"])
def test_however_often_it_is_raised_or_flagged_one_unsent_email_is_left(
    db_session: Session, clock: FrozenClock, blocked: Task, how: str
) -> None:
    lead = make_admin(db_session, name="Dev Lead")
    tasks = TaskService(db_session, clock, MAIL)
    tasks.update(lead, blocked.id, TaskUpdate(priority=HIGH))
    away, back = {
        "raised again": (TaskUpdate(priority=LOW), TaskUpdate(priority=HIGH)),
        "flagged again": (TaskUpdate(blocked_reason=None), TaskUpdate(blocked_reason="Again")),
    }[how]

    tasks.update(lead, blocked.id, away)
    tasks.update(lead, blocked.id, back)

    assert unsent(db_session, blocked) == 1


def test_flagging_and_raising_at_once_sends_one_email_and_one_bell(
    db_session: Session, clock: FrozenClock, site: Project, asha: User, meera: User
) -> None:
    lead = make_admin(db_session, name="Dev Lead")
    task = make_task(db_session, project=site, assignee=asha)

    TaskService(db_session, clock, MAIL).update(
        lead, task.id, TaskUpdate(priority=HIGH, blocked_reason="Vendor late")
    )

    assert emails(db_session) == [(meera.id, Email.BLOCKED_ALERT)]
    assert rung(db_session) == [(meera.id, Kind.TASK_BLOCKED)]


@pytest.mark.parametrize(
    "change",
    [
        TaskUpdate(priority=MEDIUM),
        TaskUpdate(priority=LOW),
        TaskUpdate(priority=HIGH, blocked_reason=None),
        TaskUpdate(priority=HIGH, status=TaskStatus.COMPLETED),
    ],
    ids=["same", "lowered", "raised and cleared", "raised and completed"],
)
def test_a_blocked_task_not_left_high_and_blocked_emails_nobody(
    db_session: Session, clock: FrozenClock, blocked: Task, change: TaskUpdate
) -> None:
    lead = make_admin(db_session, name="Dev Lead")

    TaskService(db_session, clock, MAIL).update(lead, blocked.id, change)

    assert emails(db_session) == []


def test_editing_a_blocked_task_that_was_already_high_emails_nothing_more(
    db_session: Session, clock: FrozenClock, site: Project, asha: User
) -> None:
    lead = make_admin(db_session, name="Dev Lead")
    task = make_task(db_session, project=site, assignee=asha, priority=HIGH)
    tasks = TaskService(db_session, clock, MAIL)
    tasks.update(asha, task.id, TaskUpdate(blocked_reason="Vendor late"))

    tasks.update(lead, task.id, TaskUpdate(title="Ship it", priority=HIGH))

    assert len(emails(db_session)) == 1


@pytest.mark.parametrize("why", ["the manager raised it", "on hold", "email off"])
def test_raising_a_blocked_task_keeps_the_flags_guards(
    db_session: Session, clock: FrozenClock, blocked: Task, meera: User, why: str
) -> None:
    raiser = meera if why == "the manager raised it" else make_admin(db_session, name="Dev Lead")
    if why == "on hold":
        blocked.project.status, blocked.project.paused_at = ProjectStatus.PAUSED, clock.now()
        db_session.flush()
    settings = NO_MAIL if why == "email off" else MAIL

    TaskService(db_session, clock, settings).update(raiser, blocked.id, TaskUpdate(priority=HIGH))

    assert emails(db_session) == []
