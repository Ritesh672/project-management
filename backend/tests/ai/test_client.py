"""The model client: request shape, fallback between models, and keeping the key secret.

Every test uses httpx.MockTransport; nothing here touches the network.
"""

import json
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from app.ai.client import EndpointError, ModelEndpoint, OpenAICompatibleClient, endpoints_from
from app.cli import check_llm
from app.core.config import Settings
from app.core.errors import AIUnavailableError

KEY = "gsk_test_secret_value"
SCHEMA = {
    "type": "object",
    "properties": {"tasks": {"type": "array", "items": {"type": "string"}}},
    "required": ["tasks"],
    "additionalProperties": False,
}
PRIMARY = ModelEndpoint("https://api.groq.com/openai/v1", "openai/gpt-oss-120b", KEY, {"x": 1})
FALLBACK = ModelEndpoint("https://api.groq.com/openai/v1", "qwen/qwen3.8-27b", KEY)

Handler = Callable[[httpx.Request], httpx.Response]


def answer(content: object, finish_reason: str = "stop") -> httpx.Response:
    text = content if isinstance(content, str) else json.dumps(content)
    message = {"message": {"role": "assistant", "content": text}, "finish_reason": finish_reason}
    return httpx.Response(200, json={"choices": [message]})


def error(status: int, message: str = "nope") -> httpx.Response:
    return httpx.Response(status, json={"error": {"message": message}})


def client_with(handler: Handler, endpoints: list[ModelEndpoint] | None = None):
    calls: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return handler(request)

    client = OpenAICompatibleClient(
        endpoints if endpoints is not None else [PRIMARY, FALLBACK],
        transport=httpx.MockTransport(record),
        max_output_tokens=1234,
    )
    return client, calls


def ask(client: OpenAICompatibleClient):
    return client.complete_json(system="sys", user="scope", schema_name="plan", schema=SCHEMA)


def body(request: httpx.Request) -> dict:
    return json.loads(request.content)


def test_request_asks_for_strict_json_schema_with_the_key_in_the_header() -> None:
    client, calls = client_with(lambda _r: answer({"tasks": ["a"]}))

    reply = ask(client)

    assert reply.data == {"tasks": ["a"]}
    assert reply.model == "api.groq.com · openai/gpt-oss-120b"
    request = calls[0]
    assert str(request.url) == "https://api.groq.com/openai/v1/chat/completions"
    assert request.headers["authorization"] == f"Bearer {KEY}"
    sent = body(request)
    assert sent["model"] == "openai/gpt-oss-120b"
    assert sent["messages"] == [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "scope"},
    ]
    assert sent["response_format"]["json_schema"] == {
        "name": "plan",
        "strict": True,
        "schema": SCHEMA,
    }
    assert sent["max_tokens"] == 1234
    assert sent["x"] == 1  # endpoint extras such as reasoning_effort


@pytest.mark.parametrize(
    "primary_failure",
    [
        lambda: error(429, "Rate limit reached for model on tokens per minute"),
        lambda: error(500),
        lambda: error(401, "Invalid API Key"),
        lambda: answer("not json at all"),
        lambda: answer('["a list, not an object"]'),
        lambda: answer('{"tasks": ["a"', finish_reason="length"),
        lambda: httpx.Response(200, json={"unexpected": True}),
    ],
    ids=["rate-limited", "server-error", "bad-key", "not-json", "not-object", "cut-off", "shape"],
)
def test_fallback_answers_when_the_first_model_cannot(primary_failure) -> None:  # noqa: ANN001
    def handler(request: httpx.Request) -> httpx.Response:
        if body(request)["model"] == PRIMARY.model:
            return primary_failure()
        return answer({"tasks": ["from fallback"]})

    client, calls = client_with(handler)

    reply = ask(client)

    assert reply.data == {"tasks": ["from fallback"]}
    assert reply.model.endswith("qwen/qwen3.8-27b")
    assert [body(c)["model"] for c in calls] == [PRIMARY.model, FALLBACK.model]
    assert "x" not in body(calls[1])  # extras belong to their own endpoint


def test_timeouts_and_connection_errors_move_on() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if body(request)["model"] == PRIMARY.model:
            raise httpx.ReadTimeout("slow", request=request)
        raise httpx.ConnectError("no route", request=request)

    client, _ = client_with(handler)

    with pytest.raises(AIUnavailableError) as raised:
        ask(client)

    assert raised.value.details == {
        "tried": [
            "api.groq.com · openai/gpt-oss-120b: timed out",
            "api.groq.com · qwen/qwen3.8-27b: could not connect (ConnectError)",
        ]
    }


