"""Redaction of customer messages before they reach an LLM.

Legal requirement: no customer phone numbers or addresses in third-party AI
logs. The LLM only needs to know *what* the customer wants, so everything
personal becomes a placeholder. The rules err towards removing too much: a
lost word costs a little accuracy, a leaked address breaks the law.

Order matters: phone numbers go first (their digit groups look like pincodes),
then every address sign (the parsed address, wider nets for what the parser
could not see, pincode-sized numbers), then e-mails and UPI ids (whole, even
with a phone number, a known id or the name inside), then names. No step removes
an address placeholder an earlier step wrote.
"""

import re
from collections.abc import Iterable, Sequence

from app.nlu.address import (
    LINE1_SEPARATOR,
    NOT_AFTER_ABBREVIATION,
    has_landmark_cue,
    parse_address,
)
from app.nlu.text import PHONE_NUMBER, has_phrase, normalize, tidy

PHONE = "[PHONE]"
ADDRESS = "[ADDRESS]"
LANDMARK = "[LANDMARK]"
PINCODE = "[PINCODE]"
EMAIL = "[EMAIL]"
UPI_ID = "[UPI_ID]"
NAME = "[NAME]"
IDENTIFIER = "[ID]"
NUMBER = "[NUMBER]"

# Name parts shorter than this ("Al", "Om") also occur inside ordinary words.
NAME_PART_MIN_LENGTH = 3

_OUR_PLACEHOLDERS = (PHONE, ADDRESS, LANDMARK, PINCODE, EMAIL, UPI_ID, NAME, IDENTIFIER, NUMBER)
_PLACEHOLDER = re.compile("|".join(re.escape(p) for p in _OUR_PLACEHOLDERS))
# A customer's square bracket becomes a round one, so only our exact placeholders
# keep theirs (they stay, so that redacting twice changes nothing more).
_PLACEHOLDER_OR_BRACKET = re.compile(rf"{_PLACEHOLDER.pattern}|[\[\]]")
_ROUND_BRACKET = {"[": "(", "]": ")"}

# An e-mail or a UPI id: a whole run without spaces or brackets that holds an @
# between two characters. The match is always the whole run, never its tail, so a
# character no pattern knows (a zero-width space, a Hindi vowel sign) cannot leave
# the start of a handle behind. Phone numbers and known ids were replaced before this
# and count as run text ("rk-98765 43210@ybl" is "rk-[PHONE]@ybl" by then: a spaced
# phone number spans words, a handle never does). Every other placeholder ends the
# run, so an address sign glued to a handle survives it ("ravi@okaxis,[ADDRESS]").
# Linear: a match starts only where a run starts, never after a [PHONE] or an [ID].
_RUN_PLACEHOLDERS = (PHONE, IDENTIFIER)
_RUN_PLACEHOLDER = "|".join(re.escape(p) for p in _RUN_PLACEHOLDERS)
_RUN_START = r"(?<![^\s\[\]])" + "".join(rf"(?<!{re.escape(p)})" for p in _RUN_PLACEHOLDERS)
_HANDLE_UNIT = rf"(?:{_RUN_PLACEHOLDER}|[^\s\[\]])"
_HANDLE_EDGE = rf"(?:{_RUN_PLACEHOLDER}|[^\s@\[\]])"
_HANDLE = re.compile(rf"{_RUN_START}{_HANDLE_UNIT}*{_HANDLE_EDGE}@{_HANDLE_EDGE}{_HANDLE_UNIT}*")
# Sentence punctuation after a handle is not part of its provider ("ravi@okaxis.").
_TRAILING_PUNCTUATION = ".,;:!?)\"'"
# House numbers: "B-14", "#42", "12/4". A date written 12/4 also matches; it is
# withheld from the LLM too (fail closed), and the customer's read-back corrects it.
# Spaces were collapsed by tidy(), so " ?" is enough around the slash.
_HOUSE_NUMBER = re.compile(
    r"(?<!\w)(?:[A-Za-z]{1,3}-\d{1,5}|#\s?\d{1,5}|\d{1,5} ?/ ?\d{1,5})(?!\w)"
)
# 5 to 7 digits (a pincode, or one mistyped by a digit), even glued to letters or a
# hyphen ("Nashik-411038", "pincode4110388"). Known ids were replaced before this.
_PINCODE_LIKE = re.compile(r"(?<!\d)(?:\d{3} \d{3}|\d{5,7})(?!\d)")
# House numbers, amounts, ids: none of them help the LLM understand the request.
_LONG_NUMBER = re.compile(r"\d{3,}")
# Ten digits left in groups of one or two ("98.76.54.32.10", "98,76,54,32,10"): a phone
# number. Matched last, when every run of 3+ digits is a placeholder already: at the
# start it would read "B 12, 101, 799034" as one and hide the pincode, an address sign.
_SPLIT_PHONE_NUMBER = re.compile(r"(?<!\w)\+?\d(?:[ .,/_-]{0,2}\d){9,}(?!\w)")
# Sentence and clause breaks; the delimiters are kept when splitting. An
# abbreviation's full stop ("Opp. City Mall") is not one.
_CLAUSE_BREAK = re.compile(rf"([,\n!?\u0964]|{NOT_AFTER_ABBREVIATION}\.(?=\s|$))", re.IGNORECASE)

