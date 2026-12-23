"""The understanding agent: rules first, then the LLM on redacted text. Made-up data."""

import pytest

from app.agents.understanding import (
    LLM_MESSAGE_MAX_CHARS,
    Intent,
    MessageContext,
    Source,
    UnderstandingAgent,
    read_locally,
)
from app.integrations.llm import LlmRejected, LlmUnavailable
from app.integrations.tms.schemas import Slot
from app.models.enums import Language
from tests.llm_fakes import FAKE_MODEL, FAKE_USAGE, FakeLlm

pytestmark = pytest.mark.anyio

# ---------- settled by the rules: no LLM call ----------


@pytest.mark.parametrize(
    ("message", "intent"),
    [
        ("STOP", Intent.OPT_OUT),
        ("stop bhejna band karo", Intent.OPT_OUT),
        ("Haan sahi hai", Intent.CONFIRM),
        ("ஆம், சரி", Intent.CONFIRM),
        ("Nahi", Intent.DENY),
    ],
)
async def test_rules_settle_stop_and_bare_answers(message: str, intent: Intent) -> None:
    llm = FakeLlm()

    understanding = await UnderstandingAgent(llm).understand(message)

    assert (understanding.intent, understanding.source) == (intent, Source.RULES)
    assert llm.calls == []


async def test_stop_wins_over_everything_else() -> None:
    # Legal: a customer who says STOP is never messaged again, whatever else they said.
    understanding = await UnderstandingAgent(FakeLlm()).understand(
        "Deliver tomorrow evening to Flat 9, Rose Villa, 799034. STOP"
    )

    assert understanding.intent is Intent.OPT_OUT


async def test_rules_settle_an_address_and_it_never_reaches_the_llm() -> None:
    llm = FakeLlm()

    understanding = await UnderstandingAgent(llm).understand(
        "Address galat hai. Plot 7, Green Colony, Ram Mandir ke paas, pincode 799010"
    )

    assert understanding.intent is Intent.ADDRESS_CHANGE
    assert understanding.address is not None
    assert (understanding.address.line1, understanding.address.pincode) == (
        "Plot 7, Green Colony",
        "799010",
    )
    assert understanding.language is Language.HINGLISH
    assert llm.calls == []


@pytest.mark.parametrize(
    "message", ["Sorry, it is 411038", "Sorry, 411038 hai", "மன்னிக்கவும், 411038"]
)
async def test_a_short_pincode_reply_is_an_address_correction(message: str) -> None:
    understanding = await UnderstandingAgent(FakeLlm()).understand(message)

    assert understanding.intent is Intent.ADDRESS_CHANGE
    assert understanding.address is not None
    assert understanding.address.pincode == "411038"


async def test_a_bad_pincode_is_still_an_address_change_with_the_pincode_flagged() -> None:
    understanding = await UnderstandingAgent(FakeLlm()).understand(
        "Flat 9, Rose Villa, near Metro Station, pincode 56003"
    )

    assert understanding.intent is Intent.ADDRESS_CHANGE
    assert understanding.address is not None
    assert understanding.address.invalid_pincode


@pytest.mark.parametrize(
    ("message", "day", "time_slot"),
    [
        ("Yes I want it. tomorrow morning works", 1, Slot.MORNING),
        ("Haan chahiye. kal subah mein aa jao bhaiya", 1, Slot.MORNING),
        ("परसों शाम को आइए", 2, Slot.EVENING),
        # The negation is about the past, in another clause: "I wasn't home".
        ("Main ghar pe nahi tha, parso subah theek hai", 2, Slot.MORNING),
        ("I was not at home. Tomorrow afternoon please", 1, Slot.AFTERNOON),
    ],
)
async def test_rules_settle_a_day_and_slot(message: str, day: int, time_slot: Slot) -> None:
    llm = FakeLlm()

    understanding = await UnderstandingAgent(llm).understand(message)

    assert understanding.intent is Intent.RESCHEDULE
    assert (understanding.day_offset, understanding.slot) == (day, time_slot)
    assert understanding.source is Source.RULES
    assert llm.calls == []


def test_read_locally_leaves_the_rest_to_the_llm() -> None:
    assert read_locally("Cash nahi tha. Online pay kar sakta hoon kya?") is None
    # A day alone is not a booking.
    assert read_locally("Aaj match kaun jeeta?") is None
    # A longer sentence around a 6-digit number is not a pincode reply.
    assert read_locally("My order 123456 has not arrived yet") is None


# ---------- the LLM, on redacted text ----------