def test_a_model_without_schema_mode_is_asked_again_in_plain_json_mode() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if body(request)["response_format"]["type"] == "json_schema":
            return error(400, "This model does not support response format `json_schema`")
        return answer({"tasks": ["plain"]})

    client, calls = client_with(handler, [FALLBACK])

    reply = ask(client)

    assert reply.data == {"tasks": ["plain"]}
    retry = body(calls[1])
    assert retry["response_format"] == {"type": "json_object"}
    assert json.dumps(SCHEMA) in retry["messages"][0]["content"]


def test_when_every_model_fails_the_error_is_a_503_without_the_key() -> None:
    client, _ = client_with(lambda _r: error(429, "slow down"))

    with pytest.raises(AIUnavailableError) as raised:
        ask(client)

    assert raised.value.http_status == 503
    assert "add tasks by hand" in raised.value.message
    assert len(raised.value.details["tried"]) == 2
    assert KEY not in repr(raised.value.details) + raised.value.message


def test_a_refused_key_never_repeats_the_providers_message() -> None:
    """OpenAI-style 401s echo a masked key: it must not reach admins or logs."""
    masked = "Incorrect API key provided: gsk_PRIM**********7890"
    client, _ = client_with(lambda _r: error(401, masked), [PRIMARY])

    with pytest.raises(AIUnavailableError) as raised:
        ask(client)

    assert raised.value.details["tried"] == [
        "api.groq.com · openai/gpt-oss-120b: HTTP 401: the API key was refused"
    ]


def test_labels_never_show_credentials_in_a_url() -> None:
    endpoint = ModelEndpoint("https://user:pw@models.example.com/v1", "m", KEY)
    assert endpoint.label == "models.example.com · m"


def test_the_client_closes_its_connections() -> None:
    with OpenAICompatibleClient([PRIMARY]) as client:
        pass
    assert client._http.is_closed


def test_long_provider_messages_are_shortened() -> None:
    client, _ = client_with(lambda _r: error(500, "x" * 5000), [PRIMARY])

    with pytest.raises(AIUnavailableError) as raised:
        ask(client)

    assert len(raised.value.details["tried"][0]) < 300


def test_without_a_key_ai_is_off_and_says_how_to_turn_it_on() -> None:
    client = OpenAICompatibleClient.from_settings(Settings(llm_api_key=None))

    with pytest.raises(AIUnavailableError) as raised:
        ask(client)

    assert "LLM_API_KEY" in raised.value.message


# settings


def test_default_endpoints_are_groq_gpt_oss_then_qwen_on_the_same_key() -> None:
    endpoints = endpoints_from(Settings(llm_api_key=KEY))

    assert [(e.base_url, e.model) for e in endpoints] == [
        ("https://api.groq.com/openai/v1", "openai/gpt-oss-120b"),
        ("https://api.groq.com/openai/v1", "qwen/qwen3.8-27b"),
    ]
    assert endpoints[0].extra == {"reasoning_effort": "low"}
    assert endpoints[1].extra == {}
    assert endpoints[1].api_key == KEY


def test_the_primary_key_is_never_sent_to_another_provider() -> None:
    with pytest.raises(ValueError, match="LLM_FALLBACK_API_KEY"):
        Settings(
            llm_api_key=KEY,
            llm_fallback_base_url="https://openrouter.ai/api/v1",
            llm_fallback_model="google/gemma-4-31b-it:free",
        )


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:11434/v1",
        "http://127.0.0.1:11434/v1",
        "http://10.0.4.7:8000/v1",
        "http://ollama:11434/v1",
        "http://vllm:8000/v1",
        "http://local_llm:8000/v1",
    ],
)
def test_plain_http_is_fine_for_a_model_on_your_own_network(url: str) -> None:
    assert Settings(llm_base_url=url).llm_base_url == url


@pytest.mark.parametrize(
    "url", ["http://api.groq.com/openai/v1", "http://134744072:8000/v1", "http://8.8.8.8/v1"]
)
def test_plain_http_to_a_public_host_is_refused(url: str) -> None:
    with pytest.raises(ValueError, match="https://"):
        Settings(llm_base_url=url)


def test_fallback_can_use_another_provider_and_key() -> None:
    settings = Settings(
        llm_api_key=KEY,
        llm_fallback_base_url="https://openrouter.ai/api/v1/",
        llm_fallback_model="google/gemma-4-31b-it:free",
        llm_fallback_api_key="or-key",
    )

    fallback = endpoints_from(settings)[1]

    assert (fallback.base_url, fallback.api_key) == ("https://openrouter.ai/api/v1", "or-key")


