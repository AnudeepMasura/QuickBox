"""Opening language (A9) and the fixed outreach messages: no LLM involved."""

import re

import pytest

from app.models.enums import Language, ReasonCode
from app.security.promises import reads_as_a_promise
from app.services.outreach_templates import opener, opening_language, reminder

DEVANAGARI = re.compile(r"[\u0900-\u097F]")
TAMIL = re.compile(r"[\u0B80-\u0BFF]")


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

    # R-21 / K4, with the send path's own check: a template that tripped it would
    # hand every case to the desk instead of messaging the customer.
    assert not [text for text in texts if reads_as_a_promise(text)]
