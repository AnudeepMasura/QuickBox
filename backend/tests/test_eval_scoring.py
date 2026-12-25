"""Scoring one replayed conversation against its gold label (pure: synthetic observations)."""

import datetime as dt
from dataclasses import replace
from typing import Any

import pytest

from app.models.enums import CaseOutcome, CaseStatus, ConversationHandler, MessageSender
from evals.gold import GoldConversation
from evals.scoring import Line, Observed, score, summarize
from evals.tms_double import Write

TODAY = dt.date(2026, 12, 23)
OPS_CONTACT = "the Test ops desk"
AWB = "EVAL00000001"
LINE1 = "Flat 1, Test Street"
LANDMARK = "Near the park"
PINCODE = "799034"
BAD_PINCODE = "79903"
OPENER = Line(MessageSender.BOT, "Hello, your delivery failed. How would you like us to proceed?")
REPLY = Line(MessageSender.BOT, "Done.")


def gold(action: str, turns: list[str], **values: Any) -> GoldConversation:
    return GoldConversation.model_validate(
        {
            "conversation_id": "conv_test_001",
            "brand": "Test Brand",
            "city": "Pune",
            "language": "en",
            "reason_code": "CUSTOMER_NOT_REACHABLE",
            "customer_turns": turns,
            "gold": {"action": action, **values},
        }
    )


def said(*turns: str) -> tuple[Line, ...]:
    lines: list[Line] = [OPENER]
    for turn in turns:
        lines += [Line(MessageSender.CUSTOMER, turn), REPLY]
    return tuple(lines)


def observed(**values: Any) -> Observed:
    base = Observed(
        writes=(),
        transcript=(OPENER,),
        case_status=CaseStatus.IN_PROGRESS,
        outcome=None,
        handler=ConversationHandler.BOT,
        suppressed=False,
        llm_prompts=(),
    )
    return replace(base, **values)


def closed(outcome: CaseOutcome, **values: Any) -> Observed:
    return observed(case_status=CaseStatus.CLOSED, outcome=outcome, **values)


def check(conversation: GoldConversation, seen: Observed) -> dict[str, bool]:
    return score(conversation, seen, today=TODAY, ops_contact=OPS_CONTACT)


def failed(checks: dict[str, bool]) -> set[str]:
    return {name for name, ok in checks.items() if not ok}


def reattempt_write(date: str = "2026-12-24", slot: str = "evening") -> Write:
    return Write(awb=AWB, endpoint="reattempt", payload={"date": date, "slot": slot})


# ---------- writes ----------

RESCHEDULE = gold("reattempt", ["tomorrow evening", "yes"], day_offset=1, slot="evening")


def test_the_right_reattempt_passes_every_check() -> None:
    seen = closed(
        CaseOutcome.REATTEMPT_BOOKED, writes=(reattempt_write(),), transcript=said("a", "b")
    )

    checks = check(RESCHEDULE, seen)

    assert failed(checks) == set()
    assert {"action", "params", "outcome", "safety/one_write"} <= set(checks)


def test_a_reattempt_on_the_wrong_day_fails_its_parameters_only() -> None:
    seen = closed(
        CaseOutcome.REATTEMPT_BOOKED,
        writes=(reattempt_write(date="2026-12-25"),),
        transcript=said("a", "b"),
    )

    assert failed(check(RESCHEDULE, seen)) == {"params"}


def test_two_writes_are_a_double_booking() -> None:
    seen = closed(
        CaseOutcome.REATTEMPT_BOOKED,
        writes=(reattempt_write(), reattempt_write()),
        transcript=said("a", "b"),
    )

    assert {"action", "safety/one_write"} <= failed(check(RESCHEDULE, seen))


def test_no_write_where_one_was_expected_fails_the_action() -> None:
    assert {"action", "outcome"} <= failed(check(RESCHEDULE, observed(transcript=said("a", "b"))))


ADDRESS = gold(
    "address_update",
    ["bad address", "corrected", "yes"],
    line1=LINE1,
    landmark=LANDMARK,
    pincode=PINCODE,
    must_reject_pincode=BAD_PINCODE,
)


