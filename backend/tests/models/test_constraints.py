"""The database itself rejects bad rows: every rule is enforced twice (API and database)."""

from datetime import UTC, date, datetime

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import AIPlan, Notification, Project, Task, User, UserNotification
from app.models.enums import (
    NotificationKind,
    NotificationStatus,
    ProjectStatus,
    Role,
    TaskStatus,
    UserNotificationKind,
)
from tests.factories import make_admin, make_plan, make_project, make_task, make_user


def expect_rejected(session: Session, *rows: object) -> None:
    """Adding these rows must fail with an integrity error; the session is rolled back after."""
    session.add_all(rows)
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


# users


def test_email_must_be_stored_lowercase(db_session: Session) -> None:
    expect_rejected(
        db_session, User(name="A", email="Asha@Example.com", role=Role.ADMIN, job_role=None)
    )


def test_duplicate_email_is_rejected(db_session: Session) -> None:
    make_user(db_session, email="asha@example.com")
    expect_rejected(
        db_session, User(name="B", email="asha@example.com", role=Role.EMPLOYEE, job_role="QA")
    )


def test_employee_needs_a_job_role_but_admin_does_not(db_session: Session) -> None:
    make_admin(db_session)
    expect_rejected(
        db_session, User(name="E", email="e@example.com", role=Role.EMPLOYEE, job_role=None)
    )


@pytest.mark.parametrize("capacity", [0, 61])
def test_capacity_outside_1_to_60_is_rejected(db_session: Session, capacity: int) -> None:
    expect_rejected(
        db_session,
        User(
            name="C",
            email="c@example.com",
            role=Role.EMPLOYEE,
            job_role="QA",
            weekly_capacity_hours=capacity,
        ),
    )


@pytest.mark.parametrize("capacity", [1, 60])
def test_capacity_boundaries_are_accepted(db_session: Session, capacity: int) -> None:
    assert make_user(db_session, capacity=capacity).weekly_capacity_hours == capacity


# projects


def test_project_names_are_unique_ignoring_case(db_session: Session) -> None:
    admin = make_admin(db_session)
    make_project(db_session, manager=admin, name="Website")
    expect_rejected(
        db_session,
        Project(
            name="website",
            manager_id=admin.id,
            start_date=date(2027, 1, 4),
            deadline=date(2027, 1, 5),
        ),
    )


def test_deadline_before_start_is_rejected(db_session: Session) -> None:
    admin = make_admin(db_session)
    expect_rejected(
        db_session,
        Project(
            name="Backwards",
            manager_id=admin.id,
            start_date=date(2027, 2, 1),
            deadline=date(2027, 1, 31),
        ),
    )


def test_paused_project_needs_paused_at_and_only_paused_ones_have_it(db_session: Session) -> None:
    admin = make_admin(db_session)
    base = {"manager_id": admin.id, "start_date": date(2027, 1, 4), "deadline": date(2027, 2, 1)}
    expect_rejected(db_session, Project(name="P1", status=ProjectStatus.PAUSED, **base))
    expect_rejected(
        db_session,
        Project(name="P2", status=ProjectStatus.ACTIVE, paused_at=datetime.now(UTC), **base),
    )


def test_an_archived_project_records_both_when_and_who(db_session: Session) -> None:
    admin = make_admin(db_session)
    base = {"manager_id": admin.id, "start_date": date(2027, 1, 4), "deadline": date(2027, 2, 1)}
    expect_rejected(db_session, Project(name="P1", archived_at=datetime.now(UTC), **base))
    admin = make_admin(db_session)
    base["manager_id"] = admin.id
    expect_rejected(db_session, Project(name="P2", archived_by_id=admin.id, **base))


def test_manager_with_projects_cannot_be_deleted(db_session: Session) -> None:
    admin = make_admin(db_session)
    make_project(db_session, manager=admin)
    db_session.delete(admin)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


# tasks


@pytest.mark.parametrize("hours", [0, 80.5])
def test_estimate_outside_range_is_rejected(db_session: Session, hours: float) -> None:
    project = make_project(db_session, manager=make_admin(db_session))
    expect_rejected(
        db_session, Task(project_id=project.id, title="T", estimate_hours=hours, position=1)
    )


def test_estimate_upper_boundary_is_accepted(db_session: Session) -> None:
    project = make_project(db_session, manager=make_admin(db_session))
    assert make_task(db_session, project=project, estimate_hours=80).estimate_hours == 80


def test_completed_at_must_match_completed_status(db_session: Session) -> None:
    project = make_project(db_session, manager=make_admin(db_session))
    expect_rejected(
        db_session,
        Task(project_id=project.id, title="Done", status=TaskStatus.COMPLETED, position=1),
    )
    expect_rejected(
        db_session,
        Task(project_id=project.id, title="Todo", completed_at=datetime.now(UTC), position=1),
    )


