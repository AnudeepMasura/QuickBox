"""Opening language (A9) and the fixed outreach messages: no LLM involved."""

import re

import pytest

from app.models.enums import Language, ReasonCode
from app.security.promises import reads_as_a_promise
from app.services.outreach_templates import opener, opening_language, reminder
from app.workflows.brand_policy import Tone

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


# ---------- Phase 20: the brand's tone and languages ----------

FRIENDLY_EN = "Hi Asha, this is Dellivery about your Test Brand order. "


def test_the_friendly_tone_is_the_wording_we_always_sent() -> None:
    assert opener(Language.EN, ReasonCode.ADDRESS_ISSUE, name="Asha", brand="Test Brand") == (
        opener(
            Language.EN,
            ReasonCode.ADDRESS_ISSUE,
            name="Asha",
            brand="Test Brand",
            tone=Tone.FRIENDLY,
        )
    )
    assert opener(
        Language.EN, ReasonCode.ADDRESS_ISSUE, name="Asha", brand="Test Brand"
    ).startswith(FRIENDLY_EN)


@pytest.mark.parametrize("language", list(Language))
def test_a_formal_tone_changes_only_the_greeting(language: Language) -> None:
    def both(tone: Tone) -> tuple[str, str]:
        return (
            opener(language, ReasonCode.COD_NOT_READY, name="Asha", brand="B", tone=tone),
            reminder(language, name="Asha", brand="B", tone=tone),
        )

    friendly, formal = both(Tone.FRIENDLY), both(Tone.FORMAL)

    for friendly_text, formal_text in zip(friendly, formal, strict=True):
        assert formal_text != friendly_text
        # Everything after the greeting's comma is the same reviewed text.
        assert formal_text.split(",", 1)[1] == friendly_text.split(",", 1)[1]
        assert "Asha" in formal_text and "STOP" in formal_text
        assert not reads_as_a_promise(formal_text)
        assert bool(DEVANAGARI.search(formal_text)) is (language is Language.HI)
        assert bool(TAMIL.search(formal_text)) is (language is Language.TA)


def test_braces_in_a_name_stay_text_in_the_formal_greeting() -> None:
    text = opener(
        Language.EN, ReasonCode.ADDRESS_ISSUE, name="{brand}", brand="B", tone=Tone.FORMAL
    )

    assert text.startswith("Dear {brand},")


def test_the_opener_uses_a_language_the_brand_offers() -> None:
    offered = frozenset({Language.EN, Language.HI})

    assert opening_language(None, "Chennai", offered=offered) is Language.EN  # Tamil city
    assert opening_language(Language.HI, "Chennai", offered=offered) is Language.HI
    assert opening_language(Language.TA, "Pune", offered=frozenset({Language.HI})) is Language.HI
