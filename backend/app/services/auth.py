"""Signing in and setting a password from a one-time link."""

from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import AuthenticationError, InvalidTokenError
from app.core.security import (
    DUMMY_PASSWORD_HASH,
    create_session_token,
    hash_one_time_token,
    hash_password,
    verify_password,
)
from app.models import User
from app.repositories.users import UserRepository

WRONG_CREDENTIALS = "Wrong email or password."


class AuthService:
    """Checks credentials and issues sessions; knows nothing about cookies or HTTP."""

    def __init__(self, session: Session, clock: Clock, settings: Settings) -> None:
        self.session = session
        self.clock = clock
        self.settings = settings
        self.users = UserRepository(session)

    def login(self, email: str, password: str) -> User:
        """The user if the credentials are right.

        Unknown email, wrong password, no password yet and deactivated account all get the same
        error, and the hash check always runs, so the response reveals nothing about the account.
        """
        user = self.users.get_by_email(email)
        stored_hash = user.password_hash if user and user.password_hash else DUMMY_PASSWORD_HASH
        password_ok = verify_password(stored_hash, password)
        if user is None or not user.is_active or user.password_hash is None or not password_ok:
            raise AuthenticationError(WRONG_CREDENTIALS)
        return user

    def session_token(self, user: User) -> str:
        """A signed token for this user that expires after `session_hours`."""
        return create_session_token(
            user.id, self.clock.now(), self.settings.secret_key, self.settings.session_hours
        )

    def set_password(self, token: str, password: str) -> User:
        """Use a one-time link: set the password and make the link unusable."""
        user = self.users.get_by_password_token(hash_one_time_token(token))
        expires = user.password_token_expires_at if user else None
        if user is None or not user.is_active or expires is None or expires <= self.clock.now():
            raise InvalidTokenError(
                "This link is invalid or has expired. Ask an admin for a new one."
            )
        user.password_hash = hash_password(password)
        user.password_token_hash = None
        user.password_token_expires_at = None
        self.session.commit()
        return user
