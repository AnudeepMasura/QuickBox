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
        # Phase 12: wordings the pack never used.
        "Pls unsubscribe my number",
        "never message me again",
        "remove my number from your list",
        # Phase 19: missed by the rules on the held-out v2 set.
        "Please remove me from your list",
        "take me off your list",
        "எனக்கு இனி மெசேஜ் வேண்டாம்",  # I don't want messages any more
        "Dobara msg mat karna",
        "aage se contact mat karna",
        "आगे से मेसेज मत भेजना",  # the other common spelling of "message"
        "मुझसे संपर्क मत करो",
        "कृपया मैसेज न करें",
        "bas ab msg mat",  # a whole-word phrase at the very end
        "தயவுசெய்து மெசேஜ் அனுப்பாதே",
        "செய்தி அனுப்புவதை நிறுத்துங்கள்",
        # Phase 13 audit: a clause of "stop" and nothing but softeners, and the
        # everyday "don't send me messages" family. Missing one is a legal breach.
        "STOP STOP",
        "stop stop stop",
        "pls stop",
        "plz stop",
        "stop pls",
        "Stop now",
        "please stop now",
        "just stop it",
        "stop karo",
        "bas stop kar do",
        "dont send me messages",
        "Don't send me any more messages",
        "do not send msgs",
        "no more msgs",
        "no more texts please",
        "dont msg me",
        "Do not msg me again",
        "never msg me",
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
        # The same words, saying something else.
        "मेसेज मिला, कल भेज दो",  # got the message
        "message aaya tha par phone band tha",
        "மெசேஜ் கிடைத்தது, நாளை அனுப்புங்கள்",  # got the message, send it tomorrow
        "Don't send the parcel today, send it tomorrow",
        "You never message before coming, call me next time",
        "Please remove the old address",
        # Phrases match word prefixes: "mat" must not reach into "matlab" (meaning).
        "इस मैसेज मतलब क्या है?",
        "is msg matlab kya hai?",
        # Softeners around "stop" count only when nothing else is in the clause.
        "Stop at the gate now",
        "Stop now and deliver it tomorrow",
        "Delivery stop karo, I will collect it",  # asks to hold the parcel, not the messages
        # "don't send ... messages" only with nothing but small words in between.
        "Don't send the parcel today",
        "Don't send the parcel message me first",
        "No more delays please",
        "Please send messages on WhatsApp",
        "",
    ],
)
def test_other_messages_are_not_opt_outs(text: str) -> None:
    assert not is_opt_out(text)


@pytest.mark.parametrize(
    "text",
    # 25 to 50 times the longest text the rules read (MESSAGE_MAX_CHARS): quadratic work would show.
    ["dont send " * 5_000, "dont send " + "me " * 20_000 + "parcel", "stop " * 20_000 + "x"],
)
def test_the_opt_out_rules_stay_linear_on_a_flood(text: str) -> None:
    started = time.perf_counter()
    is_opt_out(text)
    assert time.perf_counter() - started < 0.5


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
        # Phase 12: a yes with words that only confirm it.
        "Yes, do it",
        "Correct, please proceed",
        "yes that's right",
        "Okay fine, go ahead",
        "हाँ, कर दो",
        "जी हाँ सही है",
        "हाँ जी, बिल्कुल",
        "haan ji kar do",
        "bilkul sahi",
        "sahi hai, kar dijiye",
        "ஆமாம் சரி",
        "சரி செய்யுங்க",
        "ஆமா, சரிதான்",
        # Long, but every word only confirms.
        "haan ji bilkul sahi hai kar dijiye",
        # What may come before the yes itself.
        "That's right",
        "it is correct",
        "ji haan",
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
        # Confirming words around something else, or with no yes in them.
        "Yes, do it tomorrow",
        "ok but not today",
        "haan kar do, par kal",
        "haan nahi",
        "do it",
        "kar do",
        "Yes, go ahead and send it back",
        "சரி, நாளைக்கு செய்யுங்க",  # okay, do it tomorrow
        "right turn after the temple",
    ],
)
def test_a_yes_or_no_with_more_to_say_is_not_a_bare_answer(text: str) -> None:
    assert confirmation(text) is None


@pytest.mark.parametrize(
    "text",
    [
        # Asked back, with or without a question mark: never an explicit yes (R-15).
        "Is that right?",
        "is it correct",
        "Is that ok?",
        "is it confirmed?",
        "Do it right?",
        "सही है?",
        "sahi hai?",
        "சரி?",
        "Correct?",
        "ok?",
        "yes?",
        "Yes\uff1f",  # a full-width question mark
    ],
)
def test_a_question_is_never_a_yes(text: str) -> None:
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
