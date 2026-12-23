"""Redaction of customer messages before they reach an LLM.

Legal requirement: no customer phone numbers or addresses in third-party AI
logs. The LLM only needs to know *what* the customer wants, so everything
personal becomes a placeholder. The rules err towards removing too much: a
lost word costs a little accuracy, a leaked address breaks the law.

Order matters: e-mails and UPI ids go first (one may hold a phone number or the
name), then phone numbers (their digit groups look like pincodes), then the parsed
address, then wider nets for what the parser could not see.
"""

import re
from collections.abc import Iterable

from app.nlu.address import (
    LINE1_SEPARATOR,
    NOT_AFTER_ABBREVIATION,
    has_landmark_cue,
    parse_address,
)
from app.nlu.text import PHONE_DIGITS, PHONE_NUMBER, has_phrase, normalize, tidy

PHONE = "[PHONE]"
ADDRESS = "[ADDRESS]"
LANDMARK = "[LANDMARK]"
PINCODE = "[PINCODE]"
EMAIL = "[EMAIL]"
UPI_ID = "[UPI_ID]"
NAME = "[NAME]"
IDENTIFIER = "[ID]"
NUMBER = "[NUMBER]"

# Name parts shorter than this ("Al", "Om") also occur inside ordinary words.
NAME_PART_MIN_LENGTH = 3

_OUR_PLACEHOLDERS = (PHONE, ADDRESS, LANDMARK, PINCODE, EMAIL, UPI_ID, NAME, IDENTIFIER, NUMBER)
_PLACEHOLDER = re.compile("|".join(re.escape(p) for p in _OUR_PLACEHOLDERS))
# A customer's square bracket becomes a round one, so only our exact placeholders
# keep theirs (they stay, so that redacting twice changes nothing more).
_PLACEHOLDER_OR_BRACKET = re.compile(rf"{_PLACEHOLDER.pattern}|[\[\]]")
_ROUND_BRACKET = {"[": "(", "]": ")"}

# handle@provider (an e-mail when the provider part has a dot, else a UPI id such as
# "name@okaxis") or a phone number, in ONE pass: either can hold or end inside the
# other ("rk-9876543210@okaxis", "98 76 54 32 10@ybl", "me@98 76 54 32 10"), so two
# passes in either order split one of them. The regex takes the whole token from its
# leftmost start. No length limit: customers ignore RFC limits, and a limit lets a
# long handle through. Linear: lookbehinds let a match start only where a run starts,
# and a failed handle on a long digit run is followed by a phone match over all of it.
_HANDLE_LOCAL = rf"(?:(?<!\w){PHONE_DIGITS}|(?<![\w.+-])[\w.+-]+)"
_HANDLE_PROVIDER = rf"(?:{PHONE_DIGITS}(?![\w.])|[\w-]+(?:\.[\w-]+)*)"
_PHONE_OR_HANDLE = re.compile(rf"{_HANDLE_LOCAL}@{_HANDLE_PROVIDER}|{PHONE_NUMBER.pattern}")
# House numbers: "B-14", "#42", "12/4". A date written 12/4 also matches; it is
# withheld from the LLM too (fail closed), and the customer's read-back corrects it.
# Spaces were collapsed by tidy(), so " ?" is enough around the slash.
_HOUSE_NUMBER = re.compile(
    r"(?<!\w)(?:[A-Za-z]{1,3}-\d{1,5}|#\s?\d{1,5}|\d{1,5} ?/ ?\d{1,5})(?!\w)"
)
# 5 to 7 digits (a pincode, or one mistyped by a digit), even glued to letters or a
# hyphen ("Nashik-411038", "pincode4110388"). Known ids were replaced before this.
_PINCODE_LIKE = re.compile(r"(?<!\d)(?:\d{3} \d{3}|\d{5,7})(?!\d)")
# House numbers, amounts, ids: none of them help the LLM understand the request.
_LONG_NUMBER = re.compile(r"\d{3,}")
# Sentence and clause breaks; the delimiters are kept when splitting. An
# abbreviation's full stop ("Opp. City Mall") is not one.
_CLAUSE_BREAK = re.compile(rf"([,\n!?\u0964]|{NOT_AFTER_ABBREVIATION}\.(?=\s|$))", re.IGNORECASE)

