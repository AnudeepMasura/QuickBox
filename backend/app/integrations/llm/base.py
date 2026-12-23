"""The provider-neutral LLM contract: structured output in, a validated model out.

Nothing here may hold or log a prompt or an answer: both carry customer text
(redacted, but still the customer's words). Error messages are fixed strings.
"""

from dataclasses import dataclass
from typing import Generic, Protocol, TypeVar

from pydantic import BaseModel, ConfigDict

OutputT = TypeVar("OutputT", bound=BaseModel)


class LlmUsage(BaseModel):
    """Token counts for cost tracking (Q4). Thinking tokens are billed as output."""

    model_config = ConfigDict(frozen=True)

    prompt_tokens: int = 0
    output_tokens: int = 0
    thinking_tokens: int = 0
    total_tokens: int = 0


@dataclass(frozen=True)
class LlmResult(Generic[OutputT]):
    output: OutputT
    usage: LlmUsage
    # The model that actually answered: providers reroute retired ids.
    model: str


class LlmError(Exception):
    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class LlmUnavailable(LlmError):
    """Timeouts, rate limits and server errors that outlasted our retries."""


class LlmRejected(LlmError):
    """The provider refused the request: bad key, unknown model, invalid request.
    A configuration problem, not bad luck: retrying will not help."""


class LlmBadOutput(LlmError):
    """No answer (blocked, empty) or one that does not fit the schema."""


class LlmClient(Protocol):
    @property
    def model(self) -> str: ...

    async def generate(
        self, *, instructions: str, prompt: str, schema: type[OutputT]
    ) -> LlmResult[OutputT]: ...
