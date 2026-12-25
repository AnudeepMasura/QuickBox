"""An LlmClient that answers from the gold label: the workflow measured on its own.

With perfect understanding, does the conversation still end in the gold outcome? An
upper bound for the pipeline, never a score of understanding: the report says so.
The harness wraps it in RecordingLlm (evals/recording.py) like any other LLM.
"""

from typing import Any

from app.agents.understanding import Intent
from app.integrations.llm import LlmResult, LlmUsage
from app.integrations.llm.base import OutputT
from evals.gold import CONFIRMED_ACTIONS, FIRST_INTENT, GoldAction, GoldConversation

ORACLE_MODEL = "oracle"
_NO_USAGE = LlmUsage()


class OracleLlm:
    def __init__(self) -> None:
        self._answer: dict[str, Any] = {"intent": Intent.UNCLEAR}

    @property
    def model(self) -> str:
        return ORACLE_MODEL

    def expect(self, conversation: GoldConversation, *, turn: int) -> None:
        """The answer for the customer's message number `turn` (from 0)."""
        gold = conversation.gold
        last = turn == len(conversation.customer_turns) - 1
        if turn == 0 and gold.action is not GoldAction.NO_REPLY:
            answer: dict[str, Any] = {"intent": FIRST_INTENT[gold.action]}
            if gold.action is GoldAction.REATTEMPT:
                answer |= {"day_offset": gold.day_offset, "slot": gold.slot}
        elif last and gold.action in CONFIRMED_ACTIONS:
            answer = {"intent": Intent.CONFIRM}
        else:
            answer = {"intent": Intent.UNCLEAR}
        self._answer = answer

    async def generate(
        self, *, instructions: str, prompt: str, schema: type[OutputT]
    ) -> LlmResult[OutputT]:
        return LlmResult(
            output=schema.model_validate(self._answer), usage=_NO_USAGE, model=ORACLE_MODEL
        )
