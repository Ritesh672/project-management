"""The in-app inbox: one row per thing the app tells one person (the bell)."""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import UserNotificationKind, text_enum
from app.models.user import User

TEXT_CHARS = 500  # the longest names (100), title (200) and project (120) fit whole


class UserNotification(Base):
    """What one person was told, and when they read it. Not an email: those are `Notification`.

    `text` is saved when the event happens, so the history reads the same after a rename or a
    deletion. `dedupe_key` is set only by scheduled work, which may run again for the same event.
    """

    __tablename__ = "user_notifications"
    __table_args__ = (
        # The unread count (every 30 seconds per open tab) and the unread list, newest first.
        Index("ix_user_notifications_inbox", "recipient_id", "read_at", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    recipient_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    kind: Mapped[UserNotificationKind] = mapped_column(text_enum(UserNotificationKind, "kind"))
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    # Indexed for deletions, which set these to null.
    project_id: Mapped[int | None] = mapped_column(
        ForeignKey("projects.id", ondelete="SET NULL"), index=True
    )
    task_id: Mapped[int | None] = mapped_column(
        ForeignKey("tasks.id", ondelete="SET NULL"), index=True
    )
    issue_id: Mapped[int | None] = mapped_column(
        ForeignKey("issues.id", ondelete="SET NULL"), index=True
    )
    text: Mapped[str] = mapped_column(String(TEXT_CHARS))
    dedupe_key: Mapped[str | None] = mapped_column(String(200), unique=True)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # From the Clock, not the database, like the email outbox's.
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    actor: Mapped[User | None] = relationship(foreign_keys=[actor_id])
