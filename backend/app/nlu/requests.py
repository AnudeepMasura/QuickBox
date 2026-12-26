"""Requests the rules can settle without an LLM: pay online, send it back, abuse.

Precision first, as for every rule here. Paying online and a return are read back
and need an explicit yes before any write (R-15), so a false hit costs one turn.
Abuse ends the conversation (R-22) with no read-back, so only unmistakable insults
count: borderline words ("pagal", "useless", "bekaar", "லூசு") alone, words said of things
("stupid phone") and complaints go to the LLM, and so does an insult in a clause about
the speaker ("I'm such an idiot") or a negated one. A borderline word aimed at the person
we are ("you people are useless", "tum log bekaar ho", "pagal ho kya") is an insult
(Phase 18), and so is a curse ("go to hell"). Two requests in one message are never
settled here.
"""

import re
from enum import StrEnum

from app.nlu.negation import has_negation
from app.nlu.text import clauses, has_phrase, normalize


class Request(StrEnum):
    PAY_ONLINE = "pay_online"
    RETURN = "return"
    ABUSE = "abuse"


def _normalized(*phrases: str) -> tuple[str, ...]:
    """In the form normalize() gives messages (NFC: "क़" is two code points after it).
    A trailing space survives: the phrase must end a word ("fool " is not "foolproof")."""
    return tuple(normalize(p) + (" " if p.endswith(" ") else "") for p in phrases)


# A way to pay, never a bare "online" or "card": "I ordered it online" asks for nothing.
_PAY_ONLINE = _normalized(
    # English
    "pay online",
    "online pay",
    "online payment",
    "payment online",
    "payment link",
    "link to pay",
    "pay by card",
    "pay with card",
    "pay with my card",
    "pay by my card",
    "debit card",
    "credit card",
    "net banking",
    "netbanking",
    "upi",
    "gpay",
    "google pay",
    "phonepe",
    "phone pe",
    "paytm",
    "prepaid",
    # Hinglish
    "card se",
    # Hindi
    "ऑनलाइन पेमेंट",
    "ऑनलाइन भुगतान",
    "ऑनलाइन पे",
    "पेमेंट लिंक",
    "यूपीआई",
    "कार्ड से",
    "गूगल पे",
    "फोनपे",
    "पेटीएम",
    # Tamil
    "ஆன்லைன் பேமெண்ட்",
    "ஆன்லைனில் கட்ட",
    "ஆன்லைனில் பணம்",
    "ஆன்லைனில் செலுத்த",
    "பேமெண்ட் லிங்க்",
    "ஜிபே",
    "ஜி பே",
    "கூகுள் பே",
    "போன்பே",
    "கார்டு மூலம்",
)

# "I don't want it", never "I don't want to ...": that negates something else.
_RETURN = _normalized(
    # English
    "send it back",
    "send this back",
    "send back",
    "return it",
    "return this",
    "return my order",
    "return the parcel",
    "return the package",
    "return the order",
    "return the item",
    "return the product",
    "return the shipment",
    "return to sender",
    "never ordered",
    "didnt order",
    "did not order",
    "dont want it",
    "dont want this",
    "dont want the",
    "do not want it",
    "do not want this",
    "do not want the",
    "cancel my order",
    "cancel the order",
    "cancel this order",
    "cancel it",
    "not interested",
    # Hinglish
    "wapas bhej",
    "vapas bhej",
    "wapas kar",
    "vapas kar",
    "return kar",
    "nahi chahiye",
    "nai chahiye",
    "order nahi kiya",
    "maine order nahi",
    "cancel kar",
    "nahi lena",
    "nahi leni",
    # Hindi
    "वापस भेज",
    "वापस कर",
    "लौटा द",
    "नहीं चाहिए",
    "ऑर्डर नहीं किया",
    "आर्डर नहीं किया",
    "कैंसल कर",
    "कैंसिल कर",
    "रद्द कर",
    # Tamil
    "திருப்பி அனுப்ப",
    "ரிட்டர்ன்",
    "எனக்கு வேண்டாம்",
    "பார்சல் வேண்டாம்",
    "ஆர்டர் வேண்டாம்",
    "ஆர்டர் பண்ணவே இல்லை",
    "ஆர்டர் செய்யவில்லை",
    "கேன்சல்",
)
# A return turned down: these win over the phrases above.
_NOT_RETURN = _normalized(
    "dont send",
    "do not send",
    "dont return",
    "do not return",
    "dont cancel",
    "do not cancel",
    "dont want to return",
    "dont want to cancel",
    "dont want to send",
    "do not want to return",
    "do not want to cancel",
    "do not want to send",
    "dont want return",
    "dont want cancel",
    "wapas mat",
    "vapas mat",
    "return mat",
    "cancel mat",
    "वापस मत",
    "मत लौटा",
    "कैंसल मत",
    "रद्द मत",
    "அனுப்ப வேண்டாம்",
    "அனுப்பவும் வேண்டாம்",
    "கேன்சல் செய்ய வேண்டாம்",
    "கேன்சல் பண்ண வேண்டாம்",
    "ரிட்டர்ன் வேண்டாம்",
)

