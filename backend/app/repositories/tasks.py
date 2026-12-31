"""Queries about tasks: one search that serves every task list."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import ARRAY, Integer, and_, case, func, literal, or_, select, update
from sqlalchemy.orm import selectinload
from sqlalchemy.sql.elements import ColumnElement

from app.models import Project, Task
from app.models.enums import TaskPriority, TaskStatus
from app.repositories.base import Repository, contains_pattern
from app.repositories.users import WEEK_DAYS
from app.schemas.tasks import ProjectTaskQuery, SortOrder, TaskSort

# Priority sorts by meaning, not alphabetically ("high" < "low" < "medium" as text).
PRIORITY_RANK = case(
    {TaskPriority.HIGH: 3, TaskPriority.MEDIUM: 2, TaskPriority.LOW: 1}, value=Task.priority
)
# The board's columns, left to right: the order the statuses are declared in.
STATUS_RANK = case({status: rank for rank, status in enumerate(TaskStatus)}, value=Task.status)

OPEN = Task.status != TaskStatus.COMPLETED
# A task whose project is not archived and neither paused nor completed (`Project.ongoing`), for
# queries that don't join the project.
IN_ONGOING_PROJECT = Task.project.has(Project.ongoing)
# A task whose project is not archived: archived work leaves every list and count.
NOT_ARCHIVED = Task.project.has(~Project.archived)
# Open work in ongoing projects first, then open work on hold, then finished work; within each,
# soonest due (late first, no date last), then priority.
ATTENTION_ORDER = [
    case((and_(OPEN, IN_ONGOING_PROJECT), 0), (OPEN, 1), else_=2),
    Task.due_date.asc().nulls_last(),
    PRIORITY_RANK.desc(),
]


@dataclass(frozen=True)
class WeekCounts:
    """A project's numbers for the Monday report."""

    completed_last_week: int
    blocked: int
    due_next_week: int


@dataclass(frozen=True)
class TaskSlice:
    """The first tasks of a group, and how many there are in all."""

    items: list[Task]
    total: int