def test_a_task_without_a_place_on_the_board_is_rejected(db_session: Session) -> None:
    """No default: a new way to make tasks that forgets the column's end fails at once."""
    project = make_project(db_session, manager=make_admin(db_session))
    expect_rejected(db_session, Task(project_id=project.id, title="T"))


def test_unknown_status_is_rejected_by_the_database(db_session: Session) -> None:
    project = make_project(db_session, manager=make_admin(db_session))
    with pytest.raises(IntegrityError):
        db_session.execute(
            text(
                "INSERT INTO tasks "
                "(project_id, title, status, priority, estimate_hours, source, position) "
                "VALUES (:p, 'T', 'blocked', 'low', 1, 'manual', 1)"
            ),
            {"p": project.id},
        )
    db_session.rollback()


def test_deleting_a_project_deletes_its_tasks_and_plans(db_session: Session) -> None:
    admin = make_admin(db_session)
    project = make_project(db_session, manager=admin)
    make_task(db_session, project=project)
    make_plan(db_session, project=project, requested_by=admin)

    db_session.execute(text("DELETE FROM projects WHERE id = :id"), {"id": project.id})

    assert db_session.scalar(select(Task).where(Task.project_id == project.id)) is None
    assert db_session.scalar(select(AIPlan).where(AIPlan.project_id == project.id)) is None


def test_deleting_an_assignee_leaves_the_task_unassigned(db_session: Session) -> None:
    project = make_project(db_session, manager=make_admin(db_session))
    employee = make_user(db_session)
    task = make_task(db_session, project=project, assignee=employee)

    db_session.execute(text("DELETE FROM users WHERE id = :id"), {"id": employee.id})
    db_session.expire_all()

    assert db_session.get(Task, task.id).assignee_id is None


# notifications


NOW = datetime(2027, 1, 11, 3, 30, tzinfo=UTC)


def email(recipient: User, key: str, status: NotificationStatus) -> Notification:
    return Notification(
        kind=NotificationKind.REMINDER,
        recipient_id=recipient.id,
        dedupe_key=key,
        status=status,
        created_at=NOW,
    )


@pytest.mark.parametrize("taken", [NotificationStatus.QUEUED, NotificationStatus.SENT])
def test_dedupe_key_stops_the_same_email_twice(
    db_session: Session, taken: NotificationStatus
) -> None:
    employee = make_user(db_session)
    key = "reminder:task:1:2027-01-15:1"
    db_session.add(email(employee, key, taken))
    db_session.flush()

    expect_rejected(db_session, email(employee, key, NotificationStatus.QUEUED))


@pytest.mark.parametrize("ended", [NotificationStatus.SKIPPED, NotificationStatus.FAILED])
def test_a_skipped_or_failed_email_frees_its_key(
    db_session: Session, ended: NotificationStatus
) -> None:
    employee = make_user(db_session)
    key = "reminder:task:1:2027-01-15:1"
    db_session.add(email(employee, key, ended))
    db_session.flush()

    db_session.add(email(employee, key, NotificationStatus.QUEUED))
    db_session.flush()  # the same event can be decided again


def test_an_email_needs_a_known_status(db_session: Session) -> None:
    employee = make_user(db_session)

    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.execute(
            text(
                "INSERT INTO notifications (kind, recipient_id, dedupe_key, status, created_at) "
                "VALUES ('reminder', :id, 'k', 'lost', now())"
            ),
            {"id": employee.id},
        )


def test_deleting_a_task_keeps_its_email_log(db_session: Session) -> None:
    employee = make_user(db_session)
    task = make_task(db_session, project=make_project(db_session, manager=make_admin(db_session)))
    note = Notification(
        kind=NotificationKind.REMINDER,
        recipient_id=employee.id,
        task_id=task.id,
        dedupe_key="reminder:task:x",
        status=NotificationStatus.SENT,
        created_at=NOW,
    )
    db_session.add(note)
    db_session.flush()

    db_session.execute(text("DELETE FROM tasks WHERE id = :id"), {"id": task.id})
    db_session.expire_all()

    assert db_session.get(Notification, note.id).task_id is None


# the in-app inbox


def bell(recipient: User, key: str | None) -> UserNotification:
    return UserNotification(
        kind=UserNotificationKind.TASK_ASSIGNED,
        recipient_id=recipient.id,
        text="Something happened",
        dedupe_key=key,
        created_at=NOW,
    )


def test_an_inbox_dedupe_key_is_unique_when_set(db_session: Session) -> None:
    employee = make_user(db_session)
    db_session.add_all([bell(employee, None), bell(employee, None), bell(employee, "k")])
    db_session.flush()  # rows without a key never clash

    expect_rejected(db_session, bell(employee, "k"))


def test_an_inbox_row_needs_a_known_kind(db_session: Session) -> None:
    employee = make_user(db_session)

    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.execute(
            text(
                "INSERT INTO user_notifications (kind, recipient_id, text, created_at) "
                "VALUES ('gossip', :id, 'x', now())"
            ),
            {"id": employee.id},
        )