def test_empty_values_from_env_files_count_as_not_set() -> None:
    """docker compose passes LLM_API_KEY="" when .env leaves it blank."""
    assert endpoints_from(Settings(llm_api_key="", llm_fallback_api_key="")) == []
    settings = Settings(llm_api_key=KEY, llm_fallback_api_key=" ", llm_fallback_base_url="")
    assert endpoints_from(settings)[1].api_key == KEY


def test_empty_fallback_model_turns_the_fallback_off() -> None:
    assert len(endpoints_from(Settings(llm_api_key=KEY, llm_fallback_model=""))) == 1


def test_base_url_must_be_http() -> None:
    with pytest.raises(ValueError, match="https://"):
        Settings(llm_base_url="api.groq.com/openai/v1")


def test_the_key_never_shows_in_reprs() -> None:
    settings = Settings(llm_api_key=KEY)

    assert KEY not in repr(settings)
    assert KEY not in repr(endpoints_from(settings))


# python -m app.cli check-llm


def test_check_llm_reports_each_model(capsys: pytest.CaptureFixture[str]) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if body(request)["model"] == PRIMARY.model:
            return error(429, "Rate limit reached")
        return answer({"ok": True})

    client, _ = client_with(handler)

    assert check_llm(client) == 0
    out = capsys.readouterr().out
    assert "FAIL api.groq.com · openai/gpt-oss-120b" in out
    assert "OK   api.groq.com · qwen/qwen3.8-27b" in out
    assert "use the fallback" in out


def test_check_llm_fails_when_nothing_answers(capsys: pytest.CaptureFixture[str]) -> None:
    client, _ = client_with(lambda _r: error(401, "Invalid API Key"))

    assert check_llm(client) == 1
    assert "HTTP 401: the API key was refused" in capsys.readouterr().out


def test_check_llm_asks_for_a_short_answer() -> None:
    client, calls = client_with(lambda _r: answer({"ok": True}), [PRIMARY])

    client.probe()

    assert body(calls[0])["max_tokens"] == 300


def test_check_llm_without_a_key_explains(capsys: pytest.CaptureFixture[str]) -> None:
    assert check_llm(OpenAICompatibleClient([])) == 1
    assert "LLM_API_KEY" in capsys.readouterr().out


