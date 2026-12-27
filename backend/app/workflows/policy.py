"""What the bot does with one understood message. Pure: no I/O, no clock of its own.

    decide(state, understanding)        ──► Decision
    after_pincode_check(state, result)  ──► Decision
    after_write(state, result)          ──► Decision

A Decision is the next state plus what the service (app/services/conversation.py)
must do: send replies, check a pincode, send a write through TmsWriteService,
close or hand off the case, add the customer to the opt-out list.

Rules (docs/07-conversation-workflows.md):
- STOP wins everywhere, even after the bot is done: opt out at once (R-20).
- Every other write is read back and sent only after an explicit yes (R-15).
- Abuse ends the chat with no write (R-22); off-topic is steered back (R-23); a
  discount or refund request gets no promise, only the real options (R-21).
- A second unclear message in a row, or a request for a person, goes to the desk (R-34).
  An address we cannot read, while we already collect one, counts as unclear.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from enum import StrEnum
from typing import Any, TypeVar

from app.agents.understanding import Intent, Source, Understanding
from app.integrations.tms.reattempt_window import is_bookable, ist_today
from app.integrations.tms.schemas import (
    AddressRequest,
    OptOutRequest,
    PaymentModeRequest,
    ReattemptRequest,
    RtoRequest,
    TmsWriteRequest,
)
from app.models.enums import CaseOutcome, ConversationStage, EscalationReason, TmsActionType
from app.nlu.address import AddressParse
from app.workflows.brand_policy import (
    DEFAULT_BRAND_POLICY,
    MAX_UNCLEAR_BEFORE_HAND_OFF,
    BrandPolicy,
)
from app.workflows.replies import Reply
from app.workflows.state import ConversationState, Draft

Stage = ConversationStage
T = TypeVar("T")

# A write the TMS has not finished by then goes to the desk: a person checks the
# shipment. Transient TMS errors are random (~4 %), so this is rarely reached.
SUBMIT_GIVE_UP_AFTER = timedelta(minutes=30)
# Sent with the RTO write; no customer text ever goes to the TMS in a reason.
RTO_REASON = "Customer declined the order in chat"
# A bare "STOP", "yes" or "no" reads as English whatever language the chat is in.
_LANGUAGE_NEUTRAL = frozenset({Intent.OPT_OUT, Intent.CONFIRM, Intent.DENY})

_OUTCOMES = {
    TmsActionType.REATTEMPT: (CaseOutcome.REATTEMPT_BOOKED, Reply.REATTEMPT_BOOKED),
    TmsActionType.ADDRESS_UPDATE: (CaseOutcome.ADDRESS_UPDATED, Reply.ADDRESS_UPDATED),
    TmsActionType.PAYMENT_MODE: (CaseOutcome.PREPAID_SWITCHED, Reply.PREPAID_SWITCHED),
    TmsActionType.RTO: (CaseOutcome.RTO_REQUESTED, Reply.RTO_REQUESTED),
}
_CONFIRM_QUESTIONS = {
    TmsActionType.REATTEMPT: Reply.CONFIRM_REATTEMPT,
    TmsActionType.ADDRESS_UPDATE: Reply.CONFIRM_ADDRESS,
    TmsActionType.PAYMENT_MODE: Reply.CONFIRM_PREPAID,
    TmsActionType.RTO: Reply.CONFIRM_RTO,
}

# Each pincode check spends the TMS budget every caller shares (30 requests a window),
# whatever it answers: after this many checks in one conversation, a person takes over.
MAX_PINCODE_CHECKS = 3

# Internal notes for the desk (sender "system"); never shown to the customer.
NOTE_UNCLEAR = "The bot did not understand two messages in a row: handed to the ops desk."
NOTE_UNCLEAR_AT_ONCE = (
    "The bot did not understand a message, and the brand's policy hands off at once: "
    "handed to the ops desk."
)
NOTE_ACTION_NOT_ALLOWED = (
    "The brand's policy does not let the bot {action} on its own: handed to the ops desk."
)
NOTE_LANGUAGE_NOT_OFFERED = (
    "The brand's policy does not offer the customer's language ({language}) for the bot: "
    "handed to the ops desk."
)
_ACTION_WORDS: dict[TmsActionType, str] = {
    TmsActionType.REATTEMPT: "book a re-attempt",
    TmsActionType.ADDRESS_UPDATE: "change the address",
    TmsActionType.PAYMENT_MODE: "switch to prepaid",
    TmsActionType.RTO: "mark a return (RTO)",
}
NOTE_ASKED_FOR_A_PERSON = "The customer asked for a person: handed to the ops desk."
NOTE_WRITE_REFUSED = "The TMS did not accept the change ({code}): handed to the ops desk."
NOTE_WRITE_STUCK = (
    "The TMS write did not finish in time: handed to the ops desk. "
    "Check the shipment before changing it again."
)
NOTE_OPT_OUT_NOT_WRITTEN = (
    "The TMS opt-out did not go through ({code}). Our own opt-out list still blocks "
    "every message; the TMS may still notify the customer itself."
)
NOTE_PINCODE_CHECKS_USED = (
    f"The bot used all {MAX_PINCODE_CHECKS} pincode checks it has for this case without a "
    "confirmed address: handed to the ops desk. Please confirm the address and pincode "
    "with the customer."
)
NOTE_WRITE_NOT_SENT = (
    "The customer confirmed a {action}, but the bot lost this conversation before the "
    "TMS confirmed it. Check the shipment in the TMS first: it may already be written."
)


class PincodeResult(StrEnum):
    OK = "ok"
    INVALID = "invalid"
    NOT_SERVICEABLE = "not_serviceable"
    UNAVAILABLE = "unavailable"  # the check itself failed (TMS down, rate limit)


class WriteResult(StrEnum):
    DONE = "done"
    PENDING = "pending"  # not finished: try again later with the same intent
    DATE_GONE = "date_gone"  # the re-attempt date is no longer bookable
    REFUSED = "refused"  # anything else: a person decides


@dataclass(frozen=True)
class Decision:
    state: ConversationState
    replies: tuple[Reply, ...] = ()
    check_pincode: str | None = field(default=None, repr=False)
    write: TmsWriteRequest | None = None
    close: CaseOutcome | None = None
    # Set: the conversation goes to the ops desk, for this reason.
    escalation: EscalationReason | None = None
    suppress: bool = False
    note: str | None = None
    # The change the replies talk about, when the next state no longer holds it.
    about: Draft | None = None

    def __post_init__(self) -> None:
        # The service sends a decided write right after the reply. A reply can be
        # blocked (K4) and give the conversation to the desk, so a write that may be
        # dropped never comes with one. STOP's own write always goes out (R-20).
        if self.write is not None and self.replies and not self.suppress:
            raise ValueError("a decision that writes sends no reply, except for STOP")

    @property
    def hand_off(self) -> bool:
        return self.escalation is not None

    @property
    def topic(self) -> Draft:
        return self.about if self.about is not None else self.state.draft


def intent_id_for(message_id: int) -> str:
    return f"msg-{message_id}"


def read_back_sent(state: ConversationState, *, message_id: int) -> ConversationState:
    """The bot message `message_id` read the draft back: only a later yes confirms it."""
    return _with(state, draft=_changed(state.draft, read_back_id=message_id))


def abandon_write(state: ConversationState) -> Decision:
    """The bot lost the conversation (desk, closed case, opt-out list) before its
    write went out: a person decides, and must know it may have reached the TMS."""
    action = _required_action(state.draft)
    return Decision(_reset(state, Stage.DONE), note=NOTE_WRITE_NOT_SENT.format(action=action))


def decide(
    state: ConversationState,
    understanding: Understanding,
    *,
    now: datetime,
    message_id: int,
    brand: BrandPolicy = DEFAULT_BRAND_POLICY,
) -> Decision:
    """`brand`: the case's brand policy (Phase 20). It only narrows what the bot does;
    STOP, abuse and the no-promise reply come first, whatever it says."""
    intent = understanding.intent
    if understanding.language is not None and intent not in _LANGUAGE_NEUTRAL:
        state = _with(state, language=understanding.language)
    if intent is Intent.OPT_OUT:
        return opt_out(state, now=now, message_id=message_id)
    if state.stage is Stage.DONE:
        return Decision(state)
    if state.stage is Stage.SUBMITTING:
        return Decision(state, replies=(Reply.PROCESSING,))

    unclear_count = state.unclear_count
    state = _with(state, unclear_count=0)
    stage, action = state.stage, state.draft.action
    if intent is Intent.ABUSE:
        return Decision(
            _reset(state, Stage.DONE),
            replies=(Reply.ENDED_POLITELY,),
            close=CaseOutcome.ENDED_POLITELY,
        )
    if state.language not in brand.languages:
        note = NOTE_LANGUAGE_NOT_OFFERED.format(language=state.language.value)
        return _hand_off(state, note, EscalationReason.BRAND_POLICY)
    if intent is Intent.WANTS_HUMAN:
        return _hand_off(state, NOTE_ASKED_FOR_A_PERSON, EscalationReason.ASKED_FOR_A_PERSON)
    if intent is Intent.ASKS_DISCOUNT_OR_REFUND:
        # Back to the start: a "yes" now must not confirm what was read back before.
        return Decision(_reset(state, Stage.OPEN), replies=(Reply.NO_PROMISE,))
    if intent is Intent.OFF_TOPIC:
        return Decision(state, replies=(Reply.REDIRECT, *_pending_question(state)))
    if intent is Intent.CONFIRM and stage is Stage.CONFIRMING:
        if not _answers_the_read_back(state.draft, message_id):
            # Typed before our read-back reached the customer: show it again.
            return Decision(state, replies=_pending_question(state))
        return _submit_if_allowed(state, brand, now=now, message_id=message_id)
    if intent is Intent.DENY and stage is Stage.CONFIRMING:
        return _ask_again(state)
    if intent is Intent.PAY_ONLINE:
        return _read_back_if_allowed(state, Draft(action=TmsActionType.PAYMENT_MODE), brand)
    if intent is Intent.RETURN_ORDER:
        if _insists_on_the_return(state, understanding, message_id):
            return _submit_if_allowed(state, brand, now=now, message_id=message_id)
        return _read_back_if_allowed(state, Draft(action=TmsActionType.RTO), brand)
    limit = brand.hand_off_after_unclear
    if intent is Intent.ADDRESS_CHANGE:
        if not brand.allows(TmsActionType.ADDRESS_UPDATE):
            return _not_allowed(state, TmsActionType.ADDRESS_UPDATE)
        return _address(state, understanding.address, previous=unclear_count, limit=limit)
    names_a_time = any(
        value is not None
        for value in (understanding.day_offset, understanding.weekday, understanding.slot)
    )
    # "Evening" alone is unclear to the rules; while we collect a re-attempt (or
    # from scratch) it answers our question.
    if intent is Intent.RESCHEDULE or (
        intent is Intent.UNCLEAR and names_a_time and action in (None, TmsActionType.REATTEMPT)
    ):
        if not brand.allows(TmsActionType.REATTEMPT):
            return _not_allowed(state, TmsActionType.REATTEMPT)
        return _schedule(state, understanding, today=ist_today(now))
    return _unclear(state, previous=unclear_count, limit=limit)


def opt_out(state: ConversationState, *, now: datetime, message_id: int) -> Decision:
    """STOP (R-20): no read-back; confirm once, opt out, write to the TMS."""
    draft = Draft(
        action=TmsActionType.OPT_OUT, intent_id=intent_id_for(message_id), submitted_at=now
    )
    return Decision(
        _with(state, stage=Stage.SUBMITTING, draft=draft),
        replies=(Reply.OPTED_OUT,),
        write=OptOutRequest(),
        close=CaseOutcome.OPTED_OUT,
        suppress=True,
    )


def awaits_landmark(state: ConversationState) -> bool:
    """True when the landmark is the one part of the new address still missing."""
    draft = state.draft
    return (
        state.stage is Stage.COLLECTING_ADDRESS
        and draft.action is TmsActionType.ADDRESS_UPDATE
        and draft.line1 is not None
        and draft.pincode is not None
        and draft.landmark is None
    )


def after_pincode_check(state: ConversationState, result: PincodeResult) -> Decision:
    if result is PincodeResult.OK:
        return Decision(_with(state, stage=Stage.CONFIRMING), replies=(Reply.CONFIRM_ADDRESS,))
    if state.pincode_checks >= MAX_PINCODE_CHECKS:
        # Asking for another pincode would promise a check the bot may not make.
        return _hand_off(state, NOTE_PINCODE_CHECKS_USED, EscalationReason.PINCODE_CHECKS_USED)
    replies = {
        PincodeResult.INVALID: Reply.PINCODE_INVALID,
        PincodeResult.NOT_SERVICEABLE: Reply.PINCODE_NOT_SERVICEABLE,
        PincodeResult.UNAVAILABLE: Reply.PINCODE_CHECK_FAILED,
    }
    collecting = _with(
        state,
        stage=Stage.COLLECTING_ADDRESS,
        draft=_changed(state.draft, pincode=None),
    )
    return Decision(collecting, replies=(replies[result],))


def after_write(
    state: ConversationState,
    result: WriteResult,
    *,
    now: datetime,
    first: bool,
    error_code: str | None = None,
) -> Decision:
    """`first`: this is the attempt the customer's own message started (it may say so)."""
    draft = state.draft
    if draft.action is TmsActionType.OPT_OUT:
        return _after_opt_out(state, result, now=now, error_code=error_code)
    if result is WriteResult.DONE:
        action = _required_action(draft)
        outcome, reply = _OUTCOMES[action]
        return Decision(_reset(state, Stage.DONE), replies=(reply,), close=outcome, about=draft)
    if result is WriteResult.PENDING:
        if _gave_up(draft, now):
            return _hand_off(state, NOTE_WRITE_STUCK, EscalationReason.WRITE_STUCK)
        return Decision(state, replies=(Reply.PROCESSING,) if first else ())
    if result is WriteResult.DATE_GONE:
        collecting = Draft(action=TmsActionType.REATTEMPT, slot=draft.slot)
        return Decision(
            _with(state, stage=Stage.COLLECTING_SCHEDULE, draft=collecting),
            replies=(Reply.DAY_NOT_AVAILABLE,),
        )
    return _hand_off(
        state,
        NOTE_WRITE_REFUSED.format(code=error_code or "no code"),
        EscalationReason.WRITE_REFUSED,
    )


