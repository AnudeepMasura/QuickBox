"""Fixed outreach messages: the opener (R-01) and the one reminder (R-04).

Templates, not the LLM: they go out to every customer, so they must be cheap,
predictable and reviewable. Rules they follow:
- Written in the customer's language *and script* (R-02); Hinglish is Roman.
- No promise of refunds, discounts or free delivery (R-21).
- Every message says how to stop messages (R-20).
- No date words like "today": the backlog holds NDRs that are days old (A7).
The Hindi, Hinglish and Tamil wording should get a native speaker's review
before real customers see it.
"""

from app.models.enums import Language, ReasonCode

# docs/02-pilot-data.md "Language by city": each pilot city has exactly one
# non-null preferred_language, so a missing one defaults from the city (A9).
CITY_LANGUAGES: dict[str, Language] = {
    "delhi": Language.HI,
    "jaipur": Language.HI,
    "lucknow": Language.HI,
    "mumbai": Language.HI,
    "patna": Language.HI,
    "chennai": Language.TA,
    "coimbatore": Language.TA,
    "bengaluru": Language.EN,
    "hyderabad": Language.EN,
    "pune": Language.EN,
}
FALLBACK_LANGUAGE = Language.EN


def opening_language(preferred: Language | None, city: str) -> Language:
    """The language of our first message. The customer's own reply language wins later."""
    if preferred is not None:
        return preferred
    return CITY_LANGUAGES.get(city.strip().casefold(), FALLBACK_LANGUAGE)


_GREETING: dict[Language, str] = {
    Language.EN: "Hi {name}, this is Dellivery about your {brand} order.",
    Language.HI: "नमस्ते {name}, हम Dellivery से आपके {brand} ऑर्डर के बारे में बात कर रहे हैं।",
    Language.HINGLISH: (
        "Namaste {name}, hum Dellivery se aapke {brand} order ke baare mein baat kar rahe hain."
    ),
    Language.TA: ("வணக்கம் {name}, உங்கள் {brand} ஆர்டர் பற்றி Dellivery-இலிருந்து தொடர்பு கொள்கிறோம்."),
}

_WHAT_HAPPENED: dict[Language, dict[ReasonCode, str]] = {
    Language.EN: {
        ReasonCode.CUSTOMER_NOT_REACHABLE: (
            "Our courier could not reach you on the last delivery attempt."
        ),
        ReasonCode.ADDRESS_ISSUE: (
            "Our courier could not find your address on the last delivery attempt."
        ),
        ReasonCode.FUTURE_DELIVERY_REQUESTED: "You asked us to deliver it on another day.",
        ReasonCode.CUSTOMER_REFUSED: "The delivery was refused on the last attempt.",
        ReasonCode.COD_NOT_READY: (
            "The cash-on-delivery payment was not ready on the last attempt."
        ),
    },
    Language.HI: {
        ReasonCode.CUSTOMER_NOT_REACHABLE: (
            "पिछली डिलीवरी कोशिश पर हमारा कूरियर आपसे संपर्क नहीं कर पाया।"
        ),
        ReasonCode.ADDRESS_ISSUE: "पिछली डिलीवरी कोशिश पर हमारे कूरियर को आपका पता नहीं मिला।",
        ReasonCode.FUTURE_DELIVERY_REQUESTED: "आपने डिलीवरी किसी और दिन करने को कहा था।",
        ReasonCode.CUSTOMER_REFUSED: "पिछली कोशिश पर डिलीवरी लेने से मना किया गया।",
        ReasonCode.COD_NOT_READY: "पिछली कोशिश पर कैश-ऑन-डिलीवरी का भुगतान तैयार नहीं था।",
    },
    Language.HINGLISH: {
        ReasonCode.CUSTOMER_NOT_REACHABLE: (
            "Pichhli delivery koshish par hamara courier aapse sampark nahi kar paaya."
        ),
        ReasonCode.ADDRESS_ISSUE: (
            "Pichhli delivery koshish par hamare courier ko aapka address nahi mila."
        ),
        ReasonCode.FUTURE_DELIVERY_REQUESTED: "Aapne delivery kisi aur din karne ko kaha tha.",
        ReasonCode.CUSTOMER_REFUSED: "Pichhli koshish par delivery lene se mana kiya gaya.",
        ReasonCode.COD_NOT_READY: (
            "Pichhli koshish par cash-on-delivery ka payment ready nahi tha."
        ),
    },
    Language.TA: {
        ReasonCode.CUSTOMER_NOT_REACHABLE: (
            "கடந்த டெலிவரி முயற்சியில் எங்கள் கூரியர் உங்களைத் தொடர்பு கொள்ள முடியவில்லை."
        ),
        ReasonCode.ADDRESS_ISSUE: (
            "கடந்த டெலிவரி முயற்சியில் எங்கள் கூரியருக்கு உங்கள் முகவரி கிடைக்கவில்லை."
        ),
        ReasonCode.FUTURE_DELIVERY_REQUESTED: "டெலிவரியை வேறு ஒரு நாளில் செய்யச் சொன்னீர்கள்.",
        ReasonCode.CUSTOMER_REFUSED: "கடந்த முயற்சியில் டெலிவரி மறுக்கப்பட்டது.",
        ReasonCode.COD_NOT_READY: "கடந்த முயற்சியில் கேஷ்-ஆன்-டெலிவரி பணம் தயாராக இல்லை.",
    },
}

