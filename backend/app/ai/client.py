"""A small client for any OpenAI-compatible chat-completions API, with a fallback model.

The planner asks for JSON that matches a schema. This module only gets an answer. `ask` calls one
model and says why it failed (`EndpointError.kind`): a per-minute rate limit, a daily one, the
provider or network being down, or an answer that isn't usable JSON. The worker's pacer
(`app/ai/pacer.py`) decides what to do about each. `complete_json` simply tries each configured
model in turn. Checking the answer against the plan schema (and asking again with the errors) is
the planner's job, one layer up.

The API key is never logged, printed or put in an error.
"""

import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol
from urllib.parse import urlparse

import httpx

from app.core.config import Settings
from app.core.errors import AIUnavailableError

logger = logging.getLogger(__name__)

_DETAIL_CHARS = 200  # enough of a provider's error message to act on
PROBE_MAX_TOKENS = 300  # room for a reasoning model's thinking plus {"ok": true}


@dataclass(frozen=True)
class ModelEndpoint:
    """One model at one provider."""

    base_url: str
    model: str
    api_key: str = field(repr=False)
    extra: dict[str, Any] = field(default_factory=dict)  # provider-specific body fields

    @property
    def label(self) -> str:
        """Safe to log and show: host name and model, never a key or URL credentials."""
        return f"{urlparse(self.base_url).hostname} · {self.model}"


@dataclass(frozen=True)
class ModelReply:
    """Parsed JSON from the model, who produced it, and what it cost (when the provider says)."""

    data: dict[str, Any]
    model: str
    seconds: float
    prompt_tokens: int | None = None
    answer_tokens: int | None = None
    finish_reason: str | None = None

    def usage(self) -> dict[str, Any]:
        """Counts only, safe to store and log: never the prompt or the answer."""
        return {
            "model": self.model,
            "seconds": self.seconds,
            "prompt_tokens": self.prompt_tokens,
            "answer_tokens": self.answer_tokens,
            "finish_reason": self.finish_reason,
        }


@dataclass(frozen=True)
class ProbeResult:
    """Outcome of a one-line test call to one endpoint."""

    model: str
    ok: bool
    detail: str
    seconds: float


class ModelClient(Protocol):
    """What the planner needs. Tests use a fake with the same method."""

    def complete_json(
        self,
        *,
        system: str,
        user: str,
        schema_name: str,
        schema: dict[str, Any],
        max_tokens: int | None = None,
    ) -> ModelReply: ...


FailureKind = Literal["minute", "day", "down", "answer"]


class EndpointError(Exception):
    """One model couldn't answer. The message is safe to show and log.

    `kind` says why: `minute` and `day` are rate limits (per minute, or for the day), `down` is
    the provider, the network or the key, and `answer` means the reply wasn't usable JSON.
    `retry_after` is the provider's suggested wait in seconds, when it gave one. For a bad answer,
    `usage` holds the call's counts (as `ModelReply.usage`), so a cut-off answer is measured too.
    """

    def __init__(
        self, message: str, kind: FailureKind = "down", retry_after: float | None = None
    ) -> None:
        super().__init__(message)
        self.kind: FailureKind = kind
        self.retry_after = retry_after
        self.usage: dict[str, Any] | None = None
        self.response: httpx.Response | None = None


def endpoints_from(settings: Settings) -> list[ModelEndpoint]:
    """The models to try, in order. Empty when no API key is configured."""
    if settings.llm_api_key is None:
        return []
    key = settings.llm_api_key.get_secret_value()
    effort = {"reasoning_effort": settings.llm_reasoning_effort}
    endpoints = [
        ModelEndpoint(
            settings.llm_base_url,
            settings.llm_model,
            key,
            effort if settings.llm_reasoning_effort else {},
        )
    ]
    if settings.llm_fallback_model:
        fallback_url = settings.llm_fallback_base_url or settings.llm_base_url
        fallback_key = settings.llm_fallback_api_key
        same_host = urlparse(fallback_url).hostname == urlparse(settings.llm_base_url).hostname
        if fallback_key is not None:
            endpoints.append(
                ModelEndpoint(
                    fallback_url, settings.llm_fallback_model, fallback_key.get_secret_value()
                )
            )
        elif same_host:  # Settings refuses a different host without its own key
            endpoints.append(ModelEndpoint(fallback_url, settings.llm_fallback_model, key))
    return endpoints


