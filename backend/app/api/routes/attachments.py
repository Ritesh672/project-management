"""Files on a task or a project, for admins and the project's members."""

from collections.abc import Sequence
from typing import Annotated

from fastapi import APIRouter, Depends, File, UploadFile, status
from fastapi.responses import FileResponse

from app.api.deps import ClockDep, CurrentUser, DbSession, SettingsDep, StorageDep
from app.api.params import PathId
from app.api.responses import SIGNED_IN, errors
from app.models.enums import FileType
from app.schemas.attachments import AttachmentRead
from app.services.attachments import AttachmentService

router = APIRouter(tags=["attachments"], responses=SIGNED_IN)

_NO_TASK = errors({404: "No such task, or not in a project of yours"})
_NO_PROJECT = errors({404: "No such project, or not one of yours"})
_NO_FILE = errors({404: "No such file, or not in a project of yours"})
_REFUSED = errors(
    {
        409: "It already has 20 files; or the project is archived, or paused or completed "
        "(employees)",
        413: "Over 10 MB",
        415: "Not a PNG, JPEG, GIF or WebP image or a PDF, or its name says something else",
    }
)
_BYTES = {
    200: {
        "description": "The file, with the type found when it was uploaded",
        "content": {
            kind.value: {"schema": {"type": "string", "format": "binary"}} for kind in FileType
        },
    }
}


def get_attachment_service(
    db: DbSession, clock: ClockDep, settings: SettingsDep, storage: StorageDep
) -> AttachmentService:
    """Build the service for one request."""
    return AttachmentService(db, clock, settings, storage)


Service = Annotated[AttachmentService, Depends(get_attachment_service)]
Upload = Annotated[
    UploadFile, File(description="A PNG, JPEG, GIF or WebP image or a PDF, up to 10 MB")
]


@router.get(
    "/tasks/{task_id}/attachments",
    response_model=list[AttachmentRead],
    summary="A task's files",
    responses=_NO_TASK,
)
def list_task_files(
    actor: CurrentUser, task_id: PathId, service: Service
) -> Sequence[AttachmentRead]:
    """Newest first, at most 20."""
    return service.list(actor, "task", task_id)


@router.post(
    "/tasks/{task_id}/attachments",
    response_model=AttachmentRead,
    status_code=status.HTTP_201_CREATED,
    summary="Add a file to a task",
    responses={
        **_NO_TASK,
        **errors({403: "Employees may only add files to their own tasks"}),
        **_REFUSED,
    },
)
def add_task_file(
    actor: CurrentUser, task_id: PathId, file: Upload, service: Service
) -> AttachmentRead:
    """The type is read from the bytes, and the name's extension must match it."""
    return service.add(actor, "task", task_id, file.filename, file.file)


@router.get(
    "/projects/{project_id}/attachments",
    response_model=list[AttachmentRead],
    summary="A project's own files",
    responses=_NO_PROJECT,
)
def list_project_files(
    actor: CurrentUser, project_id: PathId, service: Service
) -> Sequence[AttachmentRead]:
    """Newest first, at most 20; its tasks' files are listed with each task."""
    return service.list(actor, "project", project_id)


@router.post(
    "/projects/{project_id}/attachments",
    response_model=AttachmentRead,
    status_code=status.HTTP_201_CREATED,
    summary="Add a file to a project",
    responses={**_NO_PROJECT, **_REFUSED},
)
def add_project_file(
    actor: CurrentUser, project_id: PathId, file: Upload, service: Service
) -> AttachmentRead:
    """As on a task, but any member may."""
    return service.add(actor, "project", project_id, file.filename, file.file)


@router.get(
    "/attachments/{attachment_id}/file",
    response_class=FileResponse,
    summary="Open or download a file",
    responses={**_BYTES, **_NO_FILE},
)
def open_file(actor: CurrentUser, attachment_id: PathId, service: Service) -> FileResponse:
    """Images are sent to be shown in the page, PDFs as a download."""
    row, path = service.open(actor, attachment_id)
    return FileResponse(
        path,
        media_type=row.content_type.value,
        filename=row.filename,
        content_disposition_type=(
            "inline" if row.content_type.value.startswith("image/") else "attachment"
        ),
        headers={
            "X-Content-Type-Options": "nosniff",  # never guessed to be a web page
            "Cache-Control": "private, no-store",  # no copy left on a shared computer
        },
    )


@router.delete(
    "/attachments/{attachment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a file",
    responses={
        **_NO_FILE,
        **errors(
            {
                403: "Someone else's file (employees)",
                409: "The project is archived, or paused or completed (employees)",
            }
        ),
    },
)
def delete_file(actor: CurrentUser, attachment_id: PathId, service: Service) -> None:
    """One you uploaded; admins may delete any."""
    service.delete(actor, attachment_id)