# Insults that name a person. Not "stupid" or "dumb" (a phone, a network can be) and
# not "fool" (also a verb: "don't fool me"). "gadha " must end a word: Gadhada is a town.
_ABUSE = _normalized(
    # English
    "idiot",
    "moron",
    "fools ",
    "bastard",
    "shut up",
    # Hinglish
    "bewakoof",
    "bevkoof",
    "bewkoof",
    "ullu ke pat",  # patthe, pathe
    "kamine",
    "kamina",
    "gadhe",
    "gadha ",
    "nalayak",
    "nalaayak",
    "harami",
    "chutiya",
    # Hindi
    "बेवकूफ",
    "बेवक़ूफ़",
    "उल्लू के पट्ठे",
    "कमीने",
    "कमीना",
    "गधे",
    "गधा ",
    "नालायक",
    "हरामी",
    # Tamil
    "முட்டாள்",
    "அறிவில்லா",
    "மடைய",
    "பயனற்றவர்",  # a useless person; பயனற்ற alone is said of things
    "உதவாக்கரை",  # good-for-nothing
    # Curses (Phase 18)
    "go to hell",
    "to hell with you",
    "bhaad mein jao",
    "bhaad me jao",
    "bhad mein jao",
    "bhad me jao",
    "भाड़ में जाओ",
    "भाड़ में जाइए",
    "நாசமா போ",
    "நாசமாப் போ",
)


# Borderline words that insult only when aimed at the person we are (Phase 18): "you
# sent a useless product" and "packaging bekaar thi" are complaints, for the LLM.
def _one_of(*words: str) -> str:
    return "(?:" + "|".join(re.escape(normalize(word)) for word in words) + ")"


_YOU = _one_of(
    "you",
    "you all",
    "you guys",
    "you people",
    "youre",
    "u",
    "tum",
    "tum log",
    "tum sab",
    "aap",
    "aap log",
    "aap sab",
    "तुम",
    "तुम लोग",
    "तुम सब",
    "आप",
    "आप लोग",
    "आप सब",
)
# Between "you" and the word: a verb of being and an intensifier, at most.
_LINK = "(?: (?:are|r)(?: (?:so|totally|really))?| bilkul| ekdum)?"
_DISPARAGING = _one_of(
    "useless",
    "worthless",
    "pathetic",
    "bekaar",
    "bekar",
    "nikamme",
    "nikamma",
    "faltu",
    "बेकार",
    "निकम्मे",
    "निकम्मा",
    "फालतू",
)
# One compiled pattern, on normalize()d text: fixed words, so linear time.
_AIMED_AT_YOU = re.compile(rf"(?<!\S){_YOU}{_LINK} {_DISPARAGING}")
# "Are you mad?": "ho" is the second person ("hai kya" may be about someone else).
_ARE_YOU_MAD = _normalized(
    "pagal ho kya",
    "paagal ho kya",
    "pagal ho gaye ho kya",
    "paagal ho gaye ho kya",
    "pagal ho gaye kya",
    "paagal ho gaye kya",
    "पागल हो क्या",
    "पागल हो गए हो क्या",
    "पागल हो गए क्या",
)
# "bekaar mein" / "faltu mein": for nothing ("you worry for nothing").
_FOR_NOTHING = _normalized(
    "bekaar mein",
    "bekaar me ",
    "bekar mein",
    "bekar me ",
    "faltu mein",
    "faltu me ",
    "बेकार में",
    "फालतू में",
)
# I / me / my: an insult in the same clause may be aimed at the speaker.
_FIRST_PERSON = frozenset(
    normalize(word)
    for word in (
        # English
        "i",
        "im",
        "ive",
        "me",
        "my",
        "mine",
        "myself",
        # Hinglish
        "main",
        "mai",
        "mera",
        "meri",
        "mere",
        "mujhe",
        "maine",
        "mujhse",
        # Hindi
        "मैं",
        "मै",
        "मेरा",
        "मेरी",
        "मेरे",
        "मुझे",
        "मैंने",
        "मुझसे",
        # Tamil
        "நான்",
        "என்",
        "எனக்கு",
        "என்னை",
        "என்னுடைய",
    )
)


