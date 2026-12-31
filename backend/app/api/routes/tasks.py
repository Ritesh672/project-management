"""Tasks. One query object (filters, search, sort, paging) serves every task list."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import AdminUser, ClockDep, CurrentUser, DbSession, SettingsDep, StorageDep
from app.api.params import PathId
from app.api.responses import SIGNED_IN, ErrorResponse
from app.schemas.common import Page
from app.schemas.tasks import (
    ProjectTaskQuery,
    TaskCreate,
    TaskMove,
    TaskQuery,
    TaskRead,
    TaskUpdate,
)
from app.services.tasks import TaskService

router = APIRouter(tags=["tasks"], responses=SIGNED_IN)

_NOT_FOUND = {
    404: {
        "model": ErrorResponse,
        "description": "No such task or project, or not a project of yours",
    }
}
_ADMIN_ONLY = {403: {"model": ErrorResponse, "description": "Admins only"}}
_ARCHIVED = {409: {"model": ErrorResponse, "description": "The project is archived"}}


def get_task_service(db: DbSession, clock: ClockDep, settings: SettingsDep) -> TaskService:
    """Build the service for one request."""
    return TaskService(db, clock, settings)


Service = Annotated[TaskService, Depends(get_task_service)]
Filters = Annotated[TaskQuery, Query()]
ProjectFilters = Annotated[ProjectTaskQuery, Query()]  # the project comes from the path


@router.get(
    "/projects/{project_id}/tasks",
    response_model=Page[TaskRead],
    summary="A project's tasks",
    responses=_NOT_FOUND,
)
def list_project_tasks(
    actor: CurrentUser, project_id: PathId, query: ProjectFilters, service: Service
) -> Page[TaskRead]:
    """404 for a missing project; an empty page for a project with no tasks."""
    return service.search_project(actor, project_id, query)


@router.post(
    "/projects/{project_id}/tasks",
    response_model=TaskRead,
    status_code=status.HTTP_201_CREATED,
    summary="Add a task to a project",
    responses={**_NOT_FOUND, **_ADMIN_ONLY, **_ARCHIVED},
)
def create_task(
    actor: AdminUser, project_id: PathId, body: TaskCreate, service: Service
) -> TaskRead:
    """The assignee, if given, must be an active employee."""
    return service.create(actor, project_id, body)


@router.get("/tasks", response_model=Page[TaskRead], summary="Tasks across projects")
def list_tasks(actor: CurrentUser, query: Filters, service: Service) -> Page[TaskRead]:
    """Every task for admins (filter with `project_id`); an employee's own tasks for employees."""
    return service.search(actor, query)


@router.get("/tasks/{task_id}", response_model=TaskRead, summary="One task", responses=_NOT_FOUND)
def get_task(actor: CurrentUser, task_id: PathId, service: Service) -> TaskRead:
    """Admins see any task; employees any of a project they are a member of."""
    return service.get(actor, task_id)


@router.patch(
    "/tasks/{task_id}",
    response_model=TaskRead,
    summary="Edit a task or change its status",
    responses={
        **_NOT_FOUND,
        403: {
            "model": ErrorResponse,
            "description": "Employees: only the status and blocked flag of their own tasks",
        },
        409: {
            "model": ErrorResponse,
            "description": "The project is archived, or paused or completed (employees)",
        },
    },
)
def update_task(
    actor: CurrentUser, task_id: PathId, body: TaskUpdate, service: Service
) -> TaskRead:
    """Completing a task records when; reopening clears it."""
    return service.update(actor, task_id, body)


@router.patch(
    "/tasks/{task_id}/move",
    response_model=TaskRead,
    summary="Move a card on the board",
    responses={
        404: {"model": ErrorResponse, "description": "No such task, or not in a project of yours"},
        403: {"model": ErrorResponse, "description": "Employees may only move their own cards"},
        409: {
            "model": ErrorResponse,
            "description": "`after_id` is no longer in that column; or the project is archived, "
            "or paused or completed (employees)",
        },
    },
)
def move_task(actor: CurrentUser, task_id: PathId, body: TaskMove, service: Service) -> TaskRead:
    """The card goes to the `status` column, right after `after_id` or, when null, at the top. A
    change of column changes the status, as an edit does; moving it to where it already is changes
    nothing."""
    return service.move(actor, task_id, body)


@router.delete(
    "/tasks/{task_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a task",
    responses={**_NOT_FOUND, **_ADMIN_ONLY, **_ARCHIVED},
)
def delete_task(_: AdminUser, task_id: PathId, service: Service, storage: StorageDep) -> None:
    """Remove one task, with its comments and files."""
    service.delete(task_id, storage)
