"""Deterministic understanding: language, STOP, yes/no, negation. No LLM involved."""

import time

import pytest

from app.models.enums import Language
from app.nlu.confirmation import Confirmation, confirmation
from app.nlu.language import detect_language
from app.nlu.negation import has_negation
from app.nlu.opt_out import is_opt_out
from app.nlu.text import tidy

# ---------- language (R-02: reply in the customer's language and script) ----------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Sorry I missed the call. Please come tomorrow evening.", Language.EN),
        ("Can I pay online instead?", Language.EN),
        ("Please do it tomorrow", Language.EN),  # "do" is English too
        ("Haan sahi hai", Language.HINGLISH),
        ("Cash nahi tha. Online pay kar sakta hoon kya?", Language.HINGLISH),
        ("Sorry, 560001 hai", Language.HINGLISH),
        ("हाँ, सही है", Language.HI),
        ("आज मैच कौन जीता?", Language.HI),
        ("ஆம், சரி", Language.TA),
        # Addresses are written in English inside Hindi / Tamil sentences.
        ("पता गलत है। Flat 101, Lake View Apartments, Sector 21, पिनकोड 560001", Language.HI),
        ("முகவரி தவறு. Flat 101, Lake View Apartments, பின்கோடு 560001", Language.TA),
    ],
)
def test_the_language_comes_from_the_script_and_hinglish_words(
    text: str, expected: Language
) -> None:
    assert detect_language(text) is expected


@pytest.mark.parametrize("text", ["560001", "!!", "", "  "])
def test_a_message_without_letters_has_no_language(text: str) -> None:
    assert detect_language(text) is None


# ---------- STOP (R-20) ----------


@pytest.mark.parametrize(
    "text",
    [
        "STOP",
        "stop",
        " Stop. ",
        "STOP!",
        "unsubscribe",
        "stop bhejna band karo",
        "Messages band karo",
        "please stop sending me messages",
        "don't message me again",
        "do not contact me",
        "मैसेज मत भेजो",
        "मैसेज बंद करो",
        "செய்திகளை நிறுத்துங்கள்",
        # A clause of its own counts, wherever it sits in the message.
        "Deliver to Flat 9, Rose Villa, 799034. Actually, STOP.",
        "Theek hai. STOP",
        "Unsubscribe!\nThanks",
    ],
)
def test_opt_out_requests_are_recognised(text: str) -> None:
    assert is_opt_out(text)


@pytest.mark.parametrize(
    "text",
    [
        # Abuse that happens to contain "stop" is not an opt-out (gold: close politely).
        "You people are useless idiots, stop wasting my time",
        "Pagal ho kya, baar baar message kyun",
        "Phone band tha, kal bhej do",  # "band" = switched off
        "Please stop by tomorrow evening",
        # "stop" inside a longer clause is not a clause of its own.
        "Can you stop at the gate, not the door",
        "Yes, correct",
        "",
    ],
)
def test_other_messages_are_not_opt_outs(text: str) -> None:
    assert not is_opt_out(text)


# ---------- yes / no (R-15: an explicit yes before any write) ----------


@pytest.mark.parametrize(
    "text",
    [
        "Yes, correct",
        "yes",
        "Yes.",
        "Haan sahi hai",
        "haan",
        "ha ji",
        "हाँ, सही है",
        "ஆம், சரி",
        "ok",
        "Correct",
    ],
)
def test_a_plain_yes_is_a_confirmation(text: str) -> None:
    assert confirmation(text) is Confirmation.YES


@pytest.mark.parametrize(
    "text", ["No", "no, wrong", "Nahi", "galat hai", "नहीं", "இல்லை", "not correct"]
)
def test_a_plain_no_is_a_denial(text: str) -> None:
    assert confirmation(text) is Confirmation.NO


@pytest.mark.parametrize(
    "text",
    [
        # These start with "yes" but ask for something: not a confirmation.
        "Yes I want it. tomorrow morning works",
        "Haan chahiye. kal subah mein aa jao bhaiya",
        "हाँ चाहिए, कल सुबह में आ जाइए।",
        "No, I never ordered this. Cancel it.",
        "Yes but change the address",
        "",
    ],
)
def test_a_yes_or_no_with_more_to_say_is_not_a_bare_answer(text: str) -> None:
    assert confirmation(text) is None


# ---------- negation (a negated day is never booked on rules alone) ----------


@pytest.mark.parametrize(
    "text",
    [
        "Not tomorrow evening, I am travelling",
        "Don't come tomorrow",
        "I can't take it tomorrow morning",
        "Kal nahi, parso shaam",
        "Main ghar pe nhi tha",
        "Kal mat aana",
        "कल नहीं, परसों शाम",
        "நாளை வேண்டாம்",
        "நாளை முடியாது",
    ],
)
def test_negations(text: str) -> None:
    assert has_negation(text)


@pytest.mark.parametrize(
    "text",
    [
        "Tomorrow evening works",
        "Please note: deliver tomorrow",
        "Nothing else, tomorrow morning is fine",
        "Haan chahiye. kal subah mein aa jao bhaiya",
        "",
    ],
)
def test_no_negation(text: str) -> None:
    assert not has_negation(text)


# ---------- tidy (runs before every pattern over customer text) ----------


def test_tidy_collapses_whitespace_and_keeps_line_breaks() -> None:
    assert tidy("Flat  9 ,\t Rose Villa \n \n  near   City Mall") == (
        "Flat 9 , Rose Villa\nnear City Mall"
    )


def test_tidy_is_linear_on_a_whitespace_flood() -> None:
    started = time.perf_counter()
    tidy("a" + " " * 200_000 + "b")
    assert time.perf_counter() - started < 0.5
