"""Join the notifications (M11) and board (M12) branches; the schema itself doesn't change.

Both started from the project archive. They touch different tables (M11 the inbox and comments, M12
`tasks`), so it doesn't matter which one a database applied first.

Revision ID: c5d92e7a1f46
Revises: a94c3e5d7b12, e4a8d25c9b13
Create Date: 2026-12-31
"""

from collections.abc import Sequence

revision: str = "c5d92e7a1f46"
down_revision: tuple[str, ...] = ("a94c3e5d7b12", "e4a8d25c9b13")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
