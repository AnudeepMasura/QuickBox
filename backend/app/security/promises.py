"""K4: words that read as a promise of money back, a discount or free delivery.

Checked on every bot message right before it is sent (app/services/bot_messages.py)
and by the template tests. A plain substring match after NFC + casefold: a false
alarm hands the conversation to a person, a miss is a promise the brand would have
to honour (CALL:19), so the match errs wide. None of the pilot's 10 brands or 199
customer names (both are filled into messages) contains one of these words.
"""

import unicodedata

PROMISE_WORDS: tuple[str, ...] = (
    # English and Hinglish (Roman script)
    "refund",
    "discount",
    "free",
    "cashback",
    "money back",
    "compensat",
    "chhoot",
    "chhut",
    "muft",
    "paise wapas",
    "paisa wapas",
    # Hindi
    "रिफंड",
    "छूट",
    "मुफ्त",
    "मुफ़्त",
    "फ्री",
    "डिस्काउंट",
    "पैसे वापस",
    # Tamil
    "தள்ளுபடி",
    "இலவச",
    "பணம் திரும்ப",
    "ரீஃபண்ட்",
)


def _fold(text: str) -> str:
    # NFC on both sides: Devanagari letters with a nukta (फ़) have two spellings.
    return unicodedata.normalize("NFC", text).casefold()


_FOLDED_WORDS = tuple(_fold(word) for word in PROMISE_WORDS)


def reads_as_a_promise(text: str) -> bool:
    folded = _fold(text)
    return any(word in folded for word in _FOLDED_WORDS)
