"""Sign-in and password-link requests."""

from typing import Annotated

from pydantic import BaseModel, EmailStr, StringConstraints

from app.schemas.common import Password


class LoginRequest(BaseModel):
    """Email and password. Any password length is accepted here: the check is the hash."""

    email: EmailStr
    password: Annotated[str, StringConstraints(min_length=1, max_length=200)]


class SetPasswordRequest(BaseModel):
    """The token from an invite or reset link, and the new password (10+ characters)."""

    token: Annotated[str, StringConstraints(min_length=16, max_length=200)]
    password: Password
