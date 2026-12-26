"""Set-password links, shared by the API (a link to copy) and the email sender (an invite)."""

from datetime import datetime, timedelta

from app.core.clock import Clock
from app.core.config import Settings
from app.core.security import new_one_time_token
from app.models import User


def issue_password_link(user: User, clock: Clock, settings: Settings) -> tuple[str, datetime]:
    """A new set-password link for `user`; any older one stops working.

    Only the token's hash is stored; the raw token exists only in the returned URL, after `#`,
    which browsers never send to a server, so it can't end up in nginx or API access logs.
    """
    raw, token_hash = new_one_time_token()
    expires = clock.now() + timedelta(hours=settings.password_token_hours)
    user.password_token_hash = token_hash
    user.password_token_expires_at = expires
    return f"{settings.app_base_url}/set-password#token={raw}", expires
