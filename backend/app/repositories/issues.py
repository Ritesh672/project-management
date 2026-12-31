"""Every query on issues and their history."""

from datetime import datetime

from sqlalchemy import Select, func, select
from sqlalchemy.orm import selectinload
from sqlalchemy.sql.elements import ColumnElement

from app.models import Issue, IssueEvent, Task, User
from app.models.enums import UNFINISHED_ISSUE_STATUSES, IssueEventKind
from app.repositories.base import Repository
from app.schemas.issues import IssueQuery

LINKS = [  # everything an issue is shown with, one query each
    selectinload(Issue.project),
    selectinload(Issue.task),
    selectinload(Issue.reporter),
    selectinload(Issue.assignee),
]


class IssueRepository(Repository[Issue]):
    """Data access for the issues and issue_events tables."""

    model = Issue

    def search(self, project_id: int, query: IssueQuery) -> tuple[list[Issue], int]:
        """A project's issues, newest first, filtered and paged, and how many there are in all."""
        stmt = select(Issue).where(Issue.project_id == project_id)
        if query.status:
            stmt = stmt.where(Issue.status.in_(query.status))
        if query.severity:
            stmt = stmt.where(Issue.severity.in_(query.severity))
        if query.assignee_id is not None:
            stmt = stmt.where(Issue.assignee_id == query.assignee_id)
        if query.unassigned:
            stmt = stmt.where(Issue.assignee_id.is_(None))
        total = self.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        page = (
            stmt.options(*LINKS)
            .order_by(Issue.created_at.desc(), Issue.id.desc())
            .limit(query.limit)
            .offset(query.offset)
        )
        return list(self.session.scalars(page)), total

    def history(self, issue_id: int, *, limit: int, offset: int) -> tuple[list[IssueEvent], int]:
        """An issue's events with who did them, newest first, and how many there are in all."""
        where = IssueEvent.issue_id == issue_id
        total = self.session.scalar(select(func.count(IssueEvent.id)).where(where)) or 0
        rows = self.session.scalars(
            select(IssueEvent)
            .where(where)
            .options(selectinload(IssueEvent.actor))
            .order_by(IssueEvent.created_at.desc(), IssueEvent.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(rows), total

    def get_loaded(self, issue_id: int) -> Issue | None:
        """An issue with its project, task and people."""
        return self.session.scalar(self._one(issue_id))

    def get_for_change(self, issue_id: int) -> Issue | None:
        """The same, as it is now and row-locked until the transaction ends: one change at a
        time. NO KEY UPDATE, so a comment on it (which only refers to it) need not wait."""
        query = self._one(issue_id).with_for_update(key_share=True)
        return self.session.scalar(query.execution_options(populate_existing=True))

    @staticmethod
    def _one(issue_id: int) -> Select:
        return select(Issue).where(Issue.id == issue_id).options(*LINKS)

    def get_many_loaded(self, issue_ids: list[int]) -> dict[int, Issue]:
        """Issues by id with their project, task and people."""
        if not issue_ids:
            return {}
        issues = self.session.scalars(select(Issue).where(Issue.id.in_(issue_ids)).options(*LINKS))
        return {issue.id: issue for issue in issues}

    def unfinished_of(self, user_id: int) -> list[Issue]:
        """A person's open and in-progress issues, row-locked in id order."""
        query = (
            select(Issue)
            .where(Issue.assignee_id == user_id, Issue.status.in_(UNFINISHED_ISSUE_STATUSES))
            .order_by(Issue.id)
            .with_for_update(key_share=True)
            .execution_options(populate_existing=True)
        )
        return list(self.session.scalars(query))

    def lock_linked(self, task_id: int) -> None:
        """Lock the issues about a task, in id order, before a delete of the task unlinks them."""
        self._lock_in_id_order(Issue.task_id == task_id)

    def lock_for_delete(self, project_id: int) -> None:
        """Lock a project's issues, in id order, before they are deleted with it: FOR UPDATE, as a
        DELETE takes itself."""
        self._lock_in_id_order(Issue.project_id == project_id, deleting=True)

    def _lock_in_id_order(self, which: ColumnElement[bool], *, deleting: bool = False) -> None:
        query = select(Issue.id).where(which).order_by(Issue.id)
        self.session.scalars(query.with_for_update(key_share=not deleting)).all()

    def task_to_link(self, project_id: int, task_id: int) -> Task | None:
        """The task if it is in the project, held (KEY SHARE) so it can't be deleted before the
        link to it is saved."""
        return self.session.scalar(
            select(Task)
            .where(Task.id == task_id, Task.project_id == project_id)
            .with_for_update(read=True, key_share=True)
        )

    def record(
        self,
        issue: Issue,
        actor: User,
        kind: IssueEventKind,
        now: datetime,
        *,
        old: str | None = None,
        new: str | None = None,
    ) -> None:
        """Add one row to the issue's history; saved with the change it describes."""
        self.session.add(
            IssueEvent(
                issue_id=issue.id,
                actor_id=actor.id,
                kind=kind,
                from_value=old,
                to_value=new,
                created_at=now,
            )
        )
