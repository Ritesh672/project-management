"""Email outbox: notifications become the queue as well as the log.

Queued and skipped statuses, attempts and the next try, the Message-ID that groups rows sent in
one email, a dedupe key that is unique only among queued and sent rows (so a skipped or failed
follow-up can be decided again), an index for the sender, and created_at taken from the app's
Clock instead of the database's.

Revision ID: c3aa2374da03
Revises: cfd517e94028
Create Date: 2026-12-25 18:38:11.512947
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c3aa2374da03"
down_revision: str | None = "cfd517e94028"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

LIVE = "status IN ('queued', 'sent')"


def upgrade() -> None:
    op.drop_constraint(op.f("ck_notifications_status"), "notifications", type_="check")
    op.create_check_constraint(
        op.f("ck_notifications_status"),
        "notifications",
        "status IN ('queued', 'sent', 'failed', 'skipped')",
    )
    op.add_column(
        "notifications", sa.Column("attempts", sa.Integer(), server_default="0", nullable=False)
    )
    op.add_column(
        "notifications", sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("notifications", sa.Column("message_id", sa.String(length=250), nullable=True))
    op.alter_column("notifications", "created_at", server_default=None)
    op.drop_constraint(op.f("uq_notifications_dedupe_key"), "notifications", type_="unique")
    op.create_index(
        "uq_notifications_dedupe_key_live",
        "notifications",
        ["dedupe_key"],
        unique=True,
        postgresql_where=sa.text(LIVE),
    )
    op.create_index(
        "ix_notifications_due",
        "notifications",
        ["next_attempt_at"],
        unique=False,
        postgresql_where=sa.text("status = 'queued'"),
    )


def downgrade() -> None:
    op.drop_index(
        "ix_notifications_due",
        table_name="notifications",
        postgresql_where=sa.text("status = 'queued'"),
    )
    op.drop_index(
        "uq_notifications_dedupe_key_live",
        table_name="notifications",
        postgresql_where=sa.text(LIVE),
    )
    # Before M6 a key was unique across every row, and only sent and failed existed: keep the
    # newest row of each key, and record what never went out as failed.
    op.execute(
        "DELETE FROM notifications a USING notifications b "
        "WHERE a.dedupe_key = b.dedupe_key AND a.id < b.id"
    )
    op.execute("UPDATE notifications SET status = 'failed' WHERE status IN ('queued', 'skipped')")
    op.create_unique_constraint(
        op.f("uq_notifications_dedupe_key"), "notifications", ["dedupe_key"]
    )
    op.alter_column("notifications", "created_at", server_default=sa.text("now()"))
    op.drop_column("notifications", "message_id")
    op.drop_column("notifications", "next_attempt_at")
    op.drop_column("notifications", "attempts")
    op.drop_constraint(op.f("ck_notifications_status"), "notifications", type_="check")
    op.create_check_constraint(
        op.f("ck_notifications_status"), "notifications", "status IN ('sent', 'failed')"
    )
