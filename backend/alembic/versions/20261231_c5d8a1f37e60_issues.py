"""Issues and their history; comments on an issue; issues in the inbox and the email outbox.

`comments.task_id` becomes optional beside `issue_id`, and exactly one of the two is set.

Revision ID: c5d8a1f37e60
Revises: a94c3e5d7b12
Create Date: 2026-12-31
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c5d8a1f37e60"
down_revision: str | None = "a94c3e5d7b12"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

INBOX_BEFORE = (
    "kind IN ('task_assigned', 'status_changed', 'task_blocked', 'due_soon', 'overdue', "
    "'late_untouched', 'mentioned')"
)
INBOX_AFTER = (
    "kind IN ('task_assigned', 'status_changed', 'task_blocked', 'due_soon', 'overdue', "
    "'late_untouched', 'mentioned', 'issue_raised', 'issue_assigned', 'issue_status_changed')"
)
OUTBOX_BEFORE = "kind IN ('invite', 'reminder', 'escalation', 'blocked_alert', 'weekly_report')"
OUTBOX_AFTER = (
    "kind IN ('invite', 'reminder', 'escalation', 'blocked_alert', 'weekly_report', 'issue_alert')"
)


def _text_enum(name: str, *values: str) -> sa.Enum:
    return sa.Enum(*values, name=name, native_enum=False, create_constraint=True, length=20)


def _replace_kind_check(table: str, condition: str) -> None:
    name = op.f(f"ck_{table}_kind")
    op.drop_constraint(name, table, type_="check")
    op.create_check_constraint(name, table, condition)


def upgrade() -> None:
    op.create_table(
        "issues",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("task_id", sa.Integer(), nullable=True),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("reporter_id", sa.Integer(), nullable=False),
        sa.Column("assignee_id", sa.Integer(), nullable=True),
        sa.Column(
            "severity", _text_enum("severity", "critical", "high", "medium", "low"), nullable=False
        ),
        sa.Column(
            "status",
            _text_enum("status", "open", "in_progress", "resolved", "closed"),
            nullable=False,
        ),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(status = 'closed') = (closed_at IS NOT NULL)",
            name=op.f("ck_issues_closed_at_matches_status"),
        ),
        sa.CheckConstraint(
            "status = 'closed' OR (status = 'resolved') = (resolved_at IS NOT NULL)",
            name=op.f("ck_issues_resolved_at_matches_status"),
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_issues_project_id_projects"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["task_id"], ["tasks.id"], name=op.f("fk_issues_task_id_tasks"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["reporter_id"],
            ["users.id"],
            name=op.f("fk_issues_reporter_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["assignee_id"],
            ["users.id"],
            name=op.f("fk_issues_assignee_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_issues")),
    )
    op.create_index("ix_issues_project_status", "issues", ["project_id", "status"])
    op.create_index("ix_issues_assignee_status", "issues", ["assignee_id", "status"])
    op.create_index(op.f("ix_issues_task_id"), "issues", ["task_id"])

    op.create_table(
        "issue_events",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("issue_id", sa.Integer(), nullable=False),
        sa.Column("actor_id", sa.Integer(), nullable=False),
        sa.Column(
            "kind",
            _text_enum(
                "kind",
                "created",
                "edited",
                "linked",
                "severity_changed",
                "assigned",
                "status_changed",
                "reopened",
                "commented",
            ),
            nullable=False,
        ),
        sa.Column("from_value", sa.String(length=200), nullable=True),
        sa.Column("to_value", sa.String(length=200), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["issue_id"],
            ["issues.id"],
            name=op.f("fk_issue_events_issue_id_issues"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["actor_id"],
            ["users.id"],
            name=op.f("fk_issue_events_actor_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_issue_events")),
    )
    op.create_index("ix_issue_events_issue_created", "issue_events", ["issue_id", "created_at"])

    op.add_column("comments", sa.Column("issue_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        op.f("fk_comments_issue_id_issues"),
        "comments",
        "issues",
        ["issue_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.alter_column("comments", "task_id", nullable=True)
    op.create_check_constraint(
        op.f("ck_comments_one_subject"), "comments", "(task_id IS NULL) <> (issue_id IS NULL)"
    )
    op.create_index("ix_comments_issue_created", "comments", ["issue_id", "created_at"])

    for table in ("user_notifications", "notifications"):
        op.add_column(table, sa.Column("issue_id", sa.Integer(), nullable=True))
        op.create_foreign_key(
            op.f(f"fk_{table}_issue_id_issues"),
            table,
            "issues",
            ["issue_id"],
            ["id"],
            ondelete="SET NULL",
        )
    op.create_index(op.f("ix_user_notifications_issue_id"), "user_notifications", ["issue_id"])
    _replace_kind_check("user_notifications", INBOX_AFTER)
    _replace_kind_check("notifications", OUTBOX_AFTER)


def downgrade() -> None:
    # The older schema has no name for these events, so their rows go. A mention on an issue is
    # still a mention: it stays, without its link.
    op.execute(f"DELETE FROM notifications WHERE NOT ({OUTBOX_BEFORE})")
    op.execute(f"DELETE FROM user_notifications WHERE NOT ({INBOX_BEFORE})")
    _replace_kind_check("notifications", OUTBOX_BEFORE)
    _replace_kind_check("user_notifications", INBOX_BEFORE)
    op.drop_index(op.f("ix_user_notifications_issue_id"), table_name="user_notifications")
    op.drop_column("notifications", "issue_id")
    op.drop_column("user_notifications", "issue_id")

    # Nor a place for a comment on an issue.
    op.execute("DELETE FROM comments WHERE task_id IS NULL")
    op.drop_index("ix_comments_issue_created", table_name="comments")
    op.drop_constraint(op.f("ck_comments_one_subject"), "comments", type_="check")
    op.alter_column("comments", "task_id", nullable=False)
    op.drop_column("comments", "issue_id")

    op.drop_table("issue_events")
    op.drop_table("issues")