# Words that only occur in addresses: the clause holding one is removed whole.
_LOCALITY_WORDS = (
    "nagar",
    "colony",
    "apartment",
    "apts",
    "society",
    "enclave",
    "vihar",
    "layout",
    "residency",
    "villa",
    "mohalla",
    "gali",
    "chowk",
    "sector",
    "नगर",
    "कॉलोनी",
    "अपार्टमेंट",
    "सोसाइटी",
    "मोहल्ला",
    "गली",
    "मार्ग",
    "चौक",
    "विहार",
    "सेक्टर",
    "நகர்",
    "தெரு",
    "சாலை",
    "வீதி",
    "காலனி",
    "குடியிருப்பு",
    "அபார்ட்மெண்ட்",
)
# One-word localities end in these ("Tulsinagar", "Ramapuram"); the word must
# be longer than the suffix, so Hindi "pura" (whole) alone is not one.
_LOCALITY_SUFFIXES = (
    "nagar",
    "pura",
    "puram",
    "halli",
    "palya",
    "ganj",
    "bagh",
    "wadi",
    "gudi",
    "नगर",
    "गंज",
    "நகர்",
    "புரம்",
)
# A street word right after a name is a street: "Church Street", "Shanti Marg".
# After these words it is ordinary speech: "on the road", "main road pe".
_STREET_WORDS = frozenset({"road", "rd", "street", "marg", "lane", "avenue", "रोड", "मार्ग"})
_NOT_A_NAME = frozenset(
    {"the", "a", "an", "on", "this", "that", "my", "your", "our", "main", "same", "wrong"}
    | {"of", "at", "to", "in", "ki", "ka", "ke", "pe", "par", "की", "का", "के", "पर"}
)
# Words that are an address only next to a number: "Flat 9", but not "the road".
_STRUCTURE_WORDS = (
    "house",
    "h no",
    "hno",
    "flat",
    "plot",
    "floor",
    "block",
    "tower",
    "wing",
    "building",
    "road",
    "rd",
    "street",
    "lane",
    "cross",
    "phase",
    "stage",
    "door",
    "मकान",
    "फ्लैट",
    "रोड",
    "ब्लॉक",
    "வீடு",
)


def redact(text: str, *, names: Iterable[str] = (), identifiers: Iterable[str] = ()) -> str:
    """`names`: the customer's name as the TMS has it. `identifiers`: AWB, NDR id."""
    text = _PLACEHOLDER_OR_BRACKET.sub(_round_bracket, tidy(text))
    # First of all: a handle may hold the name ("rk.sharma@okaxis") and must go whole.
    text = _PHONE_OR_HANDLE.sub(_phone_or_handle_placeholder, text)

    parsed = parse_address(text)
    if parsed is not None:
        if parsed.landmark:
            text = _replace_whole(text, [parsed.landmark], LANDMARK)
        if parsed.line1:
            text = _replace_whole(text, parsed.line1.split(LINE1_SEPARATOR), ADDRESS)

    text = _replace_whole(text, identifiers, IDENTIFIER)
    text = _replace_whole(text, _name_variants(names), NAME)
    text = _redact_address_clauses(text)
    text = _PINCODE_LIKE.sub(PINCODE, text)
    return _LONG_NUMBER.sub(NUMBER, text)


def _round_bracket(match: re.Match[str]) -> str:
    return _ROUND_BRACKET.get(match.group(), match.group())


def _phone_or_handle_placeholder(match: re.Match[str]) -> str:
    _, at, provider = match.group().partition("@")
    if not at:
        return PHONE
    return EMAIL if "." in provider else UPI_ID


def _name_variants(names: Iterable[str]) -> list[str]:
    variants: list[str] = []
    for name in names:
        variants.append(name.strip())
        variants.extend(part for part in name.split() if len(part) >= NAME_PART_MIN_LENGTH)
    return variants


def _replace_whole(text: str, values: Iterable[str], placeholder: str) -> str:
    """Each value as a whole word, any case; longest first so parts of a value
    that also stand alone ("Ravi" in "Ravi Kumar") cannot split it."""
    # tidy(): the message was normalised (NFC), so the values must be too, or a
    # name typed in another Unicode form never matches.
    for value in sorted({tidy(v).strip() for v in values if v.strip()}, key=len, reverse=True):
        pattern = re.compile(rf"(?<!\w){re.escape(value)}(?!\w)", re.IGNORECASE)
        text = pattern.sub(placeholder, text)
    return text


def _redact_address_clauses(text: str) -> str:
    pieces = _CLAUSE_BREAK.split(text)
    for index in range(0, len(pieces), 2):  # odd indexes are the delimiters
        if looks_like_address(pieces[index]):
            lead = pieces[index][: len(pieces[index]) - len(pieces[index].lstrip())]
            pieces[index] = f"{lead}{ADDRESS}"
    return "".join(pieces)


def looks_like_address(clause: str) -> bool:
    # Our own placeholders are not an address: "near [LANDMARK]" is already safe.
    clause = _PLACEHOLDER.sub(" ", clause)
    words = normalize(clause)
    tokens = words.split()
    if any(has_phrase(words, word) for word in _LOCALITY_WORDS):
        return True
    if any(
        token.endswith(suffix) and len(token) > len(suffix)
        for token in tokens
        for suffix in _LOCALITY_SUFFIXES
    ):
        return True
    if any(
        token in _STREET_WORDS and index > 0 and tokens[index - 1] not in _NOT_A_NAME
        for index, token in enumerate(tokens)
    ):
        return True
    if _HOUSE_NUMBER.search(clause) or has_landmark_cue(clause):
        return True
    has_digit = any(ch.isdigit() for ch in clause)
    return has_digit and any(has_phrase(words, word) for word in _STRUCTURE_WORDS)
