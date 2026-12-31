"""Plan with AI: ask for a plan, follow it, re-plan, approve, retry or discard. Admins only.

Asking only queues the plan; the worker drafts it (`python -m app.worker`). The screen polls
`GET /plans/{id}` until it is ready or failed.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.api.deps import AdminUser, ClockDep, DbSession, SettingsDep
from app.api.params import PathId
from app.api.responses import SIGNED_IN, ErrorResponse
from app.schemas.plans import DraftEdits, PlanApplied, PlanCreate, PlanRead
from app.services.plans import PlanService

router = APIRouter(tags=["ai plans"], responses=SIGNED_IN)

_ADMIN = {403: {"model": ErrorResponse, "description": "Admins only"}}
_NOT_FOUND = {404: {"model": ErrorResponse, "description": "No such plan or project"}}
_BUSY = {409: {"model": ErrorResponse, "description": "Not in a state that allows this"}}
_RULES = {422: {"model": ErrorResponse, "description": "Invalid input, or a rule it breaks"}}


def get_plan_service(db: DbSession, clock: ClockDep, settings: SettingsDep) -> PlanService:
    """Build the service for one request."""
    return PlanService(db, clock, settings)


Service = Annotated[PlanService, Depends(get_plan_service)]


@router.post(
    "/projects/{project_id}/plans",
    response_model=PlanRead,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Ask for a plan",
    responses={
        **_ADMIN,
        **_NOT_FOUND,
        409: {
            "model": ErrorResponse,
            "description": "The project has a plan in progress (its id in details), or is paused "
            "or completed",
        },
        **_RULES,
        503: {"model": ErrorResponse, "description": "AI planning isn't set up (no key)"},
    },
)
def create_plan(
    actor: AdminUser, project_id: PathId, body: PlanCreate, service: Service
) -> PlanRead:
    """Queue a plan from a scope (the AI decides the steps, or the admin gives them) or from a
    meeting transcript. One open plan per project."""
    return service.create(actor, project_id, body)


@router.get(
    "/projects/{project_id}/plans",
    response_model=list[PlanRead],
    summary="A project's plans",
    responses={**_ADMIN, **_NOT_FOUND},
)
def list_plans(_: AdminUser, project_id: PathId, service: Service) -> list[PlanRead]:
    """Newest first: the screen looks for one queued, running or ready."""
    return service.list(project_id)


@router.get(
    "/plans/{plan_id}",
    response_model=PlanRead,
    summary="One plan",
    responses={**_ADMIN, **_NOT_FOUND},
)
def get_plan(_: AdminUser, plan_id: PathId, service: Service) -> PlanRead:
    """Status, progress and, once ready, the draft: steps, tasks with person, due date, reason
    and flags, and how far past the deadline it runs."""
    return service.get(plan_id)


@router.post(
    "/plans/{plan_id}/allocate",
    response_model=PlanRead,
    summary="Re-plan dates",
    responses={**_ADMIN, **_NOT_FOUND, **_BUSY, **_RULES},
)
def allocate_plan(_: AdminUser, plan_id: PathId, body: DraftEdits, service: Service) -> PlanRead:
    """Save the admin's edits and place the draft again on the project and team as they are now.
    People and dates the admin changed are kept."""
    return service.allocate(plan_id, body)


@router.post(
    "/plans/{plan_id}/apply",
    response_model=PlanApplied,
    status_code=status.HTTP_201_CREATED,
    summary="Create the tasks",
    responses={**_ADMIN, **_NOT_FOUND, **_BUSY, **_RULES},
)
def apply_plan(
    actor: AdminUser, plan_id: PathId, body: DraftEdits, service: Service
) -> PlanApplied:
    """Create the ticked tasks as edited, all or none. The plan's text is deleted."""
    return service.apply(actor, plan_id, body)


@router.post(
    "/plans/{plan_id}/retry",
    response_model=PlanRead,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Try again",
    responses={
        **_ADMIN,
        **_NOT_FOUND,
        **_BUSY,
        503: {"model": ErrorResponse, "description": "No key"},
    },
)
def retry_plan(_: AdminUser, plan_id: PathId, service: Service) -> PlanRead:
    """Queue a failed plan again with its stored text."""
    return service.retry(plan_id)


@router.delete(
    "/plans/{plan_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Discard a plan",
    responses={**_ADMIN, **_NOT_FOUND, **_BUSY},
)
def discard_plan(_: AdminUser, plan_id: PathId, service: Service) -> None:
    """Discard a plan and its text (not once its tasks were created)."""
    service.discard(plan_id)
