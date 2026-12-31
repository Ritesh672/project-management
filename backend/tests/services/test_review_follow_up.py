"""Follow-up emails treat a task in review as open: its assignee is reminded, and its manager told
when it is late and nobody has moved it.

The frozen clock starts on Monday 11 January 2027 at 09:00 IST.
"""

from datetime import UTC, date, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import Notification, Project, Task, User, UserNotification
from app.models.enums import NotificationKind, TaskPriority, TaskStatus, UserNotificationKind
from app.schemas.tasks import TaskUpdate
from app.services.notifications import NotificationService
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
LAST_WEEK = datetime(2027, 1, 4, tzinfo=UTC)
LATE, TOMORROW = date(2027, 1, 7), date(2027, 1, 12)


@pytest.fixture()
def meera(db_session: Session) -> User:
    return make_admin(db_session, name="Meera Rao", email="meera@example.com")


@pytest.fixture()
def asha(db_session: Session) -> User:
    return make_user(db_session, name="Asha Rao", email="asha@example.com")


@pytest.fixture()
def site(db_session: Session, meera: User) -> Project:
    return make_project(db_session, manager=meera, name="Website relaunch")


def in_review(db_session: Session, site: Project, asha: User, due: date) -> Task:
    """In review, High priority (so its reminders are emailed too) and untouched for a week."""
    return make_task(
        db_session,
        project=site,
        assignee=asha,
        status=TaskStatus.REVIEW,
        priority=TaskPriority.HIGH,
        due_date=due,
        created_at=LAST_WEEK,
    )


def rows(db_session: Session, kind: NotificationKind) -> list[Notification]:
    db_session.expire_all()
    return list(db_session.scalars(select(Notification).where(Notification.kind == kind)))


def test_a_task_in_review_due_soon_reminds_its_assignee(
    db_session: Session, clock: FrozenClock, site: Project, asha: User
) -> None:
    task = in_review(db_session, site, asha, TOMORROW)

    NotificationService(db_session, clock, MAIL).queue_daily()

    [reminder] = rows(db_session, NotificationKind.REMINDER)
    assert (reminder.task_id, reminder.recipient_id) == (task.id, asha.id)
    [bell] = db_session.scalars(select(UserNotification))
    assert (bell.kind, bell.recipient_id) == (UserNotificationKind.DUE_SOON, asha.id)


def test_a_late_task_left_in_review_escalates_and_the_email_is_sent(
    db_session: Session, clock: FrozenClock, site: Project, meera: User, asha: User
) -> None:
    task = in_review(db_session, site, asha, LATE)
    service = NotificationService(db_session, clock, MAIL)

    service.queue_daily()
    [escalation] = rows(db_session, NotificationKind.ESCALATION)
    composed = service.compose(NotificationKind.ESCALATION, [escalation.id])

    assert (escalation.task_id, escalation.recipient_id) == (task.id, meera.id)
    assert composed.email is not None  # still open when its turn came


def test_sending_a_late_task_to_review_counts_as_moving_it(
    db_session: Session, clock: FrozenClock, site: Project, asha: User
) -> None:
    """The assignee did something, so the manager hears only if it then sits for two working
    days, like any other status change."""
    task = in_review(db_session, site, asha, LATE)
    task.status = TaskStatus.IN_PROGRESS
    db_session.flush()
    TaskService(db_session, clock, MAIL).update(asha, task.id, TaskUpdate(status=TaskStatus.REVIEW))
    service = NotificationService(db_session, clock, MAIL)

    service.queue_daily()
    assert rows(db_session, NotificationKind.ESCALATION) == []

    clock.advance(days=3)  # Thursday: untouched since Monday
    service.queue_daily()
    assert [r.task_id for r in rows(db_session, NotificationKind.ESCALATION)] == [task.id]


def test_the_monday_report_counts_review_as_open(
    db_session: Session, clock: FrozenClock, site: Project, meera: User, asha: User
) -> None:
    in_review(db_session, site, asha, LATE).blocked_reason = "Waiting for legal"
    in_review(db_session, site, asha, TOMORROW)
    db_session.flush()

    [line] = NotificationService(db_session, clock, MAIL).report_lines(meera.id)

    assert (line["overdue"], line["blocked"], line["due_next_week"]) == (1, 1, 1)
    assert (line["progress"], line["completed_last_week"]) == (0, 0)
