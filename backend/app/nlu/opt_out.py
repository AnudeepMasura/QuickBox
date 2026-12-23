"""STOP detection (R-20). Deterministic: an opt-out must never depend on an LLM.

Strict on purpose. "stop wasting my time" is abuse, not an opt-out (gold:
close politely), and "phone band tha" means the phone was off. Anything less
clear goes to the LLM, which can still classify it as an opt-out.
"""

from app.nlu.text import clauses, has_phrase, normalize

# A whole clause: "STOP", but also "Theek hai. STOP" or "Flat 9, ... Actually, STOP."
# A clause break never splits "stop wasting my time", so abuse stays abuse.
_EXACT = frozenset(
    {"stop", "stop please", "please stop", "stop all", "unsubscribe", "opt out", "optout"}
)

# Anywhere in the message, starting at a word boundary.
_PHRASES = (
    # English
    "stop sending",
    "stop messaging",
    "stop texting",
    "stop contacting",
    "stop the messages",
    "dont message",
    "do not message",
    "dont text",
    "do not text",
    "dont contact",
    "do not contact",
    "no more messages",
    # Hinglish
    "stop bhejna",
    "bhejna band",
    "message band",
    "messages band",
    "msg band",
    "message mat bhej",
    "messages mat bhej",
    # Hindi
    "मैसेज मत भेज",
    "मैसेज बंद",
    "संदेश मत भेज",
    "संदेश बंद",
    # Tamil ("stop the messages", "don't send messages")
    "செய்திகளை நிறுத்த",
    "மெசேஜ் அனுப்ப வேண்டாம்",
    "செய்தி அனுப்ப வேண்டாம்",
)


def is_opt_out(text: str) -> bool:
    if any(normalize(clause) in _EXACT for clause in clauses(text)):
        return True
    normalized = normalize(text)
    return any(has_phrase(normalized, phrase) for phrase in _PHRASES)
