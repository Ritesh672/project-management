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
TASK_POSITION = "e4a8d25c9b13"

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


def test_existing_tasks_are_placed_in_id_order_per_project_and_column(
    connection: Connection, migrate: Migrate
) -> None:
    migrate("downgrade", REVIEW_STATUS)
    one, two = add_project(connection, "one"), add_project(connection, "two")
    first = add_task(connection, one, "todo")
    other_project = add_task(connection, two, "todo")
    doing = add_task(connection, one, "in_progress")
    second = add_task(connection, one, "todo")
    waiting = add_task(connection, one, "review")
    third = add_task(connection, one, "todo")
    edited = connection.scalar(text("SELECT max(updated_at) FROM tasks"))

    migrate("upgrade", TASK_POSITION)

    rows = connection.execute(text("SELECT id, position FROM tasks"))
    assert {row.id: row.position for row in rows} == {
        first: 1,
        second: 2,
        third: 3,
        doing: 1,
        waiting: 1,
        other_project: 1,
    }
    assert connection.scalar(text("SELECT max(updated_at) FROM tasks")) == edited


def test_the_whole_milestone_goes_back_with_tasks_on_the_board(
    connection: Connection, migrate: Migrate
) -> None:
    migrate("downgrade", TASK_POSITION)
    project = add_project(connection, "board")
    waiting = connection.scalar(
        text(
            "INSERT INTO tasks (project_id, title, status, priority, estimate_hours, source,"
            " position) VALUES (:p, 'T', 'review', 'low', 1, 'manual', 1) RETURNING id"
        ),
        {"p": project},
    )

    migrate("downgrade", BEFORE_BOARD)
    assert statuses(connection) == {waiting: "in_progress"}

    migrate("upgrade", TASK_POSITION)
    assert connection.scalar(text("SELECT position FROM tasks")) == 1
