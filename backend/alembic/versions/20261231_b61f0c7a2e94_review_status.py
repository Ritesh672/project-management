"""Review: a fourth task status, between in progress and completed.

Revision ID: b61f0c7a2e94
Revises: 40e164d2dbde
Create Date: 2026-12-31
"""

from collections.abc import Sequence

from alembic import op

revision: str = "b61f0c7a2e94"
down_revision: str | None = "40e164d2dbde"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Autogenerate doesn't see CHECK constraints: written by hand.
STATUS_CHECK = "ck_tasks_status"


def upgrade() -> None:
    op.drop_constraint(op.f(STATUS_CHECK), "tasks", type_="check")
    op.create_check_constraint(
        op.f(STATUS_CHECK), "tasks", "status IN ('todo', 'in_progress', 'review', 'completed')"
    )


def downgrade() -> None:
    op.drop_constraint(op.f(STATUS_CHECK), "tasks", type_="check")
    # Back to the nearest earlier status: a task in review is open work, never completed.
    op.execute("UPDATE tasks SET status = 'in_progress' WHERE status = 'review'")
    op.create_check_constraint(
        op.f(STATUS_CHECK), "tasks", "status IN ('todo', 'in_progress', 'completed')"
    )
