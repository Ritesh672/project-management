"""Asking the model for one answer and checking it, with one retry: shared by the drafters."""

import logging
from collections.abc import Callable
from typing import Any

from app.ai.checks import AnswerProblemsError
from app.ai.client import EndpointError
from app.ai.pacer import ModelPacer
from app.ai.plan_errors import PlanDiscardedError, PlanFailedError
from app.ai.prompts import PlanRequest
from app.models.enums import PlanError

logger = logging.getLogger("taskflow.ai")

RESULT_VERSION = 1  # the shape of a plan's stored `result`


def ask_and_check[CheckedT](
    pacer: ModelPacer,
    request: PlanRequest,
    still_wanted: Callable[[], bool],
    check: Callable[[dict[str, Any]], CheckedT],
    max_tokens: int,
) -> tuple[CheckedT, list[dict[str, Any]]]:
    """Ask, check, and ask once more with the problems if the answer can't be used.

    Returns the checked answer and each call's token counts. Fails the plan with
    `invalid_answer` after two unusable answers, and stops if the plan is no longer wanted.
    """
    calls: list[dict[str, Any]] = []
    problems: list[str] | None = None
    for _attempt in range(2):
        if not still_wanted():
            raise PlanDiscardedError
        current = request if problems is None else request.with_problems(problems)
        try:
            reply = pacer.complete_json(
                system=current.system,
                user=current.user,
                schema_name=current.schema_name,
                schema=current.schema,
                max_tokens=max_tokens,
            )
        except EndpointError as bad:  # the pacer only lets bad answers through
            calls.append((bad.usage or {}) | {"usable": False})
            problems = [_problem(bad)]
            continue
        try:
            checked = check(reply.data)
        except AnswerProblemsError as found:
            calls.append(reply.usage() | {"usable": False})
            logger.info("answer had %d problems; asking again", len(found.problems))
            problems = found.problems
            continue
        calls.append(reply.usage() | {"usable": True})
        return checked, calls
    raise PlanFailedError(PlanError.INVALID_ANSWER, calls)


def _problem(bad: EndpointError) -> str:
    """What to tell the model about an answer that wasn't usable JSON."""
    if "cut off" in str(bad):
        return "the answer was cut off before it ended: use fewer, larger tasks (at most 20)"
    return "the answer was not one JSON object matching the schema"
