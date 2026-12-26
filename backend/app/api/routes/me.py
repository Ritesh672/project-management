"""The signed-in person's own views. (Who you are is `/api/auth/me`.)"""

from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import ClockDep, CurrentUser, DbSession
from app.api.responses import SIGNED_IN
from app.schemas.my_work import MyWorkSummary
from app.services.my_work import MyWorkService

router = APIRouter(prefix="/me", tags=["me"], responses=SIGNED_IN)


def get_my_work_service(db: DbSession, clock: ClockDep) -> MyWorkService:
    """Build the service for one request."""
    return MyWorkService(db, clock)


Service = Annotated[MyWorkService, Depends(get_my_work_service)]


@router.get("/summary", response_model=MyWorkSummary, summary="My work")
def my_work(actor: CurrentUser, service: Service) -> MyWorkSummary:
    """Your tasks across projects: overdue, due today, the next 7 days, later, recently done."""
    return service.summary(actor)
