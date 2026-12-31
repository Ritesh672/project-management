"""Issues: requests and responses."""

from datetime import datetime
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.enums import IssueEventKind, IssueSeverity, IssueStatus
from app.schemas.common import MAX_ID, Id, reject_null
from app.schemas.projects import PersonRef
from app.schemas.tasks import ProjectRef, TaskDescription, Title


def _blank_to_none(value: str | None) -> str | None:
    return value or None


class TaskRef(BaseModel):
    """Just enough of a task to show and link it."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str


class IssueRead(BaseModel):
    """An issue as the API shows it."""

    id: int
    project: ProjectRef
    task: TaskRef | None = Field(description="The task it is about, if any")
    title: str
    description: str | None
    reporter: PersonRef
    assignee: PersonRef | None
    severity: IssueSeverity
    status: IssueStatus
    next_statuses: list[IssueStatus] = Field(
        description="Where it can move from here, for whoever may move it"
    )
    resolved_at: datetime | None = Field(description="Kept once closed; cleared by reopening")
    closed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class IssueEventRead(BaseModel):
    """One line of an issue's history. The values are as they read then: a status or severity, a
    person's name, or a task's title; null for none, and for kinds that have no value."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: IssueEventKind
    actor: PersonRef
    from_value: str | None
    to_value: str | None
    created_at: datetime


class IssueCreate(BaseModel):
    """A new issue in a project. Only admins may send `assignee_id`."""

    title: Title
    description: TaskDescription | None = None
    severity: IssueSeverity = IssueSeverity.MEDIUM
    task_id: Id | None = None
    assignee_id: Id | None = None

    _blank_description = field_validator("description")(_blank_to_none)


class IssueUpdate(BaseModel):
    """Partial update. Admins may send any field; the reporter `title`, `description` and
    `task_id`. The status changes through its own endpoint.

    Sending `task_id: null` removes the link, `assignee_id: null` leaves the issue with nobody.
    """

    title: Title | None = None
    description: TaskDescription | None = None
    severity: IssueSeverity | None = None
    task_id: Id | None = None
    assignee_id: Id | None = None

    _not_null = field_validator("title", "severity", mode="before")(reject_null)
    _blank_description = field_validator("description")(_blank_to_none)


class IssueStatusChange(BaseModel):
    """Where to move an issue; only the statuses in its `next_statuses` are allowed."""

    status: IssueStatus


class IssueQuery(BaseModel):
    """Filters and paging for a project's issues; filters combine with AND."""

    status: list[IssueStatus] = Field(default_factory=list, description="Repeat for several")
    severity: list[IssueSeverity] = Field(default_factory=list, description="Repeat for several")
    assignee_id: Id | None = None
    unassigned: bool = False
    limit: int = Field(default=50, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=MAX_ID)

    @model_validator(mode="after")
    def _assignee_filters_exclude_each_other(self) -> Self:
        if self.unassigned and self.assignee_id is not None:
            raise ValueError("Use either assignee_id or unassigned=true, not both.")
        return self
