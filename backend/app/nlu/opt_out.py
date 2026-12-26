"""STOP detection (R-20). Deterministic: an opt-out must never depend on an LLM.

Strict on purpose. "stop wasting my time" is abuse, not an opt-out (gold:
close politely), and "phone band tha" means the phone was off. Anything less
clear goes to the LLM, which can still classify it as an opt-out.
"""

import re

from app.nlu.text import clauses, has_phrase, normalize

# A whole clause: "STOP", but also "Theek hai. STOP" or "Flat 9, ... Actually, STOP."
# A clause break never splits "stop wasting my time", so abuse stays abuse.
_EXACT = frozenset({"unsubscribe", "opt out", "optout"})

# A clause of "stop" and nothing but these ("pls stop", "STOP STOP", "stop karo") is an
# opt-out. One other word ("stop at the gate", "delivery stop karo") and it is not.
_STOP = "stop"
_STOP_SOFTENERS = frozenset(
    {_STOP, "please", "pls", "plz", "now", "all", "it", "just", "bas", "karo", "kar", "do", "kardo"}
)

# "dont send me any more messages", within one clause, with only small words between
# "send" and the messages: "dont send the parcel message me first" is not an opt-out.
_DONT_SEND_MESSAGES = re.compile(
    r"(?<!\S)(?:dont|do not) send(?: (?:me|us|any|more|the|these|your|such)){0,3}"
    r" (?:messages?|msgs?|texts?|sms)(?!\S)"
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
    "no more msg",
    "no more text",
    "no more sms",
    "dont msg",
    "do not msg",
    "never msg me",
    "unsubscribe",
    # "never message me", not "you never message before coming"
    "never message me",
    "never text me",
    "never contact me",
    "remove my number",
    "remove me from your list",
    "remove me from the list",
    "take me off your list",
    "take me off the list",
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
    # "(I) don't want messages"
    "மெசேஜ் வேண்டாம்",
    "செய்தி வேண்டாம்",
)


def is_opt_out(text: str) -> bool:
    if any(_is_opt_out_clause(normalize(clause)) for clause in clauses(text)):
        return True
    # The extra space lets a phrase that must end a word also end the message.
    padded = normalize(text) + " "
    return any(has_phrase(padded, phrase) for phrase in _PHRASES)


def _is_opt_out_clause(clause: str) -> bool:
    if clause in _EXACT or _DONT_SEND_MESSAGES.search(clause):
        return True
    clause_words = set(clause.split(" "))
    return _STOP in clause_words and clause_words <= _STOP_SOFTENERS
