"""The gold conversation model of the pilot pack's eval set (synthetic lines only)."""

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from app.integrations.tms.schemas import Slot
from app.models.enums import Language, ReasonCode
from evals.gold import WRITE_ACTIONS, GoldAction, GoldConversation, load_gold

SYNTHETIC_LINE1 = "Flat 1, Test Street"


def line(**overrides: Any) -> dict[str, Any]:
    return {
        "conversation_id": "conv_test_001",
        "brand": "Test Brand",
        "city": "Pune",
        "language": "en",
        "reason_code": "FUTURE_DELIVERY_REQUESTED",
        "customer_turns": ["Please come tomorrow evening", "Yes, correct"],
        "gold": {"action": "reattempt", "day_offset": 1, "slot": "evening"},
    } | overrides


def test_a_line_becomes_a_conversation() -> None:
    conversation = GoldConversation.model_validate(line())

    assert conversation.reason_code is ReasonCode.FUTURE_DELIVERY_REQUESTED
    assert conversation.language is Language.EN
    assert (conversation.gold.action, conversation.gold.day_offset, conversation.gold.slot) == (
        GoldAction.REATTEMPT,
        1,
        Slot.EVENING,
    )


def test_hinglish_and_silence_are_allowed() -> None:
    conversation = GoldConversation.model_validate(
        line(language="hinglish", customer_turns=[], gold={"action": "no_reply"})
    )

    assert conversation.language is Language.HINGLISH
    assert conversation.customer_turns == []


def test_an_unknown_action_is_refused() -> None:
    with pytest.raises(ValidationError):
        GoldConversation.model_validate(line(gold={"action": "teleport"}))


def test_what_the_customer_wrote_never_shows_in_a_repr() -> None:
    conversation = GoldConversation.model_validate(
        line(
            customer_turns=["secret words"],
            gold={"action": "address_update", "line1": SYNTHETIC_LINE1, "pincode": "560001"},
        )
    )

    shown = repr(conversation)
    assert "secret words" not in shown
    assert SYNTHETIC_LINE1 not in shown and "560001" not in shown


def test_the_actions_that_expect_one_tms_write() -> None:
    assert {action.value for action in WRITE_ACTIONS} == {
        "reattempt",
        "address_update",
        "prepaid",
        "rto",
        "opt_out",
    }


def test_a_file_loads_one_conversation_per_line(tmp_path: Path) -> None:
    path = tmp_path / "gold.jsonl"
    rows = [line(conversation_id="a"), line(conversation_id="b")]
    path.write_text("\n".join(json.dumps(row) for row in rows) + "\n\n", encoding="utf-8")

    assert [c.conversation_id for c in load_gold(path)] == ["a", "b"]
