"""In-app inbox: the kinds the 9:00 job and a blocked flag write.

Revision ID: e2b84d6f1c07
Revises: 7c1f0a9d53be
Create Date: 2026-12-30
"""

from collections.abc import Sequence

from alembic import op

revision: str = "e2b84d6f1c07"
down_revision: str | None = "7c1f0a9d53be"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BEFORE = "kind IN ('task_assigned', 'status_changed')"
AFTER = (
    "kind IN ('task_assigned', 'status_changed', 'task_blocked', 'due_soon', 'overdue', "
    "'late_untouched')"
)


def _replace_check(condition: str) -> None:
    name = op.f("ck_user_notifications_kind")
    op.drop_constraint(name, "user_notifications", type_="check")
    op.create_check_constraint(name, "user_notifications", condition)


def upgrade() -> None:
    _replace_check(AFTER)


def downgrade() -> None:
    # The older schema has no name for these events, so their history goes.
    op.execute(f"DELETE FROM user_notifications WHERE NOT ({BEFORE})")
    _replace_check(BEFORE)