class OpenAICompatibleClient:
    """Calls each endpoint in turn until one returns JSON."""

    def __init__(
        self,
        endpoints: list[ModelEndpoint],
        *,
        timeout_seconds: float = 60,
        max_output_tokens: int = 3000,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.endpoints = endpoints
        self.max_output_tokens = max_output_tokens
        self._http = httpx.Client(timeout=timeout_seconds, transport=transport)

    def close(self) -> None:
        """Close the HTTP connection pool."""
        self._http.close()

    def __enter__(self) -> "OpenAICompatibleClient":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    @classmethod
    def from_settings(
        cls, settings: Settings, transport: httpx.BaseTransport | None = None
    ) -> "OpenAICompatibleClient":
        """The client the app uses, built from LLM_* settings."""
        return cls(
            endpoints_from(settings),
            timeout_seconds=settings.llm_timeout_seconds,
            max_output_tokens=settings.llm_max_output_tokens,
            transport=transport,
        )

    def ask(
        self,
        endpoint: ModelEndpoint,
        *,
        system: str,
        user: str,
        schema_name: str,
        schema: dict[str, Any],
        max_tokens: int | None = None,
    ) -> ModelReply:
        """JSON matching `schema` from this one endpoint, or an `EndpointError` saying why not.

        `max_tokens` is the answer budget for this call (default `LLM_MAX_OUTPUT_TOKENS`).
        """
        started = time.monotonic()
        try:
            data, response = self._ask(
                endpoint, system, user, schema_name, schema, max_tokens=max_tokens
            )
        except EndpointError as failure:
            if failure.kind == "answer":
                seconds = round(time.monotonic() - started, 2)
                counts = _usage(failure.response) if failure.response is not None else (None,) * 3
                failure.usage = ModelReply({}, endpoint.label, seconds, *counts).usage()
                _log_usage(endpoint.label, failure.usage, "an unusable answer")
            raise
        reply = ModelReply(
            data, endpoint.label, round(time.monotonic() - started, 2), *_usage(response)
        )
        _log_usage(endpoint.label, reply.usage(), "an answer")
        return reply

    def complete_json(
        self,
        *,
        system: str,
        user: str,
        schema_name: str,
        schema: dict[str, Any],
        max_tokens: int | None = None,
    ) -> ModelReply:
        """JSON matching `schema` from the first endpoint that manages it."""
        if not self.endpoints:
            raise AIUnavailableError(
                "AI planning isn't set up on this server (no LLM_API_KEY). "
                "You can still add tasks by hand."
            )
        tried: list[str] = []
        for endpoint in self.endpoints:
            try:
                return self.ask(
                    endpoint,
                    system=system,
                    user=user,
                    schema_name=schema_name,
                    schema=schema,
                    max_tokens=max_tokens,
                )
            except EndpointError as reason:
                logger.warning("model %s failed: %s", endpoint.label, reason)
                tried.append(f"{endpoint.label}: {reason}")
        raise AIUnavailableError(
            "The AI planner couldn't answer right now. Try again in a minute, "
            "or add tasks by hand.",
            details={"tried": tried},
        )

    def probe(self) -> list[ProbeResult]:
        """Send a tiny request to every endpoint; used by `python -m app.cli check-llm`."""
        schema = {
            "type": "object",
            "properties": {"ok": {"type": "boolean"}},
            "required": ["ok"],
            "additionalProperties": False,
        }
        results = []
        for endpoint in self.endpoints:
            started = time.monotonic()
            try:
                data, _ = self._ask(
                    endpoint,
                    "Answer in JSON.",
                    'Reply with {"ok": true}.',
                    "probe",
                    schema,
                    max_tokens=PROBE_MAX_TOKENS,
                )
                ok, detail = data.get("ok") is True, "answered" if data.get("ok") else str(data)
            except EndpointError as reason:
                ok, detail = False, str(reason)
            results.append(
                ProbeResult(endpoint.label, ok, detail, round(time.monotonic() - started, 2))
            )
        return results

    def _ask(
        self,
        endpoint: ModelEndpoint,
        system: str,
        user: str,
        schema_name: str,
        schema: dict[str, Any],
        max_tokens: int | None = None,
    ) -> tuple[dict[str, Any], httpx.Response]:
        budget = max_tokens or self.max_output_tokens
        strict = {
            "type": "json_schema",
            "json_schema": {"name": schema_name, "strict": True, "schema": schema},
        }
        response = self._post(endpoint, system, user, strict, budget)
        if (
            response.status_code == 400
            and not _bad_generation(response)
            and _rejects_json_schema(response)
        ):
            # Some models only offer plain JSON mode: describe the schema in the prompt instead.
            # The planner validates the answer against the schema either way.
            described = f"{system}\n\nReply with one JSON object matching this JSON Schema:\n"
            described += json.dumps(schema)
            response = self._post(endpoint, described, user, {"type": "json_object"}, budget)
        if response.status_code in (401, 403):
            # Some providers echo a masked key in this message: never pass it on.
            raise EndpointError(f"HTTP {response.status_code}: the API key was refused")
        if response.status_code == 429:
            raise _rate_limited(response)
        if response.status_code == 400 and _bad_generation(response):
            # Groq checks the JSON itself and answers 400 when the model's output doesn't parse
            # or fit the schema: a bad answer, which the planner may ask for again.
            failure = EndpointError(f"HTTP 400: {_provider_message(response)}", "answer")
            failure.response = response
            raise failure
        if response.status_code != 200:
            reason = f"HTTP {response.status_code}: {_provider_message(response)}"
            raise EndpointError(reason)
        try:
            return _json_answer(response), response
        except EndpointError as failure:
            failure.response = response  # for its token counts
            raise

    def _post(
        self,
        endpoint: ModelEndpoint,
        system: str,
        user: str,
        response_format: dict[str, Any],
        max_tokens: int,
    ) -> httpx.Response:
        body = {
            "model": endpoint.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "response_format": response_format,
            "temperature": 0.2,
            "max_tokens": max_tokens,
            **endpoint.extra,
        }
        try:
            return self._http.post(
                f"{endpoint.base_url}/chat/completions",
                json=body,
                headers={"Authorization": f"Bearer {endpoint.api_key}"},
            )
        except httpx.TimeoutException as exc:
            raise EndpointError("timed out") from exc
        except httpx.HTTPError as exc:
            raise EndpointError(f"could not connect ({type(exc).__name__})") from exc


def _json_answer(response: httpx.Response) -> dict[str, Any]:
    """The JSON object in a successful chat-completions response."""
    try:
        choice = response.json()["choices"][0]
        content = choice["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise EndpointError("unexpected response shape") from exc
    if choice.get("finish_reason") == "length":
        raise EndpointError("answer was cut off (output token limit)", "answer")
    try:
        data = json.loads(content)
    except (TypeError, json.JSONDecodeError) as exc:
        raise EndpointError("answer was not valid JSON", "answer") from exc
    if not isinstance(data, dict):
        raise EndpointError("answer was not a JSON object", "answer")
    return data


# Groq names the limit it hit: "... on tokens per day (TPD): Limit 200000 ..." or
# "... on requests per minute (RPM) ...". Anything that isn't a daily limit is treated as one
# that clears within the minute.
_DAILY = re.compile(r"per day|\((?:tpd|rpd)\)", re.IGNORECASE)
_TRY_AGAIN = re.compile(r"try again in (?:(\d+)m(?!s))?(\d+(?:\.\d+)?)(ms|s)", re.IGNORECASE)
_BAD_GENERATION = re.compile(
    r"failed to generate json|does not match the expected schema|json_validate_failed",
    re.IGNORECASE,
)


def _rate_limited(response: httpx.Response) -> EndpointError:
    """A 429 as an EndpointError: per minute or for the day, with the wait it suggests."""
    message = _provider_message(response)
    kind: FailureKind = "day" if _DAILY.search(message) else "minute"
    return EndpointError(f"HTTP 429: {message}", kind, _retry_after(response, message))


def _retry_after(response: httpx.Response, message: str) -> float | None:
    """Seconds to wait: the Retry-After header, else "try again in 1m2.5s" in the message."""
    header = response.headers.get("retry-after", "")
    try:
        seconds = float(header)
    except ValueError:
        seconds = None
    if seconds is not None and seconds >= 0:
        return seconds
    match = _TRY_AGAIN.search(message)
    if match:
        amount = float(match.group(2)) / (1000 if match.group(3).lower() == "ms" else 1)
        return int(match.group(1) or 0) * 60 + amount
    return None


def _bad_generation(response: httpx.Response) -> bool:
    """True when a 400 says the model's JSON didn't parse or fit (Groq: json_validate_failed)."""
    try:
        code = response.json().get("error", {}).get("code") or ""
    except (ValueError, AttributeError):
        code = ""
    if code == "json_validate_failed":
        return True
    return _BAD_GENERATION.search(_provider_message(response)) is not None


def _usage(response: httpx.Response) -> tuple[int | None, int | None, str | None]:
    """(prompt tokens, answer tokens, finish reason) from an OpenAI-style response, as far as it
    says."""
    try:
        body = response.json()
        usage = body.get("usage") or {}
        choices = body.get("choices") or [{}]
        reason = choices[0].get("finish_reason") if isinstance(choices[0], dict) else None
    except (ValueError, AttributeError, IndexError, TypeError):
        return None, None, None
    prompt, answer = usage.get("prompt_tokens"), usage.get("completion_tokens")
    return (
        prompt if isinstance(prompt, int) else None,
        answer if isinstance(answer, int) else None,
        reason if isinstance(reason, str) else None,
    )


def _log_usage(label: str, usage: dict[str, Any], what: str) -> None:
    """One line of counts per call: never the prompt or the answer."""
    logger.info(
        "model %s gave %s in %.1fs: %s prompt tokens, %s answer tokens, finish reason %s",
        label,
        what,
        usage["seconds"],
        usage["prompt_tokens"],
        usage["answer_tokens"],
        usage["finish_reason"],
    )


def _rejects_json_schema(response: httpx.Response) -> bool:
    """True when a 400 says the model doesn't support JSON-schema response formats."""
    message = _provider_message(response).lower()
    return "json_schema" in message or "response_format" in message or "response format" in message


def _provider_message(response: httpx.Response) -> str:
    """The provider's own error text, shortened (401/403 never reach here: see _ask)."""
    try:
        message = response.json().get("error", {}).get("message") or response.text
    except (ValueError, AttributeError):
        message = response.text
    return " ".join(str(message).split())[:_DETAIL_CHARS]
