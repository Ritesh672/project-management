"""Comments on a task or an issue: who may read, write and delete them. Never logged."""

from typing import Literal

from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import ConflictError, NotFoundError, PermissionDeniedError
from app.models import Comment, Issue, Project, Task, User
from app.repositories.comments import CommentRepository
from app.repositories.projects import ProjectRepository
from app.schemas.comments import CommentCreate, CommentRead
from app.schemas.common import Page
from app.services.inbox import InboxService
from app.services.issues import IssueService
from app.services.mentions import mentioned
from app.services.tasks import TaskService

Subject = Literal["task", "issue"]


class CommentService:
    """Whoever may open a task or an issue may read and write its comments, while its project
    allows it."""

    def __init__(self, session: Session, clock: Clock, settings: Settings) -> None:
        self.session = session
        self.clock = clock
        self.comments = CommentRepository(session)
        self.projects = ProjectRepository(session)
        self.inbox = InboxService(session, clock)
        self.tasks = TaskService(session, clock, settings)
        self.issues = IssueService(session, clock, settings)

    def list(
        self, actor: User, subject: Subject, subject_id: int, *, limit: int, offset: int
    ) -> Page[CommentRead]:
        """Its comments, newest first; 404 if the actor can't open the task or issue."""
        about = self._visible(actor, subject, subject_id)
        rows, total = self.comments.page(about, limit=limit, offset=offset)
        items = [CommentRead.model_validate(row) for row in rows]
        return Page(items=items, total=total, limit=limit, offset=offset)

    def add(
        self, actor: User, subject: Subject, subject_id: int, data: CommentCreate
    ) -> CommentRead:
        """Add a comment and, in the same transaction, ring the bell of each member it mentions;
        an issue's history also says that someone commented."""
        about = self._visible(actor, subject, subject_id)
        project = self._open_for_writing(actor, about)
        comment = self.comments.add(
            Comment(
                task_id=about.id if isinstance(about, Task) else None,
                issue_id=about.id if isinstance(about, Issue) else None,
                author_id=actor.id,
                body=data.body,
                created_at=self.clock.now(),
            )
        )
        if isinstance(about, Issue):
            self.issues.commented(actor, about)
        if "@" in data.body:
            members = self.projects.members(project.id)
            people = mentioned(data.body, [(member.id, member.name) for member in members])
            self.inbox.mentioned(actor, about, people)
        self.session.commit()
        return CommentRead.model_validate(comment)

    def delete(self, actor: User, comment_id: int) -> None:
        """Delete your own comment, or as an admin anyone's. Notifications it caused stay, and so
        does the line in an issue's history."""
        comment = self.comments.get(comment_id)
        if comment is None:
            raise NotFoundError(f"Comment {comment_id} not found.")
        try:
            if comment.task_id is not None:
                about: Task | Issue = self._visible(actor, "task", comment.task_id)
            else:
                about = self._visible(actor, "issue", comment.issue_id)
        except NotFoundError:  # say nothing about a task or issue they can't open
            raise NotFoundError(f"Comment {comment_id} not found.") from None
        if not actor.is_admin and comment.author_id != actor.id:
            raise PermissionDeniedError("You can only delete your own comments.")
        self._open_for_writing(actor, about)
        self.comments.delete(comment)
        self.session.commit()

    def _visible(self, actor: User, subject: Subject, subject_id: int) -> Task | Issue:
        service = self.issues if subject == "issue" else self.tasks
        return service.get_visible(actor, subject_id)

    def _open_for_writing(self, actor: User, about: Task | Issue) -> Project:
        """The project, share-locked so it can't be paused or archived before this change is
        saved; 409 if it is archived, or for an employee on hold."""
        project = self.tasks.project_for_change(about.project_id)
        if not actor.is_admin and not project.ongoing:
            raise ConflictError(
                f"This project is {project.status.value}, so only admins can change its comments."
            )
        return project
