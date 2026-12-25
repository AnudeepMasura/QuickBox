"""A bare yes / no to a read-back (R-15: a TMS write needs an explicit yes).

Only the *whole* message counts: "Haan chahiye. kal subah aa jao" starts with
"haan" but asks for a re-attempt; it is not a confirmation of anything. A yes may
come with words that only confirm it ("Yes, do it", "haan kar do", "சரி
செய்யுங்க"): every word must be one of those, and one must be a yes. Any other word
("tomorrow", "but", "nahi") makes it something more than a yes, for the LLM or a
person to read. A false yes writes to the TMS; a missed one costs a turn.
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


# Words that say yes on their own...
_YES_WORDS = frozenset(
    {
        # English
        "yes",
        "yeah",
        "yep",
        "ok",
        "okay",
        "sure",
        "correct",
        "right",
        "fine",
        "confirm",
        "confirmed",
        "absolutely",
        "exactly",
        # Hinglish
        "haan",
        "han",
        "haa",
        "haanji",
        "sahi",
        "theek",
        "thik",
        "bilkul",
        # Hindi
        "हाँ",
        "हां",
        "सही",
        "ठीक",
        "बिल्कुल",
        "बिलकुल",
        # Tamil
        "ஆம்",
        "ஆமாம்",
        "ஆமா",
        "சரி",
        "சரிதான்",
        "ஓகே",
    }
)
# ...and words that may stand next to one: "go ahead", "kar do", "செய்யுங்க".
_CONFIRMING_WORDS = frozenset(
    {
        # English ("that's" normalizes to "thats"); "do" serves Hinglish too
        "do",
        "it",
        "go",
        "ahead",
        "please",
        "pls",
        "proceed",
        "thats",
        "that",
        "is",
        "its",
        "done",
        # Hinglish
        "ji",
        "hai",
        "kar",
        "karo",
        "kardo",
        "dijiye",
        "dijie",
        "bhai",
        # Hindi
        "जी",
        "है",
        "कर",
        "करो",
        "दो",
        "दीजिए",
        "दीजिये",
        "कीजिए",
        # Tamil ("do it", "go ahead")
        "செய்யுங்கள்",
        "செய்யுங்க",
        "பண்ணுங்க",
        "பண்ணுங்கள்",
    }
)


def confirmation(text: str) -> Confirmation | None:
    normalized = normalize(text)
    if normalized in _YES:
        return Confirmation.YES
    if normalized in _NO:
        return Confirmation.NO
    if _is_composed_yes(normalized.split(" ")):
        return Confirmation.YES
    return None


def _is_composed_yes(words: list[str]) -> bool:
    # No length limit: when every word only confirms, a long message says nothing more.
    return any(word in _YES_WORDS for word in words) and all(
        word in _YES_WORDS or word in _CONFIRMING_WORDS for word in words
    )
