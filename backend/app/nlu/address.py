"""Address parsing: line1, landmark and pincode from a customer's message.

Rules, not the LLM: customer addresses must never reach a third-party AI. What
this returns is read back to the customer and confirmed before any TMS write,
so a wrong split costs one more turn, never a wrong delivery.
"""

import re
import unicodedata

from pydantic import BaseModel, ConfigDict, Field

from app.nlu.text import PHONE_NUMBER, tidy

PINCODE_LENGTH = 6
# Joins the parts of line1. Each part is a comma-free piece of the message as
# typed, so the redactor can find it again by splitting on this.
LINE1_SEPARATOR = ", "

_PIN_CUE = r"(?:pin\s*code|pincode|pin|पिन\s*कोड|पिनकोड|பின்\s*கோடு|பின்கோடு)"
# The number the customer meant as the pincode: a run of 5 to 7 digits (one off
# either way is a typo we ask about) or 3 + 3 with a space. Longer runs are phone
# numbers, shorter ones house numbers; digits glued to letters or a hyphen are
# ids ("B-14", AWBs). A trailing "hai" belongs to the sentence, not the address.
_PINCODE = re.compile(
    rf"(?:{_PIN_CUE}\s*(?:is\s+|:\s*|-\s*)?)?"
    r"(?<![\w-])(?P<digits>\d{3} \d{3}|\d{5,7})(?![\w-])"
    r"(?:\s*(?:hai|है)(?!\w))?",
    re.IGNORECASE,
)

# Sentence ends that close a lead-in such as "The address is wrong." A full stop
# counts only before a space, and not after an abbreviation ("H.No. 12").
_TERMINATOR = re.compile(r"[:\u0964]|[.!?](?=\s)")
_ABBREVIATIONS = frozenset(
    {"no", "h.no", "hno", "st", "rd", "apt", "opp", "nr", "sec", "blk", "flr", "ph", "dr"}
    | {"mr", "mrs", "ms", "smt", "shri", "sri"}
)
# Longer than the longest abbreviation ("h.no", "shri").
_ABBREVIATION_LOOKBACK = 8
# Put before a full-stop pattern: the stop of an abbreviation ends nothing. Splitting
# "Opp. City Mall" there would part the landmark from its cue.
NOT_AFTER_ABBREVIATION = "".join(rf"(?<!\b{re.escape(a)})" for a in sorted(_ABBREVIATIONS))
# Pieces checked for a landmark cue: any full stop counts ("Mall.Come" too).
_CUE_PIECE_BREAK = re.compile(rf"[,!?\n\u0964]|{NOT_AFTER_ABBREVIATION}\.", re.IGNORECASE)
# How a message may open before the address itself, when no colon or full stop
# ends the lead-in. "pata" / "पता" alone also means "know" ("pata nahi"), so they
# need a "my", "new" or "correct" in front; "address" / "முகவரி" never do.
_STARTER = re.compile(
    r"^(?:it\s+is|it['\u2019]?s|this\s+is"
    r"|(?:(?:my|the|mera|meri|hamara|humara)\s+)?"
    r"(?:(?:new|correct|full|right|naya|sahi|pura)\s+)?address(?:\s+(?:is|hai|h))?"
    r"|(?:mera|meri|hamara|humara|naya|sahi)\s+(?:(?:naya|sahi|pura)\s+)?pata(?:\s+(?:hai|h))?"
    r"|(?:(?:मेरा|हमारा)\s+)?(?:(?:नया|सही|पूरा)\s+)?एड्रेस(?:\s+है)?"
    r"|(?:मेरा|हमारा|नया|सही)\s+(?:(?:नया|सही|पूरा)\s+)?पता(?:\s+है)?"
    r"|(?:(?:என்|எனது|எங்கள்)\s+)?(?:(?:புது|புதிய|சரியான)\s+)?(?:முகவரி|அட்ரஸ்)"
    r"(?:\s+(?:இது|இதுதான்))?"
    r")\s+",
    re.IGNORECASE,
)

