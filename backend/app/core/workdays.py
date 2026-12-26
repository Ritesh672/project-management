"""Working days: Monday to Friday, the calendar the allocator plans on and the 9:00 jobs run on.

Public holidays are not known (Later in docs/BACKLOG.md).
"""

from datetime import date, timedelta


def is_working_day(day: date) -> bool:
    """Monday to Friday."""
    return day.weekday() < 5


def working_day(day: date) -> date:
    """The day itself on a weekday, otherwise the Monday after."""
    while not is_working_day(day):
        day += timedelta(days=1)
    return day


def working_days_after(start: date, end: date) -> int:
    """Working days in (start, end]: how far `end` runs past `start`."""
    days, day = 0, start
    while day < end:
        day += timedelta(days=1)
        days += is_working_day(day)
    return days


def working_days_from(first: date, end: date) -> int:
    """Working days from `first` up to but not including `end`: [first, end)."""
    return working_days_after(first - timedelta(days=1), end - timedelta(days=1))


def add_working_days(day: date, count: int) -> date:
    """The `count`th working day after `day` (before it for a negative count)."""
    step = 1 if count >= 0 else -1
    left = abs(count)
    while left:
        day += timedelta(days=step)
        left -= is_working_day(day)
    return day
