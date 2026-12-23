"""Text normalisation shared by the rules."""

import re
import unicodedata

# Apostrophes are dropped ("don't" → "dont"); other punctuation separates words.
# Typographic forms (phone keyboards insert them) as escapes: \u2019 right quote,
# \u201c/\u201d double quotes, \u2013/\u2014 dashes, \u2026 ellipsis, \u0964 danda.
_APOSTROPHES = re.compile("['\u2019`]")
# "@" and "+" too: a word glued to an e-mail or UPI id ("ravi@okaxis+Flat") stays visible.
_PUNCTUATION = re.compile('[.,!?;:@+\u0964|"\u201c\u201d()\\[\\]{}\\-\u2013\u2014\u2026/\\\\*~_]')
_SPACES = re.compile(r"\s+")
_CLAUSE_BREAK = re.compile("[,.!?;\n\u0964]")
_HORIZONTAL_SPACES = re.compile(r"[^\S\n]+")
# After spaces are collapsed: a newline with its neighbouring spaces and newlines.
# Not \s*\n\s*: that rescans a long space run at every position (quadratic).
_LINE_BREAKS = re.compile(r" ?\n[ \n]*")

# Ten or more digits, single spaces or hyphens allowed between them ("+91 98765
# 43210"): an Indian mobile or landline with its code. Shorter runs are pincodes,
# amounts or house numbers.
PHONE_NUMBER = re.compile(r"(?<!\w)\+?\d(?:[ -]?\d){9,}(?!\w)")


def tidy(text: str) -> str:
    """NFC, one space between words, one newline between lines; case and
    punctuation kept. Run before any pattern over customer text: with no long
    whitespace runs left, no pattern can backtrack quadratically over one."""
    text = _HORIZONTAL_SPACES.sub(" ", unicodedata.normalize("NFC", text))
    return _LINE_BREAKS.sub("\n", text)


def normalize(text: str) -> str:
    """Casefolded words separated by single spaces. NFC first, so the same Hindi or
    Tamil word typed with different Unicode sequences compares equal."""
    text = unicodedata.normalize("NFC", text).casefold()
    text = _PUNCTUATION.sub(" ", _APOSTROPHES.sub("", text))
    return _SPACES.sub(" ", text).strip()


def words(text: str) -> list[str]:
    normalized = normalize(text)
    return normalized.split(" ") if normalized else []


def has_phrase(normalized: str, phrase: str) -> bool:
    """`phrase` starts at a word boundary (suffixes allowed: Tamil and Hindi inflect)."""
    return re.search(rf"(?<!\S){re.escape(phrase)}", normalized) is not None


def clauses(text: str) -> list[str]:
    """Pieces between commas and sentence ends (the danda included)."""
    return _CLAUSE_BREAK.split(text)
