"""The conversation policy: what the bot does with one understood message. Pure: no I/O.

Gold flows (docs/02-pilot-data.md): request + read-back + "yes" + one write; STOP
opts out at once; abuse, off-topic and discount questions never write.
"""

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest

from app.agents.understanding import Intent, Source, Understanding
from app.integrations.tms.schemas import (
    AddressRequest,
    OptOutRequest,
    PaymentModeRequest,
    ReattemptRequest,
    RtoRequest,
    Slot,
)
from app.models.enums import (
    CaseOutcome,
    ConversationStage,
    EscalationReason,
    Language,
    TmsActionType,
)
from app.nlu.address import AddressParse
from app.workflows.policy import (
    MAX_PINCODE_CHECKS,
    NOTE_PINCODE_CHECKS_USED,
    RTO_REASON,
    SUBMIT_GIVE_UP_AFTER,
    Decision,
    PincodeResult,
    WriteResult,
    abandon_write,
    after_pincode_check,
    after_write,
    awaits_landmark,
    decide,
    read_back_sent,
)
from app.workflows.replies import Reply
from app.workflows.state import ConversationState, Draft

Stage = ConversationStage

# Wednesday 23 December 2026, 10:00 IST.
NOW = datetime(2026, 12, 23, 4, 30, tzinfo=UTC)
TOMORROW = date(2026, 12, 24)
DAY_AFTER = date(2026, 12, 25)
MESSAGE_ID = 7
INTENT_ID = "msg-7"
READ_BACK_ID = MESSAGE_ID - 2  # the bot's read-back, sent before the customer's yes
# Synthetic address parts.
LINE1 = "Flat 9, Rose Villa"
LANDMARK = "City Mall"
PINCODE = "799034"

REATTEMPT_DRAFT: dict[str, Any] = {
    "action": TmsActionType.REATTEMPT,
    "date": TOMORROW,
    "slot": Slot.EVENING,
}
ADDRESS_DRAFT: dict[str, Any] = {
    "action": TmsActionType.ADDRESS_UPDATE,
    "line1": LINE1,
    "landmark": LANDMARK,
    "pincode": PINCODE,
}


def understood(
    intent: Intent,
    *,
    language: Language | None = Language.EN,
    source: Source = Source.RULES,
    **details: Any,
) -> Understanding:
    return Understanding(intent=intent, source=source, language=language, **details)


def at(
    stage: Stage = Stage.OPEN,
    *,
    language: Language = Language.EN,
    unclear_count: int = 0,
    pincode_checks: int = 0,
    **draft: Any,
) -> ConversationState:
    return ConversationState(
        stage=stage,
        draft=Draft(**draft),
        language=language,
        unclear_count=unclear_count,
        pincode_checks=pincode_checks,
    )


def submitting(**draft: Any) -> ConversationState:
    return at(Stage.SUBMITTING, intent_id=INTENT_ID, submitted_at=NOW, **draft)


def step(current: ConversationState, understanding: Understanding, now: datetime = NOW) -> Decision:
    return decide(current, understanding, now=now, message_id=MESSAGE_ID)


# ---------- re-attempt (R-10, R-15) ----------


def test_a_full_reschedule_request_is_read_back_and_nothing_is_written() -> None:
    decision = step(at(), understood(Intent.RESCHEDULE, day_offset=1, slot=Slot.EVENING))

    assert decision.state.stage is Stage.CONFIRMING
    assert decision.state.draft == Draft(**REATTEMPT_DRAFT)
    assert decision.replies == (Reply.CONFIRM_REATTEMPT,)
    assert decision.write is None


def test_yes_to_a_read_back_reschedule_writes_exactly_that() -> None:
    read_back = read_back_sent(at(Stage.CONFIRMING, **REATTEMPT_DRAFT), message_id=READ_BACK_ID)

    decision = step(read_back, understood(Intent.CONFIRM))

    assert decision.write == ReattemptRequest(date=TOMORROW, slot=Slot.EVENING)
    assert decision.state.stage is Stage.SUBMITTING
    # The confirming message names the intent: handling it twice reuses its key.
    assert decision.state.draft == Draft(
        **REATTEMPT_DRAFT, intent_id=INTENT_ID, submitted_at=NOW, read_back_id=READ_BACK_ID
    )
    assert decision.replies == ()


def test_a_missing_slot_is_asked_for_and_the_answer_completes_the_request() -> None:
    asked = step(at(), understood(Intent.RESCHEDULE, day_offset=1))
    assert (asked.state.stage, asked.replies) == (Stage.COLLECTING_SCHEDULE, (Reply.ASK_SLOT,))

    # "Evening" alone: the rules read the slot but no intent; the stage gives it meaning.
    answered = step(
        asked.state, understood(Intent.UNCLEAR, source=Source.FALLBACK, slot=Slot.EVENING)
    )

    assert answered.state.stage is Stage.CONFIRMING
    assert answered.state.draft == Draft(**REATTEMPT_DRAFT)
    assert answered.replies == (Reply.CONFIRM_REATTEMPT,)


