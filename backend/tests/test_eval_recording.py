"""The prompt recorder the harness wraps around every LLM (oracle or real)."""

import pytest

from app.agents.understanding import Intent, LlmReading
from app.integrations.llm import LlmResult, LlmUnavailable, LlmUsage
from app.integrations.llm.base import OutputT
from evals.recording import RecordingLlm

pytestmark = pytest.mark.anyio


class _Answers:
    model = "fake-model"

    async def generate(
        self, *, instructions: str, prompt: str, schema: type[OutputT]
    ) -> LlmResult[OutputT]:
        return LlmResult(
            output=schema.model_validate({"intent": Intent.OFF_TOPIC}),
            usage=LlmUsage(total_tokens=7),
            model=self.model,
        )


class _Fails:
    model = "fake-model"

    async def generate(
        self, *, instructions: str, prompt: str, schema: type[OutputT]
    ) -> LlmResult[OutputT]:
        raise LlmUnavailable("down")


async def test_it_keeps_every_prompt_and_passes_the_answer_through() -> None:
    llm = RecordingLlm(_Answers())

    first = await llm.generate(instructions="i", prompt="one", schema=LlmReading)
    await llm.generate(instructions="i", prompt="two", schema=LlmReading)

    assert llm.prompts == ["one", "two"]
    assert first.output.intent is Intent.OFF_TOPIC
    assert first.usage.total_tokens == 7
    assert llm.model == "fake-model"


async def test_a_prompt_counts_even_when_the_provider_fails() -> None:
    llm = RecordingLlm(_Fails())

    with pytest.raises(LlmUnavailable):
        await llm.generate(instructions="i", prompt="sent anyway", schema=LlmReading)

    assert llm.prompts == ["sent anyway"]
