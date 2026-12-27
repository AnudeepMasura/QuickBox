"""Groq integration using an in-memory HTTP transport. No live requests."""

import json
import traceback
from collections.abc import Callable

import httpx2
import pytest
from pydantic import BaseModel, SecretStr

from app.agents.understanding import Intent, LlmReading, MessageContext, Source, UnderstandingAgent
from app.core.config import DEFAULT_GROQ_MODEL, Settings
from app.integrations.llm import LlmBadOutput, LlmRejected, LlmUnavailable, LlmUsage
from app.integrations.llm.factory import build_llm_client
from app.integrations.llm.groq import GroqClient

pytestmark = pytest.mark.anyio

FAKE_KEY = "fake-groq-key-for-tests"
PRIVATE_TEXT = "private-customer-text"


class Answer(BaseModel):
    intent: str
    detail: str | None = None


def completion(content: str | None = '{"intent":"pay_online","detail":null}') -> httpx2.Response:
    return httpx2.Response(
        200,
        json={
            "model": "groq-returned-model",
            "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
            "usage": {
                "prompt_tokens": 12,
                "completion_tokens": 9,
                "completion_tokens_details": {"reasoning_tokens": 5},
                "total_tokens": 21,
            },
        },
    )


class FakeGroq:
    def __init__(self, *responses: httpx2.Response | Exception) -> None:
        self.responses = list(responses)
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def client(http: httpx2.AsyncClient) -> GroqClient:
    return GroqClient(
        api_key=SecretStr(FAKE_KEY),
        model=DEFAULT_GROQ_MODEL,
        http=http,
        timeout_seconds=5,
        max_attempts=2,
        retry_delay_seconds=0,
    )


async def test_request_schema_auth_and_usage() -> None:
    fake = FakeGroq(completion())
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(fake)) as http:
        result = await client(http).generate(
            instructions="Classify", prompt="kal aana", schema=Answer
        )
    request = fake.requests[0]
    assert str(request.url) == "https://api.groq.com/openai/v1/chat/completions"
    assert request.headers["authorization"] == f"Bearer {FAKE_KEY}"
    assert FAKE_KEY not in str(request.url)
    body = json.loads(request.content)
    assert body["model"] == DEFAULT_GROQ_MODEL
    assert body["messages"] == [
        {"role": "system", "content": "Classify"},
        {"role": "user", "content": "kal aana"},
    ]
    fmt = body["response_format"]["json_schema"]
    assert fmt["strict"] is True
    assert fmt["schema"]["required"] == ["intent", "detail"]
    assert fmt["schema"]["additionalProperties"] is False
    assert "default" not in fmt["schema"]["properties"]["detail"]
    assert result.output == Answer(intent="pay_online")
    assert result.model == "groq-returned-model"
    assert result.usage == LlmUsage(
        prompt_tokens=12, output_tokens=4, thinking_tokens=5, total_tokens=21
    )


def test_agent_schema_is_strict_and_preserves_enums() -> None:
    from app.integrations.llm.groq import _strict_schema

    schema = _strict_schema(LlmReading.model_json_schema())
    assert schema["required"] == ["intent", "day_offset", "slot"]
    assert schema["additionalProperties"] is False
    assert "Intent" in schema["$defs"]
    assert "Slot" in schema["$defs"]
    slot = schema["properties"]["slot"]["anyOf"]
    # Groq rejects a nullable enum $ref as an ambiguous anyOf branch.
    assert slot[0]["type"] == "string"
    assert slot[0]["enum"] == ["morning", "afternoon", "evening"]
    assert slot[1] == {"type": "null", "enum": [None]}
    assert "$ref" not in slot[0]
    original_slot = LlmReading.model_json_schema()["properties"]["slot"]["anyOf"][0]
    assert original_slot["$ref"] == "#/$defs/Slot"