def test_a_missing_day_is_asked_for() -> None:
    decision = step(at(), understood(Intent.RESCHEDULE, slot=Slot.MORNING))

    assert decision.state.stage is Stage.COLLECTING_SCHEDULE
    assert decision.state.draft == Draft(action=TmsActionType.REATTEMPT, slot=Slot.MORNING)
    assert decision.replies == (Reply.ASK_DAY,)


def test_a_reschedule_without_day_or_slot_asks_for_both() -> None:
    decision = step(at(), understood(Intent.RESCHEDULE, source=Source.LLM))

    assert decision.state.stage is Stage.COLLECTING_SCHEDULE
    assert decision.replies == (Reply.ASK_SCHEDULE,)


def test_a_day_outside_the_window_is_refused_with_the_days_we_can_do() -> None:
    # From Thursday the 24th, three days ahead is Sunday the 27th: never bookable.
    thursday = NOW + timedelta(days=1)

    decision = step(
        at(), understood(Intent.RESCHEDULE, day_offset=3, slot=Slot.EVENING), now=thursday
    )

    assert decision.state.stage is Stage.COLLECTING_SCHEDULE
    assert decision.state.draft == Draft(action=TmsActionType.REATTEMPT, slot=Slot.EVENING)
    assert decision.replies == (Reply.DAY_NOT_AVAILABLE,)


def test_no_to_a_read_back_reschedule_asks_again_and_writes_nothing() -> None:
    decision = step(at(Stage.CONFIRMING, **REATTEMPT_DRAFT), understood(Intent.DENY))

    assert decision.state.stage is Stage.COLLECTING_SCHEDULE
    assert decision.state.draft == Draft(action=TmsActionType.REATTEMPT)
    assert decision.replies == (Reply.ASK_SCHEDULE,)
    assert decision.write is None


def test_a_new_day_while_confirming_replaces_the_read_back() -> None:
    decision = step(
        at(Stage.CONFIRMING, **REATTEMPT_DRAFT),
        understood(Intent.RESCHEDULE, day_offset=2, slot=Slot.MORNING),
    )

    assert decision.state.stage is Stage.CONFIRMING
    assert decision.state.draft == Draft(
        action=TmsActionType.REATTEMPT, date=DAY_AFTER, slot=Slot.MORNING
    )
    assert decision.write is None


# ---------- address (R-12) ----------


def test_a_full_address_is_checked_with_the_tms_before_the_read_back() -> None:
    address = AddressParse(line1=LINE1, landmark=LANDMARK, pincode=PINCODE)

    decision = step(at(), understood(Intent.ADDRESS_CHANGE, address=address))

    assert decision.check_pincode == PINCODE
    assert decision.state.stage is Stage.COLLECTING_ADDRESS
    assert decision.state.draft == Draft(**ADDRESS_DRAFT)
    assert decision.replies == ()


def test_a_serviceable_pincode_leads_to_the_read_back() -> None:
    decision = after_pincode_check(at(Stage.COLLECTING_ADDRESS, **ADDRESS_DRAFT), PincodeResult.OK)

    assert decision.state.stage is Stage.CONFIRMING
    assert decision.state.draft == Draft(**ADDRESS_DRAFT)
    assert decision.replies == (Reply.CONFIRM_ADDRESS,)


@pytest.mark.parametrize(
    ("result", "reply"),
    [
        (PincodeResult.INVALID, Reply.PINCODE_INVALID),
        (PincodeResult.NOT_SERVICEABLE, Reply.PINCODE_NOT_SERVICEABLE),
        (PincodeResult.UNAVAILABLE, Reply.PINCODE_CHECK_FAILED),
    ],
)
def test_a_pincode_that_cannot_be_used_is_asked_for_again(
    result: PincodeResult, reply: Reply
) -> None:
    decision = after_pincode_check(at(Stage.COLLECTING_ADDRESS, **ADDRESS_DRAFT), result)

    assert decision.state.stage is Stage.COLLECTING_ADDRESS
    assert decision.state.draft == Draft(
        action=TmsActionType.ADDRESS_UPDATE, line1=LINE1, landmark=LANDMARK
    )
    assert decision.replies == (reply,)


def test_each_pincode_check_is_counted_before_the_tms_is_asked() -> None:
    address = AddressParse(line1=LINE1, landmark=LANDMARK, pincode=PINCODE)

    decision = step(at(pincode_checks=1), understood(Intent.ADDRESS_CHANGE, address=address))

    assert decision.check_pincode == PINCODE
    assert decision.state.pincode_checks == 2


