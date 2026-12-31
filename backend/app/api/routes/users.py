"""People management. Every route here is admin-only."""

from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.api.deps import AdminUser, ClockDep, DbSession, SettingsDep
from app.api.params import Limit, Offset, PathId, PeopleSearch
from app.api.responses import SIGNED_IN, ErrorResponse
from app.core.config import Settings
from app.models import User
from app.models.enums import Role
from app.schemas.common import Page
from app.schemas.users import (
    InviteRead,
    InviteRequest,
    UserCreate,
    UserRead,
    UserUpdate,
    UserWithWorkload,
)
from app.services.users import Invite, UserService

router = APIRouter(prefix="/users", tags=["people"], responses=SIGNED_IN)

_ADMIN_ONLY = {
    401: {"model": ErrorResponse, "description": "Not signed in"},
    403: {"model": ErrorResponse, "description": "Admins only"},
}


def get_user_service(db: DbSession, clock: ClockDep, settings: SettingsDep) -> UserService:
    """Build the service for one request."""
    return UserService(db, clock, settings)


Service = Annotated[UserService, Depends(get_user_service)]


def _invite_read(invite: Invite, settings: Settings) -> InviteRead:
    return InviteRead(
        user=UserRead.model_validate(invite.user),
        delivery=invite.delivery,
        invite_url=invite.url,
        expires_at=invite.expires_at,
        link_hours=settings.password_token_hours,
    )


@router.get("", response_model=Page[UserWithWorkload], summary="People", responses=_ADMIN_ONLY)
def list_users(
    _: AdminUser,
    service: Service,
    limit: Limit = 50,
    offset: Offset = 0,
    q: PeopleSearch = None,
    role: Role | None = None,
    include_inactive: bool = False,
) -> Page[UserWithWorkload]:
    """Everyone, with open tasks, open estimated hours and overdue tasks."""
    return service.list(
        search=q, role=role, include_inactive=include_inactive, limit=limit, offset=offset
    )


@router.post(
    "",
    response_model=InviteRead,
    status_code=status.HTTP_201_CREATED,
    summary="Add a person",
    responses={**_ADMIN_ONLY, 409: {"model": ErrorResponse, "description": "Email already used"}},
)
def create_user(
    _: AdminUser, body: UserCreate, service: Service, settings: SettingsDep
) -> InviteRead:
    """Create the account. Their invite is emailed (`delivery: email`), or with email off the
    one-time link they use to set a password is returned to copy (`delivery: link`)."""
    return _invite_read(service.create(body), settings)


@router.get(
    "/{user_id}",
    response_model=UserWithWorkload,
    summary="One person",
    responses={**_ADMIN_ONLY, 404: {"model": ErrorResponse, "description": "No such person"}},
)
def get_user(_: AdminUser, user_id: PathId, service: Service) -> UserWithWorkload:
    """One person with their workload."""
    return service.get(user_id)


@router.patch(
    "/{user_id}",
    response_model=UserRead,
    summary="Edit, change role or deactivate",
    responses={
        **_ADMIN_ONLY,
        404: {"model": ErrorResponse, "description": "No such person"},
        409: {
            "model": ErrorResponse,
            "description": "Email used, or a change to your own account that isn't allowed",
        },
    },
)
def update_user(acting: AdminUser, user_id: PathId, body: UserUpdate, service: Service) -> User:
    """Partial update. Deactivating someone unassigns their unfinished tasks and issues."""
    return service.update(acting, user_id, body)


@router.post(
    "/{user_id}/invite",
    response_model=InviteRead,
    summary="New invite or reset link",
    responses={
        **_ADMIN_ONLY,
        404: {"model": ErrorResponse, "description": "No such person"},
        409: {"model": ErrorResponse, "description": "The person is deactivated"},
        422: {"model": ErrorResponse, "description": "Email asked for where it can't be used"},
    },
)
def reissue_link(
    _: AdminUser,
    user_id: PathId,
    service: Service,
    settings: SettingsDep,
    body: InviteRequest | None = None,
) -> InviteRead:
    """A lost invite (emailed again, or a link to copy) or a forgotten password (always a link
    to copy); the previous link stops working."""
    return _invite_read(service.reissue_link(user_id, body.send if body else None), settings)
