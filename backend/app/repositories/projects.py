"""Queries about projects, including their task counts."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.orm import selectinload

from app.models import Project, Task, User
from app.models.enums import ProjectStatus, Role, TaskStatus
from app.repositories.base import Repository, contains_pattern

# Who is a member of a project: its manager, and everyone active with a task in it, finished ones
# included. The one definition, for queries over projects and people; admins need no membership.
IS_MEMBER = and_(
    User.is_active,
    or_(
        Project.manager_id == User.id,
        select(Task.id)
        .where(Task.project_id == Project.id, Task.assignee_id == User.id)
        .correlate(Project, User)
        .exists(),
    ),
)


@dataclass(frozen=True)
class ProjectCounts:
    """Aggregates over one project's tasks."""

    total: int
    todo: int
    in_progress: int
    review: int
    completed: int
    overdue: int
    after_deadline: int  # open tasks due after the project's deadline
    hours_total: float
    hours_completed: float


class ProjectRepository(Repository[Project]):
    """Data access for the projects table."""

    model = Project

    def name_taken(self, name: str, except_id: int | None = None) -> bool:
        """True if another project already uses this name, ignoring case."""
        query = select(Project.id).where(func.lower(Project.name) == name.lower())
        if except_id is not None:
            query = query.where(Project.id != except_id)
        return self.session.scalar(query) is not None

    def is_member(self, project_id: int, user_id: int) -> bool:
        """True if the person is a member of the project (see IS_MEMBER)."""
        query = self._members(project_id).where(User.id == user_id)
        return self.session.scalar(query) is not None

    def members(self, project_id: int) -> list[User]:
        """The project's members, by name."""
        query = self._members(project_id).order_by(func.lower(User.name), User.id)
        return list(self.session.scalars(query))

    def who_can_open(self, project_id: int, user_ids: set[int]) -> set[int]:
        """Which of these people can open what is in the project (while it isn't archived): its
        members, and active admins."""
        can = or_(IS_MEMBER, and_(User.is_active, User.role == Role.ADMIN))
        query = select(User.id).join(Project, can).where(Project.id == project_id)
        return set(self.session.scalars(query.where(User.id.in_(user_ids))))

    @staticmethod
    def _members(project_id: int) -> Select:
        return select(User).join(Project, IS_MEMBER).where(Project.id == project_id)

    def find(
        self,
        *,
        member_id: int | None,
        search: str | None,
        status: ProjectStatus | None,
        archived: bool,
        limit: int,
        offset: int,
    ) -> tuple[list[Project], int]:
        """Projects that aren't archived, newest first; or with `archived`, only archived ones,
        most recently archived first. `member_id` limits them to projects that person is
        a member of."""
        query = select(Project).where(Project.archived if archived else ~Project.archived)
        if member_id is not None:
            query = query.where(
                Project.id.in_(select(Project.id).join(User, IS_MEMBER).where(User.id == member_id))
            )
        if search:
            query = query.where(Project.name.ilike(contains_pattern(search), escape="\\"))
        if status is not None:
            query = query.where(Project.status == status)
        total = self.session.scalar(select(func.count()).select_from(query.subquery())) or 0
        newest = Project.archived_at if archived else Project.created_at
        page = (
            query.options(selectinload(Project.manager), selectinload(Project.archived_by))
            .order_by(newest.desc(), Project.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(self.session.scalars(page)), total

    def get_for_update(self, project_id: int) -> Project | None:
        """The project, row-locked until the transaction ends: one state change at a time."""
        return self._locked(project_id, read=False)

    def get_for_share(self, project_id: int) -> Project | None:
        """The project, share-locked: its state can't change until the transaction ends."""
        return self._locked(project_id, read=True)

    def hold_ongoing(self) -> set[int]:
        """Ids of the ongoing projects, each held until commit against a delete, a pause or any
        other change that takes the project (`get_for_update`). Locked in id order. KEY SHARE is
        the lock a row referring to a project takes, so edits of its tasks carry on meanwhile."""
        query = (
            select(Project.id)
            .where(Project.ongoing)
            .order_by(Project.id)
            .with_for_update(read=True, key_share=True)  # FOR KEY SHARE
        )
        return set(self.session.scalars(query))

    def _locked(self, project_id: int, *, read: bool) -> Project | None:
        query = (
            select(Project)
            .where(Project.id == project_id)
            .with_for_update(read=read)  # read=True is FOR SHARE
            .execution_options(populate_existing=True)  # fresh values, not the cached object
        )
        return self.session.scalar(query)

    def reported(self, manager_id: int | None = None) -> list[Project]:
        """Projects neither completed nor archived, with their managers, for the Monday report;
        one manager's, or everyone's (by manager, then name)."""
        query = (
            select(Project)
            .options(selectinload(Project.manager))
            .where(Project.status != ProjectStatus.COMPLETED, ~Project.archived)
            .order_by(Project.manager_id, func.lower(Project.name))
        )
        if manager_id is not None:
            query = query.where(Project.manager_id == manager_id)
        return list(self.session.scalars(query))

    def counts(
        self, project_ids: Sequence[int], today: date, assignee_id: int | None = None
    ) -> dict[int, ProjectCounts]:
        """Task counts for several projects in one grouped query (no N+1).

        With `assignee_id`, only that person's tasks are counted.
        """
        if not project_ids:
            return {}
        query = self._counts_query(today).where(Task.project_id.in_(project_ids))
        if assignee_id is not None:
            query = query.where(Task.assignee_id == assignee_id)
        rows = self.session.execute(query)
        return {row.project_id: ProjectCounts(*row[1:]) for row in rows}

    @staticmethod
    def _counts_query(today: date) -> Select:
        done = Task.status == TaskStatus.COMPLETED
        return (
            select(
                Task.project_id,
                func.count(),
                func.count().filter(Task.status == TaskStatus.TODO),
                func.count().filter(Task.status == TaskStatus.IN_PROGRESS),
                func.count().filter(Task.status == TaskStatus.REVIEW),
                func.count().filter(done),
                func.count().filter(~done, Project.ongoing, Task.due_date < today),
                func.count().filter(~done, Task.due_date > Project.deadline),
                func.coalesce(func.sum(Task.estimate_hours), 0.0),
                func.coalesce(func.sum(Task.estimate_hours).filter(done), 0.0),
            )
            .join(Project, Project.id == Task.project_id)
            .group_by(Task.project_id)
        )
