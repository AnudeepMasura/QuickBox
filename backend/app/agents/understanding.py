"""Understanding one customer message: what they want, plus details we can act on.

Rules first (app/nlu): STOP, a bare yes/no, an address, a day and a slot, a clear
request to pay online or send the parcel back, unmistakable abuse. They are exact,
free, and keep customer data on our side. Only what they cannot
settle goes to the LLM, redacted, and the LLM only names an intent (and a day
and slot). It never writes, books or promises anything: the workflow decides,
and every TMS write is read back to the customer first.

    rules ──(settled)──────────────────────────► END
      └────(not settled)──► redact ──► classify ──► END

Fail closed: if the rules or the redactor see any sign of an address, the
message is settled locally (source `withheld`) and never reaches the LLM.
Redaction cannot know every building or street name; this way it need not.
"""

import logging
from dataclasses import dataclass
from enum import StrEnum
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.agents.prompts import (
    UNDERSTANDING_INSTRUCTIONS,
    UNDERSTANDING_PROMPT_VERSION,
    understanding_prompt,
)
from app.integrations.llm import LlmClient, LlmError, LlmUsage
from app.integrations.tms.schemas import FREE_TEXT_MAX_LENGTH, Slot
from app.models.enums import Language
from app.nlu.address import AddressParse, parse_address
from app.nlu.confirmation import Confirmation, asks_a_question, confirmation
from app.nlu.language import detect_language
from app.nlu.negation import has_negation
from app.nlu.opt_out import is_opt_out
from app.nlu.requests import Request, is_hedged, is_plain_refusal, local_request
from app.nlu.schedule import day_offset, slot, weekday
from app.nlu.text import PHONE_NUMBER, clauses, tidy, words
from app.security.promises import reads_as_a_promise
from app.security.redaction import ADDRESS, LANDMARK, PINCODE, redact, talks_about_an_address

logger = logging.getLogger(__name__)

# Rules and redaction read at most this much (a chat message is rarely longer).
# STOP is still looked for in the whole message: a long message never hides it.
MESSAGE_MAX_CHARS = 2000
# Cost guard: a pasted essay is still one intent. Applied after redaction, which
# needs the whole message to see an address.
LLM_MESSAGE_MAX_CHARS = 1000
# The re-attempt window (R-05): today to three days ahead. The write guard
# checks the real calendar (IST, no Sundays); this only drops nonsense.
MAX_DAY_OFFSET = 3
# "Sorry, it is 411038": a pincode with at most this many other words is the
# answer to our pincode question, not a sentence that happens to hold a number.
PINCODE_REPLY_MAX_OTHER_WORDS = 3
# "Krishna Sweets", "the temple behind the bus stand": a landmark is a name, not a
# sentence. A longer answer to our landmark question may say something else.
LANDMARK_MAX_WORDS = 6
# "I told you, I never ordered this": insisting is short. A longer refusal is read back.
FIRM_REFUSAL_MAX_WORDS = 12
# Dropped from the end of a landmark answer ("Canara Bank ATM."): never part of the place.
_TRAILING_MARKS = ".,;:!\u0964"


class Intent(StrEnum):
    RESCHEDULE = "reschedule"
    ADDRESS_CHANGE = "address_change"
    PAY_ONLINE = "pay_online"
    RETURN_ORDER = "return_order"
    OPT_OUT = "opt_out"
    CONFIRM = "confirm"
    DENY = "deny"
    ABUSE = "abuse"
    OFF_TOPIC = "off_topic"
    ASKS_DISCOUNT_OR_REFUND = "asks_discount_or_refund"
    WANTS_HUMAN = "wants_human"
    UNCLEAR = "unclear"


class Source(StrEnum):
    RULES = "rules"
    LLM = "llm"
    # No LLM configured, it failed, or the conversation used its share: unclear.
    FALLBACK = "fallback"
    # Never sent to the LLM (R-24): the message holds address data the rules could
    # not fully read (decided locally: address_change), or it answers our address
    # question and the rules could not settle it (unclear: we ask again).
    WITHHELD = "withheld"


class MessageContext(BaseModel):
    """What we know about the customer and the conversation around this message."""

    # forbid: a mistyped flag would otherwise be dropped, silently switching it off.
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    customer_name: str | None = Field(default=None, repr=False)
    # AWB, NDR id: anything that ties the message to a shipment.
    identifiers: tuple[str, ...] = Field(default=(), repr=False)
    # We asked for an address or read one back: the reply may be an address with
    # no sign the rules know ("Kamala Mansion, Mysore"), so it never goes to the LLM.
    expecting_address: bool = False
    # The landmark is the one part of the new address still missing (R-12): a short
    # plain reply ("Canara Bank ATM") is the landmark, though it carries no "near" cue.
    expecting_landmark: bool = False
    # False once the conversation used its share of LLM calls (K8): the rules
    # still decide, everything else is unclear, so an endless chat ends at the desk.
    llm_allowed: bool = True
    # The case's brand: its name is never an insult (a pilot brand is called Bewakoof).
    brand: str | None = None

    @model_validator(mode="after")
    def _landmark_is_part_of_an_address(self) -> "MessageContext":
        # Fail closed: a reply that is not the landmark still never reaches the LLM.
        if self.expecting_landmark and not self.expecting_address:
            raise ValueError("expecting_landmark needs expecting_address")
        return self


