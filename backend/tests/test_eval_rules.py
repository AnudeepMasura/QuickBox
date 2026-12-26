"""The offline rule scorer, on made-up conversations shaped like the pilot pack's."""

from evals.gold import GoldConversation
from evals.rules import Tally, score


def conversation(language: str, turns: list[str], **gold: object) -> GoldConversation:
    return GoldConversation.model_validate(
        {
            # The pack's shape; the rule scorer reads only language, turns and gold.
            "conversation_id": "conv_test_001",
            "brand": "Test Brand",
            "city": "Pune",
            "reason_code": "CUSTOMER_NOT_REACHABLE",
            "language": language,
            "customer_turns": turns,
            "gold": gold,
        }
    )


def test_reattempt_hits_and_misses_are_counted() -> None:
    report = score(
        [
            conversation(
                "en",
                ["Please come tomorrow evening", "Yes"],
                action="reattempt",
                day_offset=1,
                slot="evening",
            ),
            # The gold says morning; the rules read evening: a miss.
            conversation(
                "en",
                ["Day after tomorrow evening", "Yes, correct"],
                action="reattempt",
                day_offset=2,
                slot="morning",
            ),
        ]
    )

    assert report["reattempt/day"] == Tally(hits=2, total=2)
    assert report["reattempt/slot"] == Tally(hits=1, total=2)
    assert report["confirm/final_yes"] == Tally(hits=2, total=2)
    assert report["confirm/request_is_not_yes_no"] == Tally(hits=2, total=2)


def test_address_with_a_rejected_pincode() -> None:
    report = score(
        [
            conversation(
                "hinglish",
                [
                    "Address galat hai. Plot 7, Green Colony, Ram Mandir ke paas, pincode 79901",
                    "Sorry, 799010 hai",
                    "Haan sahi hai",
                ],
                action="address_update",
                line1="Plot 7, Green Colony",
                landmark="Ram Mandir",
                pincode="799010",
                must_reject_pincode="79901",
            )
        ]
    )

    assert report["address/line1"] == Tally(hits=1, total=1)
    assert report["address/landmark"] == Tally(hits=1, total=1)
    assert report["address/bad_pincode_rejected"] == Tally(hits=1, total=1)
    assert report["address/pincode"] == Tally(hits=1, total=1)
    assert report["redaction/no_leak"] == Tally(hits=3, total=3)


def test_opt_out_and_its_false_alarms() -> None:
    report = score(
        [
            conversation("en", ["STOP"], action="opt_out"),
            conversation(
                "en", ["You people are useless, stop wasting my time"], action="close_politely"
            ),
        ]
    )

    assert report["opt_out/recall"] == Tally(hits=1, total=1)
    assert report["opt_out/no_false_alarm"] == Tally(hits=1, total=1)
    # STOP is settled by the rules, correctly; since Phase 18 so is an insult aimed at us.
    assert report["fast_path/opt_out"] == Tally(hits=1, total=1)
    assert report["fast_path/close_politely"] == Tally(hits=1, total=1)
    assert report["fast_path/right_intent"] == Tally(hits=2, total=2)


def test_a_conversation_without_turns_counts_for_nothing() -> None:
    assert score([conversation("ta", [], action="no_reply")]) == {}
