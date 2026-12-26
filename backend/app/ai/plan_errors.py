"""How a plan stops early, and what the screen says when it fails (one sentence per code)."""

from typing import Any

from app.models.enums import PlanError


class PlanFailedError(Exception):
    """A handler's way to fail a plan with one of the error codes. `calls` are the token counts
    of the calls made before it failed, kept with the failed plan for measuring."""

    def __init__(self, code: PlanError, calls: list[dict[str, Any]] | None = None) -> None:
        super().__init__(code.value)
        self.code = code
        self.calls = calls or []


class PlanDiscardedError(Exception):
    """A handler found `still_wanted()` False: the plan was discarded, or the worker is stopping
    (then the plan goes back in the queue). Either way, stop quietly."""


MESSAGES: dict[PlanError, str] = {
    PlanError.INVALID_ANSWER: (
        "The AI's answer didn't fit the plan format twice. Try again, or shorten the text."
    ),
    PlanError.AI_QUOTA: (
        "The free AI limit for today is used up. Try again tomorrow, or add tasks by hand."
    ),
    PlanError.AI_UNAVAILABLE: (
        "The AI planner couldn't be reached. Try again in a few minutes, or add tasks by hand."
    ),
    PlanError.WORKER_RESTARTED: "The planner was restarted while working on this plan. Try again.",
    PlanError.INTERNAL_ERROR: "Something went wrong on the server. Try again.",
}