@pytest.mark.parametrize(
    "failure",
    [httpx2.Response(429), httpx2.Response(503), httpx2.ReadTimeout(PRIVATE_TEXT)],
    ids=["rate-limit", "server", "timeout"],
)
async def test_transient_failures_retry(failure: httpx2.Response | Exception) -> None:
    fake = FakeGroq(failure, completion())
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(fake)) as http:
        result = await client(http).generate(instructions="i", prompt="p", schema=Answer)
    assert result.output.intent == "pay_online"
    assert len(fake.requests) == 2


async def test_exhausted_retries_are_sanitized() -> None:
    fake = FakeGroq(httpx2.ReadTimeout(PRIVATE_TEXT), httpx2.Response(500, text=PRIVATE_TEXT))
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(fake)) as http:
        with pytest.raises(LlmUnavailable) as caught:
            await client(http).generate(instructions="i", prompt="p", schema=Answer)
    assert caught.value.status == 500
    assert PRIVATE_TEXT not in "".join(traceback.format_exception(caught.value))
    assert len(fake.requests) == 2


@pytest.mark.parametrize("status", [400, 401, 403, 404, 302])
async def test_rejections_do_not_retry_or_expose_body(status: int) -> None:
    fake = FakeGroq(httpx2.Response(status, text=PRIVATE_TEXT))
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(fake)) as http:
        with pytest.raises(LlmRejected) as caught:
            await client(http).generate(instructions="i", prompt="p", schema=Answer)
    assert caught.value.status == status
    assert PRIVATE_TEXT not in str(caught.value)
    assert len(fake.requests) == 1


@pytest.mark.parametrize(
    "response",
    [
        httpx2.Response(200, text=PRIVATE_TEXT),
        httpx2.Response(200, json={"choices": []}),
        completion(None),
        completion(PRIVATE_TEXT),
        completion('{"wrong":"private-customer-text"}'),
        httpx2.Response(
            200, json={"choices": [{"message": {"content": "{}"}, "finish_reason": "length"}]}
        ),
    ],
)
async def test_bad_output_is_sanitized(response: httpx2.Response) -> None:
    fake = FakeGroq(response)
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(fake)) as http:
        with pytest.raises(LlmBadOutput) as caught:
            await client(http).generate(instructions="i", prompt="p", schema=Answer)
    assert PRIVATE_TEXT not in "".join(traceback.format_exception(caught.value))
    assert len(fake.requests) == 1


async def test_provider_selection_and_model_defaults(
    make_settings: Callable[..., Settings],
) -> None:
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(FakeGroq())) as http:
        settings = make_settings(llm_provider="groq", groq_api_key=FAKE_KEY)
        selected = build_llm_client(settings, http=http)
        assert isinstance(selected, GroqClient)
        assert selected.model == DEFAULT_GROQ_MODEL
        assert FAKE_KEY not in repr(settings)
        override = make_settings(llm_provider="groq", groq_api_key=FAKE_KEY, llm_model="custom")
        assert build_llm_client(override, http=http).model == "custom"
        assert (
            build_llm_client(make_settings(llm_provider="groq", gemini_api_key="unused"), http=http)
            is None
        )
        assert build_llm_client(make_settings(groq_api_key=FAKE_KEY), http=http) is None


@pytest.mark.parametrize(
    "message",
    [
        "Cash ka intezaam nahi ho paya, koi aur tareeka hai?",
        "எனக்கு வேறு வழி இருக்கிறதா?",
    ],
)
async def test_agent_uses_redacted_multilingual_input_and_falls_back(message: str) -> None:
    fake = FakeGroq(
        completion('{"intent":"pay_online","day_offset":null,"slot":null}'), httpx2.Response(401)
    )
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(fake)) as http:
        agent = UnderstandingAgent(client(http))
        context = MessageContext(customer_name="Anita", identifiers=("AWB123456",))
        reading = await agent.understand(f"{message} Anita AWB123456", context=context)
        fallback = await agent.understand(message, context=context)
    assert reading.source is Source.LLM
    assert reading.intent is Intent.PAY_ONLINE
    sent = json.loads(fake.requests[0].content)["messages"][1]["content"]
    assert message in sent
    assert "Anita" not in sent
    assert "AWB123456" not in sent
    assert fallback.source is Source.FALLBACK
    assert fallback.intent is Intent.UNCLEAR
