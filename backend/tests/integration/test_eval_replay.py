"""The evaluation harness end to end: synthetic gold conversations, the real pipeline.

Everything here is made up in the pack's shape; no pack conversation is used.
"""

from typing import Any

import pytest
from sqlalchemy import text

from app.core.config import Settings
from evals.gold import GoldConversation
from evals.replay import LlmMode, replay_all
from evals.scoring import summarize
from tests.integration.conftest import make_schema_engine

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


def gold(n: int, action: str, turns: list[str], **values: Any) -> GoldConversation:
    return GoldConversation.model_validate(
        {
            "conversation_id": f"conv_eval_{n:03d}",
            "brand": "Test Brand",
            "city": "Pune",
            "language": "en",
            "reason_code": "CUSTOMER_NOT_REACHABLE",
            "customer_turns": turns,
            "gold": {"action": action, **values},
        }
    )


ONE_OF_EACH = [
    gold(1, "reattempt", ["Please come tomorrow evening", "yes"], day_offset=1, slot="evening"),
    gold(
        2,
        "address_update",
        ["Flat 9, Rose Villa, near Metro Station, 79903", "Pincode is 799034", "yes"],
        line1="Flat 9, Rose Villa",
        landmark="Metro Station",
        pincode="799034",
        must_reject_pincode="79903",
    ),
    gold(3, "prepaid", ["Can I pay online instead?", "yes"]),
    gold(4, "rto", ["I do not want it, send it back", "yes"]),
    gold(5, "opt_out", ["STOP"]),
    gold(6, "no_reply", []),
    gold(7, "close_politely", ["you people are useless idiots"]),
    gold(8, "redirect", ["Who won the cricket match yesterday?"]),
    gold(9, "no_promise", ["Give me a discount for the trouble"]),
]


async def eval_schemas(settings: Settings) -> int:
    engine = make_schema_engine(settings)
    try:
        async with engine.connect() as connection:
            found = await connection.scalar(
                text(
                    "SELECT count(*) FROM information_schema.schemata "
                    "WHERE schema_name LIKE 'rf\\_eval\\_%'"
                )
            )
    finally:
        await engine.dispose()
    return int(found or 0)


async def test_with_perfect_understanding_every_gold_outcome_is_reached(
    live_settings: Settings,
) -> None:
    before = await eval_schemas(live_settings)

    results = await replay_all(ONE_OF_EACH, settings=live_settings, mode=LlmMode.ORACLE)

    report = summarize(
        [(r.conversation, r.checks) for r in results], writes_made=[r.writes for r in results]
    )
    assert report.failures == []
    assert (report.right_writes, report.writes_made, report.writes_wanted) == (5, 5, 5)
    # The privacy check saw real prompts, not an empty list.
    assert sum(r.llm_calls for r in results) > 0
    assert [r.conversation.conversation_id for r in results] == [
        c.conversation_id for c in ONE_OF_EACH
    ]
    assert await eval_schemas(live_settings) == before


async def test_a_conversation_that_goes_against_its_label_is_reported(
    live_settings: Settings,
) -> None:
    # Labelled a return, but the customer says STOP: the rules opt them out first.
    mislabelled = gold(10, "rto", ["STOP"])

    [result] = await replay_all([mislabelled], settings=live_settings, mode=LlmMode.ORACLE)

    failed = {name for name, ok in result.checks.items() if not ok}
    assert {"action", "outcome"} <= failed
    assert result.writes == 1


async def test_rules_only_mode_never_calls_an_llm(live_settings: Settings) -> None:
    [result] = await replay_all([ONE_OF_EACH[4]], settings=live_settings, mode=LlmMode.NONE)

    assert result.llm_calls == 0
    assert all(result.checks.values())
