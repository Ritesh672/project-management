"""Runs queued AI plans, one at a time, and records how each one ended.

A plan's life in the worker:

1. `run_next` claims the oldest queued plan (`FOR UPDATE SKIP LOCKED`), marks it running and
   commits, so the API shows it as running at once.
2. The handler for its source drafts the plan (scope, steps or transcript; `app/ai/planner.py`).
   It reports progress per part and asks `still_wanted()` before each model call,
   so a plan discarded mid-run stops instead of spending quota.
3. The outcome is saved in a new transaction: ready with the result, or failed with an error code.
   A plan deleted meanwhile stays deleted.

Each step uses its own short session, so no transaction stays open while the model thinks.
Nothing here logs input text or model answers: only ids, counts, timings and error codes.
"""

import logging
import threading
import time
import traceback
from collections.abc import Callable, Mapping
from datetime import timedelta
from typing import Any

from app.ai.client import EndpointError
from app.ai.jobs import PlanHandler, PlanJob, SessionScope
from app.ai.limits import INPUT_RETENTION_DAYS
from app.ai.pacer import ModelPacer
from app.ai.plan_errors import PlanDiscardedError, PlanFailedError
from app.core.clock import Clock
from app.core.errors import AIQuotaError, AIUnavailableError
from app.models.enums import PlanError, PlanSource, PlanStatus
from app.repositories.ai_plans import AIPlanRepository

logger = logging.getLogger("taskflow.worker")