# A hedge or a "but": the customer is not sure yet ("…but let me check with my brother").
# Such a refusal is no insistence (R-14): it never stands for the yes at the RTO read-back.
# Generous on purpose: a firm refusal missed here only means one more read-back.
_HEDGE_PHRASES = _normalized(
    "but ",
    "maybe",
    "perhaps",
    "might ",
    "not sure",
    "let me",
    "check",
    "wait",
    "hold on",
    "ask my",
    "later",
    "dont know",
    "lekin",
    "par ",
    "magar",
    "shayad",
    "pata nahi",
    "puch",
    "pooch",
    "ruko",
    "rukiye",
    "baad me",
    "dekh",
    "लेकिन",
    "पर ",
    "मगर",
    "शायद",
    "पता नहीं",
    "पूछ",
    "रुको",
    "रुकिए",
    "बाद में",
    "देख",
    "ஆனால்",
    "ஆனா ",
    "ஒருவேளை",
    "தெரியல",
    "தெரியவில்லை",
    "கேட்டு",
    "இருங்க",
    "அப்புறம்",
    "பிறகு",
    "பார்த்து",
)
# A trailing space survives _normalized(): "but " must end a word ("button" is no hedge).
_HEDGES = re.compile("(?<!\\S)(?:" + "|".join(re.escape(p) for p in _HEDGE_PHRASES) + ")")


def is_hedged(text: str) -> bool:
    return _HEDGES.search(normalize(text) + " ") is not None


def _word_runs(*phrases: str) -> frozenset[tuple[str, ...]]:
    return frozenset(tuple(normalize(phrase).split(" ")) for phrase in phrases)


_THE_PARCEL = ("this", "it", "this parcel", "the parcel", "this order", "the order")
_THE_PARCEL += ("this package", "the package", "this item", "the item")
# R-14: what a refusal of the parcel says, whole. A list of what counts, never of
# exceptions: "I don't want the return" holds "dont want" and refuses the return.
_PLAIN_REFUSALS = _word_runs(
    # English
    *(
        f"{refusal} {thing}".strip()
        for refusal in ("never ordered", "didnt order", "did not order", "dont want", "do not want")
        for thing in ("", *_THE_PARCEL)
    ),
    *(
        f"{verb} {thing}"
        for verb in ("never asked for", "return", "cancel")
        for thing in _THE_PARCEL
    ),
    *(f"send {thing} back" for thing in _THE_PARCEL),
    "send back",
    "return to sender",
    "cancel my order",
    "not interested",
    # Hinglish
    "nahi chahiye",
    "nai chahiye",
    "nahin chahiye",
    "nahi lena",
    "nahi leni",
    "order nahi kiya",
    "wapas bhej do",
    "vapas bhej do",
    "wapas bhejo",
    "vapas bhejo",
    "wapas bhej dijiye",
    "vapas bhej dijiye",
    "wapas kar do",
    "vapas kar do",
    "return kar do",
    "return karo",
    "cancel kar do",
    "cancel karo",
    # Hindi
    "नहीं चाहिए",
    "नहीं लेना",
    "ऑर्डर नहीं किया",
    "आर्डर नहीं किया",
    "वापस भेज दो",
    "वापस भेज दीजिए",
    "वापस भेजो",
    "वापस कर दो",
    "लौटा दो",
    "लौटा दीजिए",
    "कैंसल कर दो",
    "कैंसिल कर दो",
    "रद्द कर दो",
    "रद्द कीजिए",
    # Tamil
    "வேண்டாம்",
    "பார்சல் வேண்டாம்",
    "ஆர்டர் வேண்டாம்",
    "ஆர்டர் பண்ணவே இல்லை",
    "ஆர்டர் செய்யவில்லை",
    "ஆர்டர் பண்ணல",
    "திருப்பி அனுப்புங்க",
    "திருப்பி அனுப்புங்கள்",
    "திருப்பி அனுப்பவும்",
    "கேன்சல் பண்ணுங்க",
    "கேன்சல் செய்யுங்கள்",
)
# Words around a refusal that change nothing: who says it, courtesy, "I told you".
_AROUND_A_REFUSAL = _word_runs(
    # English
    "i",
    "im",
    "am",
    "please",
    "pls",
    "plz",
    "sir",
    "madam",
    "maam",
    "sorry",
    "just",
    "really",
    "at all",
    "again",
    "already",
    "told you",
    "said",
    "bro",
    "boss",
    # A yes before the refusal answers the return read-back: "Yes, return it".
    "yes",
    "yeah",
    "yep",
    # Hinglish
    "mujhe",
    "muje",
    "mujhko",
    "maine",
    "ye",
    "yeh",
    "bhai",
    "bhaiya",
    "ji",
    "bas",
    "bola na",
    "kaha na",
    "haan",
    "haa",
    # Hindi
    "मुझे",
    "मैंने",
    "यह",
    "ये",
    "जी",
    "भाई",
    "भैया",
    "बस",
    "प्लीज़",
    "प्लीज",
    "कहा ना",
    "बोला ना",
    "हाँ",
    "हां",
    # Tamil
    "எனக்கு",
    "நான்",
    "இது",
    "சார்",
    "மேடம்",
    "ப்ளீஸ்",
    "தயவுசெய்து",
    "அண்ணா",
    "சொன்னேன்",
    "ஏற்கனவே",
    "ஆமாம்",
    "ஆமா",
)
_LONGEST_RUN = max(len(run) for run in _PLAIN_REFUSALS | _AROUND_A_REFUSAL)