_ASK: dict[Language, str] = {
    Language.EN: "How would you like us to proceed? Just reply here. Reply STOP to stop messages.",
    Language.HI: "आप कैसे आगे बढ़ना चाहेंगे? बस यहाँ जवाब दें। मैसेज बंद करने के लिए STOP लिखें।",
    Language.HINGLISH: (
        "Aap kaise aage badhna chahenge? Bas yahan reply karein. "
        "Messages band karne ke liye STOP likhein."
    ),
    Language.TA: (
        "எப்படித் தொடர விரும்புகிறீர்கள்? இங்கே பதில் அளியுங்கள். செய்திகளை நிறுத்த STOP என்று அனுப்புங்கள்."
    ),
}

_REMINDER: dict[Language, str] = {
    Language.EN: (
        "Hi {name}, a reminder about your {brand} delivery. "
        "Reply here so we can arrange it. Reply STOP to stop messages."
    ),
    Language.HI: (
        "नमस्ते {name}, आपके {brand} ऑर्डर की डिलीवरी के बारे में याद दिला रहे हैं। "
        "यहाँ जवाब दें ताकि हम इसे आगे बढ़ा सकें। मैसेज बंद करने के लिए STOP लिखें।"
    ),
    Language.HINGLISH: (
        "Namaste {name}, aapke {brand} order ki delivery ke baare mein yaad dila rahe hain. "
        "Yahan reply karein taaki hum ise aage badha sakein. "
        "Messages band karne ke liye STOP likhein."
    ),
    Language.TA: (
        "வணக்கம் {name}, உங்கள் {brand} ஆர்டர் டெலிவரி பற்றி நினைவூட்டுகிறோம். "
        "நாங்கள் ஏற்பாடு செய்ய இங்கே பதில் அளியுங்கள். "
        "செய்திகளை நிறுத்த STOP என்று அனுப்புங்கள்."
    ),
}


def opener(language: Language, reason: ReasonCode, *, name: str, brand: str) -> str:
    # format() never re-parses the values, so braces in a name stay text.
    greeting = _GREETING[language].format(name=name, brand=brand)
    return f"{greeting} {_WHAT_HAPPENED[language][reason]} {_ASK[language]}"


def reminder(language: Language, *, name: str, brand: str) -> str:
    return _REMINDER[language].format(name=name, brand=brand)
