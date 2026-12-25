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

# Anywhere in the message, starting at a word boundary. A phrase ending in a space
# ends at a word boundary too: "msg mat " must not reach into "msg matlab" (meaning).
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
    "unsubscribe",
    # "never message me", not "you never message before coming"
    "never message me",
    "never text me",
    "never contact me",
    "remove my number",
    # Hinglish
    "stop bhejna",
    "bhejna band",
    "message band",
    "messages band",
    "msg band",
    "message mat bhej",
    "messages mat bhej",
    "message mat kar",
    "messages mat kar",
    "msg mat ",
    "contact mat kar",
    # Hindi; मेसेज is as common a spelling as मैसेज
    "मैसेज मत ",
    "मैसेज न ",
    "मैसेज बंद",
    "मेसेज मत ",
    "मेसेज न ",
    "मेसेज बंद",
    "संदेश मत भेज",
    "संदेश बंद",
    "संपर्क मत कर",
    "संपर्क न कर",
    # Tamil ("stop the messages", "don't send messages", "stop sending messages")
    "செய்திகளை நிறுத்த",
    "மெசேஜ் அனுப்ப வேண்டாம்",
    "செய்தி அனுப்ப வேண்டாம்",
    "மெசேஜ் அனுப்பாத",
    "செய்தி அனுப்பாத",
    "மெசேஜ் அனுப்புவதை நிறுத்த",
    "செய்தி அனுப்புவதை நிறுத்த",
)


def is_opt_out(text: str) -> bool:
    if any(normalize(clause) in _EXACT for clause in clauses(text)):
        return True
    # The extra space lets a phrase that must end a word also end the message.
    padded = normalize(text) + " "
    return any(has_phrase(padded, phrase) for phrase in _PHRASES)
