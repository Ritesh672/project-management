"""Issues: problems raised in a project, for admins and the project's members."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import ClockDep, CurrentUser, DbSession, SettingsDep
from app.api.params import Limit, Offset, PathId
from app.api.responses import SIGNED_IN, errors
from app.schemas.common import Page
from app.schemas.issues import (
    IssueCreate,
    IssueEventRead,
    IssueQuery,
    IssueRead,
    IssueStatusChange,
    IssueUpdate,
)
from app.services.issues import IssueService

router = APIRouter(tags=["issues"], responses=SIGNED_IN)

_NO_PROJECT = errors({404: "No such project, or not one of yours"})
_NO_ISSUE = errors({404: "No such issue, or not in a project of yours"})
_ON_HOLD = "The project is archived, or paused or completed (employees)"


def get_issue_service(db: DbSession, clock: ClockDep, settings: SettingsDep) -> IssueService:
    """Build the service for one request."""
    return IssueService(db, clock, settings)


Service = Annotated[IssueService, Depends(get_issue_service)]
Filters = Annotated[IssueQuery, Query()]


@router.get(
    "/projects/{project_id}/issues",
    response_model=Page[IssueRead],
    summary="A project's issues",
    responses=_NO_PROJECT,
)
def list_issues(
    actor: CurrentUser, project_id: PathId, query: Filters, service: Service
) -> Page[IssueRead]:
    """Newest first. Members see every issue of the project, not only their own."""
    return service.list(actor, project_id, query)


@router.post(
    "/projects/{project_id}/issues",
    response_model=IssueRead,
    status_code=status.HTTP_201_CREATED,
    summary="Raise an issue",
    responses={
        **_NO_PROJECT,
        **errors({403: "An assignee sent by an employee", 409: _ON_HOLD}),
    },
)
def create_issue(
    actor: CurrentUser, project_id: PathId, body: IssueCreate, service: Service
) -> IssueRead:
    """It starts open. The linked task, if any, must be in the same project; the assignee an
    active employee with a task in it."""
    return service.create(actor, project_id, body)


@router.get(
    "/issues/{issue_id}", response_model=IssueRead, summary="One issue", responses=_NO_ISSUE
)
def get_issue(actor: CurrentUser, issue_id: PathId, service: Service) -> IssueRead:
    """Admins see any issue; employees those of projects they are a member of."""
    return service.get(actor, issue_id)


@router.patch(
    "/issues/{issue_id}",
    response_model=IssueRead,
    summary="Edit an issue",
    responses={
        **_NO_ISSUE,
        **errors(
            {
                403: "Employees: only the title, description and task of an issue they raised",
                409: _ON_HOLD,
            }
        ),
    },
)
def update_issue(
    actor: CurrentUser, issue_id: PathId, body: IssueUpdate, service: Service
) -> IssueRead:
    """Partial update; only admins change the severity or the assignee."""
    return service.update(actor, issue_id, body)


@router.post(
    "/issues/{issue_id}/status",
    response_model=IssueRead,
    summary="Move an issue to another status",
    responses={
        **_NO_ISSUE,
        **errors(
            {
                403: "Employees: only the reporter and the assignee",
                409: f"Not one of its `next_statuses`. {_ON_HOLD}",
            }
        ),
    },
)
def change_issue_status(
    actor: CurrentUser, issue_id: PathId, body: IssueStatusChange, service: Service
) -> IssueRead:
    """Only to one of its `next_statuses`. A resolved or closed issue moved to open is reopened."""
    return service.change_status(actor, issue_id, body.status)


@router.get(
    "/issues/{issue_id}/activity",
    response_model=Page[IssueEventRead],
    summary="An issue's history",
    responses=_NO_ISSUE,
)
def list_issue_activity(
    actor: CurrentUser,
    issue_id: PathId,
    service: Service,
    limit: Limit = 50,
    offset: Offset = 0,
) -> Page[IssueEventRead]:
    """One row per change, newest first."""
    return service.activity(actor, issue_id, limit=limit, offset=offset)
