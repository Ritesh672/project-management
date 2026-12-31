"""Aggregates every route module under the /api prefix."""

from fastapi import APIRouter

from app.api.routes import (
    attachments,
    auth,
    comments,
    dashboard,
    health,
    issues,
    me,
    notifications,
    plans,
    projects,
    tasks,
    users,
)

api_router = APIRouter(prefix="/api")
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(projects.router)
api_router.include_router(tasks.router)
api_router.include_router(issues.router)
api_router.include_router(comments.router)
api_router.include_router(attachments.router)
api_router.include_router(me.router)
api_router.include_router(notifications.router)
api_router.include_router(dashboard.router)
api_router.include_router(plans.router)
