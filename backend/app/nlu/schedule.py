"""Relative day and delivery slot in a customer message (R-10).

Returns None unless exactly one day (or slot) is named: "not tomorrow, day
after" must lead to a question, never to a guessed booking. Whether the day is
bookable (IST window, no Sunday) is checked later, by the write guard.
"""

import re
from dataclasses import dataclass
from typing import TypeVar

from app.integrations.tms.schemas import Slot
from app.nlu.text import normalize


@dataclass(frozen=True)
class _Term:
    phrase: str
    # Tamil words take suffixes ("நாளைக்கு" = "to tomorrow"), so they match as a
    # prefix; Latin and Hindi words must match whole ("कलकत्ता" is not "कल").
    prefix: bool = False

    def pattern(self) -> re.Pattern[str]:
        tail = r"\S*" if self.prefix else r"(?!\S)"
        return re.compile(rf"(?<!\S){re.escape(self.phrase)}{tail}")


K = TypeVar("K")

TODAY, TOMORROW, DAY_AFTER = 0, 1, 2

_DAYS: dict[int, tuple[_Term, ...]] = {
    DAY_AFTER: (
        _Term("day after tomorrow"),
        _Term("day after tmrw"),
        _Term("parso"),
        _Term("parson"),
        _Term("परसों"),
        _Term("परसो"),
        _Term("நாளை மறுநாள்", prefix=True),
    ),
    TOMORROW: (
        _Term("tomorrow"),
        _Term("tmrw"),
        _Term("tmr"),
        _Term("tommorow"),
        _Term("tomorow"),
        _Term("kal"),  # also "yesterday", but in a delivery chat it means tomorrow
        _Term("कल"),
        _Term("நாளை", prefix=True),
    ),
    TODAY: (_Term("today"), _Term("aaj"), _Term("आज"), _Term("இன்று", prefix=True)),
}

_SLOTS: dict[Slot, tuple[_Term, ...]] = {
    Slot.MORNING: (
        _Term("morning"),
        _Term("subah"),
        _Term("subha"),
        _Term("सुबह"),
        _Term("காலை", prefix=True),
    ),
    Slot.AFTERNOON: (
        _Term("afternoon"),
        _Term("noon"),
        _Term("dopahar"),
        _Term("dopehar"),
        _Term("dupahar"),
        _Term("दोपहर"),
        _Term("மதியம்", prefix=True),
    ),
    Slot.EVENING: (
        _Term("evening"),
        _Term("shaam"),
        _Term("sham"),
        _Term("शाम"),
        _Term("மாலை", prefix=True),
    ),
}

# Greetings name a time of day without asking for a slot.
_GREETINGS = ("good morning", "good afternoon", "good evening")


def day_offset(text: str) -> int | None:
    """0 = today, 1 = tomorrow, 2 = day after tomorrow; None if not exactly one."""
    return _single(normalize(text), _DAYS)


def slot(text: str) -> Slot | None:
    normalized = normalize(text)
    for greeting in _GREETINGS:
        normalized = normalized.replace(greeting, " ")
    return _single(normalized, _SLOTS)


def _single(normalized: str, vocabulary: dict[K, tuple[_Term, ...]]) -> K | None:
    remaining = f" {normalized} "
    found: set[K] = set()
    # Longest phrases first, removed once found: "day after tomorrow" must not
    # also count as "tomorrow", nor "நாளை மறுநாள்" as "நாளை".
    terms = sorted(
        ((term, key) for key, group in vocabulary.items() for term in group),
        key=lambda pair: len(pair[0].phrase),
        reverse=True,
    )
    for term, key in terms:
        pattern = term.pattern()
        if pattern.search(remaining):
            found.add(key)
            remaining = pattern.sub(" ", remaining)
    return found.pop() if len(found) == 1 else None
