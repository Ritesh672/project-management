"""Project health: progress against time elapsed, from the server's date."""

from datetime import date

import pytest

from app.services.health import Health, assess, time_elapsed_percent

START, DEADLINE = date(2027, 1, 1), date(2027, 1, 11)  # ten days


@pytest.mark.parametrize(
    ("today", "percent"),
    [
        (date(2026, 12, 25), 0),  # not started yet
        (START, 0),
        (date(2027, 1, 4), 30),
        (date(2027, 1, 8), 70),
        (DEADLINE, 100),
        (date(2027, 2, 1), 100),  # past the deadline it stays at 100
    ],
)
def test_time_elapsed_runs_from_start_to_deadline(today: date, percent: int) -> None:
    assert time_elapsed_percent(START, DEADLINE, today) == percent


def test_time_elapsed_rounds_down() -> None:
    assert time_elapsed_percent(date(2027, 1, 1), date(2027, 1, 4), date(2027, 1, 2)) == 33


def test_a_one_day_project_is_all_or_nothing() -> None:
    day = date(2027, 1, 5)
    assert time_elapsed_percent(day, day, date(2027, 1, 4)) == 0
    assert time_elapsed_percent(day, day, day) == 100


@pytest.mark.parametrize(
    ("progress", "elapsed", "expected"),
    [
        (50, 40, Health.ON_TRACK),  # ahead
        (30, 40, Health.ON_TRACK),  # 10 points behind is still on track
        (29, 40, Health.AT_RISK),  # more than 10 behind
        (15, 40, Health.AT_RISK),  # 25 behind is at risk
        (14, 40, Health.OFF_TRACK),  # more than 25 behind
        (0, 30, Health.OFF_TRACK),  # nothing planned or done, 30% in
    ],
)
def test_health_compares_progress_with_time(progress: int, elapsed: int, expected: Health) -> None:
    assert (
        assess(progress, elapsed, past_deadline=False, open_tasks=3, open_after_deadline=0)
        == expected
    )


def test_past_the_deadline_with_open_work_is_off_track_however_close() -> None:
    assert (
        assess(99, 100, past_deadline=True, open_tasks=1, open_after_deadline=0) == Health.OFF_TRACK
    )


def test_past_the_deadline_with_everything_done_is_on_track() -> None:
    assert (
        assess(100, 100, past_deadline=True, open_tasks=0, open_after_deadline=0) == Health.ON_TRACK
    )


def test_an_open_task_due_after_the_deadline_puts_the_project_at_risk() -> None:
    assert (
        assess(60, 40, past_deadline=False, open_tasks=3, open_after_deadline=1) == Health.AT_RISK
    )


def test_a_task_past_the_deadline_doesnt_soften_off_track() -> None:
    late = assess(0, 30, past_deadline=False, open_tasks=3, open_after_deadline=1)

    assert late == Health.OFF_TRACK
