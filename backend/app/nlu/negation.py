"""Negation: "not tomorrow evening" names a day and a slot it does not want.

Whole words only: "note" and "nothing" are not "not". When this fires, the day
and slot found by the rules are not trusted; the LLM reads the message instead.
"""

from app.nlu.text import words

_NEGATIONS = frozenset(
    {"not", "no", "dont", "cant", "cannot", "wont", "never", "isnt", "wasnt"}
    | {"nahi", "nahin", "nhi", "mat", "na"}
    | {"नहीं", "नही", "मत", "ना"}
    | {"இல்லை", "வேண்டாம்", "முடியாது"}
)


def has_negation(text: str) -> bool:
    return not _NEGATIONS.isdisjoint(words(text))