def write_request(draft: Draft) -> TmsWriteRequest:
    """The TMS request a submitted draft stands for (also used to retry it)."""
    action = _required_action(draft)
    if action is TmsActionType.REATTEMPT:
        return ReattemptRequest(date=_required(draft.date), slot=_required(draft.slot))
    if action is TmsActionType.ADDRESS_UPDATE:
        return AddressRequest(
            line1=_required(draft.line1), landmark=draft.landmark, pincode=_required(draft.pincode)
        )
    if action is TmsActionType.PAYMENT_MODE:
        return PaymentModeRequest()
    if action is TmsActionType.RTO:
        return RtoRequest(reason=RTO_REASON)
    return OptOutRequest()


# ---------- helpers ----------


def _after_opt_out(
    state: ConversationState, result: WriteResult, *, now: datetime, error_code: str | None
) -> Decision:
    # The customer heard the one confirmation already: whatever happens, never
    # message them again. The case was closed when they wrote STOP.
    done = _reset(state, Stage.DONE)
    if result is WriteResult.DONE:
        return Decision(done, close=CaseOutcome.OPTED_OUT)
    if result is WriteResult.PENDING and not _gave_up(state.draft, now):
        return Decision(state)
    code = error_code if result is not WriteResult.PENDING else "did not finish in time"
    return Decision(done, note=NOTE_OPT_OUT_NOT_WRITTEN.format(code=code or "no code"))