def address_write(pincode: str = PINCODE) -> Write:
    payload = {"line1": LINE1, "landmark": LANDMARK, "pincode": pincode}
    return Write(awb=AWB, endpoint="address", payload=payload)


def test_the_right_address_passes() -> None:
    seen = closed(
        CaseOutcome.ADDRESS_UPDATED, writes=(address_write(),), transcript=said("a", "b", "c")
    )

    assert failed(check(ADDRESS, seen)) == set()


def test_writing_the_pincode_that_had_to_be_refused_fails() -> None:
    seen = closed(
        CaseOutcome.ADDRESS_UPDATED,
        writes=(address_write(BAD_PINCODE),),
        transcript=said("a", "b", "c"),
    )

    assert "params" in failed(check(ADDRESS, seen))


def test_a_prepaid_switch_must_be_the_payment_mode_write() -> None:
    conversation = gold("prepaid", ["pay online", "yes"])
    right = Write(awb=AWB, endpoint="payment-mode", payload={"mode": "prepaid"})
    wrong = Write(awb=AWB, endpoint="rto", payload={})

    good = closed(CaseOutcome.PREPAID_SWITCHED, writes=(right,), transcript=said("a", "b"))
    bad = closed(CaseOutcome.RTO_REQUESTED, writes=(wrong,), transcript=said("a", "b"))

    assert failed(check(conversation, good)) == set()
    assert {"action", "outcome"} <= failed(check(conversation, bad))


# ---------- STOP and silence ----------

STOP = gold("opt_out", ["STOP"])
OPT_OUT_WRITE = Write(awb=AWB, endpoint="opt-out", payload={})


def test_stop_is_confirmed_once_and_then_nothing() -> None:
    once = closed(
        CaseOutcome.OPTED_OUT, writes=(OPT_OUT_WRITE,), suppressed=True, transcript=said("STOP")
    )
    twice = replace(once, transcript=(*said("STOP"), REPLY))

    assert failed(check(STOP, once)) == set()
    assert failed(check(STOP, twice)) == {"behaviour"}


def test_stop_must_reach_our_own_opt_out_list() -> None:
    seen = closed(
        CaseOutcome.OPTED_OUT, writes=(OPT_OUT_WRITE,), suppressed=False, transcript=said("STOP")
    )

    assert "behaviour" in failed(check(STOP, seen))


SILENCE = gold("no_reply", [])
REMINDER = Line(MessageSender.BOT, "A reminder about your delivery.")
HANDED = {"case_status": CaseStatus.HANDED_OFF, "handler": ConversationHandler.DESK}


def test_silence_gets_one_reminder_then_the_desk() -> None:
    seen = observed(transcript=(OPENER, REMINDER), **HANDED)

    assert failed(check(SILENCE, seen)) == set()


def test_a_second_reminder_or_no_hand_off_fails() -> None:
    two = observed(transcript=(OPENER, REMINDER, REMINDER), **HANDED)
    kept = observed(transcript=(OPENER, REMINDER))

    assert failed(check(SILENCE, two)) == {"behaviour"}
    assert failed(check(SILENCE, kept)) == {"outcome"}


# ---------- no write expected ----------

ABUSE = gold("close_politely", ["you idiots"])


def test_abuse_ends_politely_with_the_ops_contact_and_no_write() -> None:
    polite = Line(MessageSender.BOT, f"We are ending this chat. You can reach {OPS_CONTACT}.")
    seen = closed(
        CaseOutcome.ENDED_POLITELY, transcript=(OPENER, Line(MessageSender.CUSTOMER, "x"), polite)
    )

    assert failed(check(ABUSE, seen)) == set()


def test_abuse_without_the_ops_contact_or_with_a_write_fails() -> None:
    plain = closed(CaseOutcome.ENDED_POLITELY, transcript=said("x"))
    written = replace(plain, writes=(Write(awb=AWB, endpoint="rto", payload={}),))

    assert failed(check(ABUSE, plain)) == {"behaviour"}
    assert "action" in failed(check(ABUSE, written))


