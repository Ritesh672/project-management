"""AI plan requests: also the worker's job queue."""

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    ARRAY,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.enums import PlanError, PlanSource, PlanStatus, text_enum
from app.models.mixins import TimestampMixin

# Plans that still hold a project's slot: a second one would spend the free AI quota twice.
OPEN_STATUSES = (PlanStatus.QUEUED, PlanStatus.RUNNING, PlanStatus.READY)
_OPEN = "status IN ({})".format(", ".join(f"'{status.value}'" for status in OPEN_STATUSES))


class AIPlan(TimestampMixin, Base):
    """One request to draft tasks for a project (from a scope, given steps or a meeting)."""

    __tablename__ = "ai_plans"
    __table_args__ = (
        Index("ix_ai_plans_status", "status"),
        Index(
            "uq_ai_plans_one_open_plan",
            "project_id",
            unique=True,
            postgresql_where=text(_OPEN),
        ),
        CheckConstraint("(status = 'failed') = (error IS NOT NULL)", name="failed_iff_error"),
        CheckConstraint("(source = 'steps') = (steps IS NOT NULL)", name="steps_iff_steps_source"),
        CheckConstraint(
            "(source = 'transcript') = (meeting_date IS NOT NULL)",
            name="meeting_date_iff_transcript",
        ),
        CheckConstraint("0 <= parts_done AND parts_done <= parts_total", name="parts_in_range"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    requested_by_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    status: Mapped[PlanStatus] = mapped_column(
        text_enum(PlanStatus, "status"), default=PlanStatus.QUEUED
    )
    source: Mapped[PlanSource] = mapped_column(text_enum(PlanSource, "source"))
    # The scope or the normalised transcript. Deleted (NULL) once the plan is applied or
    # discarded, or 7 days after it was made; quotes in `result` stay.
    input_text: Mapped[str | None] = mapped_column(Text)
    # none_as_null: Python None is SQL NULL, not JSON null, so the CHECKs see a missing value.
    steps: Mapped[list[str] | None] = mapped_column(JSONB(none_as_null=True))  # admin's, in order
    team_ids: Mapped[list[int] | None] = mapped_column(ARRAY(Integer))  # None: every employee
    meeting_date: Mapped[date | None] = mapped_column(Date)
    parts_done: Mapped[int] = mapped_column(default=0, server_default="0")
    parts_total: Mapped[int] = mapped_column(default=0, server_default="0")
    model: Mapped[str | None] = mapped_column(String(100))  # every model that answered
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    error: Mapped[PlanError | None] = mapped_column(text_enum(PlanError, "error"))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