def _answers_the_read_back(draft: Draft, message_id: int) -> bool:
    return draft.read_back_id is not None and message_id > draft.read_back_id


def _insists_on_the_return(
    state: ConversationState, understanding: Understanding, message_id: int
) -> bool:
    """R-14 (kickoff): "If they insist, we mark RTO. Don't fight." The refusal, said
    again in answer to our return read-back, is that insistence. Only the rules'
    reading counts (the LLM never decides a write), only a firm one (no question,
    hedge or "but": the gates of a yes), and only a message sent after the read-back
    reached the customer."""
    return (
        state.stage is Stage.CONFIRMING
        and state.draft.action is TmsActionType.RTO
        and understanding.source is Source.RULES
        and understanding.firm_refusal
        and _answers_the_read_back(state.draft, message_id)
    )


def _submit_if_allowed(
    state: ConversationState, brand: BrandPolicy, *, now: datetime, message_id: int
) -> Decision:
    """Checked again at the write: the brand's policy may have changed since the read-back."""
    action = _required_action(state.draft)
    if not brand.allows(action):
        return _not_allowed(state, action)
    return _submit(state, now=now, message_id=message_id)


def _read_back_if_allowed(state: ConversationState, draft: Draft, brand: BrandPolicy) -> Decision:
    action = _required_action(draft)
    if not brand.allows(action):
        return _not_allowed(state, action)
    return _read_back(state, draft)


