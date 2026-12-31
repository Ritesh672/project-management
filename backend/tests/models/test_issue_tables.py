"""The issue tables: what the database refuses, what a deletion takes, and the migration with
rows already there (every run also takes the empty schema up, down and up: tests/conftest.py)."""

from datetime import UTC, datetime

import pytest
from alembic import command
from sqlalchemy import Engine, delete, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Comment, Issue, IssueEvent, Project, Task, User
from app.models.enums import IssueEventKind, IssueSeverity, IssueStatus
from tests.conftest import alembic_config
from tests.factories import make_admin, make_issue, make_project, make_task, make_user

NOW = datetime(2027, 1, 11, tzinfo=UTC)
BEFORE = "a94c3e5d7b12"


@pytest.fixture()
def meera(db_session: Session) -> User:
    return make_admin(db_session)


@pytest.fixture()
def site(db_session: Session, meera: User) -> Project:
    return make_project(db_session, manager=meera)


@pytest.fixture()
def task(db_session: Session, site: Project) -> Task:
    return make_task(db_session, project=site)


@pytest.fixture()
def issue(db_session: Session, site: Project, meera: User, task: Task) -> Issue:
    return make_issue(db_session, project=site, reporter=meera, task=task)


def refused(session: Session, row: object) -> None:
    with pytest.raises(IntegrityError), session.begin_nested():
        session.add(row)
        session.flush()


# comments: exactly one of a task and an issue


@pytest.mark.parametrize(("on_task", "on_issue"), [(True, True), (False, False)])
def test_a_comment_is_on_exactly_one_thing(
    db_session: Session, task: Task, issue: Issue, meera: User, on_task: bool, on_issue: bool
) -> None:
    refused(
        db_session,
        Comment(
            task_id=task.id if on_task else None,
            issue_id=issue.id if on_issue else None,
            author_id=meera.id,
            body="Hello",
            created_at=NOW,
        ),
    )


def test_a_comment_can_be_on_a_task_or_an_issue(
    db_session: Session, task: Task, issue: Issue, meera: User
) -> None:
    for link in ({"task_id": task.id}, {"issue_id": issue.id}):
        db_session.add(Comment(**link, author_id=meera.id, body="Hello", created_at=NOW))
    db_session.flush()


# the times follow the status


@pytest.mark.parametrize(
    ("status", "resolved", "closed", "fine"),
    [
        (IssueStatus.OPEN, False, False, True),
        (IssueStatus.OPEN, True, False, False),
        (IssueStatus.OPEN, False, True, False),
        (IssueStatus.IN_PROGRESS, False, False, True),
        (IssueStatus.IN_PROGRESS, True, False, False),
        (IssueStatus.IN_PROGRESS, False, True, False),
        (IssueStatus.RESOLVED, True, False, True),
        (IssueStatus.RESOLVED, False, False, False),
        (IssueStatus.RESOLVED, True, True, False),
        (IssueStatus.CLOSED, True, True, True),
        (IssueStatus.CLOSED, False, True, True),  # closed without being resolved
        (IssueStatus.CLOSED, True, False, False),
        (IssueStatus.CLOSED, False, False, False),
    ],
)
def test_resolved_at_and_closed_at_match_the_status(
    db_session: Session,
    site: Project,
    meera: User,
    status: IssueStatus,
    resolved: bool,
    closed: bool,
    fine: bool,
) -> None:
    row = Issue(
        project_id=site.id,
        reporter_id=meera.id,
        title="Broken",
        severity=IssueSeverity.LOW,
        status=status,
        resolved_at=NOW if resolved else None,
        closed_at=NOW if closed else None,
    )
    if fine:
        db_session.add(row)
        db_session.flush()
    else:
        refused(db_session, row)


@pytest.mark.parametrize("column", ["severity", "status"])
def test_an_issue_needs_a_known_severity_and_status(
    db_session: Session, issue: Issue, column: str
) -> None:
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.execute(
            text(f"UPDATE issues SET {column} = 'odd' WHERE id = :id"), {"id": issue.id}
        )


