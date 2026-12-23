"""GeminiClient against a fake Gemini API: the real SDK, a mock HTTP transport."""

import json
import traceback
from collections.abc import Callable
from typing import Any

import httpx2
import pytest
from pydantic import BaseModel, ConfigDict, SecretStr

from app.core.config import Settings
from app.integrations.llm import LlmBadOutput, LlmRejected, LlmUnavailable, LlmUsage
from app.integrations.llm.factory import build_llm_client
from app.integrations.llm.gemini import GeminiClient

pytestmark = pytest.mark.anyio

FAKE_KEY = "fake-gemini-key-0123456789"
MODEL = "gemini-test"
ADDRESS_IN_REPLY = "Flat 9 Rose Villa"


class Answer(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    intent: str


def reply(text: str | None, *, usage: dict[str, int] | None = None) -> httpx2.Response:
    candidates = [] if text is None else [{"content": {"role": "model", "parts": [{"text": text}]}}]
    body: dict[str, Any] = {"candidates": candidates, "modelVersion": "gemini-test-001"}
    if usage is not None:
        body["usageMetadata"] = usage
    return httpx2.Response(200, json=body)


def error(status: int) -> httpx2.Response:
    # Error bodies can echo what was sent; it must not reach our exceptions.
    message = f"cannot process {ADDRESS_IN_REPLY}"
    return httpx2.Response(status, json={"error": {"code": status, "message": message}})


class CarelessAnswer(BaseModel):
    """Forgets hide_input_in_errors: its ValidationError would quote the input."""

    intent: str


class FakeGemini:
    def __init__(self, *responses: httpx2.Response | Exception) -> None:
        self._responses = list(responses)
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        response = self._responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


@pytest.fixture
def make_client() -> Callable[[FakeGemini], GeminiClient]:
    def _make(fake: FakeGemini) -> GeminiClient:
        http = httpx2.AsyncClient(transport=httpx2.MockTransport(fake))
        return GeminiClient(
            api_key=SecretStr(FAKE_KEY),
            model=MODEL,
            http=http,
            timeout_seconds=5,
            max_attempts=2,
            retry_delay_seconds=0,
        )

    return _make


async def test_returns_the_validated_answer_and_the_usage(
    make_client: Callable[[FakeGemini], GeminiClient],
) -> None:
    usage = {
        "promptTokenCount": 120,
        "candidatesTokenCount": 8,
        "thoughtsTokenCount": 30,
        "totalTokenCount": 158,
    }
    fake = FakeGemini(reply('{"intent": "reschedule"}', usage=usage))

    result = await make_client(fake).generate(
        instructions="Classify.", prompt="kal aana", schema=Answer
    )

    assert result.output == Answer(intent="reschedule")
    assert result.usage == LlmUsage(
        prompt_tokens=120, output_tokens=8, thinking_tokens=30, total_tokens=158
    )
    assert result.model == "gemini-test-001"


async def test_the_request_asks_for_json_in_the_schema(
    make_client: Callable[[FakeGemini], GeminiClient],
) -> None:
    fake = FakeGemini(reply('{"intent": "reschedule"}'))

    await make_client(fake).generate(instructions="Classify.", prompt="kal aana", schema=Answer)

    (request,) = fake.requests
    assert request.url.path.endswith(f"/models/{MODEL}:generateContent")
    # The key travels in a header, never in the URL (URLs get logged by proxies).
    assert request.headers["x-goog-api-key"] == FAKE_KEY
    assert FAKE_KEY not in str(request.url)
    body = json.loads(request.content)
    assert body["contents"] == [{"parts": [{"text": "kal aana"}], "role": "user"}]
    assert body["systemInstruction"]["parts"] == [{"text": "Classify."}]
    assert body["generationConfig"]["responseMimeType"] == "application/json"
    assert body["generationConfig"]["responseJsonSchema"] == Answer.model_json_schema()


async def test_missing_usage_counts_as_zero(
    make_client: Callable[[FakeGemini], GeminiClient],
) -> None:
    result = await make_client(FakeGemini(reply('{"intent": "x"}'))).generate(
        instructions="i", prompt="p", schema=Answer
    )

    assert result.usage == LlmUsage()


@pytest.mark.parametrize(
    "first_failure",
    [error(500), error(503), error(429), httpx2.ReadTimeout("timed out")],
    ids=["500", "503", "429", "timeout"],
)
async def test_transient_failures_are_retried(
    make_client: Callable[[FakeGemini], GeminiClient], first_failure: httpx2.Response | Exception
) -> None:
    fake = FakeGemini(first_failure, reply('{"intent": "x"}'))

    result = await make_client(fake).generate(instructions="i", prompt="p", schema=Answer)

    assert result.output == Answer(intent="x")
    assert len(fake.requests) == 2


async def test_gives_up_after_the_last_attempt(
    make_client: Callable[[FakeGemini], GeminiClient],
) -> None:
    fake = FakeGemini(error(500), error(500))

    with pytest.raises(LlmUnavailable) as caught:
        await make_client(fake).generate(instructions="i", prompt="p", schema=Answer)

    assert len(fake.requests) == 2
    assert caught.value.status == 500
    assert ADDRESS_IN_REPLY not in str(caught.value)


@pytest.mark.parametrize("status", [400, 401, 403, 404])
async def test_a_rejected_request_is_not_retried(
    make_client: Callable[[FakeGemini], GeminiClient], status: int
) -> None:
    # A bad key or an unknown model will not fix itself.
    fake = FakeGemini(error(status))

    with pytest.raises(LlmRejected) as caught:
        await make_client(fake).generate(instructions="i", prompt="p", schema=Answer)

    assert len(fake.requests) == 1
    assert caught.value.status == status
    assert ADDRESS_IN_REPLY not in str(caught.value)


@pytest.mark.parametrize(
    "text",
    [None, "", f"The intent is {ADDRESS_IN_REPLY}", f'{{"answer": "{ADDRESS_IN_REPLY}"}}'],
    ids=["blocked", "empty", "not-json", "wrong-shape"],
)
async def test_an_unusable_answer_is_bad_output(
    make_client: Callable[[FakeGemini], GeminiClient], text: str | None
) -> None:
    with pytest.raises(LlmBadOutput) as caught:
        await make_client(FakeGemini(reply(text))).generate(
            instructions="i", prompt="p", schema=CarelessAnswer
        )

    # Not in the message, nor in a chained error the traceback would print.
    assert ADDRESS_IN_REPLY not in "".join(traceback.format_exception(caught.value))


async def test_no_key_means_no_llm(make_settings: Callable[..., Settings]) -> None:
    async with httpx2.AsyncClient() as http:
        assert build_llm_client(make_settings(), http=http) is None


async def test_builds_the_configured_gemini_model(make_settings: Callable[..., Settings]) -> None:
    settings = make_settings(gemini_api_key=FAKE_KEY, llm_model=MODEL)

    async with httpx2.AsyncClient() as http:
        client = build_llm_client(settings, http=http)

    assert isinstance(client, GeminiClient)
    assert client.model == MODEL
