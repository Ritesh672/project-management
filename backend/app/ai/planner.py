"""Drafts plans from a scope: the AI decides the steps, or the admin gave them.

For each plan: load the project, team and names; swap names for stand-ins; ask the model through
the pacer; check the answer (one retry with the problems found); swap the names back; return the
draft for the review screen. People and dates are added by the allocator (T17). The transcript
handler (`transcript`, app/ai/meeting.py) reuses `ask_and_check` from app/ai/asking.py.

The stored result holds the draft, notes, the stand-in map (ids, never names) and each call's
token counts. Nothing here logs the scope or the answer.
"""

import logging
from collections.abc import Callable
from typing import Any

from app.ai.allocator import allocate_draft
from app.ai.asking import RESULT_VERSION, ask_and_check
from app.ai.checks import Draft, check_plan_answer
from app.ai.context import PlanContext, load_context
from app.ai.jobs import PlanJob, SessionScope
from app.ai.limits import MAX_REQUEST_TOKENS
from app.ai.meeting import draft_from_transcript
from app.ai.pacer import ModelPacer
from app.ai.plan_errors import PlanDiscardedError
from app.ai.prompts import scope_request
from app.ai.redact import Redactor
from app.core.clock import Clock

logger = logging.getLogger("taskflow.ai")


class Planner:
    """The worker's handlers for the scope and steps ways in."""

    def __init__(self, sessions: SessionScope, clock: Clock, answer_tokens: int) -> None:
        self.sessions = sessions
        self.clock = clock
        self.answer_tokens = answer_tokens  # LLM_MAX_OUTPUT_TOKENS

    def scope(self, job: PlanJob, pacer: ModelPacer) -> dict[str, Any]:
        """From a scope: the model decides the steps."""
        return draft_from_scope(
            self._context(job), job.text, None, pacer, job.still_wanted, self.answer_tokens
        )

    def steps(self, job: PlanJob, pacer: ModelPacer) -> dict[str, Any]:
        """From a scope and the admin's steps."""
        return draft_from_scope(
            self._context(job), job.text, job.steps, pacer, job.still_wanted, self.answer_tokens
        )

    def transcript(self, job: PlanJob, pacer: ModelPacer) -> dict[str, Any]:
        """From a meeting transcript (already tidied when the plan was asked for)."""
        assert job.meeting_date is not None  # the database's CHECK guarantees it
        return draft_from_transcript(
            self._context(job),
            job.text,
            job.meeting_date,
            pacer,
            job.still_wanted,
            job.report_progress,
        )

    def _context(self, job: PlanJob) -> PlanContext:
        with self.sessions() as session:
            context = load_context(session, job.project_id, job.team_ids, self.clock.today())
        if context is None:
            raise PlanDiscardedError  # the project was deleted, and its plan with it
        return context


def draft_from_scope(
    context: PlanContext,
    scope: str,
    steps: list[str] | None,
    pacer: ModelPacer,
    still_wanted: Callable[[], bool],
    answer_tokens: int,
) -> dict[str, Any]:
    """The checked draft for a scope, as stored in the plan's `result`."""
    redactor = Redactor(context.people)
    request = scope_request(context, redactor, scope, steps)
    if request.estimated_tokens(with_retry=True) + answer_tokens > MAX_REQUEST_TOKENS:
        # The input limits keep the default budget under it (tests/ai/test_prompts.py); a larger
        # LLM_MAX_OUTPUT_TOKENS or a very large team can pass it, and Groq may then refuse.
        logger.warning("plan request may pass the per-minute token limit")

    def check(data: dict[str, Any]) -> Draft:
        return check_plan_answer(
            data,
            given_steps=steps,
            roles=context.roles,
            existing=context.existing_tasks,
            restore=redactor.restore,
        )

    draft, calls = ask_and_check(pacer, request, still_wanted, check, answer_tokens)
    result = {
        "version": RESULT_VERSION,
        **draft.as_dict(),
        "stand_ins": redactor.stand_ins(),
        "calls": calls,
    }
    return allocate_draft(result, context)