# deletions


def test_an_issue_outlives_its_task_but_not_its_project(
    db_session: Session, site: Project, task: Task, issue: Issue, meera: User
) -> None:
    db_session.add(Comment(issue_id=issue.id, author_id=meera.id, body="Hello", created_at=NOW))
    db_session.add(
        IssueEvent(
            issue_id=issue.id, actor_id=meera.id, kind=IssueEventKind.CREATED, created_at=NOW
        )
    )
    db_session.flush()

    db_session.execute(delete(Task).where(Task.id == task.id))
    db_session.expire_all()
    assert issue.task_id is None

    db_session.execute(delete(Project).where(Project.id == site.id))
    for table in ("issues", "issue_events", "comments"):
        assert db_session.scalar(text(f"SELECT count(*) FROM {table}")) == 0


# the migration


def test_the_migration_goes_down_and_up_with_rows_present(engine: Engine) -> None:
    """In one transaction, rolled back: PostgreSQL's schema changes are transactional too."""
    config = alembic_config()
    with engine.connect() as connection:
        transaction = connection.begin()
        config.attributes["connection"] = connection
        try:
            with Session(connection, join_transaction_mode="create_savepoint") as session:
                meera = make_admin(session)
                asha = make_user(session)
                site = make_project(session, manager=meera)
                task = make_task(session, project=site, assignee=asha)
                issue = make_issue(session, project=site, reporter=asha, task=task)
                ids = {"p": asha.id, "t": task.id, "i": issue.id}
                session.commit()
            connection.execute(
                text(
                    "INSERT INTO comments (task_id, issue_id, author_id, body, created_at) VALUES "
                    "(:t, NULL, :p, 'on the task', now()), (NULL, :i, :p, 'on the issue', now())"
                ),
                ids,
            )
            connection.execute(
                text(
                    "INSERT INTO issue_events (issue_id, actor_id, kind, created_at) "
                    "VALUES (:i, :p, 'created', now())"
                ),
                ids,
            )
            connection.execute(
                text(
                    "INSERT INTO user_notifications "
                    "(recipient_id, kind, task_id, issue_id, text, created_at) VALUES "
                    "(:p, 'task_assigned', :t, NULL, 'task', now()), "
                    "(:p, 'mentioned', NULL, :i, 'mention', now()), "
                    "(:p, 'issue_raised', NULL, :i, 'raised', now()), "
                    "(:p, 'issue_assigned', NULL, :i, 'assigned', now()), "
                    "(:p, 'issue_status_changed', NULL, :i, 'moved', now())"
                ),
                ids,
            )
            connection.execute(
                text(
                    "INSERT INTO notifications "
                    "(recipient_id, kind, task_id, issue_id, dedupe_key, status, created_at) "
                    "VALUES (:p, 'reminder', :t, NULL, 'a', 'sent', now()), "
                    "(:p, 'issue_alert', NULL, :i, 'b', 'queued', now())"
                ),
                ids,
            )

            command.downgrade(config, BEFORE)

            def column(query: str) -> list[object]:
                return list(connection.scalars(text(query)))

            tables = inspect(connection).get_table_names()
            assert not {"issues", "issue_events"} & set(tables)
            assert column("SELECT body FROM comments") == ["on the task"]
            assert column("SELECT text FROM user_notifications ORDER BY id") == ["task", "mention"]
            assert column("SELECT kind FROM notifications") == ["reminder"]
            nullable = {
                c["name"]: c["nullable"] for c in inspect(connection).get_columns("comments")
            }
            assert nullable["task_id"] is False

            command.upgrade(config, "head")

            assert column("SELECT body FROM comments WHERE task_id IS NOT NULL") == ["on the task"]
            assert column("SELECT count(*) FROM issues") == [0]
            with pytest.raises(IntegrityError, match="one_subject"), connection.begin_nested():
                connection.execute(
                    text(
                        "INSERT INTO comments (author_id, body, created_at) VALUES (:p, 'x', now())"
                    ),
                    ids,
                )
        finally:
            transaction.rollback()
