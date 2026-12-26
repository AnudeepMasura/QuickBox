"""Wrap any LlmClient and keep what it was sent, so the harness can prove nothing
private (phone, pincode, address) ever reached an LLM, end to end.

The prompts stay in this process's memory for the privacy check: never printed,
logged or written to a results file (they are the customer's words, redacted).
"""

from app.integrations.llm import LlmClient, LlmError, LlmResult, LlmUsage
from app.integrations.llm.base import OutputT


class RecordingLlm:
    def __init__(self, inner: LlmClient) -> None:
        self._inner = inner
        self.prompts: list[str] = []
        # Token counts only (Phase 19: usage and cost of a real run), and failed calls:
        # each one left a message unclear, so a run with many is not the model's score.
        self.usages: list[LlmUsage] = []
        self.failures = 0

    @property
    def model(self) -> str:
        return self._inner.model

    async def generate(
        self, *, instructions: str, prompt: str, schema: type[OutputT]
    ) -> LlmResult[OutputT]:
        # Before the call: a request that then fails has still left this machine.
        self.prompts.append(prompt)
        try:
            result = await self._inner.generate(
                instructions=instructions, prompt=prompt, schema=schema
            )
        except LlmError:
            self.failures += 1
            raise
        self.usages.append(result.usage)
        return result
