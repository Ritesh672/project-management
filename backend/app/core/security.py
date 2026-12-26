"""Passwords, session tokens and one-time links."""

import hashlib
import secrets
from datetime import datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.core.errors import AuthenticationError

_hasher = PasswordHasher()
_ALGORITHM = "HS256"


def hash_password(password: str) -> str:
    """Argon2id hash with a random salt."""
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """True if the password matches; never raises for a wrong password."""
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


# Checked against when the email is unknown, so a login takes as long whether or not the
# account exists (no timing hint about which emails are registered).
DUMMY_PASSWORD_HASH = hash_password("not-a-real-password")


def create_session_token(user_id: int, now: datetime, secret: str, hours: int) -> str:
    """A signed token that says who the user is and when the session ends."""
    expires = now + timedelta(hours=hours)
    return jwt.encode({"sub": str(user_id), "exp": int(expires.timestamp())}, secret, _ALGORITHM)


def read_session_token(token: str, secret: str, now: datetime) -> int:
    """Return the user id in a valid token; expiry is checked against the app clock."""
    try:
        claims = jwt.decode(
            token,
            secret,
            algorithms=[_ALGORITHM],
            options={"verify_exp": False, "require": ["sub", "exp"]},
        )
        user_id = int(claims["sub"])
    except (jwt.InvalidTokenError, ValueError) as exc:
        raise AuthenticationError("Your session is not valid. Sign in again.") from exc
    if claims["exp"] <= now.timestamp():
        raise AuthenticationError("Your session has expired. Sign in again.")
    return user_id


def new_one_time_token() -> tuple[str, str]:
    """A random token for a link, and the hash we store instead of the token itself."""
    raw = secrets.token_urlsafe(32)
    return raw, hash_one_time_token(raw)


def hash_one_time_token(raw: str) -> str:
    """SHA-256 is enough here: the token is long and random, unlike a password."""
    return hashlib.sha256(raw.encode()).hexdigest()