class PlanRunner:
    """Claims plans, runs their handler and saves the outcome."""

    def __init__(
        self,
        sessions: SessionScope,
        clock: Clock,
        pacers: Callable[[], ModelPacer],
        handlers: Mapping[PlanSource, PlanHandler],
        stopping: threading.Event | None = None,
    ) -> None:
        self.sessions = sessions
        self.clock = clock
        self.pacers = pacers
        self.handlers = handlers
        self.stopping = stopping or threading.Event()  # set on SIGTERM: claim nothing new

    def run_next(self) -> int | None:
        """Run the oldest queued plan to the end; its id, or None when nothing is queued or the
        worker is stopping."""
        if self.stopping.is_set():
            return None
        job = self._claim()
        if job is None:
            return None
        started = time.monotonic()
        pacer = self.pacers()
        result: dict[str, Any] | None = None
        error: PlanError | None = None
        try:
            handler = self.handlers.get(job.source)
            if handler is None or job.text is None:
                why = "no handler for this source" if handler is None else "its text was deleted"
                logger.error("plan %s can't run: %s", job.id, why)
                raise PlanFailedError(PlanError.INTERNAL_ERROR)
            result = handler(job, pacer)
        except PlanDiscardedError:
            if self.stopping.is_set() and self._requeue(job.id):
                logger.info("plan %s back in the queue: the worker is stopping", job.id)
            else:
                logger.info("plan %s discarded while running", job.id)
            return job.id
        except PlanFailedError as failure:
            error = failure.code
            result = {"calls": failure.calls} if failure.calls else None  # for measuring
        except AIQuotaError:
            error = PlanError.AI_QUOTA
        except AIUnavailableError:
            error = PlanError.AI_UNAVAILABLE
        except EndpointError:
            # A bad answer the handler didn't deal with: the planner asks again before this.
            error = PlanError.INVALID_ANSWER
        except Exception as crash:  # noqa: BLE001 - one broken plan must not stop the worker
            logger.error("plan %s crashed: %s", job.id, describe_crash(crash))
            error = PlanError.INTERNAL_ERROR
        self._save(job.id, pacer, result, error)
        logger.info("plan %s finished in %.1fs", job.id, time.monotonic() - started)
        return job.id

    def fail_interrupted(self) -> list[int]:
        """On start: plans left running by a stopped worker fail with `worker_restarted`."""
        with self.sessions() as session:
            ids = AIPlanRepository(session).fail_running(self.clock.now())
            session.commit()
        if ids:
            logger.warning("plans %s were interrupted by a restart", ids)
        return ids

    def clear_old_inputs(self) -> int:
        """Delete input text from plans made more than INPUT_RETENTION_DAYS ago."""
        cutoff = self.clock.now() - timedelta(days=INPUT_RETENTION_DAYS)
        with self.sessions() as session:
            count = AIPlanRepository(session).clear_inputs_made_before(cutoff)
            session.commit()
        logger.info("cleared the input text of %d old plans", count)
        return count

    def _claim(self) -> PlanJob | None:
        with self.sessions() as session:
            plan = AIPlanRepository(session).claim_next()
            if plan is None:
                return None
            plan.status = PlanStatus.RUNNING
            plan.started_at = self.clock.now()
            plan.parts_done = plan.parts_total = 0
            job = PlanJob(
                id=plan.id,
                project_id=plan.project_id,
                source=plan.source,
                text=plan.input_text,  # type: ignore[arg-type]  # checked in run_next
                steps=list(plan.steps) if plan.steps is not None else None,
                team_ids=list(plan.team_ids) if plan.team_ids is not None else None,
                meeting_date=plan.meeting_date,
                report_progress=lambda done, total, plan_id=plan.id: self._progress(
                    plan_id, done, total
                ),
                still_wanted=lambda plan_id=plan.id: self._still_wanted(plan_id),
            )
            session.commit()
        logger.info(
            "plan %s claimed: %s, %d characters", job.id, job.source.value, len(job.text or "")
        )
        return job

    def _progress(self, plan_id: int, done: int, total: int) -> None:
        with self.sessions() as session:
            AIPlanRepository(session).set_progress(plan_id, done, total)
            session.commit()

    def _still_wanted(self, plan_id: int) -> bool:
        if self.stopping.is_set():
            return False
        with self.sessions() as session:
            return AIPlanRepository(session).status_of(plan_id) == PlanStatus.RUNNING

    def _requeue(self, plan_id: int) -> bool:
        with self.sessions() as session:
            requeued = AIPlanRepository(session).requeue(plan_id)
            session.commit()
        return requeued

    def _save(
        self,
        plan_id: int,
        pacer: ModelPacer,
        result: dict[str, Any] | None,
        error: PlanError | None,
    ) -> None:
        """Save the outcome; if the database refuses it, fail the plan instead of leaving it
        running (which would hold the project's slot until the worker restarts)."""
        try:
            self._finish(plan_id, pacer, result=result, error=error)
        except Exception as crash:  # noqa: BLE001
            logger.error("plan %s: saving the outcome failed: %s", plan_id, describe_crash(crash))
            try:
                self._finish(plan_id, pacer, error=PlanError.INTERNAL_ERROR)
            except Exception as again:  # noqa: BLE001
                logger.error(
                    "plan %s: saving the failure failed too (%s); it stays running until the "
                    "worker restarts",
                    plan_id,
                    describe_crash(again),
                )

    def _finish(
        self,
        plan_id: int,
        pacer: ModelPacer,
        *,
        result: dict[str, Any] | None = None,
        error: PlanError | None = None,
    ) -> None:
        with self.sessions() as session:
            try:
                plan = AIPlanRepository(session).get_for_update(plan_id)
                if plan is None or plan.status != PlanStatus.RUNNING:
                    return  # discarded while it ran
                plan.status = PlanStatus.FAILED if error else PlanStatus.READY
                plan.error = error
                plan.result = result
                plan.model = ", ".join(pacer.models_used)[:100] or None
                plan.finished_at = self.clock.now()
                session.commit()
            except Exception:
                session.rollback()
                raise
        if error:
            logger.warning("plan %s failed: %s", plan_id, error.value)


def describe_crash(crash: BaseException) -> str:
    """The exception's type and where it was raised, never its message (it may quote input)."""
    frames = traceback.extract_tb(crash.__traceback__)
    if not frames:
        return type(crash).__name__
    last = frames[-1]
    return f"{type(crash).__name__} at {last.filename}:{last.lineno} in {last.name}"
