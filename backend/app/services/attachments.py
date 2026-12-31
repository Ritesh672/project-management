"""Files on a task or a project: who may add, open and delete them, and keeping the row and the
stored file together.

The row is the truth. A file is written before its row is saved, and removed again if that fails;
it is deleted only after its row is. So a crash in between can leave a file nobody can reach.
"""

from collections.abc import Sequence
from pathlib import Path
from typing import BinaryIO, Literal
from uuid import uuid4

from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import (
    BusinessRuleError,
    ConflictError,
    FileTooLargeError,
    NotFoundError,
    PermissionDeniedError,
    UnsupportedFileError,
)
from app.core.storage import FileStorage
from app.models import Attachment, Project, Task, User
from app.models.enums import FileType
from app.repositories.attachments import AttachmentRepository
from app.repositories.projects import ProjectRepository
from app.schemas.attachments import AttachmentRead
from app.services.file_checks import FIRST_BYTES, clean_filename, detect_type, ensure_extension
from app.services.projects import ProjectService, ensure_not_archived
from app.services.tasks import TaskService

MAX_BYTES = 10 * 1024 * 1024
MAX_FILES = 20  # on one task, and on one project itself
TOO_LARGE = "This file is too large. Files can be up to 10 MB."  # nginx says the same

Parent = Literal["task", "project"]


class AttachmentService:
    """Whoever can open a task or a project can open its files. A task's files are added by its
    assignee, a project's by any member; people delete their own. Admins may do all of it."""

    def __init__(
        self, session: Session, clock: Clock, settings: Settings, storage: FileStorage
    ) -> None:
        self.session = session
        self.clock = clock
        self.storage = storage
        self.attachments = AttachmentRepository(session)
        self.projects = ProjectRepository(session)
        self.tasks = TaskService(session, clock, settings)
        self.project_service = ProjectService(session, clock)

    def list(self, actor: User, parent: Parent, parent_id: int) -> Sequence[AttachmentRead]:
        """Its files, newest first; 404 if the actor can't open the task or project."""
        project, task = self._visible(actor, parent, parent_id)
        rows = self.attachments.listed(project.id, task.id if task else None)
        return [AttachmentRead.model_validate(row) for row in rows]

    def add(
        self, actor: User, parent: Parent, parent_id: int, filename: str | None, source: BinaryIO
    ) -> AttachmentRead:
        """Check and store a file. Its bytes are written before anything is locked, so a slow
        upload holds up nobody; whether it may be added is checked again under the lock."""
        project, _ = self._ensure_may_add(actor, parent, parent_id)
        name = clean_filename(filename)
        kind = _type_of(name, source)
        key = uuid4().hex
        try:
            size = self.storage.write(key, source, at_most=MAX_BYTES + 1)
            if size > MAX_BYTES:
                raise FileTooLargeError(TOO_LARGE)
            if self.projects.get_for_update(project.id) is None:
                raise NotFoundError(f"{parent.capitalize()} {parent_id} not found.")
            project, task = self._ensure_may_add(actor, parent, parent_id)
            row = self.attachments.add(
                Attachment(
                    project_id=project.id,
                    task_id=task.id if task else None,
                    filename=name,
                    content_type=kind,
                    size_bytes=size,
                    storage_key=key,
                    uploaded_by=actor,
                    created_at=self.clock.now(),
                )
            )
            self.session.commit()
        except BaseException:
            self.storage.remove(key)
            raise
        return AttachmentRead.model_validate(row)

    def open(self, actor: User, attachment_id: int) -> tuple[Attachment, Path]:
        """A file's row and where its bytes are; 404 too when they are missing."""
        row, _ = self._get_visible(actor, attachment_id)
        path = self.storage.find(row.storage_key)
        if path is None:
            raise _not_found(attachment_id)
        return row, path

    def delete(self, actor: User, attachment_id: int) -> None:
        """Delete your own file, or as an admin anyone's: its row, then its bytes."""
        row = self._get_deletable(actor, attachment_id)
        self.projects.get_for_update(row.project_id)
        row = self._get_deletable(actor, attachment_id)  # as it is now that its project is locked
        self.attachments.delete(row)
        self.session.commit()
        self.storage.remove(row.storage_key)

    # rules and helpers

    def _visible(self, actor: User, parent: Parent, parent_id: int) -> tuple[Project, Task | None]:
        if parent == "task":
            task = self.tasks.get_visible(actor, parent_id)
            return task.project, task
        return self.project_service.get_visible(actor, parent_id), None

    def _ensure_may_add(
        self, actor: User, parent: Parent, parent_id: int
    ) -> tuple[Project, Task | None]:
        """The project, and the task if it is one, that the file goes on: visible (404), theirs to
        add to (403), open for changes and not full (409)."""
        project, task = self._visible(actor, parent, parent_id)
        if task is not None and not actor.is_admin and task.assignee_id != actor.id:
            raise PermissionDeniedError(
                "Only this task's assignee or an admin can add files to it."
            )
        _ensure_open(actor, project)
        if self.attachments.count(project.id, task.id if task else None) >= MAX_FILES:
            raise ConflictError(f"This {parent} already has {MAX_FILES} files. Delete one first.")
        return project, task

    def _get_visible(self, actor: User, attachment_id: int) -> tuple[Attachment, Project]:
        row = self.attachments.get(attachment_id)
        if row is None:
            raise _not_found(attachment_id)
        try:
            return row, self.project_service.get_visible(actor, row.project_id)
        except NotFoundError:  # say nothing about a project they can't open
            raise _not_found(attachment_id) from None

    def _get_deletable(self, actor: User, attachment_id: int) -> Attachment:
        row, project = self._get_visible(actor, attachment_id)
        if not actor.is_admin and row.uploaded_by_id != actor.id:
            raise PermissionDeniedError("You can only delete files you uploaded.")
        _ensure_open(actor, project)
        return row


def _ensure_open(actor: User, project: Project) -> None:
    """409 if the project is archived, or for an employee on hold."""
    ensure_not_archived(project)
    if not actor.is_admin and not project.ongoing:
        raise ConflictError(
            f"This project is {project.status.value}, so only admins can change its files."
        )


def _type_of(name: str, source: BinaryIO) -> FileType:
    """The file's type, from its first bytes, when its name agrees. Leaves `source` at the start."""
    first = source.read(FIRST_BYTES)
    source.seek(0)
    if not first:
        raise BusinessRuleError("This file is empty.", field="file")
    kind = detect_type(first)
    if kind is None:
        raise UnsupportedFileError("Only PNG, JPEG, GIF and WebP images and PDFs can be attached.")
    ensure_extension(name, kind)
    return kind


def _not_found(attachment_id: int) -> NotFoundError:
    return NotFoundError(f"File {attachment_id} not found.")
