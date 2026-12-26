"""The pacer: one call a minute per model, per-minute limits waited out, daily limits and outages
moved past, and the quota error when every model is out for the day.

Time is fake: `sleep` moves a counter forward instead of waiting.
"""

from typing import Any

import pytest

from app.ai.client import EndpointError, ModelEndpoint, ModelReply
from app.ai.limits import CALL_SPACING_SECONDS, MAX_RATE_LIMIT_WAITS
from app.ai.pacer import ModelPacer
from app.core.errors import AIQuotaError, AIUnavailableError

PRIMARY = ModelEndpoint("https://api.groq.com/openai/v1", "openai/gpt-oss-120b", "k")
FALLBACK = ModelEndpoint("https://api.groq.com/openai/v1", "qwen/qwen3.8-27b", "k")


class FakeTime:
    def __init__(self) -> None:
        self.now = 1000.0
        self.slept: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


class ScriptedClient:
    """Answers each call from a script of replies or errors, per model."""

    def __init__(self, script: dict[str, list[Any]], endpoints=None) -> None:  # noqa: ANN001
        self.endpoints = [PRIMARY, FALLBACK] if endpoints is None else endpoints
        self.script = script
        self.calls: list[tuple[str, float, int | None]] = []
        self.clock: FakeTime | None = None

    def ask(
        self, endpoint: ModelEndpoint, *, max_tokens: int | None = None, **_: Any
    ) -> ModelReply:
        self.calls.append((endpoint.model, self.clock.now if self.clock else 0, max_tokens))
        outcome = self.script[endpoint.model].pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return ModelReply({"answer": outcome}, endpoint.label, 0.1)


def pacer_for(client: ScriptedClient, log: dict[str, float] | None = None):
    fake = FakeTime()
    client.clock = fake
    pacer = ModelPacer(
        client, {} if log is None else log, monotonic=fake.monotonic, sleep=fake.sleep
    )
    return pacer, fake


def ask(pacer: ModelPacer, max_tokens: int | None = 2000) -> ModelReply:
    return pacer.complete_json(
        system="s", user="u", schema_name="plan", schema={}, max_tokens=max_tokens
    )


def minute(retry_after: float | None = 5) -> EndpointError:
    return EndpointError("HTTP 429: tokens per minute", "minute", retry_after)


def day() -> EndpointError:
    return EndpointError("HTTP 429: tokens per day", "day", 3600)


def test_calls_to_one_model_are_a_minute_apart() -> None:
    client = ScriptedClient({PRIMARY.model: ["a", "b", "c"]})
    pacer, fake = pacer_for(client)

    for _ in range(3):
        ask(pacer)

    times = [at for _, at, _ in client.calls]
    assert times[1] - times[0] == CALL_SPACING_SECONDS
    assert times[2] - times[1] == CALL_SPACING_SECONDS
    assert pacer.models_used == [PRIMARY.model]


def test_spacing_carries_over_between_plans_through_the_shared_log() -> None:
    log: dict[str, float] = {}
    first = ScriptedClient({PRIMARY.model: ["a"]})
    pacer, fake = pacer_for(first, log)
    ask(pacer)

    second = ScriptedClient({PRIMARY.model: ["b"]})
    second.clock = fake
    next_plan = ModelPacer(second, log, monotonic=fake.monotonic, sleep=fake.sleep)
    fake.now += 20  # the next plan starts 20 s later
    ask(next_plan)

    assert fake.slept[-1] == pytest.approx(CALL_SPACING_SECONDS - 20)


def test_no_wait_when_the_model_has_been_idle() -> None:
    client = ScriptedClient({PRIMARY.model: ["a"]})
    pacer, fake = pacer_for(client)

    ask(pacer)

    assert fake.slept == []


def test_the_answer_budget_is_passed_through() -> None:
    client = ScriptedClient({PRIMARY.model: ["a"]})
    pacer, _ = pacer_for(client)

    ask(pacer, max_tokens=2000)

    assert client.calls[0][2] == 2000


def test_a_per_minute_limit_is_waited_out_on_the_same_model() -> None:
    client = ScriptedClient({PRIMARY.model: [minute(7.5), "a"], FALLBACK.model: []})
    pacer, fake = pacer_for(client)

    reply = ask(pacer)

    assert reply.data == {"answer": "a"}
    assert [model for model, _, _ in client.calls] == [PRIMARY.model, PRIMARY.model]
    assert client.calls[1][1] - client.calls[0][1] == pytest.approx(7.5)
    assert pacer.models_used == [PRIMARY.model]


