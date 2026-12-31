"""Projects: what admins send and what the API returns."""

from datetime import date, datetime
from typing import Annotated

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationInfo,
    field_validator,
)

from app.models.enums import Health, ProjectStatus
from app.schemas.common import Id, SafeText, VisibleText, reject_null

ProjectName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=120),
    SafeText,
    VisibleText,
]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000), SafeText]
DEADLINE_RULE = "The deadline can't be before the start date."


def _blank_to_none(value: str | None) -> str | None:
    return value or None


class PersonRef(BaseModel):
    """Just enough of a person to show their name."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str


class ProjectStats(BaseModel):
    """Counts computed from the project's tasks when asked, never stored."""

    total_tasks: int
    todo: int
    in_progress: int
    review: int
    completed: int
    overdue: int
    progress_percent: int  # share of estimated hours that are completed


class ProjectRead(BaseModel):
    """A project with its manager and task counts."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: str | None
    status: ProjectStatus
    start_date: date
    deadline: date
    paused_at: datetime | None = Field(description="When it was paused; null unless paused")
    paused_on: date | None = Field(
        description="The team's date it was paused on, which resume moves dates from"
    )
    manager: PersonRef
    archived_at: datetime | None = Field(description="When it was archived; null unless archived")
    archived_by: PersonRef | None = Field(description="Who archived it; null unless archived")
    stats: ProjectStats
    health: Health = Field(description="Progress against time elapsed; see docs/ARCHITECTURE.md")
    time_elapsed_percent: int = Field(
        description="Share of start-to-deadline gone, from the server's date"
    )
    created_at: datetime
    updated_at: datetime


class ProjectCreate(BaseModel):
    """A new project. The manager defaults to the admin creating it."""

    name: ProjectName
    description: Description | None = None
    start_date: date
    deadline: date
    manager_id: Id | None = None

    _blank_description = field_validator("description")(_blank_to_none)

    @field_validator("deadline")
    @classmethod
    def _deadline_not_before_start(cls, deadline: date, info: ValidationInfo) -> date:
        """Checked on the deadline field so the error names it (start_date is validated first)."""
        start = info.data.get("start_date")
        if start is not None and deadline < start:
            raise ValueError(DEADLINE_RULE)
        return deadline


class ProjectResumed(BaseModel):
    """A resumed project, and how far its open due dates and deadline moved."""

    project: ProjectRead
    moved_working_days: int = Field(
        description="Working days from the day it was paused up to, not including, today"
    )
    moved_tasks: int = Field(description="Open tasks with a due date, each moved that far")


class ProjectUpdate(BaseModel):
    """Fields an admin may change; the status changes through pause, resume, complete and
    reopen."""

    name: ProjectName | None = None
    description: Description | None = None
    start_date: date | None = None
    deadline: date | None = None
    manager_id: Id | None = None

    _not_null = field_validator("name", "start_date", "deadline", "manager_id", mode="before")(
        reject_null
    )
    _blank_description = field_validator("description")(_blank_to_none)
