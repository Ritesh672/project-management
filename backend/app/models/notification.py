"""The email outbox and log: one row per thing to tell one person."""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.enums import NotificationKind, NotificationStatus, text_enum
from app.models.mixins import TimestampMixin

LIVE = "status IN ('queued', 'sent')"  # rows whose dedupe key is taken


class Notification(TimestampMixin, Base):
    """An email the app has decided to send, and what became of it.

    Whoever decides an email is due inserts a row in the same transaction as the change that
    causes it; the worker's sender sends it (docs/ARCHITECTURE.md, *Email*). `dedupe_key` names
    the event (`reminder:task:42:2027-01-15:7`) and is unique among queued and sent rows, so a job
    run twice queues it once, while a row that was skipped or failed lets the next run decide again.
    """

    __tablename__ = "notifications"
    __table_args__ = (
        Index(
            "uq_notifications_dedupe_key_live",
            "dedupe_key",
            unique=True,
            postgresql_where=text(LIVE),
        ),
        Index(
            "ix_notifications_due",
            "next_attempt_at",
            postgresql_where=text("status = 'queued'"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[NotificationKind] = mapped_column(text_enum(NotificationKind, "kind"))
    recipient_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    task_id: Mapped[int | None] = mapped_column(ForeignKey("tasks.id", ondelete="SET NULL"))
    issue_id: Mapped[int | None] = mapped_column(ForeignKey("issues.id", ondelete="SET NULL"))
    dedupe_key: Mapped[str] = mapped_column(String(200))
    status: Mapped[NotificationStatus] = mapped_column(text_enum(NotificationStatus, "status"))
    attempts: Mapped[int] = mapped_column(default=0, server_default="0")
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(
        Text
    )  # the server's reply or the reason, never the email
    message_id: Mapped[str | None] = mapped_column(String(250))  # rows sent in one email share it
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # From the Clock, not the database: "already had today's follow-up" is decided on it.
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
