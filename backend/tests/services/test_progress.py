"""Progress is weighted by estimated hours and never claims 100% with work still open."""

from app.repositories.projects import ProjectCounts
from app.services.projects import _stats


def counts(done_hours: float, total_hours: float, open_tasks: int) -> ProjectCounts:
    return ProjectCounts(
        total=open_tasks + 1,
        todo=open_tasks,
        in_progress=0,
        review=0,
        completed=1,
        overdue=0,
        after_deadline=0,
        hours_total=total_hours,
        hours_completed=done_hours,
    )


def test_progress_is_weighted_by_hours() -> None:
    assert _stats(counts(30, 40, open_tasks=1)).progress_percent == 75


def test_an_open_half_hour_task_keeps_progress_below_100() -> None:
    # 399.5 of 400 hours would round to 100% while a task is still open
    assert _stats(counts(399.5, 400, open_tasks=1)).progress_percent == 99


def test_everything_done_is_100() -> None:
    assert _stats(counts(400, 400, open_tasks=0)).progress_percent == 100


def test_a_project_without_tasks_is_0() -> None:
    empty = ProjectCounts(0, 0, 0, 0, 0, 0, 0, 0.0, 0.0)
    assert _stats(empty).progress_percent == 0
