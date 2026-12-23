"""A bare yes / no to a read-back (R-15: a TMS write needs an explicit yes).

Only the *whole* message counts: "Haan chahiye. kal subah aa jao" starts with
"haan" but asks for a re-attempt; it is not a confirmation of anything.
"""

from enum import StrEnum

from app.nlu.text import normalize


class Confirmation(StrEnum):
    YES = "yes"
    NO = "no"


_YES = frozenset(
    {
        # English
        "yes",
        "y",
        "yes correct",
        "yes its correct",
        "yes that is correct",
        "correct",
        "ok",
        "okay",
        "yes ok",
        "sure",
        "yes please",
        "yep",
        "yeah",
        "confirm",
        "confirmed",
        # Hinglish
        "haan",
        "han",
        "haa",
        "ha ji",
        "haan ji",
        "haanji",
        "ji haan",
        "haan sahi hai",
        "sahi hai",
        "haan theek hai",
        "theek hai",
        "thik hai",
        "bilkul",
        "correct hai",
        # Hindi (chandrabindu and anusvara spellings)
        "हाँ",
        "हां",
        "हाँ सही है",
        "हां सही है",
        "सही है",
        "जी हाँ",
        "जी हां",
        "ठीक है",
        # Tamil
        "ஆம்",
        "ஆம் சரி",
        "சரி",
    }
)

_NO = frozenset(
    {
        # English
        "no",
        "nope",
        "no wrong",
        "wrong",
        "not correct",
        "incorrect",
        "no thats wrong",
        # Hinglish
        "nahi",
        "nahin",
        "galat",
        "galat hai",
        "nahi galat hai",
        "sahi nahi hai",
        # Hindi
        "नहीं",
        "नही",
        "गलत",
        "गलत है",
        "नहीं गलत है",
        "सही नहीं है",
        # Tamil
        "இல்லை",
        "தவறு",
        "இல்லை தவறு",
    }
)


def confirmation(text: str) -> Confirmation | None:
    normalized = normalize(text)
    if normalized in _YES:
        return Confirmation.YES
    if normalized in _NO:
        return Confirmation.NO
    return None
