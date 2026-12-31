"""Tasks: the unit of work people are assigned and reminded about."""

from datetime import date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import TaskPriority, TaskSource, TaskStatus, text_enum
from app.models.mixins import TimestampMixin

if TYPE_CHECKING:
    from app.models.project import Project
    from app.models.user import User


class Task(TimestampMixin, Base):
    """One task in one project, with at most one assignee."""

    __tablename__ = "tasks"
    __table_args__ = (
        CheckConstraint("estimate_hours > 0 AND estimate_hours <= 80", name="estimate_range"),
        CheckConstraint(
            "(status = 'completed') = (completed_at IS NOT NULL)",
            name="completed_at_matches_status",
        ),
        # Common reads: a project's board, a person's open tasks, the 9:00 due-date job.
        Index("ix_tasks_project_status_position", "project_id", "status", "position"),
        Index("ix_tasks_assignee_status", "assignee_id", "status"),
        Index("ix_tasks_open_due_date", "due_date", postgresql_where=text("status <> 'completed'")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    assignee_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    job_role: Mapped[str | None] = mapped_column(String(80))
    status: Mapped[TaskStatus] = mapped_column(
        text_enum(TaskStatus, "status"), default=TaskStatus.TODO
    )
    # Place in its board column (project and status), from 1 at the top. Only the order counts:
    # a card that leaves makes a gap.
    position: Mapped[int]
    priority: Mapped[TaskPriority] = mapped_column(
        text_enum(TaskPriority, "priority"), default=TaskPriority.MEDIUM
    )
    estimate_hours: Mapped[float] = mapped_column(Numeric(4, 1, asdecimal=False), default=4)
    due_date: Mapped[date | None] = mapped_column(Date)
    blocked_reason: Mapped[str | None] = mapped_column(String(200))
    source: Mapped[TaskSource] = mapped_column(
        text_enum(TaskSource, "source"), default=TaskSource.MANUAL
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_activity_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    project: Mapped["Project"] = relationship(back_populates="tasks")
    assignee: Mapped["User | None"] = relationship()
