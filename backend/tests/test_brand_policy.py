"""Brand policies (Phase 20): a brand can only narrow what the bot does on its own.

Anything a brand leaves out goes to a person. Global safety is never a brand setting:
STOP, the read-back, no promises, abuse and redaction behave the same for every brand.
Pure: the policy gets the brand's policy as data.
"""

from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError

from app.agents.understanding import Intent, Source, Understanding
from app.integrations.tms.schemas import OptOutRequest, Slot
from app.models.enums import (
    CaseOutcome,
    ConversationStage,
    EscalationReason,
    Language,
    TmsActionType,
)
from app.workflows.brand_policy import (
    DEFAULT_BRAND_POLICY,
    MAX_UNCLEAR_BEFORE_HAND_OFF,
    BrandAction,
    BrandPolicy,
    Tone,
)
from app.workflows.policy import Decision, decide, read_back_sent
from app.workflows.replies import Reply
from app.workflows.state import ConversationState, Draft

Stage = ConversationStage
NOW = datetime(2026, 12, 23, 4, 30, tzinfo=UTC)  # Wednesday, 10:00 IST
MESSAGE_ID = 7
READ_BACK_ID = 5
NOTHING_ALLOWED = BrandPolicy(allowed_actions=frozenset())


def understood(intent: Intent, **details: Any) -> Understanding:
    return Understanding(intent=intent, source=Source.RULES, language=Language.EN, **details)


def at(
    stage: Stage = Stage.OPEN, *, language: Language = Language.EN, **draft: Any
) -> ConversationState:
    return ConversationState(stage=stage, draft=Draft(**draft), language=language)


def step(state: ConversationState, understanding: Understanding, brand: BrandPolicy) -> Decision:
    return decide(state, understanding, now=NOW, message_id=MESSAGE_ID, brand=brand)


def handed_off(decision: Decision) -> bool:
    return (
        decision.escalation is EscalationReason.BRAND_POLICY
        and decision.replies == (Reply.HAND_OFF,)
        and decision.write is None
        and decision.state.stage is Stage.DONE
    )


# ---------- the policy itself ----------


def test_the_default_lets_the_bot_do_everything_it_did_before() -> None:
    assert DEFAULT_BRAND_POLICY == BrandPolicy(
        tone=Tone.FRIENDLY,
        allowed_actions=frozenset(BrandAction),
        languages=frozenset(Language),
        hand_off_after_unclear=MAX_UNCLEAR_BEFORE_HAND_OFF,
    )


def test_opt_out_is_no_brand_setting() -> None:
    # R-20: STOP is honoured for every brand, so a policy cannot even name it.
    assert "opt_out" not in {action.value for action in BrandAction}
    with pytest.raises(ValidationError):
        BrandPolicy.model_validate({"allowed_actions": ["opt_out"]})


@pytest.mark.parametrize(
    "fields",
    [
        {"languages": []},  # a bot that speaks nothing
        {"hand_off_after_unclear": 0},
        {"hand_off_after_unclear": MAX_UNCLEAR_BEFORE_HAND_OFF + 1},  # never later than global
        {"tone": "sarcastic"},
        {"refunds": True},  # unknown fields are refused, not ignored
    ],
)
def test_a_policy_outside_the_global_limits_is_refused(fields: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        BrandPolicy.model_validate(fields)


# ---------- actions the brand leaves out go to a person ----------


@pytest.mark.parametrize(
    ("action", "understanding"),
    [
        (BrandAction.PREPAID_SWITCH, understood(Intent.PAY_ONLINE)),
        (BrandAction.RTO, understood(Intent.RETURN_ORDER)),
        (BrandAction.REATTEMPT, understood(Intent.RESCHEDULE, day_offset=1, slot=Slot.EVENING)),
        (BrandAction.ADDRESS_UPDATE, understood(Intent.ADDRESS_CHANGE)),
    ],
)
def test_an_action_the_brand_leaves_out_goes_to_a_person(
    action: BrandAction, understanding: Understanding
) -> None:
    brand = BrandPolicy(allowed_actions=frozenset(BrandAction) - {action})

    decision = step(at(), understanding, brand)

    assert handed_off(decision)
    assert decision.note is not None and "policy" in decision.note


def test_the_actions_the_brand_allows_still_work() -> None:
    brand = BrandPolicy(allowed_actions=frozenset({BrandAction.REATTEMPT}))

    decision = step(at(), understood(Intent.RESCHEDULE, day_offset=1, slot=Slot.EVENING), brand)

    assert decision.replies == (Reply.CONFIRM_REATTEMPT,)
    assert decision.escalation is None


def test_a_yes_after_the_policy_changed_writes_nothing() -> None:
    # Read back while allowed, the brand's policy changed before the yes.
    read_back = read_back_sent(
        at(Stage.CONFIRMING, action=TmsActionType.PAYMENT_MODE), message_id=READ_BACK_ID
    )
    brand = BrandPolicy(allowed_actions=frozenset(BrandAction) - {BrandAction.PREPAID_SWITCH})

    decision = step(read_back, understood(Intent.CONFIRM), brand)

    assert handed_off(decision)


def test_insisting_on_a_return_the_brand_leaves_out_writes_nothing() -> None:
    read_back = read_back_sent(at(Stage.CONFIRMING, action=TmsActionType.RTO), message_id=1)

    decision = step(read_back, understood(Intent.RETURN_ORDER, firm_refusal=True), NOTHING_ALLOWED)

    assert handed_off(decision)


# ---------- languages ----------


def test_a_language_the_brand_does_not_offer_goes_to_a_person() -> None:
    brand = BrandPolicy(languages=frozenset({Language.EN, Language.HI}))
    tamil = Understanding(intent=Intent.PAY_ONLINE, source=Source.RULES, language=Language.TA)

    decision = step(at(), tamil, brand)

    assert handed_off(decision)
    assert decision.state.language is Language.TA  # the hand-off reply in their language


# ---------- escalation ----------


def test_a_brand_may_hand_off_at_the_first_message_not_understood() -> None:
    brand = BrandPolicy(hand_off_after_unclear=1)

    decision = step(at(), understood(Intent.UNCLEAR), brand)

    assert decision.escalation is EscalationReason.NOT_UNDERSTOOD


def test_by_default_the_first_message_not_understood_is_asked_again() -> None:
    decision = step(at(), understood(Intent.UNCLEAR), DEFAULT_BRAND_POLICY)

    assert decision.escalation is None
    assert decision.replies[0] is Reply.CLARIFY


# ---------- global safety wins over every brand ----------


def test_stop_is_honoured_whatever_the_brand_allows() -> None:
    brand = BrandPolicy(allowed_actions=frozenset(), languages=frozenset({Language.HI}))

    decision = step(at(), understood(Intent.OPT_OUT), brand)

    assert decision.write == OptOutRequest()
    assert decision.escalation is None


def test_abuse_ends_politely_whatever_the_brand_allows() -> None:
    decision = step(at(), understood(Intent.ABUSE), NOTHING_ALLOWED)

    assert decision.close is CaseOutcome.ENDED_POLITELY


def test_a_discount_is_never_promised_whatever_the_brand_allows() -> None:
    decision = step(at(), understood(Intent.ASKS_DISCOUNT_OR_REFUND), NOTHING_ALLOWED)

    assert decision.replies == (Reply.NO_PROMISE,)
    assert decision.write is None
