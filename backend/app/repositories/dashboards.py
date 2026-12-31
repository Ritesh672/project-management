"""Grouped queries behind the dashboards: every number is a COUNT or SUM with GROUP BY."""

from dataclasses import dataclass
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import Date, Select, and_, cast, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.models import Project, Task, User
from app.models.enums import ProjectStatus, Role, TaskStatus
from app.repositories.tasks import PRIORITY_RANK
from app.repositories.users import WEEK_DAYS

OPEN = Task.status != TaskStatus.COMPLETED
DONE = Task.status == TaskStatus.COMPLETED


@dataclass(frozen=True)
class TaskTotals:
    tasks: int
    todo: int
    in_progress: int
    review: int
    completed: int
    overdue: int
    blocked: int
    unassigned_open: int
    unassigned_todo: int
    unassigned_in_progress: int
    unassigned_review: int
    unassigned_completed: int


@dataclass(frozen=True)
class PersonRow:
    id: int
    name: str
    job_role: str | None
    is_active: bool
    is_employee: bool
    weekly_capacity_hours: int
    todo: int
    in_progress: int
    review: int
    completed: int
    overdue: int
    week_hours: float


@dataclass(frozen=True)
class DayHours:
    day: date
    hours: float


def _by_status(today: date) -> tuple:
    """Columns counting tasks by status, and the overdue ones (only in ongoing projects, so the
    query must join the project)."""
    return (
        func.count().filter(Task.status == TaskStatus.TODO),
        func.count().filter(Task.status == TaskStatus.IN_PROGRESS),
        func.count().filter(Task.status == TaskStatus.REVIEW),
        func.count().filter(DONE),
        func.count().filter(OPEN, Project.ongoing, Task.due_date < today),
    )


class DashboardRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    # the admin's Home

    def task_totals(self, today: date) -> TaskTotals:
        """Every task outside archived projects counted once, in one pass. Counts by status take
        all of them; the attention counts (overdue, blocked, open and unassigned) only ongoing
        work."""
        unassigned = Task.assignee_id.is_(None)
        row = self.session.execute(
            select(
                func.count(),
                *_by_status(today),
                func.count().filter(OPEN, Project.ongoing, Task.blocked_reason.is_not(None)),
                func.count().filter(OPEN, Project.ongoing, unassigned),
                func.count().filter(unassigned, Task.status == TaskStatus.TODO),
                func.count().filter(unassigned, Task.status == TaskStatus.IN_PROGRESS),
                func.count().filter(unassigned, Task.status == TaskStatus.REVIEW),
                func.count().filter(unassigned, DONE),
            )
            .select_from(Task)
            .join(Task.project)
            .where(~Project.archived)
        ).one()
        return TaskTotals(*row)

    def project_count(self) -> int:
        """Projects that aren't archived."""
        return self.session.scalar(select(func.count()).where(~Project.archived)) or 0

    def open_projects(self) -> list[Project]:
        """Every project neither completed nor archived, managers loaded in one query (counts
        come from ProjectRepository.counts). Not cut short: the health sort has to see them
        all."""
        return list(
            self.session.scalars(
                select(Project)
                .where(Project.status != ProjectStatus.COMPLETED, ~Project.archived)
                .options(selectinload(Project.manager))
                .order_by(Project.deadline, Project.id)
            )
        )

    def people(self, today: date) -> list[PersonRow]:
        """Active employees, and anyone else who holds tasks (someone deactivated, or made an
        admin, keeps their completed work), with tasks by status and this week's open hours.
        Archived projects' tasks aren't counted, as on the task list."""
        week_end = today + timedelta(days=WEEK_DAYS)
        todo, in_progress, review, completed, overdue = _by_status(today)
        work = (
            select(
                Task.assignee_id.label("user_id"),
                todo.label("todo"),
                in_progress.label("in_progress"),
                review.label("review"),
                completed.label("completed"),
                overdue.label("overdue"),
                func.sum(Task.estimate_hours)
                .filter(OPEN, Project.ongoing, Task.due_date <= week_end)
                .label("week_hours"),
            )
            .join(Task.project)
            .where(Task.assignee_id.is_not(None), ~Project.archived)
            .group_by(Task.assignee_id)
            .subquery()
        )
        rows = self.session.execute(
            select(
                User.id,
                User.name,
                User.job_role,
                User.is_active,
                User.role == Role.EMPLOYEE,
                User.weekly_capacity_hours,
                func.coalesce(work.c.todo, 0),
                func.coalesce(work.c.in_progress, 0),
                func.coalesce(work.c.review, 0),
                func.coalesce(work.c.completed, 0),
                func.coalesce(work.c.overdue, 0),
                func.coalesce(work.c.week_hours, 0.0),
            )
            .outerjoin(work, work.c.user_id == User.id)
            .where(
                or_(
                    and_(User.role == Role.EMPLOYEE, User.is_active.is_(True)),
                    work.c.user_id.is_not(None),
                )
            )
        )
        return [PersonRow(*row) for row in rows]

    # one project's overview

    def people_on_project(
        self, project_id: int, today: date, assignee_id: int | None
    ) -> tuple[list[tuple[int, str, int, int, int, int, int]], tuple[int, int, int, int]]:
        """Each assignee's tasks by status and overdue, by name; and the unassigned tasks."""
        query = (
            select(Task.assignee_id, User.name, *_by_status(today))
            .join(Task.project)
            .outerjoin(User, User.id == Task.assignee_id)
        )
        query = self._scoped(query.where(Task.project_id == project_id), assignee_id)
        rows = self.session.execute(query.group_by(Task.assignee_id, User.name).order_by(User.name))
        people, unassigned = [], (0, 0, 0, 0)
        for user_id, name, todo, in_progress, review, completed, overdue in rows:
            if user_id is None:
                unassigned = (todo, in_progress, review, completed)
            else:
                people.append((user_id, name, todo, in_progress, review, completed, overdue))
        return people, unassigned

    def hours_by_day(
        self, project_id: int, zone: ZoneInfo, assignee_id: int | None, *, completed: bool
    ) -> list[DayHours]:
        """Estimate hours per team-calendar day, of tasks created (or completed) that day."""
        moment = Task.completed_at if completed else Task.created_at
        day = cast(func.timezone(zone.key, moment), Date)
        query = select(day, func.sum(Task.estimate_hours)).where(Task.project_id == project_id)
        if completed:
            query = query.where(DONE)
        rows = self.session.execute(self._scoped(query, assignee_id).group_by(day).order_by(day))
        return [DayHours(d, float(h)) for d, h in rows]

    def due_soon(
        self, project_id: int, today: date, assignee_id: int | None, *, limit: int = 10
    ) -> tuple[list[Task], int]:
        """Open tasks due today to a week from today, soonest first, and how many in all."""
        week_end = today + timedelta(days=WEEK_DAYS)
        total = func.count().over().label("total")  # taken before LIMIT
        query = (
            select(Task, total)
            .where(
                Task.project_id == project_id,
                OPEN,
                Task.due_date >= today,
                Task.due_date <= week_end,
            )
            .options(selectinload(Task.project), selectinload(Task.assignee))
            .order_by(Task.due_date, PRIORITY_RANK.desc(), Task.id)
            .limit(limit)
        )
        rows = self.session.execute(self._scoped(query, assignee_id)).all()
        return [task for task, _ in rows], (rows[0].total if rows else 0)

    @staticmethod
    def _scoped(query: Select, assignee_id: int | None) -> Select:
        """Employees see only their own tasks, as everywhere else."""
        return query if assignee_id is None else query.where(Task.assignee_id == assignee_id)
