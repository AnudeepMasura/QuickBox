"""Bot replies: fixed templates in four languages (R-02), never a promise (R-21, K4)."""

import re
from datetime import date

import pytest

from app.integrations.tms.schemas import Slot
from app.models.enums import Language, TmsActionType
from app.security.promises import reads_as_a_promise
from app.workflows.replies import Reply, render
from app.workflows.state import Draft

WEDNESDAY = date(2026, 12, 23)
THURSDAY = date(2026, 12, 24)
# Synthetic values.
BRAND = "Test Brand"
OPS_CONTACT = "the Test ops desk"
FULL_DRAFT = Draft(
    action=TmsActionType.REATTEMPT,
    date=THURSDAY,
    slot=Slot.EVENING,
    line1="Flat 9, Rose Villa",
    landmark="City Mall",
    pincode="799034",
)
DEVANAGARI = re.compile(r"[\u0900-\u097f]")
TAMIL = re.compile(r"[\u0b80-\u0bff]")


def say(
    language: Language, *replies: Reply, draft: Draft = FULL_DRAFT, today: date = WEDNESDAY
) -> str:
    return render(replies, language, topic=draft, today=today, brand=BRAND, ops_contact=OPS_CONTACT)


@pytest.mark.parametrize("language", list(Language))
@pytest.mark.parametrize("reply", list(Reply))
def test_every_reply_exists_in_every_language_with_every_field_filled(
    reply: Reply, language: Language
) -> None:
    text = say(language, reply)

    assert text.strip()
    assert "{" not in text and "}" not in text


@pytest.mark.parametrize("language", list(Language))
@pytest.mark.parametrize("reply", list(Reply))
def test_no_reply_promises_money_back_a_discount_or_free_delivery(
    reply: Reply, language: Language
) -> None:
    # The send path's own check (K4): NO_PROMISE itself must decline without tripping it.
    assert not reads_as_a_promise(say(language, reply))


@pytest.mark.parametrize("language", list(Language))
@pytest.mark.parametrize("reply", list(Reply))
def test_no_reply_carries_a_link_of_its_own(reply: Reply, language: Language) -> None:
    # Phase 18 (R-13): the payment link is the TMS's; it sends it after the prepaid
    # switch (docs/03). The bot never makes or passes on a link.
    text = say(language, reply).casefold()

    assert not any(sign in text for sign in ("http", "://", "www."))


@pytest.mark.parametrize("reply", list(Reply))
def test_each_language_is_written_in_its_own_script(reply: Reply) -> None:
    assert DEVANAGARI.search(say(Language.HI, reply))
    assert TAMIL.search(say(Language.TA, reply))
    for language in (Language.EN, Language.HINGLISH):
        text = say(language, reply)
        assert not DEVANAGARI.search(text)
        assert not TAMIL.search(text)


@pytest.mark.parametrize(
    ("language", "day", "slot"),
    [
        (Language.EN, "Thursday 24 December", "evening"),
        (Language.HI, "गुरुवार 24 दिसंबर", "शाम"),
        (Language.HINGLISH, "Guruvaar 24 December", "shaam"),
        (Language.TA, "வியாழன் 24 டிசம்பர்", "மாலை"),
    ],
)
def test_the_read_back_names_the_day_and_slot_in_the_customers_language(
    language: Language, day: str, slot: str
) -> None:
    text = say(language, Reply.CONFIRM_REATTEMPT)

    assert day in text
    assert slot in text


@pytest.mark.parametrize("language", list(Language))
def test_the_address_read_back_shows_every_part(language: Language) -> None:
    text = say(language, Reply.CONFIRM_ADDRESS)

    for part in ("Flat 9, Rose Villa", "City Mall", "799034"):
        assert part in text


def test_an_address_read_back_without_a_landmark_does_not_mention_one() -> None:
    draft = Draft(action=TmsActionType.ADDRESS_UPDATE, line1="Flat 9", pincode="799034")

    text = say(Language.EN, Reply.CONFIRM_ADDRESS, draft=draft)

    assert "near" not in text


def test_the_days_on_offer_are_the_bookable_days_after_today() -> None:
    wednesday = say(Language.EN, Reply.ASK_DAY)
    thursday = say(Language.EN, Reply.ASK_DAY, today=THURSDAY)

    assert "Thursday 24 December, Friday 25 December or Saturday 26 December" in wednesday
    assert "Wednesday" not in wednesday
    # From Thursday, three days ahead is a Sunday: never offered.
    assert "Friday 25 December or Saturday 26 December" in thursday
    assert "Sunday" not in thursday


def test_several_replies_become_one_message() -> None:
    joined = say(Language.EN, Reply.CLARIFY, Reply.ASK_NEXT)

    assert joined == f"{say(Language.EN, Reply.CLARIFY)} {say(Language.EN, Reply.ASK_NEXT)}"


def test_customer_text_with_braces_stays_text() -> None:
    draft = Draft(action=TmsActionType.ADDRESS_UPDATE, line1="Flat {9}", pincode="799034")

    assert "Flat {9}" in say(Language.EN, Reply.CONFIRM_ADDRESS, draft=draft)
