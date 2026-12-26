"""Time as a dependency, so rules about "today" and expiry can be tested with a fixed date."""

from datetime import UTC, date, datetime
from functools import lru_cache
from zoneinfo import ZoneInfo

from app.core.config import get_settings


class Clock:
    """The current time in UTC, and today's date in the team's time zone."""

    def __init__(self, timezone: str) -> None:
        self.timezone = ZoneInfo(timezone)

    def now(self) -> datetime:
        """Timezone-aware current time in UTC."""
        return datetime.now(UTC)

    def today(self) -> date:
        """Today's date where the team works (an IST date, not the server's UTC date)."""
        return self.now().astimezone(self.timezone).date()


@lru_cache
def get_clock() -> Clock:
    """The app's clock; tests replace it with a frozen one."""
    return Clock(get_settings().team_timezone)
