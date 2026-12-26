"""The worker process: runs queued plans, sends queued email, and the daily jobs on a schedule.

    python -m app.worker              # run (the `worker` service in docker-compose.yml)
    python -m app.worker healthcheck  # exit 0 while the heartbeat is fresh (container health)

Only one worker runs: it holds a PostgreSQL advisory lock, and a second one exits at once. On
start it fails plans a stopped worker left running and clears old input text. On SIGTERM or
Ctrl+C it claims nothing new; a plan in progress goes back in the queue at its next check, or is
failed as interrupted on the next start if the process is killed first. With email on
(`SMTP_HOST` set), a second thread sends the email outbox; on stop it finishes the email in hand.
"""

import argparse
import logging
import signal
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy import Connection, Engine, text
from sqlalchemy.orm import Session

from app.ai.client import OpenAICompatibleClient
from app.ai.limits import CLEANUP_HOUR, HEARTBEAT_MAX_AGE_SECONDS, HEARTBEAT_SECONDS, POLL_SECONDS
from app.ai.pacer import ModelPacer
from app.ai.planner import Planner
from app.core.clock import Clock, get_clock
from app.core.config import Settings, get_settings
from app.core.workdays import is_working_day
from app.db.session import SessionLocal, engine
from app.mail.limits import FOLLOW_UP_HOUR
from app.mail.mailer import Mailer
from app.models.enums import PlanSource
from app.services.notifications import NotificationService
from app.worker.runner import PlanRunner, describe_crash
from app.worker.sender import MailSender, send_loop

logger = logging.getLogger("taskflow.worker")

HEARTBEAT = Path(tempfile.gettempdir()) / "taskflow-worker.heartbeat"
WORKER_LOCK_KEY = 7_461_736_101  # any fixed number; only the worker takes this advisory lock


@contextmanager
def session_scope() -> Iterator[Session]:
    """A short database session, always closed."""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def build_runner(settings: Settings, stopping: threading.Event | None = None) -> PlanRunner:
    """The runner the worker uses: real database, clock and models."""
    client = OpenAICompatibleClient.from_settings(settings)
    call_log: dict[str, float] = {}  # shared, so spacing holds from one plan to the next
    clock = get_clock()
    planner = Planner(session_scope, clock, settings.llm_max_output_tokens)
    return PlanRunner(
        session_scope,
        clock,
        pacers=lambda: ModelPacer(client, call_log),
        handlers={
            PlanSource.SCOPE: planner.scope,
            PlanSource.STEPS: planner.steps,
            PlanSource.TRANSCRIPT: planner.transcript,
        },
        stopping=stopping,
    )


def hold_worker_lock(db: Engine) -> Connection | None:
    """The connection holding the one-worker lock for this process's life; None if taken."""
    connection = db.connect()
    # Out of the pool: closing it then really ends the database session, which releases the lock
    # (a pooled connection would keep it and hand it to the next user of that connection).
    connection.detach()
    taken = connection.scalar(text("SELECT pg_try_advisory_lock(:key)"), {"key": WORKER_LOCK_KEY})
    connection.commit()  # the lock belongs to the session, not the transaction
    if taken:
        return connection
    connection.close()
    return None


def drain(runner: PlanRunner) -> int:
    """Run queued plans until none is left (or the worker is stopping); how many ran."""
    count = 0
    while runner.run_next() is not None:
        count += 1
    return count


def poll(runner: PlanRunner, stop: threading.Event, every: float = POLL_SECONDS) -> None:
    """Look for queued plans every few seconds until `stop` is set; a failed look (the database
    restarting, say) is logged and tried again."""
    while not stop.is_set():
        try:
            drain(runner)
        except Exception as crash:  # noqa: BLE001 - keep polling
            logger.error("looking for plans failed: %s", describe_crash(crash))
        stop.wait(every)


def beat(path: Path | None = None) -> None:
    """Write the heartbeat the health check reads (its time is the file's modification time)."""
    (path or HEARTBEAT).write_text(f"{time.time():.0f}\n")


def healthy(
    path: Path | None = None,
    now: Callable[[], float] = time.time,
    max_age: float = HEARTBEAT_MAX_AGE_SECONDS,
) -> bool:
    """True while the heartbeat was written within `max_age` seconds."""
    try:
        return now() - (path or HEARTBEAT).stat().st_mtime <= max_age
    except FileNotFoundError:
        return False


