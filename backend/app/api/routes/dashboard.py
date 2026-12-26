"""The admin's Home: the brief's dashboard."""

from fastapi import APIRouter

from app.api.deps import AdminUser, DashboardServiceDep
from app.api.responses import ADMIN_ONLY, SIGNED_IN
from app.schemas.dashboards import Dashboard

router = APIRouter(prefix="/dashboard", tags=["dashboard"], responses={**SIGNED_IN, **ADMIN_ONLY})


@router.get("", response_model=Dashboard, summary="Admin dashboard")
def dashboard(actor: AdminUser, service: DashboardServiceDep) -> Dashboard:
    """The brief's totals and the distribution of tasks across people, plus what needs attention,
    projects by health and this week's workload."""
    return service.home()  # AdminUser has already checked the role