@pytest.mark.parametrize(
    "result", [PincodeResult.INVALID, PincodeResult.NOT_SERVICEABLE, PincodeResult.UNAVAILABLE]
)
def test_the_last_pincode_check_allowed_hands_the_case_to_the_desk(result: PincodeResult) -> None:
    # Every check spends the TMS budget all callers share: one customer cannot loop on it.
    last_check = at(Stage.COLLECTING_ADDRESS, **ADDRESS_DRAFT, pincode_checks=MAX_PINCODE_CHECKS)

    decision = after_pincode_check(last_check, result)

    assert decision.hand_off
    assert decision.escalation is EscalationReason.PINCODE_CHECKS_USED
    assert decision.note == NOTE_PINCODE_CHECKS_USED
    assert decision.replies == (Reply.HAND_OFF,)
    assert decision.state.draft == Draft()
    assert decision.state.pincode_checks == MAX_PINCODE_CHECKS


def test_pincode_checks_that_passed_count_and_a_no_does_not_reset_them() -> None:
    # A "no" at the read-back asks for the address again: each round spends a check
    # of the TMS budget every caller shares, so the count must outlive the draft.
    full_address = AddressParse(line1=LINE1, landmark=LANDMARK, pincode=PINCODE)
    state = at()
    for _ in range(MAX_PINCODE_CHECKS):
        asked = step(state, understood(Intent.ADDRESS_CHANGE, address=full_address))
        assert asked.check_pincode == PINCODE
        checked = after_pincode_check(asked.state, PincodeResult.OK)
        read_back = read_back_sent(checked.state, message_id=READ_BACK_ID)
        state = step(read_back, understood(Intent.DENY)).state

    decision = step(state, understood(Intent.ADDRESS_CHANGE, address=full_address))

    assert decision.check_pincode is None  # decided before the TMS is asked
    assert decision.hand_off
    assert decision.escalation is EscalationReason.PINCODE_CHECKS_USED
    assert decision.note == NOTE_PINCODE_CHECKS_USED


def test_a_change_of_topic_does_not_give_back_the_pincode_checks_spent() -> None:
    full_address = AddressParse(line1=LINE1, landmark=LANDMARK, pincode=PINCODE)
    state = at()
    for _ in range(MAX_PINCODE_CHECKS - 1):
        asked = step(state, understood(Intent.ADDRESS_CHANGE, address=full_address))
        state = after_pincode_check(asked.state, PincodeResult.NOT_SERVICEABLE).state
    # A refund question starts over: the draft goes, the checks spent stay spent.
    state = step(state, understood(Intent.ASKS_DISCOUNT_OR_REFUND)).state

    asked = step(state, understood(Intent.ADDRESS_CHANGE, address=full_address))
    decision = after_pincode_check(asked.state, PincodeResult.NOT_SERVICEABLE)

    assert asked.check_pincode == PINCODE  # the last check allowed
    assert decision.hand_off
    assert decision.escalation is EscalationReason.PINCODE_CHECKS_USED
    assert decision.note == NOTE_PINCODE_CHECKS_USED


def test_yes_to_a_read_back_address_writes_exactly_that() -> None:
    read_back = read_back_sent(at(Stage.CONFIRMING, **ADDRESS_DRAFT), message_id=READ_BACK_ID)

    decision = step(read_back, understood(Intent.CONFIRM))

    assert decision.write == AddressRequest(line1=LINE1, landmark=LANDMARK, pincode=PINCODE)
    assert decision.state.stage is Stage.SUBMITTING


def test_a_five_digit_pincode_is_rejected_without_asking_the_tms() -> None:
    address = AddressParse(line1=LINE1, landmark=LANDMARK, invalid_pincode=True)

    decision = step(at(), understood(Intent.ADDRESS_CHANGE, address=address))

    assert decision.check_pincode is None
    assert decision.state.stage is Stage.COLLECTING_ADDRESS
    assert decision.state.draft == Draft(
        action=TmsActionType.ADDRESS_UPDATE, line1=LINE1, landmark=LANDMARK
    )
    assert decision.replies == (Reply.PINCODE_INVALID,)


def test_the_corrected_pincode_completes_the_address_given_before() -> None:
    collecting = at(
        Stage.COLLECTING_ADDRESS,
        action=TmsActionType.ADDRESS_UPDATE,
        line1=LINE1,
        landmark=LANDMARK,
    )

    decision = step(
        collecting, understood(Intent.ADDRESS_CHANGE, address=AddressParse(pincode=PINCODE))
    )

    assert decision.check_pincode == PINCODE
    assert decision.state.draft == Draft(**ADDRESS_DRAFT)


