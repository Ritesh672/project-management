"""Issues: problems raised in a project, and the record of what happened to each."""

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import IssueEventKind, IssueSeverity, IssueStatus, text_enum
from app.models.mixins import TimestampMixin

if TYPE_CHECKING:
    from app.models.project import Project
    from app.models.task import Task
    from app.models.user import User

VALUE_CHARS = 200  # the longest thing an event records: a task's title


class Issue(TimestampMixin, Base):
    """One problem in one project, raised by one person, with at most one assignee.

    It may be about a task of the same project (checked in the service) and outlives it: deleting
    the task only clears the link. Deleting the project deletes its issues.
    """

    __tablename__ = "issues"
    __table_args__ = (
        CheckConstraint(
            "(status = 'closed') = (closed_at IS NOT NULL)", name="closed_at_matches_status"
        ),
        # A closed issue may or may not have been resolved first.
        CheckConstraint(
            "status = 'closed' OR (status = 'resolved') = (resolved_at IS NOT NULL)",
            name="resolved_at_matches_status",
        ),
        Index("ix_issues_project_status", "project_id", "status"),
        Index("ix_issues_assignee_status", "assignee_id", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    # Indexed for deleting a task, which sets it to null.
    task_id: Mapped[int | None] = mapped_column(
        ForeignKey("tasks.id", ondelete="SET NULL"), index=True
    )
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    reporter_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    assignee_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    severity: Mapped[IssueSeverity] = mapped_column(text_enum(IssueSeverity, "severity"))
    status: Mapped[IssueStatus] = mapped_column(
        text_enum(IssueStatus, "status"), default=IssueStatus.OPEN
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    project: Mapped["Project"] = relationship()
    task: Mapped["Task | None"] = relationship()
    reporter: Mapped["User"] = relationship(foreign_keys=[reporter_id])
    assignee: Mapped["User | None"] = relationship(foreign_keys=[assignee_id])


class IssueEvent(Base):
    """One change to an issue: who, what and when. Never edited.

    The values are saved as they read then (a status, a severity, a person's name, a task's
    title), so the history survives renames and deletions.
    """

    __tablename__ = "issue_events"
    __table_args__ = (
        Index("ix_issue_events_issue_created", "issue_id", "created_at"),  # an issue's history
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    issue_id: Mapped[int] = mapped_column(ForeignKey("issues.id", ondelete="CASCADE"))
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    kind: Mapped[IssueEventKind] = mapped_column(text_enum(IssueEventKind, "kind"))
    from_value: Mapped[str | None] = mapped_column(String(VALUE_CHARS))
    to_value: Mapped[str | None] = mapped_column(String(VALUE_CHARS))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # from the Clock

    actor: Mapped["User"] = relationship()
