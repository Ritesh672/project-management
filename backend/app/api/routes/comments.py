"""Comments on a task, for admins and the project's members."""

from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.api.deps import ClockDep, CurrentUser, DbSession, SettingsDep
from app.api.params import Limit, Offset, PathId
from app.api.responses import SIGNED_IN, errors
from app.schemas.comments import CommentCreate, CommentRead
from app.schemas.common import Page
from app.services.comments import CommentService

router = APIRouter(tags=["comments"], responses=SIGNED_IN)

_NO_TASK = errors({404: "No such task, or not in a project of yours"})
_CLOSED = errors({409: "The project is archived, or paused or completed (employees)"})


def get_comment_service(db: DbSession, clock: ClockDep, settings: SettingsDep) -> CommentService:
    """Build the service for one request."""
    return CommentService(db, clock, settings)


Service = Annotated[CommentService, Depends(get_comment_service)]


@router.get(
    "/tasks/{task_id}/comments",
    response_model=Page[CommentRead],
    summary="A task's comments",
    responses=_NO_TASK,
)
def list_comments(
    actor: CurrentUser,
    task_id: PathId,
    service: Service,
    limit: Limit = 50,
    offset: Offset = 0,
) -> Page[CommentRead]:
    """Newest first."""
    return service.list(actor, task_id, limit=limit, offset=offset)


@router.post(
    "/tasks/{task_id}/comments",
    response_model=CommentRead,
    status_code=status.HTTP_201_CREATED,
    summary="Comment on a task",
    responses={**_NO_TASK, **_CLOSED},
)
def add_comment(
    actor: CurrentUser, task_id: PathId, body: CommentCreate, service: Service
) -> CommentRead:
    """`@Full Name` notifies that member of the project in the app; other names are plain text."""
    return service.add(actor, task_id, body)


@router.delete(
    "/comments/{comment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a comment",
    responses={
        **errors(
            {
                403: "Someone else's comment (employees)",
                404: "No such comment, or not in a project of yours",
            }
        ),
        **_CLOSED,
    },
)
def delete_comment(actor: CurrentUser, comment_id: PathId, service: Service) -> None:
    """Your own; admins may delete any."""
    service.delete(actor, comment_id)