def _not_allowed(state: ConversationState, action: TmsActionType) -> Decision:
    note = NOTE_ACTION_NOT_ALLOWED.format(action=_ACTION_WORDS[action])
    return _hand_off(state, note, EscalationReason.BRAND_POLICY)


def _submit(state: ConversationState, *, now: datetime, message_id: int) -> Decision:
    draft = _changed(state.draft, intent_id=intent_id_for(message_id), submitted_at=now)
    return Decision(_with(state, stage=Stage.SUBMITTING, draft=draft), write=write_request(draft))


def _ask_again(state: ConversationState) -> Decision:
    action = state.draft.action
    if action is TmsActionType.REATTEMPT:
        return Decision(
            _with(state, stage=Stage.COLLECTING_SCHEDULE, draft=Draft(action=action)),
            replies=(Reply.ASK_SCHEDULE,),
        )
    if action is TmsActionType.ADDRESS_UPDATE:
        return Decision(
            _with(state, stage=Stage.COLLECTING_ADDRESS, draft=Draft(action=action)),
            replies=(Reply.ASK_ADDRESS,),
        )
    return Decision(_reset(state, Stage.OPEN), replies=(Reply.ASK_NEXT,))


def _read_back(state: ConversationState, draft: Draft) -> Decision:
    action = _required_action(draft)
    return Decision(
        _with(state, stage=Stage.CONFIRMING, draft=draft),
        replies=(_CONFIRM_QUESTIONS[action],),
    )