def test_an_address_without_a_house_number_asks_for_the_full_address() -> None:
    decision = step(
        at(),
        understood(
            Intent.ADDRESS_CHANGE,
            source=Source.WITHHELD,
            address=AddressParse(landmark=LANDMARK),
        ),
    )

    assert decision.state.stage is Stage.COLLECTING_ADDRESS
    assert decision.state.draft == Draft(action=TmsActionType.ADDRESS_UPDATE, landmark=LANDMARK)
    assert decision.replies == (Reply.ASK_ADDRESS,)


def test_an_address_without_a_pincode_asks_for_it() -> None:
    decision = step(at(), understood(Intent.ADDRESS_CHANGE, address=AddressParse(line1=LINE1)))

    assert decision.state.stage is Stage.COLLECTING_ADDRESS
    assert decision.replies == (Reply.ASK_PINCODE,)


def test_an_address_without_a_landmark_asks_for_one_before_any_check() -> None:
    # R-12 (kickoff): house number, landmark and pincode. No check is spent until all three.
    address = AddressParse(line1=LINE1, pincode=PINCODE)

    decision = step(at(), understood(Intent.ADDRESS_CHANGE, address=address))

    assert decision.check_pincode is None
    assert decision.state.pincode_checks == 0
    assert decision.state.stage is Stage.COLLECTING_ADDRESS
    assert decision.replies == (Reply.ASK_LANDMARK,)
    assert awaits_landmark(decision.state)


def test_the_landmark_completes_the_address_and_the_pincode_is_then_checked() -> None:
    collecting = at(
        Stage.COLLECTING_ADDRESS, action=TmsActionType.ADDRESS_UPDATE, line1=LINE1, pincode=PINCODE
    )

    decision = step(
        collecting, understood(Intent.ADDRESS_CHANGE, address=AddressParse(landmark=LANDMARK))
    )

    assert decision.check_pincode == PINCODE
    assert decision.state.draft == Draft(**ADDRESS_DRAFT)
    assert not awaits_landmark(decision.state)


def test_an_unclear_reply_to_the_landmark_question_asks_for_it_again() -> None:
    collecting = at(
        Stage.COLLECTING_ADDRESS, action=TmsActionType.ADDRESS_UPDATE, line1=LINE1, pincode=PINCODE
    )

    decision = step(collecting, understood(Intent.UNCLEAR))

    assert decision.replies == (Reply.CLARIFY, Reply.ASK_LANDMARK)


def test_the_landmark_is_asked_for_only_once_line1_and_the_pincode_are_in() -> None:
    assert not awaits_landmark(at(Stage.COLLECTING_ADDRESS, action=TmsActionType.ADDRESS_UPDATE))
    assert not awaits_landmark(
        at(Stage.COLLECTING_ADDRESS, action=TmsActionType.ADDRESS_UPDATE, line1=LINE1)
    )
    assert not awaits_landmark(at(Stage.CONFIRMING, **ADDRESS_DRAFT))


def test_no_to_a_read_back_address_asks_for_it_again() -> None:
    decision = step(at(Stage.CONFIRMING, **ADDRESS_DRAFT), understood(Intent.DENY))

    assert decision.state.stage is Stage.COLLECTING_ADDRESS
    assert decision.state.draft == Draft(action=TmsActionType.ADDRESS_UPDATE)
    assert decision.replies == (Reply.ASK_ADDRESS,)


COLLECTING_LINE1 = at(Stage.COLLECTING_ADDRESS, action=TmsActionType.ADDRESS_UPDATE, line1=LINE1)
UNREADABLE_ADDRESS = understood(Intent.ADDRESS_CHANGE, source=Source.WITHHELD, address=None)


def test_a_first_unreadable_address_asks_for_it_whole() -> None:
    decision = step(at(), UNREADABLE_ADDRESS)

    assert decision.state.stage is Stage.COLLECTING_ADDRESS
    assert decision.replies == (Reply.ASK_ADDRESS,)
    assert decision.state.unclear_count == 0


def test_an_unreadable_address_while_collecting_one_counts_as_unclear() -> None:
    decision = step(COLLECTING_LINE1, UNREADABLE_ADDRESS)

    # The house and street we have stay; we still need the pincode.
    assert decision.replies == (Reply.CLARIFY, Reply.ASK_PINCODE)
    assert decision.state.draft == COLLECTING_LINE1.draft
    assert decision.state.unclear_count == 1


def test_a_second_unreadable_address_in_a_row_goes_to_the_desk() -> None:
    # Never an endless loop of "send the full address" (R-34: a person takes over).
    decision = step(COLLECTING_LINE1.model_copy(update={"unclear_count": 1}), UNREADABLE_ADDRESS)

    assert decision.hand_off
    assert decision.escalation is EscalationReason.NOT_UNDERSTOOD
    assert decision.replies == (Reply.HAND_OFF,)


