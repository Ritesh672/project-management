"""Sign in, sign out, who am I, and set a password from a link."""

from fastapi import APIRouter, Response, status

from app.api.deps import SESSION_COOKIE, ClockDep, CurrentUser, DbSession, SettingsDep
from app.api.responses import SIGNED_IN, ErrorResponse, errors
from app.core.config import Settings
from app.models import User
from app.schemas.auth import LoginRequest, SetPasswordRequest
from app.schemas.users import UserRead
from app.services.auth import AuthService

router = APIRouter(prefix="/auth", tags=["auth"], responses=errors({422: "Invalid input"}))
_SIGNED_IN = {401: SIGNED_IN[401]}

_ERRORS_401 = {401: {"model": ErrorResponse, "description": "Wrong email or password"}}


def _start_session(
    response: Response, service: AuthService, user: User, settings: Settings
) -> None:
    """Put the session token in an httpOnly cookie that scripts in the page can't read."""
    response.set_cookie(
        SESSION_COOKIE,
        service.session_token(user),
        max_age=settings.session_hours * 3600,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        path="/",
    )


@router.post("/login", response_model=UserRead, summary="Sign in", responses=_ERRORS_401)
def login(
    body: LoginRequest, response: Response, db: DbSession, clock: ClockDep, settings: SettingsDep
) -> User:
    """Check the credentials and start a session."""
    service = AuthService(db, clock, settings)
    user = service.login(body.email, body.password)
    _start_session(response, service, user, settings)
    return user


@router.post(
    "/logout", status_code=status.HTTP_204_NO_CONTENT, summary="Sign out", responses=_SIGNED_IN
)
def logout(response: Response, _: CurrentUser) -> None:
    """End the session by clearing the cookie."""
    response.delete_cookie(SESSION_COOKIE, path="/", samesite="strict")


@router.get("/me", response_model=UserRead, summary="The signed-in user", responses=_SIGNED_IN)
def me(user: CurrentUser) -> User:
    """Who is signed in; the frontend calls this on load."""
    return user


@router.post(
    "/set-password",
    response_model=UserRead,
    summary="Set a password from an invite or reset link",
    responses={
        400: {"model": ErrorResponse, "description": "The link is invalid, used or expired"}
    },
)
def set_password(
    body: SetPasswordRequest,
    response: Response,
    db: DbSession,
    clock: ClockDep,
    settings: SettingsDep,
) -> User:
    """Use the link once, set the password and sign the person in (one step fewer for them)."""
    service = AuthService(db, clock, settings)
    user = service.set_password(body.token, body.password)
    _start_session(response, service, user, settings)
    return user
