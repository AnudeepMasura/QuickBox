"""Redaction of customer messages before they reach an LLM.

Legal requirement: no customer phone numbers or addresses in third-party AI
logs. The LLM only needs to know *what* the customer wants, so everything
personal becomes a placeholder. The rules err towards removing too much: a
lost word costs a little accuracy, a leaked address breaks the law.

Order matters: phone numbers go first (their digit groups look like pincodes),
then every address sign (the parsed address, wider nets for what the parser
could not see, pincode-sized numbers), then e-mails and UPI ids (whole, even
with a phone number, a known id or the name inside), then names. No step removes
an address placeholder an earlier step wrote.
"""

import re
from collections.abc import Iterable, Sequence

from app.nlu.address import (
    LINE1_SEPARATOR,
    NOT_AFTER_ABBREVIATION,
    has_landmark_cue,
    parse_address,
)
from app.nlu.text import PHONE_NUMBER, has_phrase, normalize, tidy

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

# An e-mail or a UPI id: a whole run without spaces or brackets that holds an @
# between two characters. The match is always the whole run, never its tail, so a
# character no pattern knows (a zero-width space, a Hindi vowel sign) cannot leave
# the start of a handle behind. Phone numbers and known ids were replaced before this
# and count as run text ("rk-98765 43210@ybl" is "rk-[PHONE]@ybl" by then: a spaced
# phone number spans words, a handle never does). Every other placeholder ends the
# run, so an address sign glued to a handle survives it ("ravi@okaxis,[ADDRESS]").
# Linear: a match starts only where a run starts, never after a [PHONE] or an [ID].
_RUN_PLACEHOLDERS = (PHONE, IDENTIFIER)
_RUN_PLACEHOLDER = "|".join(re.escape(p) for p in _RUN_PLACEHOLDERS)
_RUN_START = r"(?<![^\s\[\]])" + "".join(rf"(?<!{re.escape(p)})" for p in _RUN_PLACEHOLDERS)
_HANDLE_UNIT = rf"(?:{_RUN_PLACEHOLDER}|[^\s\[\]])"
_HANDLE_EDGE = rf"(?:{_RUN_PLACEHOLDER}|[^\s@\[\]])"
_HANDLE = re.compile(rf"{_RUN_START}{_HANDLE_UNIT}*{_HANDLE_EDGE}@{_HANDLE_EDGE}{_HANDLE_UNIT}*")
# Sentence punctuation after a handle is not part of its provider ("ravi@okaxis.").
_TRAILING_PUNCTUATION = ".,;:!?)\"'"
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
    customer_names = tuple(names)
    name_variants = _name_variants(customer_names)
    # Only a full name of two or more words is no address sign ("Ravi Nagar": "Nagar"
    # is also a surname). A part of it may be a locality ("Champak Nagar"), so a part
    # alone still counts, and a single-word name too (fail closed).
    full_names = [name for name in customer_names if len(name.split()) > 1]
    text = _PLACEHOLDER_OR_BRACKET.sub(_round_bracket, tidy(text))
    text = PHONE_NUMBER.sub(PHONE, text)
    text = _replace_whole(text, identifiers, IDENTIFIER)

    # Every address sign becomes a placeholder before any handle is touched, and no
    # later step removes a placeholder: a handle pattern that reads too much can
    # then only swallow words, never the sign that makes the agent withhold.
    parsed = parse_address(text)
    if parsed is not None:
        if parsed.landmark:
            text = _replace_whole(text, [parsed.landmark], LANDMARK)
        if parsed.line1:
            text = _replace_whole(text, parsed.line1.split(LINE1_SEPARATOR), ADDRESS)
    text = _redact_address_clauses(text, ignore=full_names)
    text = _PINCODE_LIKE.sub(PINCODE, text)

    # Handles before names: a handle may hold the name ("rk.sharma@okaxis").
    text = _HANDLE.sub(_handle_placeholder, text)
    text = _replace_whole(text, name_variants, NAME)
    return _LONG_NUMBER.sub(NUMBER, text)


def _round_bracket(match: re.Match[str]) -> str:
    return _ROUND_BRACKET.get(match.group(), match.group())


def _handle_placeholder(match: re.Match[str]) -> str:
    provider = match.group().rpartition("@")[2].rstrip(_TRAILING_PUNCTUATION)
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


def _redact_address_clauses(text: str, *, ignore: Sequence[str] = ()) -> str:
    pieces = _CLAUSE_BREAK.split(text)
    for index in range(0, len(pieces), 2):  # odd indexes are the delimiters
        probe = _replace_whole(pieces[index], ignore, " ") if ignore else pieces[index]
        if looks_like_address(probe):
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
