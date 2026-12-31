"""Comments: what people say about a task, in place."""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.user import User

BODY_CHARS = 2_000


class Comment(Base):
    """One comment, never edited. The text stays as typed: whom it mentions is worked out once,
    when it is added, and saved only as the notifications it causes."""

    __tablename__ = "comments"
    __table_args__ = (
        Index("ix_comments_task_created", "task_id", "created_at"),  # a task's list
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"))
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    body: Mapped[str] = mapped_column(String(BODY_CHARS))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # from the Clock

    author: Mapped[User] = relationship()
