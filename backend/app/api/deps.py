"""Dependencies routes declare: the database session, the clock, the uploaded files, and who is
calling."""

from typing import Annotated

from fastapi import Depends
from fastapi.security import APIKeyCookie
from sqlalchemy.orm import Session

from app.core.clock import Clock, get_clock
from app.core.config import Settings, get_settings
from app.core.errors import AuthenticationError, PermissionDeniedError
from app.core.security import read_session_token
from app.core.storage import UPLOADS_DIR, FileStorage
from app.db.session import get_db
from app.models import User
from app.repositories.users import UserRepository
from app.services.dashboards import DashboardService

SESSION_COOKIE = "taskflow_session"

# Declared as a security scheme so Swagger UI shows which routes need a session.
session_cookie = APIKeyCookie(name=SESSION_COOKIE, auto_error=False)

DbSession = Annotated[Session, Depends(get_db)]
ClockDep = Annotated[Clock, Depends(get_clock)]
SettingsDep = Annotated[Settings, Depends(get_settings)]


def get_storage() -> FileStorage:
    """Where uploaded files are kept (the tests put them in a folder of their own)."""
    return FileStorage(UPLOADS_DIR)


StorageDep = Annotated[FileStorage, Depends(get_storage)]


def get_current_user(
    db: DbSession,
    clock: ClockDep,
    settings: SettingsDep,
    token: Annotated[str | None, Depends(session_cookie)],
) -> User:
    """The signed-in, active user, or 401."""
    if not token:
        raise AuthenticationError("Sign in to continue.")
    user = UserRepository(db).get(read_session_token(token, settings.secret_key, clock.now()))
    if user is None or not user.is_active:
        raise AuthenticationError("Sign in to continue.")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_admin(user: CurrentUser) -> User:
    """The signed-in user if they are an admin, otherwise 403."""
    if not user.is_admin:
        raise PermissionDeniedError("Only admins can do this.")
    return user


AdminUser = Annotated[User, Depends(require_admin)]


def get_dashboard_service(db: DbSession, clock: ClockDep) -> DashboardService:
    """The dashboards' service for one request (Home and a project's overview)."""
    return DashboardService(db, clock)


DashboardServiceDep = Annotated[DashboardService, Depends(get_dashboard_service)]