def test_check_llm_without_a_key_says_which_file_it_read(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The most common setup mistake is a .env in the wrong folder: name the one that's read."""
    monkeypatch.setenv("TASKFLOW_ENV_FILE", "/srv/taskflow.env")
    check_llm(OpenAICompatibleClient([]))
    assert str(Path("/srv/taskflow.env")) in capsys.readouterr().out  # \srv\... on Windows


# ask(): one model, and why it failed


def ask_primary(client: OpenAICompatibleClient, max_tokens: int | None = None):
    return client.ask(
        PRIMARY, system="sys", user="part", schema_name="plan", schema=SCHEMA, max_tokens=max_tokens
    )


def test_ask_calls_only_the_endpoint_it_is_given_with_that_calls_budget() -> None:
    client, calls = client_with(lambda _r: answer({"tasks": []}))

    reply = client.ask(
        FALLBACK, system="sys", user="part", schema_name="plan", schema=SCHEMA, max_tokens=2000
    )

    assert reply.model == "api.groq.com · qwen/qwen3.8-27b"
    assert len(calls) == 1
    assert body(calls[0])["model"] == "qwen/qwen3.8-27b"
    assert body(calls[0])["max_tokens"] == 2000


def test_ask_without_a_budget_uses_the_clients_default() -> None:
    client, calls = client_with(lambda _r: answer({"tasks": []}))

    ask_primary(client)

    assert body(calls[0])["max_tokens"] == 1234


@pytest.mark.parametrize(
    ("message", "headers", "kind", "retry_after"),
    [
        (
            "Rate limit reached for model `openai/gpt-oss-120b` on tokens per minute (TPM): "
            "Limit 8000, Used 7000, Requested 1500. Please try again in 7.5s.",
            {},
            "minute",
            7.5,
        ),
        ("Rate limit reached on requests per minute (RPM).", {"retry-after": "12"}, "minute", 12),
        (
            "Rate limit reached on tokens per day (TPD): Limit 200000, Used 199000. "
            "Please try again in 14m3.2s.",
            {},
            "day",
            843.2,
        ),
        ("Rate limit reached on requests per day (RPD): Limit 100.", {}, "day", None),
        ("Too many requests", {"retry-after": "soon"}, "minute", None),
    ],
    ids=["tpm-message", "rpm-header", "tpd", "rpd", "unreadable-header"],
)
def test_a_429_says_whether_the_limit_clears_this_minute_or_tomorrow(
    message: str, headers: dict[str, str], kind: str, retry_after: float | None
) -> None:
    client, _ = client_with(
        lambda _r: httpx.Response(429, json={"error": {"message": message}}, headers=headers)
    )

    with pytest.raises(EndpointError) as failure:
        ask_primary(client)

    assert failure.value.kind == kind
    if retry_after is None:
        assert failure.value.retry_after is None
    else:
        assert failure.value.retry_after == pytest.approx(retry_after)


@pytest.mark.parametrize(
    ("response", "kind"),
    [
        (lambda: error(500), "down"),
        (lambda: error(503, "over capacity"), "down"),
        (lambda: error(401, "Invalid API Key"), "down"),
        (lambda: answer("not json at all"), "answer"),
        (lambda: answer('{"tasks": ["a"', finish_reason="length"), "answer"),
        (lambda: answer('["a list"]'), "answer"),
    ],
    ids=["500", "503", "401", "not-json", "cut-off", "not-object"],
)
def test_other_failures_are_down_or_a_bad_answer(response, kind: str) -> None:  # noqa: ANN001
    client, _ = client_with(lambda _r: response())

    with pytest.raises(EndpointError) as failure:
        ask_primary(client)

    assert failure.value.kind == kind


def test_a_timeout_is_down() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    client, _ = client_with(handler)

    with pytest.raises(EndpointError) as failure:
        ask_primary(client)

    assert failure.value.kind == "down"
    assert KEY not in str(failure.value)


@pytest.mark.parametrize(
    "response",
    [
        lambda: httpx.Response(
            400,
            json={
                "error": {
                    "message": "Failed to generate JSON. Please adjust your prompt.",
                    "code": "json_validate_failed",
                }
            },
        ),
        lambda: error(400, "Generated JSON does not match the expected schema."),
    ],
    ids=["code", "message"],
)
def test_groqs_400_for_json_that_failed_its_check_is_a_bad_answer(response) -> None:  # noqa: ANN001
    client, calls = client_with(lambda _r: response())

    with pytest.raises(EndpointError) as failure:
        ask_primary(client)

    assert failure.value.kind == "answer"
    assert len(calls) == 1  # not retried in plain JSON mode: that isn't what went wrong


def test_a_wait_given_in_milliseconds_is_read() -> None:
    client, _ = client_with(
        lambda _r: error(429, "Rate limit reached on requests per minute. Try again in 520ms.")
    )

    with pytest.raises(EndpointError) as failure:
        ask_primary(client)

    assert failure.value.retry_after == pytest.approx(0.52)


def test_a_reply_carries_its_token_counts_and_logs_only_counts(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        response = answer({"tasks": ["Secret task title"]})
        payload = json.loads(response.content)
        payload["usage"] = {"prompt_tokens": 1834, "completion_tokens": 912, "total_tokens": 2746}
        return httpx.Response(200, json=payload)

    client, _ = client_with(handler)
    with caplog.at_level("INFO", logger="app.ai.client"):
        reply = ask_primary(client)

    assert (reply.prompt_tokens, reply.answer_tokens) == (1834, 912)
    assert reply.usage()["prompt_tokens"] == 1834
    assert "1834 prompt tokens, 912 answer tokens" in caplog.text
    assert "Secret task title" not in caplog.text


def test_a_reply_without_usage_has_no_counts() -> None:
    client, _ = client_with(lambda _r: answer({"tasks": []}))

    reply = ask_primary(client)

    assert (reply.prompt_tokens, reply.answer_tokens) == (None, None)


def test_an_unusable_answer_still_carries_its_counts_and_finish_reason() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        response = answer('{"tasks": ["a"', finish_reason="length")
        payload = json.loads(response.content)
        payload["usage"] = {"prompt_tokens": 1500, "completion_tokens": 3000}
        return httpx.Response(200, json=payload)

    client, _ = client_with(handler)

    with pytest.raises(EndpointError) as failure:
        ask_primary(client)

    usage = failure.value.usage
    assert usage is not None
    assert (usage["prompt_tokens"], usage["answer_tokens"], usage["finish_reason"]) == (
        1500,
        3000,
        "length",
    )
    assert usage["model"] == "api.groq.com · openai/gpt-oss-120b"


def test_a_good_answer_records_its_finish_reason() -> None:
    client, _ = client_with(lambda _r: answer({"tasks": []}))

    assert ask_primary(client).finish_reason == "stop"