class Understanding(BaseModel):
    model_config = ConfigDict(frozen=True, hide_input_in_errors=True)

    intent: Intent
    source: Source
    language: Language | None = None
    day_offset: int | None = None
    # A day named, not counted ("Friday": 0 = Monday). Which date it is depends on
    # today, so the workflow resolves it.
    weekday: int | None = Field(default=None, ge=0, le=6)
    slot: Slot | None = None
    address: AddressParse | None = None
    # A return request said plainly enough to stand for the yes at the RTO read-back
    # (R-14, "if they insist"): set by the rules only (see `_is_firm_refusal`).
    firm_refusal: bool = False
    # Set when the LLM answered (Q4: cost per conversation).
    usage: LlmUsage | None = None
    model: str | None = None
    prompt_version: str | None = None


class LlmReading(BaseModel):
    """What the LLM must return. Field descriptions go into the JSON schema it sees."""

    model_config = ConfigDict(frozen=True, hide_input_in_errors=True)

    intent: Intent
    day_offset: int | None = Field(
        default=None, description="Days from today, 0 to 3; null if no such day is named."
    )
    slot: Slot | None = Field(default=None, description="Null if no time of day is named.")


@dataclass(frozen=True)
class _Signals:
    """Everything the rules read from one message."""

    language: Language | None
    opt_out: bool
    answer: Confirmation | None
    address: AddressParse | None
    pincode_reply: bool
    # None when a clause negates them: "not tomorrow" names a day it does not want.
    day_offset: int | None
    weekday: int | None
    # A relative day and a day's name together ("nobody was home today, come on Friday"):
    # which one is asked for is a guess, so neither the rules' day nor the LLM's counts.
    two_days: bool
    slot: Slot | None
    request: Request | None
    # Refund, discount or free delivery: the LLM names that (ASKS_DISCOUNT_OR_REFUND).
    asks_for_money: bool
    # A day or time anywhere, negated or not: "I don't want it today".
    mentions_a_time: bool
    # A question mark anywhere: never a confirm, from the rules or the LLM.
    asks_a_question: bool


class _State(TypedDict, total=False):
    message: str
    context: MessageContext
    signals: _Signals
    redacted: str
    understanding: Understanding | None


def read_locally(message: str) -> Understanding | None:
    """What the agent decides without an LLM, or None when it would ask one.

    The agent's order: the rules, then the redactor's address net, then a clear
    request. No context, so no address question is in play.
    """
    signals = _read_signals(message)
    decided = _decide(signals)
    if decided is not None:
        return decided
    if _withhold_for_address(message, redact(bounded_message(message))):
        return _withheld(signals)
    return _settled_request(signals, message)


