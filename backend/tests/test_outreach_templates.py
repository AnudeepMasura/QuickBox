"""Opening language (A9) and the fixed outreach messages: no LLM involved."""

import re

import pytest

from app.models.enums import Language, ReasonCode
from app.services.outreach_templates import opener, opening_language, reminder

DEVANAGARI = re.compile(r"[\u0900-\u097F]")
TAMIL = re.compile(r"[\u0B80-\u0BFF]")
# R-21 / K4: never promise money back, discounts or free delivery. A light check
# here; the real output guard comes in Phase 7.
PROMISE_WORDS = ("refund", "discount", "free", "रिफंड", "छूट", "मुफ्त", "இலவச", "தள்ளுபடி")


@pytest.mark.parametrize(
    ("city", "expected"),
    [
        ("Delhi", Language.HI),
        ("Jaipur", Language.HI),
        ("Lucknow", Language.HI),
        ("Mumbai", Language.HI),
        ("Patna", Language.HI),
        ("Chennai", Language.TA),
        ("Coimbatore", Language.TA),
        ("Bengaluru", Language.EN),
        ("Hyderabad", Language.EN),
        ("Pune", Language.EN),
        ("  chennai ", Language.TA),
        ("Atlantis", Language.EN),
    ],
)
def test_a_missing_language_defaults_from_the_city(city: str, expected: Language) -> None:
    assert opening_language(None, city) is expected


def test_the_customers_own_language_wins_over_the_city() -> None:
    assert opening_language(Language.HINGLISH, "Chennai") is Language.HINGLISH


@pytest.mark.parametrize("language", list(Language))
@pytest.mark.parametrize("reason", list(ReasonCode))
def test_every_language_and_reason_has_a_complete_opener(
    language: Language, reason: ReasonCode
) -> None:
    text = opener(language, reason, name="Asha", brand="Test Brand")

    assert "Asha" in text
    assert "Test Brand" in text
    assert "STOP" in text  # every first message says how to opt out
    assert "{" not in text


@pytest.mark.parametrize("language", list(Language))
def test_every_language_has_a_complete_reminder(language: Language) -> None:
    text = reminder(language, name="Asha", brand="Test Brand")

    assert ("Asha" in text, "Test Brand" in text, "STOP" in text) == (True, True, True)
    assert "{" not in text


def test_braces_in_customer_data_are_kept_as_text() -> None:
    text = opener(Language.EN, ReasonCode.ADDRESS_ISSUE, name="{name}", brand="{0}")

    assert ("{name}" in text, "{0}" in text) == (True, True)


@pytest.mark.parametrize("language", list(Language))
def test_messages_are_in_the_languages_own_script(language: Language) -> None:
    text = opener(language, ReasonCode.COD_NOT_READY, name="A", brand="B") + reminder(
        language, name="A", brand="B"
    )

    assert bool(DEVANAGARI.search(text)) is (language is Language.HI)
    assert bool(TAMIL.search(text)) is (language is Language.TA)


@pytest.mark.parametrize("language", list(Language))
def test_no_message_promises_money_or_free_delivery(language: Language) -> None:
    texts = [opener(language, r, name="A", brand="B") for r in ReasonCode]
    texts.append(reminder(language, name="A", brand="B"))

    for text in texts:
        assert not [w for w in PROMISE_WORDS if w in text.lower()]
