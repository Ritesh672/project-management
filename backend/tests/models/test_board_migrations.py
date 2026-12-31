"""The board's migrations with tasks already in the database, both ways.

PostgreSQL can roll back a schema change, so each test migrates this session's own schema inside a
transaction and leaves it as it was.
"""

from collections.abc import Callable, Iterator

import pytest
from alembic import command
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import IntegrityError

from tests.conftest import alembic_config

BEFORE_BOARD = "40e164d2dbde"
REVIEW_STATUS = "b61f0c7a2e94"

Migrate = Callable[[str, str], None]


@pytest.fixture()
def connection(engine: Engine) -> Iterator[Connection]:
    with engine.connect() as connection:
        transaction = connection.begin()
        yield connection
        transaction.rollback()


@pytest.fixture()
def migrate(connection: Connection) -> Migrate:
    """Go `upgrade` or `downgrade` to a revision."""
    config = alembic_config()
    config.attributes["connection"] = connection
    return lambda direction, revision: getattr(command, direction)(config, revision)


def add_project(connection: Connection, name: str) -> int:
    manager = connection.scalar(
        text(
            "INSERT INTO users (name, email, role, weekly_capacity_hours, is_active)"
            " VALUES ('Meera', :email, 'admin', 40, true) RETURNING id"
        ),
        {"email": f"{name}@example.com"},
    )
    project = connection.scalar(
        text(
            "INSERT INTO projects (name, manager_id, status, start_date, deadline)"
            " VALUES (:name, :manager, 'active', '2027-01-04', '2027-02-26') RETURNING id"
        ),
        {"name": name, "manager": manager},
    )
    assert project is not None
    return project


def add_task(connection: Connection, project_id: int, status: str) -> int:
    task = connection.scalar(
        text(
            "INSERT INTO tasks"
            " (project_id, title, status, priority, estimate_hours, source, completed_at)"
            " VALUES (:project, 'T', :status, 'low', 1, 'manual',"
            " CASE WHEN :done THEN now() END) RETURNING id"
        ),
        {"project": project_id, "status": status, "done": status == "completed"},
    )
    assert task is not None
    return task


def statuses(connection: Connection) -> dict[int, str]:
    rows = connection.execute(text("SELECT id, status FROM tasks"))
    return {row.id: row.status for row in rows}


def test_review_is_accepted_after_the_upgrade_and_refused_before(
    connection: Connection, migrate: Migrate
) -> None:
    migrate("downgrade", BEFORE_BOARD)
    project = add_project(connection, "board")
    kept = {add_task(connection, project, s): s for s in ("todo", "in_progress", "completed")}
    with pytest.raises(IntegrityError, match="ck_tasks_status"), connection.begin_nested():
        add_task(connection, project, "review")

    migrate("upgrade", REVIEW_STATUS)

    assert statuses(connection) == kept
    add_task(connection, project, "review")
    with pytest.raises(IntegrityError, match="ck_tasks_status"), connection.begin_nested():
        add_task(connection, project, "blocked")


def test_going_back_puts_review_tasks_in_progress(connection: Connection, migrate: Migrate) -> None:
    """The nearest earlier status: still open, with no completion time to invent."""
    migrate("downgrade", REVIEW_STATUS)
    project = add_project(connection, "board")
    waiting = add_task(connection, project, "review")
    done = add_task(connection, project, "completed")

    migrate("downgrade", BEFORE_BOARD)

    assert statuses(connection) == {waiting: "in_progress", done: "completed"}
    with pytest.raises(IntegrityError, match="ck_tasks_status"), connection.begin_nested():
        add_task(connection, project, "review")
