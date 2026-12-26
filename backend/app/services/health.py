"""Project health: is the work keeping up with the calendar?

Progress (the share of estimated hours completed) is compared with the share of the project's
time that has gone. Both are whole percentages, rounded down, from the server's date. An open task
due after the deadline means the plan itself runs late, so the project is at least at risk.
"""

from datetime import date

from app.models.enums import Health

AT_RISK_GAP = 10  # more than 10 points behind the calendar
OFF_TRACK_GAP = 25  # more than 25 points behind


def time_elapsed_percent(start: date, deadline: date, today: date) -> int:
    """0 on the start day, 100 on the deadline and after; rounded down in between."""
    if today >= deadline:
        return 100
    if today <= start:
        return 0
    return 100 * (today - start).days // (deadline - start).days


def assess(
    progress_percent: int,
    time_elapsed: int,
    *,
    past_deadline: bool,
    open_tasks: int,
    open_after_deadline: int,
) -> Health:
    """Off track when past the deadline with work open, or more than 25 points behind; at risk
    when more than 10 behind or an open task is due after the deadline; on track otherwise. A
    project with no tasks has no progress, so once its time starts to pass it shows as behind:
    nothing has been planned."""
    behind = time_elapsed - progress_percent
    if (past_deadline and open_tasks > 0) or behind > OFF_TRACK_GAP:
        return Health.OFF_TRACK
    if behind > AT_RISK_GAP or open_after_deadline > 0:
        return Health.AT_RISK
    return Health.ON_TRACK


def project_health(
    start: date,
    deadline: date,
    today: date,
    *,
    progress_percent: int,
    open_tasks: int,
    open_after_deadline: int,
) -> tuple[Health, int]:
    """Health and time elapsed for one project, as the API reports them."""
    elapsed = time_elapsed_percent(start, deadline, today)
    health = assess(
        progress_percent,
        elapsed,
        past_deadline=today > deadline,
        open_tasks=open_tasks,
        open_after_deadline=open_after_deadline,
    )
    return health, elapsed