class UnderstandingAgent:
    def __init__(self, llm: LlmClient | None) -> None:
        self._llm = llm
        graph = StateGraph(_State)
        graph.add_node("rules", self._rules)
        graph.add_node("redact", self._redact)
        graph.add_node("classify", self._classify)
        graph.add_edge(START, "rules")
        graph.add_conditional_edges("rules", _route, ["redact", END])
        graph.add_edge("redact", "classify")
        graph.add_edge("classify", END)
        self._graph = graph.compile()

    async def understand(
        self, message: str, *, context: MessageContext | None = None
    ) -> Understanding:
        state = await self._graph.ainvoke(
            {"message": message, "context": context or MessageContext()}
        )
        understanding: Understanding = state["understanding"]
        logger.info(
            "message understood",
            extra={
                "understanding_intent": understanding.intent,
                "understanding_source": understanding.source,
                "llm_total_tokens": understanding.usage.total_tokens if understanding.usage else 0,
            },
        )
        return understanding

    async def _rules(self, state: _State) -> _State:
        context = state["context"]
        signals = _read_signals(state["message"], brand=context.brand)
        understanding = _decide(signals)
        if understanding is None and context.expecting_landmark:
            understanding = _landmark_answer(state["message"], signals)
        return {"signals": signals, "understanding": understanding}

    async def _redact(self, state: _State) -> _State:
        context = state["context"]
        names = [context.customer_name] if context.customer_name else []
        redacted = redact(
            bounded_message(state["message"]), names=names, identifiers=context.identifiers
        )
        return {"redacted": redacted}

    async def _classify(self, state: _State) -> _State:
        signals, redacted = state["signals"], state["redacted"]
        if _withhold_for_address(state["message"], redacted):
            return {"understanding": _withheld(signals)}
        if state["context"].expecting_address:
            return {"understanding": _not_sent(signals)}
        request = _settled_request(signals, state["message"])
        if request is not None:
            return {"understanding": request}
        cut = len(state["message"]) > MESSAGE_MAX_CHARS or len(redacted) > LLM_MESSAGE_MAX_CHARS
        redacted = redacted[:LLM_MESSAGE_MAX_CHARS]
        if self._llm is None or not state["context"].llm_allowed or not redacted.strip():
            return {"understanding": _fallback(signals)}
        try:
            result = await self._llm.generate(
                instructions=UNDERSTANDING_INSTRUCTIONS,
                prompt=understanding_prompt(redacted),
                schema=LlmReading,
            )
        except LlmError as error:
            logger.warning(
                "LLM failed; message left unclear",
                extra={"llm_error": type(error).__name__, "llm_status": error.status},
            )
            return {"understanding": _fallback(signals)}
        reading = result.output
        llm_day = reading.day_offset
        intent = reading.intent
        if intent is Intent.CONFIRM and (cut or signals.asks_a_question):
            # A confirm submits the TMS write: never on a question, nor on a
            # message the LLM saw only part of. The bot asks again.
            intent = Intent.UNCLEAR
        return {
            "understanding": Understanding(
                intent=intent,
                source=Source.LLM,
                language=signals.language,
                # The rules' reading is exact where it exists; the LLM fills the gaps.
                day_offset=_day_offset(signals, llm_day),
                weekday=signals.weekday,
                slot=signals.slot if signals.slot is not None else reading.slot,
                address=signals.address,
                usage=result.usage,
                model=result.model,
                prompt_version=UNDERSTANDING_PROMPT_VERSION,
            )
        }


def _day_offset(signals: _Signals, llm_day: int | None) -> int | None:
    if signals.two_days:
        return None
    if signals.day_offset is not None:
        return signals.day_offset
    # The LLM does not know today's date: when the rules read a day's name, its
    # offset is a guess. Otherwise a nonsense offset is dropped.
    if signals.weekday is not None or llm_day is None or not 0 <= llm_day <= MAX_DAY_OFFSET:
        return None
    return llm_day


def _route(state: _State) -> str:
    return END if state.get("understanding") is not None else "redact"


def bounded_message(message: str) -> str:
    """The first MESSAGE_MAX_CHARS, cut at a clause break so no address or phone
    number is cut in half (a half might slip past redaction)."""
    if len(message) <= MESSAGE_MAX_CHARS:
        return message
    head = message[:MESSAGE_MAX_CHARS]
    cut = max(head.rfind(mark) for mark in ",.!?\n\u0964")
    if cut <= 0:
        cut = head.rfind(" ")
    return head[:cut] if cut > 0 else head


def _read_signals(full_message: str, *, brand: str | None = None) -> _Signals:
    message = bounded_message(full_message)
    address = parse_address(message)
    negated = _negates_a_day_or_slot(message)
    relative_day, day_name = day_offset(message), weekday(message)
    two_days = relative_day is not None and day_name is not None
    return _Signals(
        language=detect_language(message),
        # The whole message: linear-time rules, and the legal one.
        opt_out=is_opt_out(full_message),
        # The whole message too: a yes leads to a write, and the cut could hide a "but".
        answer=confirmation(full_message),
        address=address,
        pincode_reply=address is not None and _is_pincode_reply(message, address),
        day_offset=None if negated or two_days else relative_day,
        weekday=None if negated or two_days else day_name,
        two_days=two_days,
        slot=None if negated else slot(message),
        request=local_request(message, brand=brand),
        asks_for_money=reads_as_a_promise(message),
        mentions_a_time=any(read(message) is not None for read in (day_offset, weekday, slot)),
        asks_a_question=asks_a_question(full_message),
    )


def _negates_a_day_or_slot(message: str) -> bool:
    """A negation in a clause that names a day or a time: "not tomorrow evening".
    "I wasn't home, come tomorrow evening" negates something else."""
    return any(
        has_negation(clause)
        and any(read(clause) is not None for read in (day_offset, weekday, slot))
        for clause in clauses(message)
    )


def _is_pincode_reply(message: str, address: AddressParse) -> bool:
    if address.line1 is not None or address.landmark is not None:
        return False
    if address.pincode is None and not address.invalid_pincode:
        return False
    other_words = [word for word in words(message) if not any(ch.isdigit() for ch in word)]
    return len(other_words) <= PINCODE_REPLY_MAX_OTHER_WORDS