def test_a_per_minute_limit_without_a_suggested_wait_waits_a_minute() -> None:
    client = ScriptedClient({PRIMARY.model: [minute(None), "a"]})
    pacer, _ = pacer_for(client)

    ask(pacer)

    assert client.calls[1][1] - client.calls[0][1] == pytest.approx(CALL_SPACING_SECONDS)


def test_a_per_minute_limit_that_keeps_coming_moves_to_the_fallback() -> None:
    client = ScriptedClient(
        {PRIMARY.model: [minute()] * (MAX_RATE_LIMIT_WAITS + 1), FALLBACK.model: ["b"]}
    )
    pacer, _ = pacer_for(client)

    reply = ask(pacer)

    assert reply.data == {"answer": "b"}
    assert [m for m, _, _ in client.calls].count(PRIMARY.model) == MAX_RATE_LIMIT_WAITS + 1
    assert pacer.models_used == [FALLBACK.model]


def test_a_very_long_suggested_wait_counts_as_the_daily_limit() -> None:
    client = ScriptedClient({PRIMARY.model: [minute(600)], FALLBACK.model: ["b"]})
    pacer, fake = pacer_for(client)

    ask(pacer)

    assert 600 not in fake.slept
    assert [m for m, _, _ in client.calls] == [PRIMARY.model, FALLBACK.model]


def test_a_daily_limit_moves_to_the_fallback_for_the_rest_of_the_plan() -> None:
    client = ScriptedClient({PRIMARY.model: [day()], FALLBACK.model: ["b", "c"]})
    pacer, _ = pacer_for(client)

    ask(pacer)
    ask(pacer)

    assert [m for m, _, _ in client.calls] == [PRIMARY.model, FALLBACK.model, FALLBACK.model]
    assert pacer.models_used == [FALLBACK.model]


def test_an_outage_moves_to_the_fallback() -> None:
    client = ScriptedClient(
        {PRIMARY.model: ["a", EndpointError("HTTP 503: over capacity")], FALLBACK.model: ["b"]}
    )
    pacer, _ = pacer_for(client)

    ask(pacer)
    ask(pacer)

    assert pacer.models_used == [PRIMARY.model, FALLBACK.model]


def test_a_bad_answer_goes_back_to_the_planner_without_trying_another_model() -> None:
    client = ScriptedClient(
        {PRIMARY.model: [EndpointError("answer was not valid JSON", "answer")], FALLBACK.model: []}
    )
    pacer, _ = pacer_for(client)

    with pytest.raises(EndpointError) as failure:
        ask(pacer)

    assert failure.value.kind == "answer"
    assert len(client.calls) == 1
    assert pacer.models_used == [PRIMARY.model]


def test_every_model_out_for_the_day_is_the_quota_error() -> None:
    client = ScriptedClient({PRIMARY.model: [day()], FALLBACK.model: [day()]})
    pacer, _ = pacer_for(client)

    with pytest.raises(AIQuotaError):
        ask(pacer)


def test_once_out_for_the_day_later_calls_fail_at_once() -> None:
    client = ScriptedClient({PRIMARY.model: [day()], FALLBACK.model: [day()]})
    pacer, _ = pacer_for(client)
    with pytest.raises(AIQuotaError):
        ask(pacer)

    with pytest.raises(AIQuotaError):
        ask(pacer)

    assert len(client.calls) == 2


def test_a_mix_of_daily_limits_and_outages_is_unavailable_not_quota() -> None:
    client = ScriptedClient({PRIMARY.model: [day()], FALLBACK.model: [EndpointError("timed out")]})
    pacer, _ = pacer_for(client)

    with pytest.raises(AIUnavailableError) as failure:
        ask(pacer)

    assert not isinstance(failure.value, AIQuotaError)


def test_without_any_model_ai_is_off() -> None:
    client = ScriptedClient({}, endpoints=[])
    pacer, _ = pacer_for(client)

    with pytest.raises(AIUnavailableError, match="LLM_API_KEY"):
        ask(pacer)
