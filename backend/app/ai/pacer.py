"""Calls the models for one plan within the free plan's limits.

The worker makes one pacer per plan and shares one call log between them, so spacing holds across
plans. Per call:

- Each model is called at most once a minute (`CALL_SPACING_SECONDS`).
- A per-minute 429 is waited out on the same model: the provider's suggested wait, or a minute.
  After `MAX_RATE_LIMIT_WAITS` of them, or a suggested wait longer than `MAX_WAIT_SECONDS`, the
  model is set aside for the rest of the plan.
- A daily 429 or an outage (5xx, timeout, refused key) sets the model aside for the rest of the
  plan and the next one is tried. The fallback is only for these, so one plan isn't read by two
  models just to save a minute.
- A bad answer (not JSON, cut off) goes back to the planner, which may ask once more.
- When every model is set aside: `AIQuotaError` if all of them hit the daily limit, otherwise
  `AIUnavailableError`.
"""

import logging
import time
from collections.abc import Callable
from typing import Any, Literal, Protocol

from app.ai.client import EndpointError, ModelEndpoint, ModelReply
from app.ai.limits import CALL_SPACING_SECONDS, MAX_RATE_LIMIT_WAITS, MAX_WAIT_SECONDS
from app.core.errors import AIQuotaError, AIUnavailableError

logger = logging.getLogger("taskflow.ai")

NO_KEY = (
    "AI planning isn't set up on this server (no LLM_API_KEY). You can still add tasks by hand."
)

SetAside = Literal["day", "down"]


class PacedClient(Protocol):
    """The part of OpenAICompatibleClient the pacer uses."""

    endpoints: list[ModelEndpoint]

    def ask(
        self,
        endpoint: ModelEndpoint,
        *,
        system: str,
        user: str,
        schema_name: str,
        schema: dict[str, Any],
        max_tokens: int | None = None,
    ) -> ModelReply: ...


class ModelPacer:
    """One plan's calls: spaced, retried and moved to the fallback as the module docstring says."""

    def __init__(
        self,
        client: PacedClient,
        call_log: dict[str, float],
        *,
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.client = client
        self._call_log = call_log  # model label -> monotonic time its next spacing counts from
        self._monotonic = monotonic
        self._sleep = sleep
        self._set_aside: dict[str, SetAside] = {}
        self.models_used: list[str] = []  # model names, in order of first answer

    def complete_json(
        self,
        *,
        system: str,
        user: str,
        schema_name: str,
        schema: dict[str, Any],
        max_tokens: int | None = None,
    ) -> ModelReply:
        """JSON from the first model that can answer, within the limits."""
        if not self.client.endpoints:
            raise AIUnavailableError(NO_KEY)
        for endpoint in self.client.endpoints:
            if endpoint.label in self._set_aside:
                continue
            reply = self._call(endpoint, system, user, schema_name, schema, max_tokens)
            if reply is not None:
                return reply
        # Short internal messages: the screen shows the sentence for the plan's error code
        # (app/ai/plan_errors.py).
        if all(reason == "day" for reason in self._set_aside.values()):
            raise AIQuotaError("every model has used its daily limit")
        raise AIUnavailableError("no model could answer")

    def _call(
        self,
        endpoint: ModelEndpoint,
        system: str,
        user: str,
        schema_name: str,
        schema: dict[str, Any],
        max_tokens: int | None,
    ) -> ModelReply | None:
        """The reply, or None once this model is set aside for the rest of the plan."""
        waits = 0
        while True:
            self._wait_turn(endpoint)
            self._call_log[endpoint.label] = self._monotonic()
            try:
                reply = self.client.ask(
                    endpoint,
                    system=system,
                    user=user,
                    schema_name=schema_name,
                    schema=schema,
                    max_tokens=max_tokens,
                )
            except EndpointError as failure:
                if failure.kind == "answer":
                    self._used(endpoint)  # it answered, badly: the planner decides what's next
                    raise
                wait = failure.retry_after
                if failure.kind == "minute" and (wait or 0) <= MAX_WAIT_SECONDS:
                    if waits < MAX_RATE_LIMIT_WAITS:
                        waits += 1
                        self._wait_from_now(endpoint, wait)
                        logger.info("model %s rate limited; waiting", endpoint.label)
                        continue
                    self._put_aside(endpoint, "down", failure)
                    return None
                reason: SetAside = "day" if failure.kind in ("day", "minute") else "down"
                self._put_aside(endpoint, reason, failure)
                return None
            self._used(endpoint)
            return reply

    def _wait_turn(self, endpoint: ModelEndpoint) -> None:
        """Sleep until this model's spacing has passed."""
        last = self._call_log.get(endpoint.label)
        if last is None:
            return
        remaining = last + CALL_SPACING_SECONDS - self._monotonic()
        if remaining > 0:
            self._sleep(remaining)

    def _wait_from_now(self, endpoint: ModelEndpoint, seconds: float | None) -> None:
        """Make the next turn come `seconds` from now (a minute when the provider didn't say)."""
        wait = CALL_SPACING_SECONDS if seconds is None else seconds
        self._call_log[endpoint.label] = self._monotonic() + wait - CALL_SPACING_SECONDS

    def _put_aside(self, endpoint: ModelEndpoint, reason: SetAside, failure: EndpointError) -> None:
        self._set_aside[endpoint.label] = reason
        logger.warning("model %s set aside for this plan (%s): %s", endpoint.label, reason, failure)

    def _used(self, endpoint: ModelEndpoint) -> None:
        if endpoint.model not in self.models_used:
            self.models_used.append(endpoint.model)