# Words that only occur in addresses: the clause holding one is removed whole.
_LOCALITY_WORDS = (
    "nagar",
    "colony",
    "apartment",
    "apts",
    "society",
    "enclave",
    "vihar",
    "layout",
    "residency",
    "villa",
    "mohalla",
    "gali",
    "chowk",
    "sector",
    "नगर",
    "कॉलोनी",
    "अपार्टमेंट",
    "सोसाइटी",
    "मोहल्ला",
    "गली",
    "मार्ग",
    "चौक",
    "विहार",
    "सेक्टर",
    "நகர்",
    "தெரு",
    "சாலை",
    "வீதி",
    "காலனி",
    "குடியிருப்பு",
    "அபார்ட்மெண்ட்",
)
# One-word localities end in these ("Tulsinagar", "Ramapuram"); the word must
# be longer than the suffix, so Hindi "pura" (whole) alone is not one.
_LOCALITY_SUFFIXES = (
    "nagar",
    "pura",
    "puram",
    "halli",
    "palya",
    "ganj",
    "bagh",
    "wadi",
    "gudi",
    "नगर",
    "गंज",
    "நகர்",
    "புரம்",
)
# A street word right after a name is a street: "Church Street", "Shanti Marg".
# After these words it is ordinary speech: "on the road", "main road pe".
_STREET_WORDS = frozenset(
    {"road", "rd", "street", "marg", "lane", "avenue", "रोड", "मार्ग"}
    # "Lotus Park", "Sadar Bazaar": a place name, though not a street (Phase 18).
    | {"park", "garden", "gardens", "heights", "towers", "complex", "plaza", "estate"}
    | {"bazaar", "bazar"}
)
_NOT_A_NAME = frozenset(
    {"the", "a", "an", "on", "this", "that", "my", "your", "our", "main", "same", "wrong"}
    | {"of", "at", "to", "in", "ki", "ka", "ke", "pe", "par", "की", "का", "के", "पर"}
)
# Words that are an address only next to a number: "Flat 9", but not "the road".
_STRUCTURE_WORDS = (
    "house",
    "h no",
    "hno",
    "flat",
    "plot",
    "floor",
    "block",
    "tower",
    "wing",
    "building",
    "road",
    "rd",
    "street",
    "lane",
    "cross",
    "phase",
    "stage",
    "door",
    "मकान",
    "फ्लैट",
    "रोड",
    "ब्लॉक",
    "வீடு",
)