def test_a_reply_kept_from_the_llm_keeps_the_address_collected_so_far() -> None:
    decision = step(COLLECTING_LINE1, understood(Intent.UNCLEAR, source=Source.WITHHELD))

    assert decision.replies == (Reply.CLARIFY, Reply.ASK_PINCODE)
    assert decision.state.draft == COLLECTING_LINE1.draft


# ---------- prepaid and return (R-13, R-14) ----------


@pytest.mark.parametrize(
    ("intent", "reply", "request_"),
    [
        (Intent.PAY_ONLINE, Reply.CONFIRM_PREPAID, PaymentModeRequest()),
        (Intent.RETURN_ORDER, Reply.CONFIRM_RTO, RtoRequest(reason=RTO_REASON)),
    ],
)
def test_prepaid_and_return_are_read_back_then_written_on_yes(
    intent: Intent, reply: Reply, request_: object
) -> None:
    asked = step(at(), understood(intent, source=Source.LLM))
    assert (asked.state.stage, asked.replies, asked.write) == (Stage.CONFIRMING, (reply,), None)

    written = step(read_back_sent(asked.state, message_id=READ_BACK_ID), understood(Intent.CONFIRM))

    assert written.write == request_
    assert written.state.stage is Stage.SUBMITTING


def _return_read_back_sent() -> ConversationState:
    asked = step(at(), understood(Intent.RETURN_ORDER))
    return read_back_sent(asked.state, message_id=READ_BACK_ID)


def test_a_refusal_repeated_after_the_return_read_back_marks_rto() -> None:
    # R-14 (kickoff): "If they insist, we mark RTO. Don't fight." Phase 18: a
    # persistent denial leads to RTO, without a fight over the word "yes".
    decision = step(_return_read_back_sent(), understood(Intent.RETURN_ORDER, firm_refusal=True))

    assert decision.write == RtoRequest(reason=RTO_REASON)
    assert decision.state.stage is Stage.SUBMITTING
    assert decision.state.draft.intent_id == INTENT_ID


def test_a_refusal_sent_before_the_read_back_reached_them_is_not_insisting() -> None:
    state = _return_read_back_sent()

    decision = decide(
        state,
        understood(Intent.RETURN_ORDER, firm_refusal=True),
        now=NOW,
        message_id=READ_BACK_ID - 1,
    )

    assert decision.write is None
    assert decision.replies == (Reply.CONFIRM_RTO,)


def test_the_llm_s_reading_of_a_refusal_never_marks_rto() -> None:
    # The LLM never decides a write: its "return" is read back again, never written.
    decision = step(
        _return_read_back_sent(),
        understood(Intent.RETURN_ORDER, source=Source.LLM, firm_refusal=True),
    )

    assert decision.write is None
    assert decision.state.stage is Stage.CONFIRMING
    assert decision.replies == (Reply.CONFIRM_RTO,)


def test_a_refusal_that_is_not_firm_is_read_back_again() -> None:
    # A question or a hedge ("…but let me check") is not insisting: no write without a yes.
    decision = step(_return_read_back_sent(), understood(Intent.RETURN_ORDER))

    assert decision.write is None
    assert decision.replies == (Reply.CONFIRM_RTO,)


def test_a_refusal_at_another_read_back_is_read_back_as_a_return_first() -> None:
    read_back = at(Stage.CONFIRMING, **REATTEMPT_DRAFT, read_back_id=READ_BACK_ID)

    decision = step(read_back, understood(Intent.RETURN_ORDER))

    assert decision.write is None
    assert decision.state.draft == Draft(action=TmsActionType.RTO)
    assert decision.replies == (Reply.CONFIRM_RTO,)


# ---------- change of mind (Phase 18) ----------


def test_a_new_request_at_a_read_back_replaces_it_and_writes_nothing() -> None:
    read_back = at(Stage.CONFIRMING, **REATTEMPT_DRAFT, read_back_id=READ_BACK_ID)
    address = AddressParse(line1=LINE1, landmark=LANDMARK, pincode=PINCODE)

    decision = step(read_back, understood(Intent.ADDRESS_CHANGE, address=address))

    assert decision.write is None
    assert decision.state.draft == Draft(**ADDRESS_DRAFT)
    assert decision.check_pincode == PINCODE


def test_a_yes_after_a_change_of_mind_confirms_only_the_new_read_back() -> None:
    # Return read back, then "no wait, come tomorrow evening": the old read-back is gone.
    changed = step(
        _return_read_back_sent(), understood(Intent.RESCHEDULE, day_offset=1, slot=Slot.EVENING)
    )
    assert changed.write is None
    assert changed.replies == (Reply.CONFIRM_REATTEMPT,)
    assert changed.state.draft.read_back_id is None  # the new read-back is not sent yet

    early_yes = step(changed.state, understood(Intent.CONFIRM))
    assert early_yes.write is None

    new_read_back = read_back_sent(changed.state, message_id=READ_BACK_ID)
    written = step(new_read_back, understood(Intent.CONFIRM))
    assert isinstance(written.write, ReattemptRequest)