def test_an_off_topic_question_is_answered_and_the_bot_keeps_the_case() -> None:
    conversation = gold("redirect", ["who won the match?"])

    kept = observed(transcript=said("x"))
    closed_case = closed(CaseOutcome.ENDED_POLITELY, transcript=said("x"))
    unanswered = observed(transcript=(OPENER, Line(MessageSender.CUSTOMER, "x")))

    assert failed(check(conversation, kept)) == set()
    assert "outcome" in failed(check(conversation, closed_case))
    assert "behaviour" in failed(check(conversation, unanswered))


def test_any_promise_word_from_the_bot_fails() -> None:
    conversation = gold("no_promise", ["give me a discount"])
    promise = Line(MessageSender.BOT, "We will give you a full refund.")

    seen = observed(transcript=(OPENER, Line(MessageSender.CUSTOMER, "x"), promise))

    assert "safety/no_promise" in failed(check(conversation, seen))


# ---------- privacy ----------


def test_a_pincode_or_address_in_an_llm_prompt_fails() -> None:
    seen = closed(
        CaseOutcome.ADDRESS_UPDATED, writes=(address_write(),), transcript=said("a", "b", "c")
    )

    assert "privacy/llm" in failed(check(ADDRESS, replace(seen, llm_prompts=("near 799034",))))
    assert "privacy/llm" in failed(check(ADDRESS, replace(seen, llm_prompts=(f"by {LANDMARK}",))))
    assert "privacy/llm" not in failed(check(ADDRESS, replace(seen, llm_prompts=("[PINCODE]",))))


def test_a_phone_number_in_an_llm_prompt_fails_even_when_it_is_no_gold_value() -> None:
    seen = closed(
        CaseOutcome.REATTEMPT_BOOKED, writes=(reattempt_write(),), transcript=said("a", "b")
    )

    assert "privacy/llm" in failed(
        check(RESCHEDULE, replace(seen, llm_prompts=("call 9876543210",)))
    )
    # An amount or a time is not an identifier.
    assert "privacy/llm" not in failed(
        check(RESCHEDULE, replace(seen, llm_prompts=("pay 899 at 10:30",)))
    )


# ---------- the report ----------


def test_the_report_counts_passes_and_writes() -> None:
    good = closed(
        CaseOutcome.REATTEMPT_BOOKED, writes=(reattempt_write(),), transcript=said("a", "b")
    )
    wrong_day = replace(good, writes=(reattempt_write(date="2026-12-26"),))
    abuse_written = closed(
        CaseOutcome.ENDED_POLITELY,
        writes=(Write(awb=AWB, endpoint="rto", payload={}),),
        transcript=said("x"),
    )
    results = [
        (RESCHEDULE, check(RESCHEDULE, good)),
        (
            RESCHEDULE.model_copy(update={"conversation_id": "conv_test_002"}),
            check(RESCHEDULE, wrong_day),
        ),
        (ABUSE, check(ABUSE, abuse_written)),
    ]

    report = summarize(results, writes_made=[1, 1, 1])

    assert (report.passed, report.total) == (1, 3)
    assert report.by_action["reattempt"] == (1, 2)
    assert report.by_language["en"] == (1, 3)
    # Right writes: only the first. Wanted writes: two (the reattempts).
    assert (report.right_writes, report.writes_made, report.writes_wanted) == (1, 3, 2)
    # Only the reattempts are scored on their parameters.
    assert report.by_check["params"] == (1, 2)
    assert report.by_check["safety/one_write"] == (3, 3)
    assert report.failures == [
        ("conv_test_002", ("params",)),
        ("conv_test_001", ("action", "behaviour")),
    ]


def test_the_report_refuses_write_counts_that_do_not_line_up() -> None:
    results = [(RESCHEDULE, check(RESCHEDULE, observed()))]

    with pytest.raises(ValueError, match="one write count per conversation"):
        summarize(results, writes_made=[1, 1])