def redact(text: str, *, names: Iterable[str] = (), identifiers: Iterable[str] = ()) -> str:
    """`names`: the customer's name as the TMS has it. `identifiers`: AWB, NDR id."""
    customer_names = tuple(names)
    name_variants = _name_variants(customer_names)
    # Only a full name of two or more words is no address sign ("Ravi Nagar": "Nagar"
    # is also a surname). A part of it may be a locality ("Champak Nagar"), so a part
    # alone still counts, and a single-word name too (fail closed).
    full_names = [name for name in customer_names if len(name.split()) > 1]
    text = _PLACEHOLDER_OR_BRACKET.sub(_round_bracket, tidy(text))
    text = PHONE_NUMBER.sub(PHONE, text)
    text = _replace_whole(text, identifiers, IDENTIFIER)

    # Every address sign becomes a placeholder before any handle is touched, and no
    # later step removes a placeholder: a handle pattern that reads too much can
    # then only swallow words, never the sign that makes the agent withhold.
    parsed = parse_address(text)
    if parsed is not None:
        if parsed.landmark:
            text = _replace_whole(text, [parsed.landmark], LANDMARK)
        if parsed.line1:
            text = _replace_whole(text, parsed.line1.split(LINE1_SEPARATOR), ADDRESS)
    text = _redact_address_clauses(text, ignore=full_names)
    text = _PINCODE_LIKE.sub(PINCODE, text)

    # Handles before names: a handle may hold the name ("rk.sharma@okaxis").
    text = _HANDLE.sub(_handle_placeholder, text)
    text = _replace_whole(text, name_variants, NAME)
    text = _redact_given_names(text)
    text = _LONG_NUMBER.sub(NUMBER, text)
    return _SPLIT_PHONE_NUMBER.sub(PHONE, text)


# A name the customer gives, spelt in a way the TMS does not know: another script
# ("सुनीता" for "Sunita"), or a relative's ("My name is Tanvika, it's my husband's").
# One word of a name: no space, bracket (a placeholder is never one) or punctuation.
_NAME_WORD = r"[^\s\[\](),.!?;:\u0964]{1,40}"
# "my name is X", "mera naam X hai": the one or two words after the cue.
_NAME_AFTER = re.compile(
    rf"(?<!\w)(?:my name is|my names|my name's|mera naam|mera nam|मेरा नाम|என் பெயர்|என் பேரு)"
    rf" ({_NAME_WORD})(?: ({_NAME_WORD}))?",
    re.IGNORECASE,
)
# "main X bol rahi hoon", "this is X here", "நான் X பேசுகிறேன்": a name between them.
_NAME_BETWEEN = re.compile(
    rf"(?<!\w)(?:main|मैं|this is|நான்) ({_NAME_WORD})(?: ({_NAME_WORD}))?"
    r"(?= (?:bol rah|बोल रह|here|speaking|பேசு))",
    re.IGNORECASE,
)
# Words that follow a cue without being a name: "my name is wrong", "main kal bol dunga".
_NOT_A_GIVEN_NAME = frozenset(
    {"wrong", "correct", "right", "not", "on", "in", "also", "the", "a", "my", "same"}
    | {"spelt", "spelled", "missing", "different", "written", "there", "and"}
    | {"galat", "sahi", "kal", "aaj", "abhi", "ab", "hai", "bhi", "ka", "ki", "ke"}
    | {"गलत", "सही", "कल", "आज", "अभी", "अब", "है", "भी", "का", "की", "के"}
    | {"தவறு", "சரி", "இப்போது", "நாளை"}
)


def _redact_given_names(text: str) -> str:
    return _NAME_BETWEEN.sub(_given_name, _NAME_AFTER.sub(_given_name, text))


def _given_name(match: re.Match[str]) -> str:
    first, second = match.group(1), match.group(2)
    if first.casefold() in _NOT_A_GIVEN_NAME:
        return match.group()
    cue = match.group()[: match.start(1) - match.start()]
    if second is None or second.casefold() in _NOT_A_GIVEN_NAME:
        rest = match.group()[match.end(1) - match.start() :]
        return f"{cue}{NAME}{rest}"
    return f"{cue}{NAME}"


def _round_bracket(match: re.Match[str]) -> str:
    return _ROUND_BRACKET.get(match.group(), match.group())


def _handle_placeholder(match: re.Match[str]) -> str:
    provider = match.group().rpartition("@")[2].rstrip(_TRAILING_PUNCTUATION)
    return EMAIL if "." in provider else UPI_ID


def _name_variants(names: Iterable[str]) -> list[str]:
    variants: list[str] = []
    for name in names:
        variants.append(name.strip())
        variants.extend(part for part in name.split() if len(part) >= NAME_PART_MIN_LENGTH)
    return variants