class TaskRepository(Repository[Task]):
    """Data access for the tasks table."""

    model = Task

    def search(
        self,
        query: ProjectTaskQuery,
        *,
        today: date,
        project_id: int | None = None,
        assignee_scope: int | None = None,
        include_archived: bool = False,
    ) -> tuple[list[Task], int]:
        """Filtered, sorted, paged tasks plus the total.

        `assignee_scope` limits results to one person's tasks (how employees are scoped);
        it is applied in addition to the caller's own filters. Archived projects' tasks are
        left out unless `include_archived`.
        """
        stmt = select(Task)
        if not include_archived:
            stmt = stmt.where(NOT_ARCHIVED)
        if project_id is not None:
            stmt = stmt.where(Task.project_id == project_id)
        if assignee_scope is not None:
            stmt = stmt.where(Task.assignee_id == assignee_scope)
        if query.status:
            stmt = stmt.where(Task.status.in_(query.status))
        if query.priority:
            stmt = stmt.where(Task.priority.in_(query.priority))
        if query.assignee_id is not None:
            stmt = stmt.where(Task.assignee_id == query.assignee_id)
        if query.unassigned:
            stmt = stmt.where(Task.assignee_id.is_(None))
        for term in query.terms:  # every word must appear, in the title or the description
            pattern = contains_pattern(term)
            stmt = stmt.where(
                or_(
                    Task.title.ilike(pattern, escape="\\"),
                    Task.description.ilike(pattern, escape="\\"),
                )
            )
        if query.overdue:  # late is only ever work in an ongoing project
            stmt = stmt.where(OPEN, Task.due_date < today, IN_ONGOING_PROJECT)
        if query.blocked:
            stmt = stmt.where(OPEN, Task.blocked_reason.is_not(None))
        if query.ongoing:
            stmt = stmt.where(IN_ONGOING_PROJECT)
        if query.due_by is not None:
            stmt = stmt.where(Task.due_date <= query.due_by)

        total = self.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        page = (
            stmt.options(selectinload(Task.project), selectinload(Task.assignee))
            .order_by(*self._ordering(query))
            .limit(query.limit)
            .offset(query.offset)
        )
        return list(self.session.scalars(page)), total

    def get_loaded(self, task_id: int) -> Task | None:
        """A task with its project and assignee, read fresh: a copy loaded before waiting for a
        lock may be one another request has since changed."""
        return self.session.scalar(
            select(Task)
            .where(Task.id == task_id)
            .options(selectinload(Task.project), selectinload(Task.assignee))
            .execution_options(populate_existing=True)
        )

    # the board: a column is one project's tasks in one status, by position. Whoever adds to or
    # reorders a column holds the project's row lock (`ProjectRepository.get_for_update`)

    def column(self, project_id: int, status: TaskStatus) -> list[int]:
        """The ids of a column's cards, top to bottom."""
        query = select(Task.id).where(Task.project_id == project_id, Task.status == status)
        return list(self.session.scalars(query.order_by(Task.position, Task.id)))

    def last_position(self, project_id: int, status: TaskStatus) -> int:
        """The place of a column's bottom card; 0 when it is empty."""
        query = select(func.max(Task.position)).where(
            Task.project_id == project_id, Task.status == status
        )
        return self.session.scalar(query) or 0

    def renumber(self, task_ids: list[int]) -> None:
        """Give a column's cards, already locked (`lock`), the places 1, 2, 3… in this order.
        `updated_at` stays: a card that only shifts wasn't edited."""
        placed = (
            func.unnest(literal(task_ids, ARRAY(Integer)))
            .table_valued("id", with_ordinality="place", name="placed")
            .render_derived()
        )
        self.session.execute(
            update(Task)
            .where(Task.id == placed.c.id, Task.position != placed.c.place)
            .values(position=placed.c.place, updated_at=Task.updated_at)
            .execution_options(synchronize_session=False)
        )

    # writing several tasks at once: whoever does locks them all first, in id order, so that two
    # such changes wait for each other instead of deadlocking (docs/ARCHITECTURE.md, *Lock order*)

    def lock(self, task_ids: list[int]) -> None:
        """Lock these tasks for a change."""
        self._lock_in_id_order(Task.id.in_(task_ids))

    def get_for_delete(self, task_id: int) -> Task | None:
        """The task as it is now, locked as a DELETE locks it; None if it has just gone."""
        query = select(Task).where(Task.id == task_id).with_for_update()
        return self.session.scalar(query.execution_options(populate_existing=True))

    def lock_for_delete(self, project_id: int) -> None:
        """Lock a project's tasks before they are deleted with it."""
        self._lock_in_id_order(Task.project_id == project_id, deleting=True)

    def hold(self, task_ids: list[int]) -> set[int]:
        """Which of these tasks still exist, each held until commit against being deleted, but not
        against being changed: FOR KEY SHARE, the lock a row referring to a task takes."""
        query = select(Task.id).where(Task.id.in_(task_ids)).order_by(Task.id)
        return set(self.session.scalars(query.with_for_update(read=True, key_share=True)))

    def _lock_in_id_order(self, *which: ColumnElement[bool], deleting: bool = False) -> list[int]:
        """Lock the matching tasks; their ids. A change takes FOR NO KEY UPDATE, which lets an
        email that refers to a task be queued meanwhile; a delete needs FOR UPDATE, as DELETE
        itself does, and taking less first would mean waiting again halfway."""
        query = select(Task.id).where(*which).order_by(Task.id)
        return list(self.session.scalars(query.with_for_update(key_share=not deleting)))

    @staticmethod
    def _ordering(query: ProjectTaskQuery) -> list[ColumnElement]:
        """The sort key, then stable tie-breakers so paging never repeats or skips a task."""
        descending = query.direction == SortOrder.DESC

        def directed(column: ColumnElement) -> ColumnElement:
            return column.desc() if descending else column.asc()

        if query.sort == TaskSort.PRIORITY:
            return [directed(PRIORITY_RANK), Task.created_at.desc(), Task.id.desc()]
        if query.sort == TaskSort.DUE_DATE:
            return [directed(Task.due_date).nulls_last(), Task.id.asc()]
        if query.sort == TaskSort.ATTENTION:
            return [*ATTENTION_ORDER, Task.id.asc()]
        if query.sort == TaskSort.POSITION:
            return [STATUS_RANK, Task.position, Task.id]
        return [directed(Task.created_at), directed(Task.id)]

    # one person's work, grouped by when it is due (My work)

    def my_work(
        self, assignee_id: int, *, today: date, done_since: datetime, limit: int
    ) -> dict[str, TaskSlice]:
        """Open tasks by due date (overdue, today, the next 7 days, later), open tasks of paused
        or completed projects (on hold), and recent completions; archived projects' in none.

        A task is in exactly one group. Each group holds its first `limit` tasks and its total.
        """
        week_end = today + timedelta(days=7)
        by_priority = [PRIORITY_RANK.desc(), Task.id.asc()]
        live = [OPEN, Project.ongoing]
        groups = {
            "overdue": ([*live, Task.due_date < today], [Task.due_date.asc(), *by_priority]),
            "today": ([*live, Task.due_date == today], by_priority),
            "next_7_days": (
                [*live, Task.due_date > today, Task.due_date <= week_end],
                [Task.due_date.asc(), *by_priority],
            ),
            "later": (
                [*live, or_(Task.due_date > week_end, Task.due_date.is_(None))],
                [Task.due_date.asc().nulls_last(), *by_priority],
            ),
            "on_hold": (
                [OPEN, ~Project.ongoing],
                [Task.due_date.asc().nulls_last(), *by_priority],
            ),
            "recently_done": (
                [Task.status == TaskStatus.COMPLETED, Task.completed_at >= done_since],
                [Task.completed_at.desc(), Task.id.desc()],
            ),
        }
        return {
            name: self._slice(
                [Task.assignee_id == assignee_id, ~Project.archived, *where], order, limit
            )
            for name, (where, order) in groups.items()
        }

    def restart_grace(self, project_id: int, now: datetime) -> None:
        """Count the project's open, assigned tasks as touched now: after a freeze, an
        escalation waits two working days again (resume, reopen, restore)."""
        task_ids = self._lock_in_id_order(
            Task.project_id == project_id, OPEN, Task.assignee_id.is_not(None)
        )
        self.session.execute(update(Task).where(Task.id.in_(task_ids)).values(last_activity_at=now))

    def open_dated_for_update(self, project_id: int) -> list[Task]:
        """A project's open tasks that have a due date: resume moves their dates. All its open
        tasks are locked, not only these: resume goes on to write the others (`restart_grace`),
        and locking them later would break the id order."""
        task_ids = self._lock_in_id_order(Task.project_id == project_id, OPEN)
        dated = select(Task).where(Task.id.in_(task_ids), Task.due_date.is_not(None))
        return list(self.session.scalars(dated.order_by(Task.id)))

    def get_many_loaded(self, task_ids: list[int]) -> dict[int, Task]:
        """Tasks by id with their project and assignee, in one query each."""
        if not task_ids:
            return {}
        tasks = self.session.scalars(
            select(Task)
            .where(Task.id.in_(task_ids))
            .options(selectinload(Task.project), selectinload(Task.assignee))
        )
        return {task.id: task for task in tasks}

    def due_by(self, last: date) -> list[Task]:
        """Open, assigned tasks due on or before `last` (overdue ones too) in followed-up
        projects, with their project."""
        return list(
            self.session.scalars(
                select(Task)
                .join(Task.project)
                .options(selectinload(Task.project))
                .where(OPEN, Project.ongoing, Task.assignee_id.is_not(None))
                .where(Task.due_date <= last)
                .order_by(Task.assignee_id, Task.due_date, Task.id)
            )
        )

    def late_and_unmoved(self, today: date, untouched_before: datetime) -> list[Task]:
        """Open tasks due before `today` in followed-up projects that nobody has, or whose
        assignee hasn't touched them (their last status change or flag, else when the task was
        made) since `untouched_before`."""
        last_touched = func.coalesce(Task.last_activity_at, Task.created_at)
        return list(
            self.session.scalars(
                select(Task)
                .join(Task.project)
                .options(selectinload(Task.project))
                .where(OPEN, Project.ongoing, Task.due_date < today)
                .where(or_(Task.assignee_id.is_(None), last_touched < untouched_before))
                .order_by(Project.manager_id, Task.due_date, Task.id)
            )
        )

    def week_counts(
        self, project_ids: list[int], today: date, since: datetime
    ) -> dict[int, WeekCounts]:
        """For each project: tasks completed since `since`, and, defined as on the dashboard, open
        tasks flagged as blocked and open tasks due from today to a week from today."""
        if not project_ids:
            return {}
        rows = self.session.execute(
            select(
                Task.project_id,
                func.count().filter(Task.completed_at >= since),
                func.count().filter(OPEN, Project.ongoing, Task.blocked_reason.is_not(None)),
                func.count().filter(
                    OPEN,
                    Project.ongoing,
                    Task.due_date.between(today, today + timedelta(days=WEEK_DAYS)),
                ),
            )
            .join(Task.project)
            .where(Task.project_id.in_(project_ids))
            .group_by(Task.project_id)
        )
        return {row[0]: WeekCounts(*row[1:]) for row in rows}

    def count_blocked(self, assignee_id: int) -> int:
        """Open tasks this person has flagged as blocked, in ongoing projects."""
        stmt = select(func.count()).where(
            Task.assignee_id == assignee_id,
            OPEN,
            Task.blocked_reason.is_not(None),
            IN_ONGOING_PROJECT,
        )
        return self.session.scalar(stmt) or 0

    def _slice(
        self, where: list[ColumnElement], order: list[ColumnElement], limit: int
    ) -> TaskSlice:
        # The window count is taken before LIMIT, so one query gives the page and the total.
        total = func.count().over().label("total")
        rows = self.session.execute(
            select(Task, total)
            .join(Task.project)
            .where(*where)
            .options(selectinload(Task.project), selectinload(Task.assignee))
            .order_by(*order)
            .limit(limit)
        ).all()
        return TaskSlice(items=[task for task, _ in rows], total=rows[0].total if rows else 0)