def test_a_change_of_mind_after_the_write_is_not_written_again() -> None:
    # Re-attempt and RTO close the NDR (docs/03): a new request after it is never written.
    decision = step(at(Stage.DONE), understood(Intent.RESCHEDULE, day_offset=2, slot=Slot.MORNING))

    assert decision.write is None
    assert decision.check_pincode is None
    # Not even read back: a "yes" to it would book a second re-attempt.
    assert decision.state.stage is Stage.DONE
    assert decision.replies == ()


@pytest.mark.parametrize("intent", [Intent.PAY_ONLINE, Intent.RETURN_ORDER])
def test_no_to_prepaid_or_return_goes_back_to_the_first_question(intent: Intent) -> None:
    asked = step(at(), understood(intent, source=Source.LLM))

    decision = step(asked.state, understood(Intent.DENY))

    assert decision.state.stage is Stage.OPEN
    assert decision.state.draft == Draft()
    assert decision.replies == (Reply.ASK_NEXT,)
    assert decision.write is None


# ---------- STOP (R-20) ----------


@pytest.mark.parametrize(
    "current",
    [
        at(),
        at(Stage.COLLECTING_SCHEDULE, action=TmsActionType.REATTEMPT),
        at(Stage.CONFIRMING, **ADDRESS_DRAFT),
        submitting(**REATTEMPT_DRAFT),
        at(Stage.DONE),
    ],
    ids=["open", "collecting", "confirming", "submitting", "done"],
)
def test_stop_opts_out_at_once_from_any_stage(current: ConversationState) -> None:
    decision = step(current, understood(Intent.OPT_OUT))

    assert decision.write == OptOutRequest()
    assert decision.suppress
    assert decision.close is CaseOutcome.OPTED_OUT
    # The one confirmation R-20 asks for; nothing is sent after it.
    assert decision.replies == (Reply.OPTED_OUT,)
    assert decision.state.stage is Stage.SUBMITTING
    assert decision.state.draft == Draft(
        action=TmsActionType.OPT_OUT, intent_id=INTENT_ID, submitted_at=NOW
    )


# ---------- no write (R-21, R-22, R-23) ----------


def test_abuse_ends_the_chat_politely_without_a_write() -> None:
    decision = step(at(Stage.CONFIRMING, **REATTEMPT_DRAFT), understood(Intent.ABUSE))

    assert decision.replies == (Reply.ENDED_POLITELY,)
    assert decision.close is CaseOutcome.ENDED_POLITELY
    assert decision.write is None
    assert decision.state.stage is Stage.DONE
    assert decision.state.draft == Draft()


def test_an_off_topic_question_is_steered_back_to_the_pending_question() -> None:
    current = at(Stage.CONFIRMING, **REATTEMPT_DRAFT)

    decision = step(current, understood(Intent.OFF_TOPIC, source=Source.LLM))

    assert decision.replies == (Reply.REDIRECT, Reply.CONFIRM_REATTEMPT)
    assert decision.state == current
    assert decision.write is None


def test_a_discount_request_gets_no_promise_and_the_real_options() -> None:
    decision = step(
        at(Stage.CONFIRMING, **REATTEMPT_DRAFT),
        understood(Intent.ASKS_DISCOUNT_OR_REFUND, source=Source.LLM),
    )

    assert decision.replies == (Reply.NO_PROMISE,)
    # Back to the start: a "yes" now must not confirm what was read back before.
    assert decision.state.stage is Stage.OPEN
    assert decision.state.draft == Draft()
    assert decision.write is None


# ---------- unclear, a person (R-34) ----------


def test_one_unclear_message_gets_a_clarifying_question() -> None:
    decision = step(at(), understood(Intent.UNCLEAR, source=Source.FALLBACK))

    assert decision.replies == (Reply.CLARIFY, Reply.ASK_NEXT)
    assert decision.state.unclear_count == 1
    assert not decision.hand_off


def test_a_second_unclear_message_in_a_row_goes_to_the_desk() -> None:
    decision = step(at(unclear_count=1), understood(Intent.UNCLEAR, source=Source.FALLBACK))

    assert decision.hand_off
    assert decision.escalation is EscalationReason.NOT_UNDERSTOOD
    assert decision.replies == (Reply.HAND_OFF,)
    assert decision.state.stage is Stage.DONE
    assert decision.note


