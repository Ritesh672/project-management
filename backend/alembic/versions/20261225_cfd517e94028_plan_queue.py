"""Plan queue: three ways into AI planning, progress, error codes, one open plan per project.

Revision ID: cfd517e94028
Revises: 4b544ffd19a9
Create Date: 2026-12-25 12:09:03.749888
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "cfd517e94028"
down_revision: str | None = "4b544ffd19a9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SOURCES = ("scope", "steps", "transcript")
ERRORS = ("invalid_answer", "ai_quota", "ai_unavailable", "worker_restarted", "internal_error")
OPEN = "status IN ('queued', 'running', 'ready')"


def _in(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{value}'" for value in values)


def upgrade() -> None:
    # The scope column becomes the input of any way in, and can be deleted after use.
    op.alter_column("ai_plans", "scope_text", new_column_name="input_text", nullable=True)
    op.add_column(
        "ai_plans",
        sa.Column("source", sa.String(length=20), server_default="scope", nullable=False),
    )
    op.alter_column("ai_plans", "source", server_default=None)
    op.create_check_constraint(
        op.f("ck_ai_plans_source"), "ai_plans", f"source IN ({_in(SOURCES)})"
    )
    op.add_column(
        "ai_plans", sa.Column("steps", postgresql.JSONB(astext_type=sa.Text()), nullable=True)
    )
    op.add_column("ai_plans", sa.Column("team_ids", sa.ARRAY(sa.Integer()), nullable=True))
    op.add_column("ai_plans", sa.Column("meeting_date", sa.Date(), nullable=True))
    op.add_column(
        "ai_plans", sa.Column("parts_done", sa.Integer(), server_default="0", nullable=False)
    )
    op.add_column(
        "ai_plans", sa.Column("parts_total", sa.Integer(), server_default="0", nullable=False)
    )

    # `error` held free text; it now holds one of a fixed list of codes, set exactly when failed.
    op.execute("UPDATE ai_plans SET error = NULL WHERE status <> 'failed'")
    op.execute(
        "UPDATE ai_plans SET error = 'internal_error' "
        f"WHERE status = 'failed' AND (error IS NULL OR error NOT IN ({_in(ERRORS)}))"
    )
    op.alter_column(
        "ai_plans",
        "error",
        existing_type=sa.Text(),
        type_=sa.String(length=20),
        existing_nullable=True,
    )
    op.create_check_constraint(op.f("ck_ai_plans_error"), "ai_plans", f"error IN ({_in(ERRORS)})")
    op.create_check_constraint(
        op.f("ck_ai_plans_failed_iff_error"),
        "ai_plans",
        "(status = 'failed') = (error IS NOT NULL)",
    )
    op.create_check_constraint(
        op.f("ck_ai_plans_steps_iff_steps_source"),
        "ai_plans",
        "(source = 'steps') = (steps IS NOT NULL)",
    )
    op.create_check_constraint(
        op.f("ck_ai_plans_meeting_date_iff_transcript"),
        "ai_plans",
        "(source = 'transcript') = (meeting_date IS NOT NULL)",
    )
    op.create_check_constraint(
        op.f("ck_ai_plans_parts_in_range"),
        "ai_plans",
        "0 <= parts_done AND parts_done <= parts_total",
    )

    # At most one open plan per project. No endpoint made plans before this, but keep the
    # newest open one per project if any exist, so the index can be built.
    op.execute(
        "UPDATE ai_plans SET status = 'failed', error = 'internal_error' "
        f"WHERE {OPEN} AND id NOT IN ("
        f"  SELECT max(id) FROM ai_plans WHERE {OPEN} GROUP BY project_id)"
    )
    op.create_index(
        "uq_ai_plans_one_open_plan",
        "ai_plans",
        ["project_id"],
        unique=True,
        postgresql_where=sa.text(OPEN),
    )


def downgrade() -> None:
    op.drop_index("uq_ai_plans_one_open_plan", table_name="ai_plans")
    for name in (
        "parts_in_range",
        "meeting_date_iff_transcript",
        "steps_iff_steps_source",
        "failed_iff_error",
        "error",
        "source",
    ):
        op.drop_constraint(op.f(f"ck_ai_plans_{name}"), "ai_plans", type_="check")
    op.alter_column(
        "ai_plans",
        "error",
        existing_type=sa.String(length=20),
        type_=sa.Text(),
        existing_nullable=True,
    )
    for column in ("parts_total", "parts_done", "meeting_date", "team_ids", "steps", "source"):
        op.drop_column("ai_plans", column)
    op.execute("UPDATE ai_plans SET input_text = '' WHERE input_text IS NULL")
    op.alter_column("ai_plans", "input_text", new_column_name="scope_text", nullable=False)