def _decide(signals: _Signals) -> Understanding | None:
    def settled(intent: Intent) -> Understanding:
        return Understanding(
            intent=intent,
            source=Source.RULES,
            language=signals.language,
            day_offset=signals.day_offset,
            weekday=signals.weekday,
            slot=signals.slot,
            address=signals.address,
        )

    # Order matters: STOP beats everything (legal), then a bare answer to our question.
    if signals.opt_out:
        return settled(Intent.OPT_OUT)
    if signals.answer is not None:
        return settled(Intent.CONFIRM if signals.answer is Confirmation.YES else Intent.DENY)
    address = signals.address
    full_address = (
        address is not None
        and address.line1 is not None
        and (address.pincode is not None or address.invalid_pincode)
    )
    if full_address or signals.pincode_reply:
        return settled(Intent.ADDRESS_CHANGE)
    names_a_day = signals.day_offset is not None or signals.weekday is not None
    if names_a_day and signals.slot is not None:
        return settled(Intent.RESCHEDULE)
    if address is not None:
        # A pincode-sized number or a landmark, but not a full address: what
        # surrounds it may be the rest of one, so the LLM never sees it.
        return _withheld(signals)
    return None


def _landmark_answer(message: str, signals: _Signals) -> Understanding | None:
    """A short, plain reply to our landmark question: the place itself, nothing else.

    Anything that could mean something more (a day, a request, a question, a "no",
    a phone number, a long sentence) is not taken as the landmark; the read-back
    then shows the customer what we will write before anything is sent.
    """
    landmark = tidy(message).strip().rstrip(_TRAILING_MARKS).strip()
    if (
        not landmark
        or len(landmark) > FREE_TEXT_MAX_LENGTH
        or len(words(landmark)) > LANDMARK_MAX_WORDS
        or not any(character.isalpha() for character in landmark)
        or signals.request is not None
        or signals.asks_for_money
        or signals.mentions_a_time
        or signals.asks_a_question
        or has_negation(landmark)
        or PHONE_NUMBER.search(landmark) is not None
    ):
        return None
    return Understanding(
        intent=Intent.ADDRESS_CHANGE,
        source=Source.RULES,
        language=signals.language,
        address=AddressParse(landmark=landmark),
    )


def _settled_request(signals: _Signals, message: str) -> Understanding | None:
    """A clear request, once no address sign and no address question are in play."""
    request = signals.request
    if request is None or signals.asks_for_money:
        return None
    # "I don't want it today" is more likely a reschedule than a return, and an insult
    # beside a time still asks for a delivery: never end that conversation here.
    if request in (Request.RETURN, Request.ABUSE) and signals.mentions_a_time:
        return None
    return Understanding(
        intent=_REQUEST_INTENT[request],
        source=Source.RULES,
        language=signals.language,
        firm_refusal=request is Request.RETURN and _is_firm_refusal(message, signals),
    )


def _is_firm_refusal(message: str, signals: _Signals) -> bool:
    """The same gates as a yes (R-15): the whole message, never cut, and no question.
    Also short, with no hedge or "but" ("…but let me check with my brother"), and
    nothing but a refusal: "no, I never asked you to return it" is none."""
    return (
        len(message) <= MESSAGE_MAX_CHARS
        and not signals.asks_a_question
        and len(words(message)) <= FIRM_REFUSAL_MAX_WORDS
        and not is_hedged(message)
        and is_plain_refusal(message)
    )


def _withhold_for_address(message: str, redacted: str) -> bool:
    """An address may be in the message: the redactor's wider net found a sign the
    parser did not (the words around it may be the rest of that address), or the
    customer talks about an address (it may hold one no pattern knows). Checked on
    the whole text: the LLM's cut must not hide a late address."""
    if any(placeholder in redacted for placeholder in (ADDRESS, LANDMARK, PINCODE)):
        return True
    return talks_about_an_address(message)


_REQUEST_INTENT = {
    Request.PAY_ONLINE: Intent.PAY_ONLINE,
    Request.RETURN: Intent.RETURN_ORDER,
    Request.ABUSE: Intent.ABUSE,
}


def _withheld(signals: _Signals) -> Understanding:
    return Understanding(
        intent=Intent.ADDRESS_CHANGE,
        source=Source.WITHHELD,
        language=signals.language,
        day_offset=signals.day_offset,
        weekday=signals.weekday,
        slot=signals.slot,
        address=signals.address,
    )


def _not_sent(signals: _Signals) -> Understanding:
    return _fallback(signals).model_copy(update={"source": Source.WITHHELD})


def _fallback(signals: _Signals) -> Understanding:
    return Understanding(
        intent=Intent.UNCLEAR,
        source=Source.FALLBACK,
        language=signals.language,
        day_offset=signals.day_offset,
        weekday=signals.weekday,
        slot=signals.slot,
        address=signals.address,
    )