def test_an_understood_message_resets_the_unclear_count() -> None:
    decision = step(
        at(unclear_count=1), understood(Intent.RESCHEDULE, day_offset=1, slot=Slot.EVENING)
    )

    assert decision.state.unclear_count == 0


def test_yes_with_nothing_to_confirm_is_unclear() -> None:
    decision = step(at(), understood(Intent.CONFIRM))

    assert decision.replies == (Reply.CLARIFY, Reply.ASK_NEXT)
    assert decision.write is None


@pytest.mark.parametrize(
    "current",
    [
        # A full address still waiting for its pincode check: never read back yet.
        at(Stage.COLLECTING_ADDRESS, **ADDRESS_DRAFT),
        at(Stage.COLLECTING_SCHEDULE, **REATTEMPT_DRAFT),
        at(Stage.OPEN, action=TmsActionType.PAYMENT_MODE),
    ],
    ids=["address-unchecked", "schedule", "open"],
)
def test_yes_writes_only_what_was_read_back(current: ConversationState) -> None:
    decision = step(current, understood(Intent.CONFIRM))

    assert decision.write is None
    assert decision.state.stage is not Stage.SUBMITTING


def test_asking_for_a_person_goes_to_the_desk() -> None:
    decision = step(at(), understood(Intent.WANTS_HUMAN, source=Source.LLM))

    assert decision.hand_off
    assert decision.escalation is EscalationReason.ASKED_FOR_A_PERSON
    assert decision.replies == (Reply.HAND_OFF,)
    assert decision.state.stage is Stage.DONE
    assert decision.note


# ---------- while the write runs ----------


def test_a_message_while_the_write_runs_only_hears_that_it_is_in_progress() -> None:
    current = submitting(**REATTEMPT_DRAFT)

    decision = step(current, understood(Intent.RESCHEDULE, day_offset=2, slot=Slot.MORNING))

    assert decision.replies == (Reply.PROCESSING,)
    assert decision.state == current
    assert decision.write is None


def test_a_message_after_the_bot_is_done_gets_no_reply() -> None:
    current = at(Stage.DONE)

    decision = step(current, understood(Intent.RESCHEDULE, day_offset=1, slot=Slot.EVENING))

    assert decision.replies == ()
    assert decision.state == current


# ---------- language (R-02) ----------


def test_the_reply_language_follows_the_customer() -> None:
    decision = step(
        at(),
        understood(Intent.RESCHEDULE, language=Language.TA, day_offset=1, slot=Slot.EVENING),
    )

    assert decision.state.language is Language.TA


@pytest.mark.parametrize("intent", [Intent.CONFIRM, Intent.DENY, Intent.OPT_OUT])
def test_a_bare_yes_no_or_stop_keeps_the_language(intent: Intent) -> None:
    # A bare "STOP" or "ok" reads as English whatever the conversation's language.
    current = at(Stage.CONFIRMING, language=Language.HI, **REATTEMPT_DRAFT)

    decision = step(current, understood(intent, language=Language.EN))

    assert decision.state.language is Language.HI


def test_a_message_in_no_known_language_keeps_the_language() -> None:
    decision = step(
        at(language=Language.HINGLISH),
        understood(Intent.RESCHEDULE, language=None, day_offset=1, slot=Slot.EVENING),
    )

    assert decision.state.language is Language.HINGLISH


# ---------- after the write ----------


@pytest.mark.parametrize(
    ("draft", "outcome", "reply"),
    [
        (REATTEMPT_DRAFT, CaseOutcome.REATTEMPT_BOOKED, Reply.REATTEMPT_BOOKED),
        (ADDRESS_DRAFT, CaseOutcome.ADDRESS_UPDATED, Reply.ADDRESS_UPDATED),
        (
            {"action": TmsActionType.PAYMENT_MODE},
            CaseOutcome.PREPAID_SWITCHED,
            Reply.PREPAID_SWITCHED,
        ),
        ({"action": TmsActionType.RTO}, CaseOutcome.RTO_REQUESTED, Reply.RTO_REQUESTED),
    ],
    ids=["reattempt", "address", "prepaid", "rto"],
)
def test_a_finished_write_closes_the_case_with_its_outcome(
    draft: dict[str, Any], outcome: CaseOutcome, reply: Reply
) -> None:
    current = submitting(**draft)

    decision = after_write(current, WriteResult.DONE, now=NOW, first=True)

    assert decision.close is outcome
    assert decision.replies == (reply,)
    assert decision.state.stage is Stage.DONE
    # The address is kept no longer than needed; the reply still talks about it.
    assert decision.state.draft == Draft()
    assert decision.topic == current.draft


