"""Attachments: the images and PDFs people add to a task or a project."""

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import FileType, text_enum
from app.models.user import User

FILENAME_CHARS = 255


class Attachment(Base):
    """One file, never edited. Its bytes are in the uploads folder, named by `storage_key`
    (`app/core/storage.py`); `filename` is only shown to people."""

    __tablename__ = "attachments"
    __table_args__ = (
        CheckConstraint("size_bytes > 0", name="size_positive"),
        Index("ix_attachments_project_task", "project_id", "task_id"),  # a project's own files
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # Always set, so deleting a project finds its tasks' files too. The service takes it from the
    # task, so the two always agree.
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    task_id: Mapped[int | None] = mapped_column(
        ForeignKey("tasks.id", ondelete="CASCADE"), index=True
    )
    filename: Mapped[str] = mapped_column(String(FILENAME_CHARS))
    # What the bytes are, not what the browser said.
    content_type: Mapped[FileType] = mapped_column(text_enum(FileType, "content_type"))
    size_bytes: Mapped[int]
    storage_key: Mapped[str] = mapped_column(String(32), unique=True)
    uploaded_by_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # from the Clock

    uploaded_by: Mapped[User] = relationship()
