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

    manager: Mapped["User"] = relationship()
    tasks: Mapped[list["Task"]] = relationship(
        back_populates="project", cascade="all, delete-orphan", passive_deletes=True
    )

    @hybrid_property
    def ongoing(self) -> bool:
        """Neither paused nor completed: only an ongoing project's work is late, counts toward
        this week's hours and attention, gets emails and can be changed by employees. Works on
        a loaded project and inside a query (`Project.ongoing`)."""
        return self.status not in QUIET_PROJECT_STATUSES

    @ongoing.inplace.expression
    @classmethod
    def _ongoing_expression(cls) -> ColumnElement[bool]:
        return cls.status.not_in(QUIET_PROJECT_STATUSES)


# Unique ignoring case: "Website" and "website" are the same project to a person.
Index("uq_projects_name_lower", func.lower(Project.name), unique=True)