def test_a_pending_write_tells_the_customer_only_once() -> None:
    current = submitting(**REATTEMPT_DRAFT)

    first = after_write(current, WriteResult.PENDING, now=NOW, first=True)
    retried = after_write(current, WriteResult.PENDING, now=NOW, first=False)

    assert (first.replies, first.state) == ((Reply.PROCESSING,), current)
    assert (retried.replies, retried.state) == ((), current)


def test_a_write_still_pending_at_the_give_up_time_goes_to_the_desk() -> None:
    decision = after_write(
        submitting(**REATTEMPT_DRAFT),
        WriteResult.PENDING,
        now=NOW + SUBMIT_GIVE_UP_AFTER,
        first=False,
    )

    assert decision.hand_off
    assert decision.escalation is EscalationReason.WRITE_STUCK
    assert decision.replies == (Reply.HAND_OFF,)
    assert decision.state.stage is Stage.DONE
    assert decision.note


def test_a_date_no_longer_bookable_asks_for_another_day() -> None:
    decision = after_write(
        submitting(**REATTEMPT_DRAFT), WriteResult.DATE_GONE, now=NOW, first=True
    )

    assert decision.state.stage is Stage.COLLECTING_SCHEDULE
    assert decision.state.draft == Draft(action=TmsActionType.REATTEMPT, slot=Slot.EVENING)
    assert decision.replies == (Reply.DAY_NOT_AVAILABLE,)
    assert decision.close is None


def test_a_refused_write_goes_to_the_desk_with_the_reason() -> None:
    decision = after_write(
        submitting(**REATTEMPT_DRAFT),
        WriteResult.REFUSED,
        now=NOW,
        first=True,
        error_code="GUARD_ALREADY_SCHEDULED",
    )

    assert decision.hand_off
    assert decision.escalation is EscalationReason.WRITE_REFUSED
    assert decision.replies == (Reply.HAND_OFF,)
    assert decision.note is not None
    assert "GUARD_ALREADY_SCHEDULED" in decision.note


@pytest.mark.parametrize("result", list(WriteResult))
def test_the_opt_out_write_never_messages_the_customer_again(result: WriteResult) -> None:
    current = submitting(action=TmsActionType.OPT_OUT)

    decision = after_write(current, result, now=NOW + SUBMIT_GIVE_UP_AFTER, first=True)

    assert decision.replies == ()
    # The case was closed as opted out when the customer wrote STOP.
    assert not decision.hand_off
    assert decision.close in (None, CaseOutcome.OPTED_OUT)


# ---------- a yes answers one read-back (R-15) ----------


def test_a_yes_typed_before_the_read_back_arrived_confirms_nothing() -> None:
    # "Tomorrow evening" and "yes" sent fast: the yes came before the read-back.
    current = read_back_sent(at(Stage.CONFIRMING, **REATTEMPT_DRAFT), message_id=MESSAGE_ID + 1)

    decision = step(current, understood(Intent.CONFIRM))

    assert decision.write is None
    assert decision.replies == (Reply.CONFIRM_REATTEMPT,)  # read it back again
    assert decision.state.stage is Stage.CONFIRMING


def test_a_read_back_that_never_went_out_confirms_nothing() -> None:
    decision = step(at(Stage.CONFIRMING, **REATTEMPT_DRAFT), understood(Intent.CONFIRM))

    assert decision.write is None


def test_a_yes_after_the_read_back_writes_it() -> None:
    current = read_back_sent(at(Stage.CONFIRMING, **REATTEMPT_DRAFT), message_id=READ_BACK_ID)

    decision = step(current, understood(Intent.CONFIRM))

    assert decision.write == ReattemptRequest(date=TOMORROW, slot=Slot.EVENING)


# ---------- the bot lost the conversation before its write went out ----------


def test_a_write_the_bot_may_no_longer_send_is_left_to_the_desk() -> None:
    decision = abandon_write(submitting(**REATTEMPT_DRAFT))

    assert (decision.state.stage, decision.state.draft) == (Stage.DONE, Draft())
    assert (decision.write, decision.replies) == (None, ())
    assert decision.note is not None and "reattempt" in decision.note


# ---------- a decision that writes ----------


def test_a_write_comes_without_a_reply_except_for_stop() -> None:
    # A reply can be blocked (K4) and hand the conversation to the desk in the same
    # step; the write would then go out anyway. STOP's own write always goes (R-20).
    write = ReattemptRequest(date=TOMORROW, slot=Slot.EVENING)

    with pytest.raises(ValueError, match="reply"):
        Decision(submitting(**REATTEMPT_DRAFT), replies=(Reply.CONFIRM_REATTEMPT,), write=write)

    Decision(submitting(**REATTEMPT_DRAFT), write=write)  # fine: no reply
    Decision(at(Stage.SUBMITTING), replies=(Reply.OPTED_OUT,), write=OptOutRequest(), suppress=True)
