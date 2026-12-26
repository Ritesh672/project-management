"""My work: one person's tasks grouped by when they need doing."""

from datetime import date

from pydantic import BaseModel, Field

from app.schemas.tasks import TaskRead


class TaskGroup(BaseModel):
    """The first tasks of a group (at most 50) and how many there are in all."""

    items: list[TaskRead]
    total: int


class MyWorkCounts(BaseModel):
    """The numbers on the attention strip."""

    overdue: int
    due_today: int
    due_next_7_days: int = Field(description="Due tomorrow through a week from today")
    blocked: int = Field(description="Open tasks flagged as blocked, whatever their due date")


class MyWorkGroups(BaseModel):
    """Every open task is in exactly one of overdue, today, next 7 days, later and on hold."""

    overdue: TaskGroup = Field(description="Most overdue first, then highest priority")
    today: TaskGroup = Field(description="Highest priority first")
    next_7_days: TaskGroup = Field(description="Soonest first, then highest priority")
    later: TaskGroup = Field(description="Soonest first; tasks with no due date last")
    on_hold: TaskGroup = Field(
        description="Open tasks of paused or completed projects, soonest due first; not counted"
    )
    recently_done: TaskGroup = Field(description="Completed in the last 7 days, newest first")


class MyWorkSummary(BaseModel):
    """What needs the signed-in person, across every project they work on."""

    today: date = Field(description="The team's today, which the groups are based on")
    counts: MyWorkCounts
    groups: MyWorkGroups
