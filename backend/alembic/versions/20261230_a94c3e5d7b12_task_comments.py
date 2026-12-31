"""Task comments, the inbox kind for a mention, and inbox indexes for deletions.

Deleting a task or project sets the inbox's links to it to null, which without an index on each
link reads the whole inbox.

Revision ID: a94c3e5d7b12
Revises: e2b84d6f1c07
Create Date: 2026-12-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a94c3e5d7b12"
down_revision: str | None = "e2b84d6f1c07"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BEFORE = (
    "kind IN ('task_assigned', 'status_changed', 'task_blocked', 'due_soon', 'overdue', "
    "'late_untouched')"
)
AFTER = (
    "kind IN ('task_assigned', 'status_changed', 'task_blocked', 'due_soon', 'overdue', "
    "'late_untouched', 'mentioned')"
)


def _replace_check(condition: str) -> None:
    name = op.f("ck_user_notifications_kind")
    op.drop_constraint(name, "user_notifications", type_="check")
    op.create_check_constraint(name, "user_notifications", condition)


def upgrade() -> None:
    op.create_table(
        "comments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("task_id", sa.Integer(), nullable=False),
        sa.Column("author_id", sa.Integer(), nullable=False),
        sa.Column("body", sa.String(length=2000), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["task_id"], ["tasks.id"], name=op.f("fk_comments_task_id_tasks"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["author_id"],
            ["users.id"],
            name=op.f("fk_comments_author_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_comments")),
    )
    op.create_index("ix_comments_task_created", "comments", ["task_id", "created_at"])
    op.create_index(op.f("ix_user_notifications_project_id"), "user_notifications", ["project_id"])
    op.create_index(op.f("ix_user_notifications_task_id"), "user_notifications", ["task_id"])
    _replace_check(AFTER)


def downgrade() -> None:
    # The older schema has no name for a mention, so those rows go, as the comments do.
    op.execute(f"DELETE FROM user_notifications WHERE NOT ({BEFORE})")
    _replace_check(BEFORE)
    op.drop_index(op.f("ix_user_notifications_task_id"), table_name="user_notifications")
    op.drop_index(op.f("ix_user_notifications_project_id"), table_name="user_notifications")
    op.drop_index("ix_comments_task_created", table_name="comments")
    op.drop_table("comments")
