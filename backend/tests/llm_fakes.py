"""A scripted LlmClient: returns canned answers, records every prompt it was sent."""

from dataclasses import dataclass

from app.integrations.llm import LlmError, LlmResult, LlmUsage
from app.integrations.llm.base import OutputT

FAKE_MODEL = "fake-llm-001"
FAKE_USAGE = LlmUsage(prompt_tokens=200, output_tokens=10, thinking_tokens=40, total_tokens=250)


@dataclass(frozen=True)
class FakeCall:
    instructions: str
    prompt: str


class FakeLlm:
    def __init__(self, *answers: dict[str, object] | LlmError) -> None:
        # Each answer is the JSON the model would return, validated by the real schema.
        self._answers = list(answers)
        self.calls: list[FakeCall] = []

    @property
    def model(self) -> str:
        return FAKE_MODEL

    async def generate(
        self, *, instructions: str, prompt: str, schema: type[OutputT]
    ) -> LlmResult[OutputT]:
        self.calls.append(FakeCall(instructions=instructions, prompt=prompt))
        answer = self._answers.pop(0)
        if isinstance(answer, LlmError):
            raise answer
        return LlmResult(output=schema.model_validate(answer), usage=FAKE_USAGE, model=FAKE_MODEL)
