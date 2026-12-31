"""The board's migrations, and their merges with the inbox's (M11) and the issues' (M13), with rows
there, both ways.

PostgreSQL can roll back a schema change, so each test migrates this session's own schema inside a
transaction and leaves it as it was.
"""

from collections.abc import Callable, Iterator

import pytest
from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import Connection, Engine, inspect, text
from sqlalchemy.exc import IntegrityError

from tests.conftest import alembic_config

BEFORE_BOARD = "40e164d2dbde"
REVIEW_STATUS = "b61f0c7a2e94"
TASK_POSITION = "e4a8d25c9b13"
TASK_COMMENTS = "a94c3e5d7b12"  # the last of M11's, a branch from the same parent
INBOX_AND_BOARD = "c5d92e7a1f46"  # those two, merged
ISSUES = "c5d8a1f37e60"  # M13's, a branch from M11's last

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


def test_the_migrations_load_outside_a_run_and_have_one_head() -> None:
    """As `alembic heads`, `history` and `merge` load them: `op` works only inside a migration."""
    assert len(ScriptDirectory.from_config(alembic_config()).get_heads()) == 1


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


# the merge with M11's branch


def add_comment_and_mention(connection: Connection, task_id: int) -> None:
    row = {"task": task_id, "author": connection.scalar(text("SELECT min(id) FROM users"))}
    connection.execute(
        text(
            "INSERT INTO comments (task_id, author_id, body, created_at)"
            " VALUES (:task, :author, 'Hello', now())"
        ),
        row,
    )
    connection.execute(
        text(
            "INSERT INTO user_notifications (recipient_id, kind, task_id, text, created_at)"
            " VALUES (:author, 'mentioned', :task, 'Mentioned you', now())"
        ),
        row,
    )


@pytest.mark.parametrize("first", [TASK_COMMENTS, TASK_POSITION], ids=["inbox", "board"])
def test_a_database_that_had_either_branch_first_gets_the_other(
    connection: Connection, migrate: Migrate, first: str
) -> None:
    migrate("downgrade", BEFORE_BOARD)
    task = add_task(connection, add_project(connection, "board"), "in_progress")

    migrate("upgrade", first)
    migrate("upgrade", "head")

    assert statuses(connection) == {task: "in_progress"}
    assert connection.scalar(text("SELECT position FROM tasks")) == 1
    connection.execute(text("UPDATE tasks SET status = 'review'"))
    add_comment_and_mention(connection, task)


def test_both_milestones_go_back_and_forward_together_with_rows_of_each(
    connection: Connection, migrate: Migrate
) -> None:
    migrate("downgrade", BEFORE_BOARD)
    task = add_task(connection, add_project(connection, "board"), "todo")
    migrate("upgrade", "head")
    connection.execute(text("UPDATE tasks SET status = 'review'"))
    add_comment_and_mention(connection, task)

    migrate("downgrade", BEFORE_BOARD)
    assert statuses(connection) == {task: "in_progress"}

    migrate("upgrade", "head")
    assert statuses(connection) == {task: "in_progress"}
    assert connection.scalar(text("SELECT position FROM tasks")) == 1
    for table in ("comments", "user_notifications"):  # the older schema had nowhere for them
        assert connection.scalar(text(f"SELECT count(*) FROM {table}")) == 0


# the merge with M13's branch


def add_issue(connection: Connection, project_id: int, task_id: int) -> int:
    """An open issue about the task, with an event, a comment and a bell of its own."""
    row = {"project": project_id, "task": task_id}
    row["person"] = connection.scalar(text("SELECT min(id) FROM users"))
    row["issue"] = connection.scalar(
        text(
            "INSERT INTO issues (project_id, task_id, title, reporter_id, severity, status)"
            " VALUES (:project, :task, 'Broken', :person, 'high', 'open') RETURNING id"
        ),
        row,
    )
    for statement in (
        "INSERT INTO issue_events (issue_id, actor_id, kind, created_at)"
        " VALUES (:issue, :person, 'created', now())",
        "INSERT INTO comments (issue_id, author_id, body, created_at)"
        " VALUES (:issue, :person, 'On the issue', now())",
        "INSERT INTO user_notifications (recipient_id, kind, issue_id, text, created_at)"
        " VALUES (:person, 'issue_raised', :issue, 'Raised', now())",
    ):
        connection.execute(text(statement), row)
    return row["issue"]


@pytest.mark.parametrize("first", [ISSUES, INBOX_AND_BOARD], ids=["issues", "board"])
def test_a_database_that_had_the_issues_or_the_board_first_gets_the_other(
    connection: Connection, migrate: Migrate, first: str
) -> None:
    migrate("downgrade", BEFORE_BOARD)
    project = add_project(connection, "both")
    task = add_task(connection, project, "in_progress")
    migrate("upgrade", first)
    if first == ISSUES:
        add_issue(connection, project, task)
    else:
        connection.execute(text("UPDATE tasks SET status = 'review'"))
    add_comment_and_mention(connection, task)

    migrate("upgrade", "head")

    if first == ISSUES:  # its rows are still there, and the task has its place
        assert connection.scalar(text("SELECT task_id FROM issues")) == task
        assert connection.scalar(text("SELECT count(*) FROM comments")) == 2
        assert statuses(connection) == {task: "in_progress"}
    else:
        assert statuses(connection) == {task: "review"}
        add_issue(connection, project, task)
    assert connection.scalar(text("SELECT position FROM tasks")) == 1


def test_all_three_milestones_go_back_and_forward_together_with_rows_of_each(
    connection: Connection, migrate: Migrate
) -> None:
    migrate("downgrade", BEFORE_BOARD)
    project = add_project(connection, "both")
    task = add_task(connection, project, "todo")
    migrate("upgrade", "head")
    connection.execute(text("UPDATE tasks SET status = 'review'"))
    add_comment_and_mention(connection, task)
    add_issue(connection, project, task)

    migrate("downgrade", TASK_COMMENTS)  # undoes only what came after it: the board stays
    assert "issues" not in inspect(connection).get_table_names()
    assert statuses(connection) == {task: "review"}
    assert connection.scalars(text("SELECT body FROM comments")).all() == ["Hello"]
    assert connection.scalars(text("SELECT text FROM user_notifications")).all() == [
        "Mentioned you"
    ]

    migrate("downgrade", BEFORE_BOARD)
    assert statuses(connection) == {task: "in_progress"}

    migrate("upgrade", "head")
    assert statuses(connection) == {task: "in_progress"}
    assert connection.scalar(text("SELECT position FROM tasks")) == 1
    for table in ("comments", "user_notifications", "issues", "issue_events"):
        assert connection.scalar(text(f"SELECT count(*) FROM {table}")) == 0
    add_issue(connection, project, task)
