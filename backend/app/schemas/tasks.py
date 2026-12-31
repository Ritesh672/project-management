"""Tasks: requests, responses and the one query object used by every task list."""

from datetime import date, datetime
from enum import StrEnum
from typing import Annotated, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    Field,
    StringConstraints,
    ValidationInfo,
    field_validator,
    model_validator,
)

from app.models.enums import ProjectStatus, TaskPriority, TaskSource, TaskStatus
from app.schemas.common import MAX_ID, Id, JobRole, SafeText, VisibleText, clean_search, reject_null
from app.schemas.projects import PersonRef

Title = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
    SafeText,
    VisibleText,
]
TaskDescription = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=5000), SafeText
]
BlockedReason = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
    SafeText,
    VisibleText,
]
# Half-hour steps from 0.5 to 80, which the column (one decimal place) stores exactly.
Estimate = Annotated[
    float, Field(ge=0.5, le=80, multiple_of=0.5, description="Estimated hours, 0.5 to 80")
]


def _blank_to_none(value: str | None) -> str | None:
    return value or None


class ProjectRef(BaseModel):
    """Just enough of a project to show and link it, and its state: a task of a paused or
    completed project is never late, and its employee can't change it."""

    id: int
    name: str
    status: ProjectStatus


class TaskRead(BaseModel):
    """A task as the API shows it; `is_overdue` uses the team's "today"."""

    id: int
    project: ProjectRef
    assignee: PersonRef | None
    title: str
    description: str | None
    job_role: str | None
    status: TaskStatus
    position: int = Field(
        description="Place in its board column from the top; only the order counts, gaps are normal"
    )
    priority: TaskPriority
    estimate_hours: float
    due_date: date | None
    due_in_days: int | None = Field(
        description="Days from the team's today to the due date; negative when late"
    )
    is_overdue: bool
    blocked_reason: str | None = Field(description="Why the assignee is stuck; null when not")
    source: TaskSource
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class TaskCreate(BaseModel):
    """A new task in a project (admins only)."""

    title: Title
    description: TaskDescription | None = None
    job_role: JobRole | None = None
    assignee_id: Id | None = None
    status: TaskStatus = TaskStatus.TODO
    priority: TaskPriority = TaskPriority.MEDIUM
    estimate_hours: Estimate = 4
    due_date: date | None = None

    _blank_description = field_validator("description")(_blank_to_none)


class TaskUpdate(BaseModel):
    """Partial update. Admins may send any field; employees `status` and `blocked_reason`.

    Sending `assignee_id: null` unassigns the task, `due_date: null` clears the date and
    `blocked_reason: null` clears the blocked flag. Completing a task clears the flag too.
    """

    title: Title | None = None
    description: TaskDescription | None = None
    job_role: JobRole | None = None
    assignee_id: Id | None = None
    status: TaskStatus | None = None
    priority: TaskPriority | None = None
    estimate_hours: Estimate | None = None
    due_date: date | None = None
    blocked_reason: BlockedReason | None = None

    _not_null = field_validator("title", "status", "priority", "estimate_hours", mode="before")(
        reject_null
    )
    _blank_description = field_validator("description")(_blank_to_none)


class TaskMove(BaseModel):
    """Where a card goes on its project's board: a column, and the card right above it there."""

    status: TaskStatus
    after_id: Id | None = Field(
        description="The task it follows in that column; null for the top of the column"
    )


class TaskSort(StrEnum):
    """What a task list can be sorted by."""

    CREATED_AT = "created_at"
    PRIORITY = "priority"
    DUE_DATE = "due_date"
    ATTENTION = "attention"  # open work first, soonest due first: what needs doing next
    POSITION = "position"  # the board: column by column, each from top to bottom


FIXED_ORDER = {TaskSort.ATTENTION, TaskSort.POSITION}  # sorts with no direction to choose


class SortOrder(StrEnum):
    """Sort direction."""

    ASC = "asc"
    DESC = "desc"


class ProjectTaskQuery(BaseModel):
    """Filters, search, sort and paging for a project's task list, validated once at the edge.

    Filters combine with AND; the search matches every word, each in the title or the
    description. Without `order`, each sort uses its natural direction: newest first, highest
    priority first, soonest due date first. `attention` has one fixed order: open tasks of ongoing
    projects, then open tasks of paused or completed ones, then completed tasks; within each,
    soonest due (overdue first, no date last), then highest priority. So does `position`, the board:
    Todo, In progress, Review, Completed, each from top to bottom.
    """

    status: list[TaskStatus] = Field(default_factory=list, description="Repeat for several")
    priority: list[TaskPriority] = Field(default_factory=list, description="Repeat for several")
    assignee_id: Id | None = None
    unassigned: bool = False
    q: Annotated[
        str | None,
        Field(description="Words to find in the title or description"),
        StringConstraints(strip_whitespace=True, max_length=100),  # trimmed, then measured
        AfterValidator(clean_search),
    ] = None
    overdue: bool = False
    blocked: bool = Field(default=False, description="Only open tasks flagged as blocked")
    ongoing: bool = Field(
        default=False,
        description="Only tasks of ongoing projects: not archived, paused or completed",
    )
    due_by: date | None = Field(
        default=None, description="Only tasks due on or before this date (undated ones excluded)"
    )
    sort: TaskSort = TaskSort.CREATED_AT
    order: SortOrder | None = None
    limit: int = Field(default=50, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=MAX_ID)

    @field_validator("order")
    @classmethod
    def _fixed_orders_have_no_direction(
        cls, order: SortOrder | None, info: ValidationInfo
    ) -> SortOrder | None:
        sort = info.data.get("sort")
        if order is not None and sort in FIXED_ORDER:
            raise ValueError(f"sort={sort} has a fixed order; leave out order.")
        return order

    @model_validator(mode="after")
    def _assignee_filters_exclude_each_other(self) -> Self:
        if self.unassigned and self.assignee_id is not None:
            raise ValueError("Use either assignee_id or unassigned=true, not both.")
        return self

    @property
    def terms(self) -> list[str]:
        """The search split into words; a task must contain all of them."""
        return self.q.split() if self.q else []

    @property
    def direction(self) -> SortOrder:
        """The requested direction, or the natural one for the chosen sort."""
        if self.order is not None:
            return self.order
        return SortOrder.ASC if self.sort == TaskSort.DUE_DATE else SortOrder.DESC


class TaskQuery(ProjectTaskQuery):
    """The same, across projects (`/api/tasks`), where the project is a filter too."""

    project_id: Id | None = None
