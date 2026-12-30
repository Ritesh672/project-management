"""Projects: one manager, many tasks, any number of AI plans."""

from datetime import date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    ColumnElement,
    Date,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    and_,
    func,
)
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import QUIET_PROJECT_STATUSES, ProjectStatus, text_enum
from app.models.mixins import TimestampMixin

if TYPE_CHECKING:
    from app.models.task import Task
    from app.models.user import User


class Project(TimestampMixin, Base):
    """A piece of work with a start date, a deadline and a manager (an admin)."""

    __tablename__ = "projects"
    __table_args__ = (
        CheckConstraint("deadline >= start_date", name="deadline_after_start"),
        CheckConstraint(
            "(status = 'paused') = (paused_at IS NOT NULL)", name="paused_at_matches_status"
        ),
        CheckConstraint(
            "(archived_at IS NULL) = (archived_by_id IS NULL)", name="archived_together"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str | None] = mapped_column(Text)
    manager_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    status: Mapped[ProjectStatus] = mapped_column(
        text_enum(ProjectStatus, "status"), default=ProjectStatus.ACTIVE
    )
    start_date: Mapped[date] = mapped_column(Date)
    deadline: Mapped[date] = mapped_column(Date)
    paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Archiving is a flag beside the status, so restoring gives back exactly the state it had.
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    archived_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )

    manager: Mapped["User"] = relationship(foreign_keys=[manager_id])
    archived_by: Mapped["User | None"] = relationship(foreign_keys=[archived_by_id])
    tasks: Mapped[list["Task"]] = relationship(
        back_populates="project", cascade="all, delete-orphan", passive_deletes=True
    )

    @hybrid_property
    def archived(self) -> bool:
        """Put away by an admin: read-only for everyone, gone for employees, left out of every
        count and list until restored. Works on a loaded project and inside a query."""
        return self.archived_at is not None

    @archived.inplace.expression
    @classmethod
    def _archived_expression(cls) -> ColumnElement[bool]:
        return cls.archived_at.is_not(None)

    @hybrid_property
    def ongoing(self) -> bool:
        """Not archived, and neither paused nor completed: only an ongoing project's work is
        late, counts toward this week's hours and attention, gets emails and can be changed by
        employees. Works on a loaded project and inside a query (`Project.ongoing`)."""
        return not self.archived and self.status not in QUIET_PROJECT_STATUSES

    @ongoing.inplace.expression
    @classmethod
    def _ongoing_expression(cls) -> ColumnElement[bool]:
        return and_(cls.archived_at.is_(None), cls.status.not_in(QUIET_PROJECT_STATUSES))


# Unique ignoring case: "Website" and "website" are the same project to a person.
Index("uq_projects_name_lower", func.lower(Project.name), unique=True)
