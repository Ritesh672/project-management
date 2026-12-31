"""Dashboards: the admin's Home (`/api/dashboard`) and a project's overview."""

from datetime import date

from pydantic import BaseModel, Field

from app.models.enums import Health, ProjectStatus
from app.schemas.projects import ProjectRead
from app.schemas.tasks import TaskRead


class StatusCounts(BaseModel):
    """Tasks by status. Everything but completed is open work."""

    todo: int
    in_progress: int
    review: int
    completed: int


class Totals(StatusCounts):
    """The brief's totals: projects, tasks, and tasks by status."""

    projects: int
    tasks: int


class Attention(BaseModel):
    """What needs an admin now, across every project."""

    overdue: int = Field(description="Open tasks past their due date")
    blocked: int = Field(description="Open tasks their assignee has flagged as blocked")
    unassigned: int = Field(description="Open tasks with nobody on them")
    over_capacity: int = Field(description="People with more hours due this week than they have")


class ProjectHealthRow(BaseModel):
    """A project as the dashboard lists it: how it's doing and what's open."""

    id: int
    name: str
    status: ProjectStatus
    deadline: date
    health: Health
    progress_percent: int
    time_elapsed_percent: int
    open_tasks: int
    overdue: int


class PersonLoad(StatusCounts):
    """One person: this week's hours against capacity, and their tasks by status."""

    id: int
    name: str
    job_role: str | None
    is_active: bool
    is_employee: bool = Field(description="False for an admin who held tasks before")
    weekly_capacity_hours: int
    week_hours: float = Field(description="Open work due by a week from today, overdue included")
    overdue: int


class Dashboard(BaseModel):
    """Everything on the admin's Home, worked out with a handful of grouped queries."""

    today: date
    totals: Totals
    attention: Attention
    projects: list[ProjectHealthRow] = Field(
        description="The first 50 projects not completed: off track first, then at risk, then on "
        "track (all of them are sorted, then cut)"
    )
    projects_total: int = Field(description="How many projects are not completed, in all")
    people: list[PersonLoad] = Field(
        description="Active employees, most loaded against their capacity first; then anyone else "
        "who holds tasks (deactivated, or now an admin), so every task is in a row"
    )
    unassigned: StatusCounts = Field(description="Tasks with nobody on them, by status")


class OverviewPerson(StatusCounts):
    """Someone with tasks on the project."""

    id: int
    name: str
    overdue: int


class BurnupPoint(BaseModel):
    """One day: the hours of work on the project so far, and the hours done."""

    date: date
    scope_hours: float = Field(description="Estimates of the tasks created by the end of the day")
    completed_hours: float = Field(description="Estimates of the tasks completed by then")


class ProjectOverview(BaseModel):
    """A project's own dashboard. Employees get the same view of just their own tasks."""

    project: ProjectRead
    people: list[OverviewPerson] = Field(description="By name")
    unassigned: StatusCounts
    burnup: list[BurnupPoint] = Field(
        description="One point per day from the start to today; empty before the start"
    )
    due_soon: list[TaskRead] = Field(description="Open tasks due today to a week out, at most 10")
    due_soon_total: int = Field(description="How many tasks are due in that time, in all")