def is_plain_refusal(text: str) -> bool:
    """The whole message refuses the parcel (R-14, "if they insist"): refusals and the
    words around one only, at least one refusal. Anything else ("no, I never asked you
    to return it", "I don't want it sent back") is no insistence on a return.

    At most one refusal per clause: "dont want" beside "send it back" may negate it
    ("don't want [to] send it back", "திருப்பி அனுப்பவும் வேண்டாம்"); a comma or a full
    stop between two ("मुझे नहीं चाहिए, वापस भेज दो") says each on its own.
    """
    refusals = [_refusals_in(clause) for clause in clauses(text)]
    return (
        all(count is not None and count <= 1 for count in refusals)
        and sum(count or 0 for count in refusals) >= 1
    )


def _refusals_in(clause: str) -> int | None:
    """The fewest refusals that, with the words around one, make up the whole clause;
    None if it cannot be read that way. Linear: one pass over the words, trying runs of
    at most `_LONGEST_RUN` words."""
    tokens = tuple(normalize(clause).split())
    fewest: list[int | None] = [None] * (len(tokens) + 1)
    fewest[0] = 0
    for start in range(len(tokens)):
        so_far = fewest[start]  # read live: earlier runs have just reached it
        if so_far is None:
            continue
        for end in range(start + 1, min(start + _LONGEST_RUN, len(tokens)) + 1):
            run = tokens[start:end]
            if run in _PLAIN_REFUSALS:
                count = so_far + 1
            elif run in _AROUND_A_REFUSAL:
                count = so_far
            else:
                continue
            known = fewest[end]
            fewest[end] = count if known is None else min(known, count)
    return fewest[-1]


def local_request(text: str, *, brand: str | None = None) -> Request | None:
    """`brand`: the case's brand, whose name is never an insult (a pilot brand is
    called Bewakoof, "fool")."""
    found = {
        request
        for request, present in (
            (Request.PAY_ONLINE, _asks_to_pay_online(text)),
            (Request.RETURN, _asks_for_a_return(text)),
            (Request.ABUSE, _insults_someone(text, brand)),
        )
        if present
    }
    return found.pop() if len(found) == 1 else None


def _asks_to_pay_online(text: str) -> bool:
    """A way to pay, in a clause that does not say no to it."""
    return any(
        _any(_padded(clause), _PAY_ONLINE) and not has_negation(clause) for clause in clauses(text)
    )


def _asks_for_a_return(text: str) -> bool:
    padded = _padded(text)
    return _any(padded, _RETURN) and not _any(padded, _NOT_RETURN)


def _insults_someone(text: str, brand: str | None) -> bool:
    """An insult, in a clause that is not about the speaker and does not say no to it."""
    name = normalize(brand) if brand else ""
    for clause in clauses(text):
        padded = _padded(clause)
        if name:
            padded = _without(padded, name)
        if not _FIRST_PERSON.isdisjoint(padded.split()):
            continue
        if _any(padded, _ABUSE):
            return True
        aimed = _AIMED_AT_YOU.search(padded) is not None or _any(padded, _ARE_YOU_MAD)
        if aimed and not _any(padded, _FOR_NOTHING) and not has_negation(clause):
            return True
    return False


def _without(padded: str, name: str) -> str:
    """`padded` with every whole-word occurrence of `name` blanked out."""
    return re.sub(rf"(?<!\S){re.escape(name)}(?!\S)", " ", padded)


def _padded(text: str) -> str:
    # The extra space lets a phrase that must end a word also end the text.
    return normalize(text) + " "


def _any(padded: str, phrases: tuple[str, ...]) -> bool:
    return any(has_phrase(padded, phrase) for phrase in phrases)