def _replace_whole(text: str, values: Iterable[str], placeholder: str) -> str:
    """Each value as a whole word, any case; longest first so parts of a value
    that also stand alone ("Ravi" in "Ravi Kumar") cannot split it."""
    # tidy(): the message was normalised (NFC), so the values must be too, or a
    # name typed in another Unicode form never matches.
    for value in sorted({tidy(v).strip() for v in values if v.strip()}, key=len, reverse=True):
        pattern = re.compile(rf"(?<!\w){re.escape(value)}(?!\w)", re.IGNORECASE)
        text = pattern.sub(placeholder, text)
    return text


def _redact_address_clauses(text: str, *, ignore: Sequence[str] = ()) -> str:
    pieces = _CLAUSE_BREAK.split(text)
    for index in range(0, len(pieces), 2):  # odd indexes are the delimiters
        probe = _replace_whole(pieces[index], ignore, " ") if ignore else pieces[index]
        if looks_like_address(probe):
            lead = pieces[index][: len(pieces[index]) - len(pieces[index].lstrip())]
            pieces[index] = f"{lead}{ADDRESS}"
    return "".join(pieces)


# Talk about where to deliver: the message may hold an address with no sign the
# redactor knows ("my new address is 14 Lotus Park"). Word prefixes, so "addres"
# also covers "address" and "addresses". "pata" and "पता" also mean "know"
# ("pata nahi"), so they count only in these pairs.
_ADDRESS_TALK = (
    "addres",
    "adres",
    "addr ",
    "i shifted",
    "we shifted",
    "i have shifted",
    "we have shifted",
    "house shifted",
    "shifted house",
    "i moved",
    "we moved",
    "i have moved",
    "we have moved",
    "moved house",
    "i live ",
    "we live ",
    "i stay in",
    "i stay at",
    "we stay in",
    "we stay at",
    "my office",
    "my shop",
    "my workplace",
    "care of",
    # Postal words of a village address ("Vill Kheri, P.O. Kheri Kalan, Distt Agra").
    # Not "post" alone: "post kab aayega" asks about the mail.
    "vill ",
    "village",
    "gram ",
    "post office",
    "p o ",
    "zila ",
    "zilla ",
    "jila ",
    "distt",
    "district",
    "tehsil",
    "tahsil",
    "taluk",
    # Hinglish
    "naya pata",
    "mera pata",
    "pura pata",
    "sahi pata",
    "galat pata",
    "pata galat",
    "pata badal",
    "pata change",
    "pata update",
    "shift ho gay",
    "shift kar liya",
    "ghar badal",
    # Where the customer lives or works: the place is probably named next (Phase 18).
    "rehta ho",
    "rehti ho",
    "rehte ha",
    "rahta ho",
    "rahti ho",
    "rahte ha",
    "reh raha",
    "reh rahi",
    "reh rahe",
    "mere office",
    "meri dukaan",
    "meri dukan",
    "meri shop",
    # Hindi
    "एड्रेस",
    "नया पता",
    "मेरा पता",
    "पूरा पता",
    "सही पता",
    "गलत पता",
    "पता गलत",
    "पता बदल",
    "शिफ्ट हो गए",
    "शिफ्ट हो गया",
    "शिफ्ट कर लिया",
    "घर बदल",
    "मकान बदल",
    "घर शिफ्ट",
    "रहता ह",
    "रहती ह",
    "रहते ह",
    "रह रहा",
    "रह रही",
    "रह रहे",
    "मेरे ऑफिस",
    "मेरे दफ्तर",
    "मेरी दुकान",
    # Postal words of a village address: village, post office, district, tehsil.
    "ग्राम ",
    "पोस्ट ऑफिस",
    "डाकघर",
    "जिला",
    "ज़िला",
    "तहसील",
    # Tamil ("address", and the English word in Tamil script)
    "முகவரி",
    "அட்ரஸ்",
    # Moved house, I live (in), my office, my shop; village, post office, district, taluk.
    "வீடு மாறி",
    "வீடு மாற்றி",
    "வீட்டை மாற்றி",
    "குடிபெயர்",
    "குடி பெயர்",
    "வசிக்கி",
    "என் ஆபீஸ்",
    "என் அலுவலக",
    "என் கடை",
    "ஆபீஸுக்கு",
    "அலுவலகத்துக்கு",
    "அலுவலகத்திற்கு",
    "கிராமம்",
    "அஞ்சலகம்",
    "மாவட்டம்",
    "தாலுகா",
)
# A house number before a name of two capitalised words: "14 Lotus Park", "3, Rose
# Garden". Not a date, a time or a count ("24 December", "5 Evening", "2 Days").
_NUMBER_BEFORE_A_NAME = re.compile(r"(?<![\w:./-])\d{1,4}(?: ?,)? ([A-Z][a-z]{2,}) [A-Z][a-z]+")
_NOT_A_PLACE = frozenset(
    {"january", "february", "march", "april", "may", "june", "july", "august"}
    | {"september", "october", "november", "december"}
    | {"jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec"}
    | {"monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"}
    | {"mon", "tue", "tues", "wed", "thu", "thur", "thurs", "fri", "sat", "sun"}
    | {"morning", "afternoon", "evening", "night", "noon", "baje", "bje"}
    | {"hour", "hours", "hrs", "min", "mins", "minutes", "day", "days", "week", "weeks"}
    | {"month", "months", "times", "rupees", "items", "pieces", "pcs", "orders", "parcels"}
)
# Lower case too: "deliver to 14 lotus park". Not a clock time ("deliver at 5:30 pm").
_SENT_TO_A_NUMBER = re.compile(
    r"(?<!\w)(?:deliver|send|bring|drop)(?: it)? (?:to|at) (?:# ?)?\d{1,4}"
    r"(?![\d:.]| ?(?:am|pm|baje|bje|o ?clock|days?|hours?|hrs|mins?|minutes)\b)"
)
# One pass over the message, not one per phrase: a long flood stays fast.
_ADDRESS_TALK_PATTERN = re.compile(
    r"(?<!\S)(?:" + "|".join(re.escape(phrase) for phrase in _ADDRESS_TALK) + ")"
)
# "deliver to Lotus Park": a place follows, whatever it is called. Not the customer
# ("send it to me"), their home (the address we have), the seller (a return), or a
# handle or channel for a payment link ("send it to ravi@okaxis", "to my email").
_SENT_TO_A_PLACE = re.compile(
    r"(?<!\w)(?:deliver|send|bring|drop|ship)(?: it| this| the (?:parcel|package|order|item))?"
    r" to (?!(?:me|us|him|her|them|you|home|my (?:home|house|email|mail|number|phone|whatsapp)"
    r"|the (?:seller|sender|brand|company))(?!\w))(?![^\s@]{0,64}@)\w"
)
# "deliver to me at Kamala Mansion", "send it to my home, kamala mansion": the
# recipient is excluded above, a place after it is not. Fail closed: everything after
# the recipient, in any case and after any separator (or none), must be words known to
# name no place (a courtesy, a day or a time, "I am home"); one other word anywhere in
# the rest of the message ("…please, kamala mansion", "…because I am at work") and the
# message is withheld.
_SENT_TO = re.compile(
    r"(?<!\w)(?:deliver|send|bring|drop|ship)(?: it| this| the (?:parcel|package|order|item))?"
    r" to (?:me|us|him|her|them|you|home|my (?:home|house))(?!\w)"
)
# A time is no place ("at 5 pm", "in 2-3 days", "at 5:30"); a bare number after "at"
# or "in" may be a house number ("at 14 kamala mansion").
_A_TIME = (
    r"\d{1,4}(?:[:.]\d{2}(?!\d)|(?: ?(?:-|to|or) ?\d{1,4})? ?"
    r"(?:am|pm|baje|bje|o ?clock|days?|hours?|hrs|mins?|minutes)(?!\w))"
)
_A_DAY = (
    r"(?:today|tomorrow|tmrw|tonight|now|soon|asap|later|kal|aaj|abhi|parso|jaldi"
    r"|morning|afternoon|evening|night|noon|subah|shaam|sham|dopahar|raat|weekend"
    r"|monday|tuesday|wednesday|thursday|friday|saturday|sunday"
    r"|(?:this|next|coming) (?:week|weekend|morning|afternoon|evening|time)"
    r"|(?:the )?(?:same day|day after(?: tomorrow)?|morning|afternoon|evening))(?!\w)"
)
# After "at", "in", "by"...: a day or a time, or these ("at home", "at the earliest").
_AFTER_A_PREPOSITION = (
    r"(?:"
    + _A_DAY
    + r"|"
    + _A_TIME
    + r"|(?:(?:the )?(?:earliest|latest)|any ?time|once|time|home|my (?:home|house))(?!\w))"
)
_NAMES_NO_PLACE = (
    r"(?:(?:please|pls|plz|thanks|thank you|thankyou|ok|okay|sir|madam|maam|ji|bhai|bhaiya"
    r"|na|yaar|only|itself|directly|instead|again|as soon as possible|and|or|but|so|because"
    r"|coz|cause|since|as|if|when|i|im|we|it|its|am|will be|available|free|home|here)(?!\w)"
    r"|"
    + _A_DAY
    + r"|"
    + _A_TIME
    + r"|(?:at|in|on|by|before|after|around|till|until|between|within|from) "
    + _AFTER_A_PREPOSITION
    + r"|(?:by|before|after|around|till|until|between|from) \d)"
)
# One known phrase, after any separators. Possessive: a long run of commas is read once.
_NO_PLACE_STEP = re.compile(r"\W*+(?:" + _NAMES_NO_PLACE + r")")
_A_WORD = re.compile(r"\w")
# Care of, son / daughter / wife of: Indian postal addresses ("c/o Sharma Store",
# "S/o Ramesh"). The slash is required: "C.O.D." is a way to pay.
_CARE_OF = re.compile(r"(?<!\w)[cdsw] ?/ ?o(?!\w)")
# "office pe bhej do", "दुकान पर भेज दीजिए": send it to where I work.
_SENT_TO_WORK = re.compile(
    r"(?<!\w)(?:office|shop|dukaan|dukan|ऑफिस|दफ्तर|दुकान)"
    r"(?: (?:pe|par|mein|me|पे|पर|में))? (?:bhej|deliver|pahuncha|de do|dedo|भेज|पहुं|पहुँ|दे दो|दे दीजिए)"
)