# Landmark cues. "near X" drops the cue; "opposite X" keeps it, as it says where.
_NEAR_BEFORE = re.compile(
    r"(?:^|\s)(?:near(?:by)?|nr\.?|landmark(?:\s+is)?\s*[:\-]?)\s+(?P<name>\S.*)$", re.IGNORECASE
)
_SIDE_BEFORE = re.compile(
    r"(?:^|\s)(?P<name>(?:opposite|opp\.?|behind|next\s+to|in\s+front\s+of)\s+\S.*)$",
    re.IGNORECASE,
)
_NEAR_AFTER = re.compile(
    r"^(?P<name>\S.*?)\s+(?:ke\s+paa?ss?|के\s+पास|அருகில்|அருகே)$", re.IGNORECASE
)
_SIDE_AFTER = re.compile(r"^\S.*\s+(?:ke\s+saa?mne|के\s+सामने|ke\s+peeche|के\s+पीछे)$", re.IGNORECASE)

_SEGMENT_EDGES = " \t\r\n.!?\u0964"


class AddressParse(BaseModel):
    model_config = ConfigDict(frozen=True, hide_input_in_errors=True)

    line1: str | None = Field(default=None, repr=False)
    landmark: str | None = Field(default=None, repr=False)
    pincode: str | None = Field(default=None, repr=False)
    # A number given as the pincode that has the wrong length. Its digits are not
    # kept: it is never written, the customer is asked again.
    invalid_pincode: bool = False


def parse_address(text: str) -> AddressParse | None:
    """None unless the message has a pincode-like number or a landmark cue.

    line1 needs a digit: a house or flat number is what a courier needs, and a
    missing one is the usual reason the delivery failed in the first place.
    """
    # A phone number is never part of an address, and its digit groups look like
    # pincodes ("98765 43210"), so it only separates segments.
    text = PHONE_NUMBER.sub(",", tidy(text))
    pincode, invalid_pincode = None, False
    matches = list(_PINCODE.finditer(text))
    if matches:
        # The last one: house numbers come first in an Indian address.
        match = matches[-1]
        digits = "".join(str(unicodedata.digit(ch)) for ch in match["digits"] if not ch.isspace())
        if len(digits) == PINCODE_LENGTH:
            pincode = digits
        else:
            invalid_pincode = True
        text = f"{text[: match.start()]},{text[match.end() :]}"

    segments = _segments(_drop_lead_in(text))
    landmark, rest = _take_landmark(segments)
    if pincode is None and not invalid_pincode and landmark is None:
        return None
    line1 = LINE1_SEPARATOR.join(rest) if any(_has_digit(part) for part in rest) else None
    return AddressParse(
        line1=line1, landmark=landmark, pincode=pincode, invalid_pincode=invalid_pincode
    )


def has_landmark_cue(text: str) -> bool:
    """Whether any comma or sentence piece of `text` names a landmark ("near X",
    "X ke paas"). For redaction, which must see cues the parser skips as lead-in."""
    return any(
        _landmark(piece.strip(_SEGMENT_EDGES)) is not None
        for piece in _CUE_PIECE_BREAK.split(tidy(text))
    )


def _has_digit(text: str) -> bool:
    return any(ch.isdigit() for ch in text)


def _drop_lead_in(text: str) -> str:
    """Cut at the last sentence end before the first digit: the address starts there."""
    first_digit = next((i for i, ch in enumerate(text) if ch.isdigit()), None)
    if first_digit is None:
        return text
    cut = 0
    for match in _TERMINATOR.finditer(text, 0, first_digit):
        # Only the word just before matters; a bounded look keeps this linear.
        before = text[max(0, match.start() - _ABBREVIATION_LOOKBACK) : match.start()].split()
        if match.group() == "." and before and before[-1].casefold() in _ABBREVIATIONS:
            continue
        cut = match.end()
    return _STARTER.sub("", text[cut:].lstrip(), count=1)


def _segments(text: str) -> list[str]:
    parts = (part.strip(_SEGMENT_EDGES) for part in text.split(","))
    return [part for part in parts if part]


def _take_landmark(segments: list[str]) -> tuple[str | None, list[str]]:
    for index, segment in enumerate(segments):
        found = _landmark(segment)
        if found is not None:
            before, landmark = found
            rest = [*segments[:index], *([before] if before else []), *segments[index + 1 :]]
            return landmark, rest
    return None, segments


def _landmark(segment: str) -> tuple[str, str] | None:
    """(the part of the segment before the cue, the landmark) or None."""
    for pattern in (_NEAR_BEFORE, _SIDE_BEFORE):
        match = pattern.search(segment)
        if match:
            return segment[: match.start()].strip(), match["name"].strip()
    match = _NEAR_AFTER.match(segment)
    if match:
        return "", match["name"].strip()
    if _SIDE_AFTER.match(segment):
        return "", segment
    return None
