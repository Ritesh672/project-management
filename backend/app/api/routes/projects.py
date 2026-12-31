"""Projects. Everyone signed in can read the projects they may see; only admins change them."""

from collections.abc import Sequence
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import (
    AdminUser,
    ClockDep,
    CurrentUser,
    DashboardServiceDep,
    DbSession,
    StorageDep,
)
from app.api.params import Limit, Offset, PathId, Search
from app.api.responses import SIGNED_IN, ErrorResponse
from app.models.enums import ProjectStatus
from app.schemas.common import Page
from app.schemas.dashboards import ProjectOverview
from app.schemas.projects import (
    PersonRef,
    ProjectCreate,
    ProjectRead,
    ProjectResumed,
    ProjectUpdate,
)
from app.services.projects import ProjectService

router = APIRouter(prefix="/projects", tags=["projects"], responses=SIGNED_IN)

_ADMIN_ONLY = {403: {"model": ErrorResponse, "description": "Admins only"}}
_NOT_FOUND = {404: {"model": ErrorResponse, "description": "No such project, or not one of yours"}}


def get_project_service(db: DbSession, clock: ClockDep) -> ProjectService:
    """Build the service for one request."""
    return ProjectService(db, clock)


Service = Annotated[ProjectService, Depends(get_project_service)]


@router.get("", response_model=Page[ProjectRead], summary="Projects")
def list_projects(
    actor: CurrentUser,
    service: Service,
    limit: Limit = 50,
    offset: Offset = 0,
    q: Search = None,
    status: ProjectStatus | None = None,
    archived: Annotated[
        bool, Query(description="Only archived projects, most recently archived first")
    ] = False,
) -> Page[ProjectRead]:
    """Newest first, with task counts and progress; archived projects only with
    `archived=true`. Employees see projects they have tasks in, and never archived ones."""
    return service.list(
        actor, search=q, status=status, archived=archived, limit=limit, offset=offset
    )


@router.post(
    "",
    response_model=ProjectRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a project",
    responses={**_ADMIN_ONLY, 409: {"model": ErrorResponse, "description": "Name already used"}},
)
def create_project(actor: AdminUser, body: ProjectCreate, service: Service) -> ProjectRead:
    """The creating admin manages it unless another active admin is named."""
    return service.create(actor, body)


@router.get(
    "/{project_id}", response_model=ProjectRead, summary="One project", responses=_NOT_FOUND
)
def get_project(actor: CurrentUser, project_id: PathId, service: Service) -> ProjectRead:
    """Details with task counts and progress."""
    return service.get(actor, project_id)


@router.get(
    "/{project_id}/members",
    response_model=list[PersonRef],
    summary="A project's members",
    responses=_NOT_FOUND,
)
def list_project_members(
    actor: CurrentUser, project_id: PathId, service: Service
) -> Sequence[PersonRef]:
    """Its manager and the active people with a task in it, by name: who a comment can mention."""
    return service.members(actor, project_id)


@router.get(
    "/{project_id}/overview",
    response_model=ProjectOverview,
    summary="Project overview",
    responses=_NOT_FOUND,
)
def project_overview(
    actor: CurrentUser,
    project_id: PathId,
    service: DashboardServiceDep,
) -> ProjectOverview:
    """Health, people by status, completed work over time (burnup) and what's due this week.
    Employees see the same view of their own tasks."""
    return service.project_overview(actor, project_id)


@router.patch(
    "/{project_id}",
    response_model=ProjectRead,
    summary="Edit a project",
    responses={
        **_ADMIN_ONLY,
        **_NOT_FOUND,
        409: {
            "model": ErrorResponse,
            "description": "Name already used, or archived (then only a new manager may be set)",
        },
    },
)
def update_project(
    actor: AdminUser, project_id: PathId, body: ProjectUpdate, service: Service
) -> ProjectRead:
    """Partial update of name, description, dates or manager. On an archived project only
    `manager_id`, sent alone, may change, so an admin who leaves can hand it over."""
    return service.update(actor, project_id, body)


_WRONG_STATE = {409: {"model": ErrorResponse, "description": "Not allowed from its current state"}}
_STATE_CHANGE = {**_ADMIN_ONLY, **_NOT_FOUND, **_WRONG_STATE}


@router.post(
    "/{project_id}/pause",
    response_model=ProjectRead,
    summary="Pause a project",
    responses=_STATE_CHANGE,
)
def pause_project(actor: AdminUser, project_id: PathId, service: Service) -> ProjectRead:
    """Planning or active becomes paused: its tasks freeze for employees, nothing in it counts
    as late or as this week's work, and no emails go out about it."""
    return service.pause(actor, project_id)


@router.post(
    "/{project_id}/resume",
    response_model=ProjectResumed,
    summary="Resume a paused project",
    responses=_STATE_CHANGE,
)
def resume_project(actor: AdminUser, project_id: PathId, service: Service) -> ProjectResumed:
    """Paused becomes active. Open due dates and the deadline move later by the working days it
    was paused (from the day it was paused up to, not including, today)."""
    return service.resume(actor, project_id)


@router.post(
    "/{project_id}/complete",
    response_model=ProjectRead,
    summary="Complete a project",
    responses=_STATE_CHANGE,
)
def complete_project(actor: AdminUser, project_id: PathId, service: Service) -> ProjectRead:
    """Planning, active or paused becomes completed. Open tasks stay as they are; it can be
    reopened."""
    return service.complete(actor, project_id)


@router.post(
    "/{project_id}/reopen",
    response_model=ProjectRead,
    summary="Reopen a completed project",
    responses=_STATE_CHANGE,
)
def reopen_project(actor: AdminUser, project_id: PathId, service: Service) -> ProjectRead:
    """Completed becomes active."""
    return service.reopen(actor, project_id)


@router.post(
    "/{project_id}/archive",
    response_model=ProjectRead,
    summary="Archive a project",
    responses=_STATE_CHANGE,
)
def archive_project(actor: AdminUser, project_id: PathId, service: Service) -> ProjectRead:
    """Put a project away with who and when; it keeps its status. Until restored it leaves the
    lists and every count, gets no emails, is read-only for everyone and is 404 to employees.
    Its open AI plan is discarded."""
    return service.archive(actor, project_id)


@router.post(
    "/{project_id}/restore",
    response_model=ProjectRead,
    summary="Restore an archived project",
    responses=_STATE_CHANGE,
)
def restore_project(actor: AdminUser, project_id: PathId, service: Service) -> ProjectRead:
    """Back exactly as it was: same status and dates, nothing moves."""
    return service.restore(actor, project_id)


@router.delete(
    "/{project_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a project and its tasks",
    responses={**_ADMIN_ONLY, **_NOT_FOUND},
)
def delete_project(_: AdminUser, project_id: PathId, service: Service, storage: StorageDep) -> None:
    """Deletes its tasks, AI plans and files too; the UI confirms with the task count first."""
    service.delete(project_id, storage)