def talks_about_an_address(text: str) -> bool:
    """Whether the customer talks about where to deliver. The whole message then
    stays away from the LLM: it may hold an address none of our patterns know."""
    padded = normalize(text) + " "  # lets a phrase that ends a word also end the text
    if _ADDRESS_TALK_PATTERN.search(padded) is not None:
        return True
    tidied = tidy(text)
    if any(
        match.group(1).casefold() not in _NOT_A_PLACE
        for match in _NUMBER_BEFORE_A_NAME.finditer(tidied)
    ):
        return True
    lowered = tidied.casefold()
    if _names_a_place_after_the_recipient(lowered):
        return True
    return any(
        pattern.search(lowered) is not None
        for pattern in (
            _SENT_TO_A_NUMBER,
            _SENT_TO_A_PLACE,
            _CARE_OF,
            _SENT_TO_WORK,
        )
    )


def _names_a_place_after_the_recipient(lowered: str) -> bool:
    """After "send it to me", skip every phrase known to name no place; any word left
    may be (part of) a place. Linear: the first recipient decides, since no later one
    can follow only known phrases ("send" is none of them)."""
    found = _SENT_TO.search(lowered)
    if found is None:
        return False
    position = found.end()
    while (step := _NO_PLACE_STEP.match(lowered, position)) is not None and step.end() > position:
        position = step.end()
    return _A_WORD.search(lowered, position) is not None


def looks_like_address(clause: str) -> bool:
    # Our own placeholders are not an address: "near [LANDMARK]" is already safe.
    clause = _PLACEHOLDER.sub(" ", clause)
    words = normalize(clause)
    tokens = words.split()
    if any(has_phrase(words, word) for word in _LOCALITY_WORDS):
        return True
    if any(
        token.endswith(suffix) and len(token) > len(suffix)
        for token in tokens
        for suffix in _LOCALITY_SUFFIXES
    ):
        return True
    if any(
        token in _STREET_WORDS and index > 0 and tokens[index - 1] not in _NOT_A_NAME
        for index, token in enumerate(tokens)
    ):
        return True
    if _HOUSE_NUMBER.search(clause) or has_landmark_cue(clause):
        return True
    has_digit = any(ch.isdigit() for ch in clause)
    return has_digit and any(has_phrase(words, word) for word in _STRUCTURE_WORDS)
