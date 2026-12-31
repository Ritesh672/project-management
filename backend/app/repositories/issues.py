"""Every query on issues and their history."""

from datetime import datetime

from sqlalchemy import Select, select
from sqlalchemy.orm import selectinload

from app.models import Issue, IssueEvent, Task, User
from app.models.enums import UNFINISHED_ISSUE_STATUSES, IssueEventKind
from app.repositories.base import Repository

LINKS = [  # everything an issue is shown with, one query each
    selectinload(Issue.project),
    selectinload(Issue.task),
    selectinload(Issue.reporter),
    selectinload(Issue.assignee),
]


class IssueRepository(Repository[Issue]):
    """Data access for the issues and issue_events tables."""

    model = Issue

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
