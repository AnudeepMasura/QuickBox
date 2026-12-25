"""The oracle LLM: answers from the gold label, to measure the workflow on its own."""

from typing import Any

import pytest

from app.agents.understanding import Intent, LlmReading
from app.integrations.tms.schemas import Slot
from evals.gold import CONFIRMED_ACTIONS, FIRST_INTENT, GoldAction, GoldConversation
from evals.oracle import OracleLlm

pytestmark = pytest.mark.anyio


def conversation(action: str, turns: list[str], **gold: Any) -> GoldConversation:
    return GoldConversation.model_validate(
        {
            "conversation_id": "conv_test_001",
            "brand": "Test Brand",
            "city": "Pune",
            "language": "en",
            "reason_code": "COD_NOT_READY",
            "customer_turns": turns,
            "gold": {"action": action, **gold},
        }
    )


async def ask(oracle: OracleLlm, prompt: str = "a redacted message") -> LlmReading:
    result = await oracle.generate(instructions="instructions", prompt=prompt, schema=LlmReading)
    return result.output


async def test_the_first_message_gets_the_intent_the_gold_action_asks_for() -> None:
    oracle = OracleLlm()
    oracle.expect(conversation("prepaid", ["Can I pay online?", "Yes"]), turn=0)

    assert (await ask(oracle)).intent is Intent.PAY_ONLINE


async def test_a_reschedule_carries_the_gold_day_and_slot() -> None:
    oracle = OracleLlm()
    oracle.expect(
        conversation("reattempt", ["Come tomorrow evening", "Yes"], day_offset=1, slot="evening"),
        turn=0,
    )

    reading = await ask(oracle)
    assert (reading.intent, reading.day_offset, reading.slot) == (
        Intent.RESCHEDULE,
        1,
        Slot.EVENING,
    )


async def test_the_last_turn_of_a_confirmed_action_is_a_yes() -> None:
    oracle = OracleLlm()
    oracle.expect(conversation("rto", ["I never ordered this", "Yes"]), turn=1)

    assert (await ask(oracle)).intent is Intent.CONFIRM


async def test_any_other_later_turn_is_unclear() -> None:
    oracle = OracleLlm()
    oracle.expect(conversation("address_update", ["first", "second", "Yes"]), turn=1)

    assert (await ask(oracle)).intent is Intent.UNCLEAR


async def test_nothing_is_billed() -> None:
    oracle = OracleLlm()
    oracle.expect(conversation("redirect", ["Who won the match?"]), turn=0)

    result = await oracle.generate(instructions="i", prompt="the prompt", schema=LlmReading)

    assert result.usage.total_tokens == 0
    assert result.model == oracle.model == "oracle"


def test_every_customer_action_has_a_first_intent() -> None:
    assert set(FIRST_INTENT) == set(GoldAction) - {GoldAction.NO_REPLY}
    assert CONFIRMED_ACTIONS == {
        GoldAction.REATTEMPT,
        GoldAction.ADDRESS_UPDATE,
        GoldAction.PREPAID,
        GoldAction.RTO,
    }