async def test_the_llm_decides_what_the_rules_cannot() -> None:
    llm = FakeLlm({"intent": "pay_online"})

    understanding = await UnderstandingAgent(llm).understand(
        "Cash nahi tha. Online pay kar sakta hoon kya?"
    )

    assert understanding.intent is Intent.PAY_ONLINE
    assert understanding.source is Source.LLM
    assert understanding.usage == FAKE_USAGE
    assert understanding.model == FAKE_MODEL
    assert understanding.prompt_version
    assert understanding.language is Language.HINGLISH
    (call,) = llm.calls
    assert "Online pay kar sakta hoon kya?" in call.prompt


async def test_no_private_data_reaches_the_llm() -> None:
    llm = FakeLlm({"intent": "address_change"})
    context = MessageContext(customer_name="Ravi Kumar", identifiers=("DLV1234567",))

    await UnderstandingAgent(llm).understand(
        "Ravi here, about DLV1234567. Deliver to Flat 304, Sunrise Apartments, Sector 21. "
        "Call 98765 43210 or mail ravi.k@example.com",
        context=context,
    )

    (call,) = llm.calls
    sent = call.instructions + call.prompt
    for private in ("Ravi", "DLV1234567", "304", "Sunrise", "Sector 21", "98765", "example.com"):
        assert private not in sent


async def test_a_negated_day_is_left_to_the_llm() -> None:
    # The rules see "tomorrow" and "evening"; the customer said the opposite.
    llm = FakeLlm({"intent": "reschedule", "day_offset": 2, "slot": "morning"})

    understanding = await UnderstandingAgent(llm).understand(
        "Not tomorrow evening, I am travelling. Day after morning is fine"
    )

    assert understanding.source is Source.LLM
    assert (understanding.day_offset, understanding.slot) == (2, Slot.MORNING)


async def test_the_rules_day_and_slot_win_over_the_llms() -> None:
    # A day without a slot is no fast path. The day the rules read is certain; the slot is not.
    llm = FakeLlm({"intent": "reschedule", "day_offset": 2, "slot": "evening"})

    understanding = await UnderstandingAgent(llm).understand("Kal aa jao please, I was busy")

    assert understanding.intent is Intent.RESCHEDULE
    assert (understanding.day_offset, understanding.slot) == (1, Slot.EVENING)


@pytest.mark.parametrize("day_offset", [-1, 4, 30])
async def test_a_day_outside_the_booking_window_is_dropped(day_offset: int) -> None:
    llm = FakeLlm({"intent": "reschedule", "day_offset": day_offset, "slot": "evening"})

    understanding = await UnderstandingAgent(llm).understand("Next week some evening")

    assert understanding.intent is Intent.RESCHEDULE
    assert understanding.day_offset is None
    assert understanding.slot is Slot.EVENING


async def test_a_long_message_is_cut_before_it_reaches_the_llm() -> None:
    llm = FakeLlm({"intent": "unclear"})

    await UnderstandingAgent(llm).understand("blah " * 1000)

    (call,) = llm.calls
    assert call.prompt.count("blah") <= LLM_MESSAGE_MAX_CHARS // len("blah ") + 1


# ---------- without an LLM ----------


@pytest.mark.parametrize(
    "failure", [LlmUnavailable("down", status=503), LlmRejected("bad key", status=401)]
)
async def test_an_llm_failure_leaves_the_message_unclear(failure: Exception) -> None:
    understanding = await UnderstandingAgent(FakeLlm(failure)).understand(
        "Cash nahi tha. Online pay kar sakta hoon kya?"
    )

    assert (understanding.intent, understanding.source) == (Intent.UNCLEAR, Source.FALLBACK)
    assert understanding.usage is None


async def test_without_an_llm_the_rules_still_work() -> None:
    agent = UnderstandingAgent(None)

    assert (await agent.understand("STOP")).intent is Intent.OPT_OUT
    unclear = await agent.understand("Cash nahi tha. Online pay kar sakta hoon kya?")
    assert (unclear.intent, unclear.source) == (Intent.UNCLEAR, Source.FALLBACK)


async def test_an_empty_message_is_unclear_without_asking_the_llm() -> None:
    llm = FakeLlm()

    understanding = await UnderstandingAgent(llm).understand("   ")

    assert understanding.intent is Intent.UNCLEAR
    assert llm.calls == []


def test_the_context_hides_its_values() -> None:
    context = MessageContext(customer_name="Ravi Kumar", identifiers=("DLV1234567",))

    assert "Ravi" not in repr(context)
    assert "DLV1234567" not in repr(context)