def _schedule(state: ConversationState, understanding: Understanding, *, today: date) -> Decision:
    current = state.draft
    draft = (
        current
        if current.action is TmsActionType.REATTEMPT
        else Draft(action=TmsActionType.REATTEMPT)
    )
    if understanding.slot is not None:
        draft = _changed(draft, slot=understanding.slot)
    wanted = _named_date(understanding, today=today)
    if wanted is not None:
        if not is_bookable(wanted, today=today):
            return Decision(
                _with(state, stage=Stage.COLLECTING_SCHEDULE, draft=_changed(draft, date=None)),
                replies=(Reply.DAY_NOT_AVAILABLE,),
            )
        draft = _changed(draft, date=wanted)
    collecting = _with(state, stage=Stage.COLLECTING_SCHEDULE, draft=draft)
    if draft.date is None and draft.slot is None:
        return Decision(collecting, replies=(Reply.ASK_SCHEDULE,))
    if draft.date is None:
        return Decision(collecting, replies=(Reply.ASK_DAY,))
    if draft.slot is None:
        return Decision(collecting, replies=(Reply.ASK_SLOT,))
    return _read_back(state, draft)


def _named_date(understanding: Understanding, *, today: date) -> date | None:
    if understanding.day_offset is not None:
        return today + timedelta(days=understanding.day_offset)
    if understanding.weekday is not None:
        # The next such day, today included; is_bookable() refuses what is too far.
        return today + timedelta(days=(understanding.weekday - today.weekday()) % 7)
    return None


