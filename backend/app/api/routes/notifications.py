"""The in-app inbox behind the bell: your own notifications, whoever you are."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import ClockDep, CurrentUser, DbSession
from app.api.params import Limit, Offset, PathId
from app.api.responses import SIGNED_IN, errors
from app.schemas.common import Page
from app.schemas.notifications import NotificationRead, UnreadCount
from app.services.inbox import InboxService

router = APIRouter(prefix="/notifications", tags=["notifications"], responses=SIGNED_IN)


def get_inbox_service(db: DbSession, clock: ClockDep) -> InboxService:
    """Build the service for one request."""
    return InboxService(db, clock)


Service = Annotated[InboxService, Depends(get_inbox_service)]


@router.get("", response_model=Page[NotificationRead], summary="Your notifications")
def list_notifications(
    actor: CurrentUser,
    service: Service,
    unread: Annotated[bool, Query(description="Only the ones you haven't read")] = False,
    limit: Limit = 50,
    offset: Offset = 0,
) -> Page[NotificationRead]:
    """What you were told, newest first."""
    return service.list(actor, unread=unread, limit=limit, offset=offset)


@router.get("/unread-count", response_model=UnreadCount, summary="How many you haven't read")
def count_unread_notifications(actor: CurrentUser, service: Service) -> UnreadCount:
    """The number on the bell; the app asks every 30 seconds."""
    return service.unread_count(actor)


@router.post(
    "/{notification_id}/read",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Mark one read",
    responses=errors({404: "No such notification, or not yours"}),
)
def mark_notification_read(actor: CurrentUser, notification_id: PathId, service: Service) -> None:
    """Marking it again changes nothing."""
    service.mark_read(actor, notification_id)


@router.post(
    "/read-all", status_code=status.HTTP_204_NO_CONTENT, summary="Mark all your notifications read"
)
def mark_all_notifications_read(actor: CurrentUser, service: Service) -> None:
    """Other people's are untouched."""
    service.mark_all_read(actor)
