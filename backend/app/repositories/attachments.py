"""Every query on attachments."""

from sqlalchemy import func, select
from sqlalchemy.orm import selectinload
from sqlalchemy.sql.elements import ColumnElement

from app.models import Attachment
from app.repositories.base import Repository


class AttachmentRepository(Repository[Attachment]):
    """Data access for the attachments table. Without a `task_id`, a project's files are the ones
    on the project itself."""

    model = Attachment

    def get(self, record_id: int) -> Attachment | None:
        """The file's row, read fresh: another request may have deleted it while this one waited
        for a lock."""
        return self.session.get(Attachment, record_id, populate_existing=True)

    def listed(self, project_id: int, task_id: int | None) -> list[Attachment]:
        """The files of a task, or of the project itself, with who uploaded them, newest first."""
        rows = self.session.scalars(
            select(Attachment)
            .where(*self._on(project_id, task_id))
            .options(selectinload(Attachment.uploaded_by))
            .order_by(Attachment.created_at.desc(), Attachment.id.desc())
        )
        return list(rows)

    def count(self, project_id: int, task_id: int | None) -> int:
        """How many files the task, or the project itself, has."""
        query = select(func.count(Attachment.id)).where(*self._on(project_id, task_id))
        return self.session.scalar(query) or 0

    @staticmethod
    def _on(project_id: int, task_id: int | None) -> list[ColumnElement[bool]]:
        # SQLAlchemy writes `== None` as IS NULL
        return [Attachment.project_id == project_id, Attachment.task_id == task_id]