def follow_up(clock: Clock, settings: Settings) -> None:
    """The 9:00 job: queue today's reminders and escalations (and Monday's reports); the sender
    sends them. Safe to run again: the dedupe keys and the one-a-day rule queue nothing new."""
    try:
        with session_scope() as session:
            run = NotificationService(session, clock, settings).queue_daily()
    except Exception as crash:  # noqa: BLE001 - logged; tomorrow's run starts afresh
        logger.error("the daily follow-up failed: %s", describe_crash(crash))
        return
    logger.info(
        "daily follow-up queued %d reminder(s), %d escalation(s), %d report(s)",
        run.reminders,
        run.escalations,
        run.reports,
    )


def daily_job(clock: Clock, settings: Settings) -> Callable[[], None] | None:
    """The 9:00 job to schedule, or None while email is off."""
    if not settings.mail_enabled:
        return None
    return lambda: follow_up(clock, settings)


def start_follow_up(clock: Clock, settings: Settings) -> Callable[[], None] | None:
    """The 9:00 job, after running today's if it was missed while the worker was down."""
    daily = daily_job(clock, settings)
    if daily is not None and follow_up_is_due(clock):
        daily()  # queues nothing already queued
    return daily


def follow_up_is_due(clock: Clock) -> bool:
    """A working day, past 9:00 team time: today's run should have happened (on start, a worker
    that was down at 9:00 runs it late)."""
    local = clock.now().astimezone(clock.timezone)
    return is_working_day(local.date()) and local.hour >= FOLLOW_UP_HOUR


def build_scheduler(
    runner: PlanRunner, timezone: str, daily: Callable[[], None] | None = None
) -> BackgroundScheduler:
    """The heartbeat, the nightly clean-up at CLEANUP_HOUR team time, and with email on the
    daily follow-up at 9:00 on working days; both run late rather than skipped if the worker was
    busy at that moment."""
    scheduler = BackgroundScheduler(timezone=timezone)
    scheduler.add_job(beat, "interval", seconds=HEARTBEAT_SECONDS, id="beat")
    scheduler.add_job(
        runner.clear_old_inputs,
        CronTrigger(hour=CLEANUP_HOUR, minute=0, timezone=timezone),
        id="clear-old-inputs",
        misfire_grace_time=None,
        coalesce=True,
    )
    if daily is not None:
        scheduler.add_job(
            daily,
            CronTrigger(day_of_week="mon-fri", hour=FOLLOW_UP_HOUR, minute=0, timezone=timezone),
            id="daily-follow-up",
            misfire_grace_time=None,
            coalesce=True,
        )
    return scheduler


def start_sender(settings: Settings, stopping: threading.Event) -> threading.Thread | None:
    """The email sender's thread, started; None while email is off."""
    if not settings.mail_enabled:
        logger.info("email is off (SMTP_HOST is empty)")
        return None
    sender = MailSender(session_scope, get_clock(), settings, Mailer(settings), stopping)
    thread = threading.Thread(target=send_loop, args=(sender, stopping), name="mail-sender")
    thread.start()
    return thread


def main(argv: list[str] | None = None) -> int:
    """Run the worker, or check its heartbeat."""
    parser = argparse.ArgumentParser(prog="python -m app.worker", description=__doc__)
    parser.add_argument("command", nargs="?", choices=["run", "healthcheck"], default="run")
    args = parser.parse_args(argv)
    if args.command == "healthcheck":
        return 0 if healthy() else 1

    settings = get_settings()
    logging.basicConfig(
        level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s"
    )
    logging.getLogger("apscheduler").setLevel(max(logging.WARNING, logging.root.level))
    lock = hold_worker_lock(engine)
    if lock is None:
        logger.error("another worker is already running; this one stops")
        return 1

    stopping = threading.Event()
    runner = build_runner(settings, stopping)
    runner.fail_interrupted()
    runner.clear_old_inputs()  # in case the worker was down at the last nightly run
    beat()
    daily = start_follow_up(get_clock(), settings)
    scheduler = build_scheduler(runner, settings.team_timezone, daily)
    scheduler.start()
    sender = start_sender(settings, stopping)
    # Set the event from another thread: the handler runs on the main thread, which may be
    # inside stop.wait() holding the event's lock at that moment.
    signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=stopping.set).start())
    logger.info("worker started")
    try:
        poll(runner, stopping)
    except KeyboardInterrupt:
        stopping.set()
    finally:
        stopping.set()
        if sender is not None:  # it finishes and records the email in hand, then stops
            sender.join(timeout=settings.smtp_timeout_seconds * 3)
        scheduler.shutdown(wait=False)
        lock.close()
    logger.info("worker stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