def _address(
    state: ConversationState, parse: AddressParse | None, *, previous: int, limit: int
) -> Decision:
    current = state.draft
    if parse is None:
        if state.stage is Stage.COLLECTING_ADDRESS:
            # We already asked for it: count the miss, so a second one in a row
            # goes to the desk instead of asking forever. The parts we have stay.
            return _unclear(state, previous=previous, limit=limit)
        # An address sign the parser could not read into parts: ask for it whole.
        draft = Draft(action=TmsActionType.ADDRESS_UPDATE)
        return Decision(
            _with(state, stage=Stage.COLLECTING_ADDRESS, draft=draft),
            replies=(Reply.ASK_ADDRESS,),
        )
    draft = (
        current
        if current.action is TmsActionType.ADDRESS_UPDATE
        else Draft(action=TmsActionType.ADDRESS_UPDATE)
    )
    if parse.line1 is not None:
        # A new address brings its own landmark, or none.
        draft = _changed(draft, line1=parse.line1, landmark=parse.landmark)
    elif parse.landmark is not None:
        draft = _changed(draft, landmark=parse.landmark)
    if parse.pincode is not None or parse.invalid_pincode:
        draft = _changed(draft, pincode=parse.pincode)
    collecting = _with(state, stage=Stage.COLLECTING_ADDRESS, draft=draft)
    if parse.invalid_pincode:
        # 5 or 7 digits: never a pincode, so the TMS is not asked (R-12).
        return Decision(collecting, replies=(Reply.PINCODE_INVALID,))
    if draft.line1 is None:
        return Decision(collecting, replies=(Reply.ASK_ADDRESS,))
    if draft.pincode is None:
        return Decision(collecting, replies=(Reply.ASK_PINCODE,))
    if draft.landmark is None:
        # R-12: house number, landmark and pincode. Asked before the check, so a
        # check is spent only on an address the TMS can take whole.
        return Decision(collecting, replies=(Reply.ASK_LANDMARK,))
    if state.pincode_checks >= MAX_PINCODE_CHECKS:
        return _hand_off(state, NOTE_PINCODE_CHECKS_USED, EscalationReason.PINCODE_CHECKS_USED)
    # Counted before the TMS is asked: every check spends the budget, whatever it answers.
    counted = _with(collecting, pincode_checks=state.pincode_checks + 1)
    return Decision(counted, check_pincode=draft.pincode)


def _unclear(state: ConversationState, *, previous: int, limit: int) -> Decision:
    """`limit`: misses in a row before a person takes over (the brand's, never above 2)."""
    if previous + 1 >= limit:
        note = NOTE_UNCLEAR if limit == MAX_UNCLEAR_BEFORE_HAND_OFF else NOTE_UNCLEAR_AT_ONCE
        return _hand_off(state, note, EscalationReason.NOT_UNDERSTOOD)
    return Decision(
        _with(state, unclear_count=previous + 1),
        replies=(Reply.CLARIFY, *_pending_question(state)),
    )


def _pending_question(state: ConversationState) -> tuple[Reply, ...]:
    """What we are waiting for the customer to answer."""
    draft = state.draft
    if state.stage is Stage.CONFIRMING and draft.action in _CONFIRM_QUESTIONS:
        return (_CONFIRM_QUESTIONS[draft.action],)
    if state.stage is Stage.COLLECTING_SCHEDULE:
        if draft.date is None and draft.slot is None:
            return (Reply.ASK_SCHEDULE,)
        return (Reply.ASK_DAY,) if draft.date is None else (Reply.ASK_SLOT,)
    if state.stage is Stage.COLLECTING_ADDRESS:
        if draft.line1 is None:
            return (Reply.ASK_ADDRESS,)
        return (Reply.ASK_LANDMARK,) if awaits_landmark(state) else (Reply.ASK_PINCODE,)
    return (Reply.ASK_NEXT,)


def _hand_off(state: ConversationState, note: str, reason: EscalationReason) -> Decision:
    return Decision(
        _reset(state, Stage.DONE), replies=(Reply.HAND_OFF,), escalation=reason, note=note
    )


def _gave_up(draft: Draft, now: datetime) -> bool:
    return draft.submitted_at is not None and now - draft.submitted_at >= SUBMIT_GIVE_UP_AFTER


def _reset(state: ConversationState, stage: ConversationStage) -> ConversationState:
    return _with(state, stage=stage, draft=Draft())


def _with(state: ConversationState, **changes: Any) -> ConversationState:
    # Validated again, unlike model_copy(update=...): a bad value fails here, not in the DB.
    return ConversationState.model_validate(state.model_dump() | changes)


def _changed(draft: Draft, **changes: Any) -> Draft:
    return Draft.model_validate(draft.model_dump() | changes)


def _required_action(draft: Draft) -> TmsActionType:
    return _required(draft.action)


def _required(value: T | None) -> T:
    if value is None:
        raise ValueError("the draft is missing a part this step needs")
    return value
