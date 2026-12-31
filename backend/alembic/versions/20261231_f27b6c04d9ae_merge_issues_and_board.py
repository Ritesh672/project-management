"""Join the issues (M13) and board (M12) branches; the schema itself doesn't change.

Both start from the comments and inbox (M11). They touch different tables (M12 `tasks`, M13 the
issues, comments and notifications), so it doesn't matter which one a database applied first.

Revision ID: f27b6c04d9ae
Revises: c5d8a1f37e60, c5d92e7a1f46
Create Date: 2026-12-31
"""

from collections.abc import Sequence

revision: str = "f27b6c04d9ae"
down_revision: tuple[str, ...] = ("c5d8a1f37e60", "c5d92e7a1f46")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
