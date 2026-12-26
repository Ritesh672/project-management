"""The worker process: the polling loop, stopping, the one-worker lock, heartbeat and schedule."""

import os
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy import Engine

from app.core.config import Settings
from app.models.enums import PlanSource
from app.worker import main as worker
from app.worker.main import (
    beat,
    build_runner,
    build_scheduler,
    drain,
    follow_up_is_due,
    healthy,
    hold_worker_lock,
    poll,
    start_sender,
)
from app.worker.sender import send_loop
from tests.fakes import FrozenClock


class Queue:
    """A runner stand-in that hands out plan ids from a script."""

    def __init__(self, ids: list[int | None | Exception], stop: threading.Event | None = None):
        self.ids = ids
        self.stop = stop
        self.calls = 0

    def run_next(self) -> int | None:
        self.calls += 1
        outcome = self.ids.pop(0) if self.ids else None
        if not self.ids and self.stop is not None:
            self.stop.set()  # the script is done: stop the loop after this round
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    def clear_old_inputs(self) -> int:
        return 0


def test_drain_runs_plans_until_none_is_left() -> None:
    assert drain(Queue([4, 7, None])) == 2  # type: ignore[arg-type]


def test_poll_keeps_looking_until_told_to_stop() -> None:
    stop = threading.Event()
    queue = Queue([3, None, None, 5, None], stop)

    poll(queue, stop, every=0)  # type: ignore[arg-type]

    assert queue.calls == 5


def test_poll_survives_a_failed_look() -> None:
    stop = threading.Event()
    queue = Queue([ConnectionError("database restarting"), 9, None], stop)

    poll(queue, stop, every=0)  # type: ignore[arg-type]

    assert queue.calls == 3


def test_poll_does_nothing_once_stopped() -> None:
    stop = threading.Event()
    stop.set()
    queue = Queue([1, None])

    poll(queue, stop, every=0)  # type: ignore[arg-type]

    assert queue.calls == 0


def test_only_one_worker_holds_the_lock(engine: Engine) -> None:
    first = hold_worker_lock(engine)
    try:
        assert first is not None
        assert hold_worker_lock(engine) is None
    finally:
        if first is not None:
            first.close()
    # released with its connection; the server ends that session a moment after close() returns,
    # so a try straight away can still find it held (this failed now and then in M7's gate)
    again = None
    for _ in range(100):
        again = hold_worker_lock(engine)
        if again is not None:
            break
        time.sleep(0.02)
    assert again is not None
    again.close()


def test_a_fresh_heartbeat_is_healthy(tmp_path: Path) -> None:
    heartbeat = tmp_path / "beat"

    beat(heartbeat)

    assert healthy(heartbeat)


def test_a_stale_or_missing_heartbeat_is_not(tmp_path: Path) -> None:
    heartbeat = tmp_path / "beat"
    assert not healthy(heartbeat)

    beat(heartbeat)
    old = time.time() - 120
    os.utime(heartbeat, (old, old))

    assert not healthy(heartbeat)


def test_the_healthcheck_command_reads_the_heartbeat(tmp_path: Path, monkeypatch) -> None:  # noqa: ANN001
    monkeypatch.setattr(worker, "HEARTBEAT", tmp_path / "beat")
    assert worker.main(["healthcheck"]) == 1

    beat()

    assert worker.main(["healthcheck"]) == 0


def test_the_schedule_has_the_heartbeat_and_a_nightly_clean_up_that_runs_late_not_never() -> None:
    scheduler = build_scheduler(Queue([None]), "Asia/Kolkata")  # type: ignore[arg-type]

    jobs = {job.id: job for job in scheduler.get_jobs()}

    assert set(jobs) == {"beat", "clear-old-inputs"}
    cleanup = jobs["clear-old-inputs"]
    assert isinstance(cleanup.trigger, CronTrigger)
    assert str(cleanup.trigger.timezone) == "Asia/Kolkata"
    assert "hour='3'" in str(cleanup.trigger)
    assert cleanup.misfire_grace_time is None


def test_the_runner_builds_without_an_ai_key_and_shares_the_stop_signal() -> None:
    stopping = threading.Event()

    runner = build_runner(Settings(llm_api_key=None, _env_file=None), stopping)  # type: ignore[call-arg]

    assert set(runner.handlers) == set(PlanSource)
    assert runner.stopping is stopping


def test_no_sender_runs_while_email_is_off() -> None:
    assert start_sender(Settings(_env_file=None), threading.Event()) is None


def test_with_email_on_the_sender_runs_until_told_to_stop(monkeypatch) -> None:  # noqa: ANN001
    passes: list[int] = []
    monkeypatch.setattr(worker.MailSender, "run_pass", lambda self: passes.append(1) or 0)
    settings = Settings(
        _env_file=None, smtp_host="mailpit", smtp_from="T <t@example.com>", smtp_starttls=False
    )
    stopping = threading.Event()

    thread = start_sender(settings, stopping)
    assert thread is not None
    deadline = time.monotonic() + 2
    while not passes and time.monotonic() < deadline:
        time.sleep(0.01)
    stopping.set()
    thread.join(timeout=2)

    assert passes and not thread.is_alive()


def test_a_failed_pass_is_logged_and_the_sender_carries_on() -> None:
    stop = threading.Event()
    calls: list[int] = []

    class Flaky:
        def run_pass(self) -> int:
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError("database restarting")
            stop.set()
            return 0

    send_loop(Flaky(), stop, every=0)  # type: ignore[arg-type]

    assert len(calls) == 2


@pytest.mark.parametrize(
    ("utc", "due"),
    [
        (datetime(2027, 1, 11, 3, 30, tzinfo=UTC), True),  # Monday 09:00 IST
        (datetime(2027, 1, 11, 3, 29, tzinfo=UTC), False),  # Monday 08:59 IST
        (datetime(2027, 1, 15, 12, 0, tzinfo=UTC), True),  # Friday afternoon
        (datetime(2027, 1, 16, 5, 0, tzinfo=UTC), False),  # Saturday
    ],
)
def test_the_follow_up_is_due_on_working_days_from_nine(utc: datetime, due: bool) -> None:
    assert follow_up_is_due(FrozenClock(utc)) is due


def test_with_email_on_the_follow_up_runs_at_nine_on_working_days_late_rather_than_never() -> None:
    scheduler = build_scheduler(
        build_runner(Settings(_env_file=None)), "Asia/Kolkata", daily=lambda: None
    )

    job = scheduler.get_job("daily-follow-up")
    assert job is not None
    assert isinstance(job.trigger, CronTrigger)
    fields = {f.name: str(f) for f in job.trigger.fields}
    assert (fields["day_of_week"], fields["hour"], fields["minute"]) == ("mon-fri", "9", "0")
    assert job.misfire_grace_time is None and job.coalesce


def test_without_email_there_is_no_follow_up_job() -> None:
    scheduler = build_scheduler(build_runner(Settings(_env_file=None)), "Asia/Kolkata")

    assert scheduler.get_job("daily-follow-up") is None


MAIL = Settings(
    _env_file=None, smtp_host="mailpit", smtp_from="T <t@example.com>", smtp_starttls=False
)


def test_no_daily_job_while_email_is_off() -> None:
    clock = FrozenClock(datetime(2027, 1, 11, 4, 0, tzinfo=UTC))

    assert worker.daily_job(clock, Settings(_env_file=None)) is None
    assert worker.start_follow_up(clock, Settings(_env_file=None)) is None


@pytest.mark.parametrize(
    ("utc", "runs_now"),
    [
        (datetime(2027, 1, 11, 4, 0, tzinfo=UTC), True),
        (datetime(2027, 1, 11, 2, 0, tzinfo=UTC), False),
    ],
    ids=["started-after-nine", "started-before-nine"],
)
def test_on_start_a_missed_follow_up_runs_at_once(
    monkeypatch, utc: datetime, runs_now: bool
) -> None:  # noqa: ANN001
    runs: list[object] = []
    monkeypatch.setattr(worker, "follow_up", lambda clock, settings: runs.append(settings))

    daily = worker.start_follow_up(FrozenClock(utc), MAIL)

    assert daily is not None  # scheduled for 9:00 either way
    assert runs == ([MAIL] if runs_now else [])
    daily()
    assert len(runs) == (2 if runs_now else 1)
