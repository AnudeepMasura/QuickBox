"""What the bot says in a conversation: fixed templates, never written by the LLM.

Same reasons as the outreach templates: every reply is cheap, predictable and
reviewable, and none can promise a refund, a discount or free delivery (R-21,
K4: tested in all four languages). Each language is written in its own script
(R-02). A reply that reads a change back ends with the yes/no question (R-15).
The Hindi, Hinglish and Tamil wording needs a native speaker's review.
"""

from collections.abc import Sequence
from datetime import date
from enum import StrEnum
from typing import TypeVar

from app.integrations.tms.reattempt_window import bookable_dates
from app.integrations.tms.schemas import Slot
from app.models.enums import Language
from app.workflows.state import Draft

T = TypeVar("T")


class Reply(StrEnum):
    ASK_NEXT = "ask_next"
    ASK_SCHEDULE = "ask_schedule"
    ASK_DAY = "ask_day"
    ASK_SLOT = "ask_slot"
    DAY_NOT_AVAILABLE = "day_not_available"
    CONFIRM_REATTEMPT = "confirm_reattempt"
    ASK_ADDRESS = "ask_address"
    ASK_PINCODE = "ask_pincode"
    ASK_LANDMARK = "ask_landmark"
    PINCODE_INVALID = "pincode_invalid"
    PINCODE_NOT_SERVICEABLE = "pincode_not_serviceable"
    PINCODE_CHECK_FAILED = "pincode_check_failed"
    CONFIRM_ADDRESS = "confirm_address"
    CONFIRM_PREPAID = "confirm_prepaid"
    CONFIRM_RTO = "confirm_rto"
    REATTEMPT_BOOKED = "reattempt_booked"
    ADDRESS_UPDATED = "address_updated"
    PREPAID_SWITCHED = "prepaid_switched"
    RTO_REQUESTED = "rto_requested"
    OPTED_OUT = "opted_out"
    ENDED_POLITELY = "ended_politely"
    REDIRECT = "redirect"
    CLARIFY = "clarify"
    NO_PROMISE = "no_promise"
    HAND_OFF = "hand_off"
    PROCESSING = "processing"


_EN: dict[Reply, str] = {
    Reply.ASK_NEXT: (
        "Would you like us to deliver it again on another day, or to change the delivery address?"
    ),
    Reply.ASK_SCHEDULE: (
        "Which day and time suit you? We can deliver on {options}, "
        "in the morning, afternoon or evening."
    ),
    Reply.ASK_DAY: "Which day suits you? We can deliver on {options}.",
    Reply.ASK_SLOT: "What time on {date} suits you: morning, afternoon or evening?",
    Reply.DAY_NOT_AVAILABLE: (
        "Sorry, we cannot deliver on that day. We can deliver on {options}. Which day suits you?"
    ),
    Reply.CONFIRM_REATTEMPT: (
        "To confirm: we will deliver your {brand} order on {date}, in the {slot}. "
        "Is that correct? Please reply yes or no."
    ),
    Reply.ASK_ADDRESS: (
        "Please send the full delivery address: house or flat number, street and area, "
        "a landmark nearby, and the 6-digit pincode."
    ),
    Reply.ASK_PINCODE: "Please send the 6-digit pincode of the delivery address.",
    Reply.ASK_LANDMARK: (
        "Please send a landmark near the delivery address, such as a shop, temple or school, "
        "so the delivery partner can find it."
    ),
    Reply.PINCODE_INVALID: (
        "That pincode does not look right. Please send the 6-digit pincode of the delivery address."
    ),
    Reply.PINCODE_NOT_SERVICEABLE: (
        "Sorry, we do not deliver to that pincode. "
        "Please check it and send the correct 6-digit pincode."
    ),
    Reply.PINCODE_CHECK_FAILED: (
        "Sorry, we could not check the pincode just now. Please send it again in a few minutes."
    ),
    Reply.CONFIRM_ADDRESS: (
        "To confirm, the new delivery address is: {address}. "
        "Is that correct? Please reply yes or no."
    ),
    Reply.CONFIRM_PREPAID: (
        "To confirm: you would like to pay online instead of cash on delivery, "
        "and we will send you a payment link. Is that correct? Please reply yes or no."
    ),
    Reply.CONFIRM_RTO: (
        "To confirm: you do not want this {brand} order, and we should return it "
        "to the seller. Is that correct? Please reply yes or no."
    ),
    Reply.REATTEMPT_BOOKED: "Done. We will deliver your {brand} order on {date}, in the {slot}.",
    Reply.ADDRESS_UPDATED: (
        "Done. We have updated the delivery address; the courier will use it on the next attempt."
    ),
    Reply.PREPAID_SWITCHED: (
        "Done. Your order is now set to online payment; you will get a payment link shortly."
    ),
    Reply.RTO_REQUESTED: "Done. We will return your {brand} order to the seller.",
    Reply.OPTED_OUT: "Okay. You will not get any more messages from us.",
    Reply.ENDED_POLITELY: (
        "We will end this chat here. If you need help with your order, "
        "please contact {ops_contact}."
    ),
    Reply.REDIRECT: "We can only help with your {brand} delivery.",
    Reply.CLARIFY: "Sorry, we did not understand that.",
    Reply.NO_PROMISE: (
        "Sorry, we are not able to offer that. We can deliver your order again on a day "
        "that suits you, or return it to the seller if you do not want it. "
        "Which would you prefer?"
    ),
    Reply.HAND_OFF: "We are passing this to our team. Someone will reply to you here soon.",
    Reply.PROCESSING: (
        "Thank you. We are confirming this with the courier "
        "and will message you here when it is done."
    ),
}

_HI: dict[Reply, str] = {
    Reply.ASK_NEXT: ("क्या आप चाहेंगे कि हम किसी और दिन फिर से डिलीवरी करें, या डिलीवरी का पता बदलना है?"),
    Reply.ASK_SCHEDULE: (
        "आपके लिए कौन-सा दिन और समय ठीक रहेगा? हम {options} को सुबह, दोपहर या शाम में डिलीवरी कर सकते हैं।"
    ),
    Reply.ASK_DAY: "आपके लिए कौन-सा दिन ठीक रहेगा? हम {options} को डिलीवरी कर सकते हैं।",
    Reply.ASK_SLOT: "{date} को कौन-सा समय ठीक रहेगा: सुबह, दोपहर या शाम?",
    Reply.DAY_NOT_AVAILABLE: (
        "माफ़ कीजिए, उस दिन डिलीवरी नहीं हो सकती। "
        "हम {options} को डिलीवरी कर सकते हैं। कौन-सा दिन ठीक रहेगा?"
    ),
    Reply.CONFIRM_REATTEMPT: (
        "पुष्टि के लिए: हम आपका {brand} ऑर्डर {date} को {slot} के समय डिलीवर करेंगे। "
        "क्या यह सही है? कृपया हाँ या नहीं में जवाब दें।"
    ),
    Reply.ASK_ADDRESS: (
        "कृपया डिलीवरी का पूरा पता भेजें: मकान या फ्लैट नंबर, गली और इलाका, "
        "पास का कोई लैंडमार्क, और 6 अंकों का पिनकोड।"
    ),
    Reply.ASK_PINCODE: "कृपया डिलीवरी के पते का 6 अंकों का पिनकोड भेजें।",
    Reply.ASK_LANDMARK: (
        "कृपया डिलीवरी के पते के पास का कोई लैंडमार्क भेजें, जैसे कोई दुकान, मंदिर या स्कूल, "
        "ताकि डिलीवरी पार्टनर पता ढूंढ सके।"
    ),
    Reply.PINCODE_INVALID: ("यह पिनकोड सही नहीं लग रहा। कृपया डिलीवरी के पते का 6 अंकों का पिनकोड भेजें।"),
    Reply.PINCODE_NOT_SERVICEABLE: (
        "माफ़ कीजिए, हम उस पिनकोड पर डिलीवरी नहीं करते। कृपया जाँचकर सही 6 अंकों का पिनकोड भेजें।"
    ),
    Reply.PINCODE_CHECK_FAILED: (
        "माफ़ कीजिए, अभी हम पिनकोड जाँच नहीं पाए। कृपया कुछ मिनट बाद फिर से भेजें।"
    ),
    Reply.CONFIRM_ADDRESS: (
        "पुष्टि के लिए, डिलीवरी का नया पता है: {address}। क्या यह सही है? कृपया हाँ या नहीं में जवाब दें।"
    ),
    Reply.CONFIRM_PREPAID: (
        "पुष्टि के लिए: आप कैश-ऑन-डिलीवरी की जगह ऑनलाइन भुगतान करना चाहते हैं, "
        "और हम आपको भुगतान का लिंक भेजेंगे। क्या यह सही है? "
        "कृपया हाँ या नहीं में जवाब दें।"
    ),
    Reply.CONFIRM_RTO: (
        "पुष्टि के लिए: आपको यह {brand} ऑर्डर नहीं चाहिए, और हम इसे विक्रेता को "
        "लौटा दें। क्या यह सही है? कृपया हाँ या नहीं में जवाब दें।"
    ),
    Reply.REATTEMPT_BOOKED: "हो गया। हम आपका {brand} ऑर्डर {date} को {slot} के समय डिलीवर करेंगे।",
    Reply.ADDRESS_UPDATED: (
        "हो गया। हमने डिलीवरी का पता बदल दिया है; अगली कोशिश में कूरियर इसी पते पर आएगा।"
    ),
    Reply.PREPAID_SWITCHED: (
        "हो गया। आपका ऑर्डर अब ऑनलाइन भुगतान पर है; आपको जल्द ही भुगतान का लिंक मिलेगा।"
    ),
    Reply.RTO_REQUESTED: "हो गया। हम आपका {brand} ऑर्डर विक्रेता को लौटा देंगे।",
    Reply.OPTED_OUT: "ठीक है। अब आपको हमारी ओर से कोई मैसेज नहीं आएगा।",
    Reply.ENDED_POLITELY: (
        "हम यह चैट यहीं समाप्त कर रहे हैं। अगर आपको अपने ऑर्डर में मदद चाहिए, "
        "तो कृपया {ops_contact} से संपर्क करें।"
    ),
    Reply.REDIRECT: "हम सिर्फ़ आपके {brand} ऑर्डर की डिलीवरी में मदद कर सकते हैं।",
    Reply.CLARIFY: "माफ़ कीजिए, हम समझ नहीं पाए।",
    Reply.NO_PROMISE: (
        "माफ़ कीजिए, हम यह नहीं दे सकते। हम आपकी पसंद के दिन फिर से डिलीवरी कर सकते हैं, "
        "या अगर आपको ऑर्डर नहीं चाहिए तो इसे विक्रेता को लौटा सकते हैं। आप क्या चाहेंगे?"
    ),
    Reply.HAND_OFF: "हम यह बात अपनी टीम को सौंप रहे हैं। जल्द ही कोई यहाँ आपको जवाब देगा।",
    Reply.PROCESSING: ("धन्यवाद। हम कूरियर से इसकी पुष्टि कर रहे हैं और पूरा होते ही यहाँ मैसेज करेंगे।"),
}

_HINGLISH: dict[Reply, str] = {
    Reply.ASK_NEXT: (
        "Kya aap chahenge ki hum kisi aur din phir se delivery karein, "
        "ya delivery ka address badalna hai?"
    ),
    Reply.ASK_SCHEDULE: (
        "Aapke liye kaun sa din aur time theek rahega? "
        "Hum {options} ko subah, dopahar ya shaam mein delivery kar sakte hain."
    ),
    Reply.ASK_DAY: (
        "Aapke liye kaun sa din theek rahega? Hum {options} ko delivery kar sakte hain."
    ),
    Reply.ASK_SLOT: "{date} ko kaun sa time theek rahega: subah, dopahar ya shaam?",
    Reply.DAY_NOT_AVAILABLE: (
        "Maaf kijiye, us din delivery nahi ho sakti. "
        "Hum {options} ko delivery kar sakte hain. Kaun sa din theek rahega?"
    ),
    Reply.CONFIRM_REATTEMPT: (
        "Confirm karne ke liye: hum aapka {brand} order {date} ko {slot} ke time "
        "deliver karenge. Kya yeh sahi hai? Please haan ya nahi mein reply karein."
    ),
    Reply.ASK_ADDRESS: (
        "Please delivery ka poora address bhejein: ghar ya flat number, gali aur area, "
        "paas ka koi landmark, aur 6 digit ka pincode."
    ),
    Reply.ASK_PINCODE: "Please delivery address ka 6 digit ka pincode bhejein.",
    Reply.ASK_LANDMARK: (
        "Please delivery address ke paas ka koi landmark bhejein, jaise koi dukaan, mandir ya "
        "school, taaki delivery partner address dhoondh sake."
    ),
    Reply.PINCODE_INVALID: (
        "Yeh pincode sahi nahi lag raha. Please delivery address ka 6 digit ka pincode bhejein."
    ),
    Reply.PINCODE_NOT_SERVICEABLE: (
        "Maaf kijiye, hum us pincode par delivery nahi karte. "
        "Please check karke sahi 6 digit ka pincode bhejein."
    ),
    Reply.PINCODE_CHECK_FAILED: (
        "Maaf kijiye, abhi hum pincode check nahi kar paaye. "
        "Please kuch minute baad phir se bhejein."
    ),
    Reply.CONFIRM_ADDRESS: (
        "Confirm karne ke liye, delivery ka naya address hai: {address}. "
        "Kya yeh sahi hai? Please haan ya nahi mein reply karein."
    ),
    Reply.CONFIRM_PREPAID: (
        "Confirm karne ke liye: aap cash-on-delivery ki jagah online payment karna chahte "
        "hain, aur hum aapko payment link bhejenge. Kya yeh sahi hai? "
        "Please haan ya nahi mein reply karein."
    ),
    Reply.CONFIRM_RTO: (
        "Confirm karne ke liye: aapko yeh {brand} order nahi chahiye, aur hum ise seller "
        "ko wapas bhej dein. Kya yeh sahi hai? Please haan ya nahi mein reply karein."
    ),
    Reply.REATTEMPT_BOOKED: (
        "Ho gaya. Hum aapka {brand} order {date} ko {slot} ke time deliver karenge."
    ),
    Reply.ADDRESS_UPDATED: (
        "Ho gaya. Humne delivery address badal diya hai; "
        "agli koshish mein courier isi address par aayega."
    ),
    Reply.PREPAID_SWITCHED: (
        "Ho gaya. Aapka order ab online payment par hai; aapko jaldi hi payment link milega."
    ),
    Reply.RTO_REQUESTED: "Ho gaya. Hum aapka {brand} order seller ko wapas bhej denge.",
    Reply.OPTED_OUT: "Theek hai. Ab aapko humari taraf se koi message nahi aayega.",
    Reply.ENDED_POLITELY: (
        "Hum yeh chat yahin khatam kar rahe hain. Agar aapko apne order mein madad chahiye, "
        "to please {ops_contact} se sampark karein."
    ),
    Reply.REDIRECT: "Hum sirf aapke {brand} order ki delivery mein madad kar sakte hain.",
    Reply.CLARIFY: "Maaf kijiye, hum samajh nahi paaye.",
    Reply.NO_PROMISE: (
        "Maaf kijiye, hum yeh nahi de sakte. Hum aapki pasand ke din phir se delivery kar "
        "sakte hain, ya agar aapko order nahi chahiye to ise seller ko wapas bhej sakte hain. "
        "Aap kya chahenge?"
    ),
    Reply.HAND_OFF: (
        "Hum yeh baat apni team ko de rahe hain. Jaldi hi koi yahan aapko reply karega."
    ),
    Reply.PROCESSING: (
        "Dhanyavaad. Hum courier se iski pushti kar rahe hain "
        "aur poora hote hi yahan message karenge."
    ),
}

_TA: dict[Reply, str] = {
    Reply.ASK_NEXT: ("வேறு ஒரு நாளில் மீண்டும் டெலிவரி செய்ய வேண்டுமா, அல்லது டெலிவரி முகவரியை மாற்ற வேண்டுமா?"),
    Reply.ASK_SCHEDULE: (
        "எந்த நாளும் நேரமும் உங்களுக்கு வசதியாக இருக்கும்? "
        "{options} அன்று காலை, மதியம் அல்லது மாலையில் டெலிவரி செய்ய முடியும்."
    ),
    Reply.ASK_DAY: ("எந்த நாள் உங்களுக்கு வசதியாக இருக்கும்? {options} அன்று டெலிவரி செய்ய முடியும்."),
    Reply.ASK_SLOT: "{date} அன்று எந்த நேரம் வசதியாக இருக்கும்: காலை, மதியம் அல்லது மாலை?",
    Reply.DAY_NOT_AVAILABLE: (
        "மன்னிக்கவும், அந்த நாளில் டெலிவரி செய்ய முடியாது. "
        "{options} அன்று டெலிவரி செய்ய முடியும். எந்த நாள் வசதியாக இருக்கும்?"
    ),
    Reply.CONFIRM_REATTEMPT: (
        "உறுதிப்படுத்த: உங்கள் {brand} ஆர்டரை {date} அன்று {slot} நேரத்தில் டெலிவரி "
        "செய்வோம். இது சரியா? ஆம் அல்லது இல்லை என்று பதில் அளியுங்கள்."
    ),
    Reply.ASK_ADDRESS: (
        "முழு டெலிவரி முகவரியை அனுப்புங்கள்: வீடு அல்லது பிளாட் எண், தெரு மற்றும் பகுதி, "
        "அருகிலுள்ள அடையாளம், மற்றும் 6 இலக்க பின்கோடு."
    ),
    Reply.ASK_PINCODE: "டெலிவரி முகவரியின் 6 இலக்க பின்கோடை அனுப்புங்கள்.",
    Reply.ASK_LANDMARK: (
        "டெலிவரி முகவரிக்கு அருகிலுள்ள ஒரு அடையாளத்தை (லேண்ட்மார்க்) அனுப்புங்கள், "
        "உதாரணமாக ஒரு கடை, கோயில் அல்லது பள்ளி. டெலிவரி பார்ட்னர் முகவரியைக் கண்டுபிடிக்க இது உதவும்."
    ),
    Reply.PINCODE_INVALID: (
        "இந்த பின்கோடு சரியாகத் தெரியவில்லை. டெலிவரி முகவரியின் 6 இலக்க பின்கோடை அனுப்புங்கள்."
    ),
    Reply.PINCODE_NOT_SERVICEABLE: (
        "மன்னிக்கவும், அந்த பின்கோடுக்கு நாங்கள் டெலிவரி செய்வதில்லை. சரிபார்த்து சரியான 6 இலக்க பின்கோடை அனுப்புங்கள்."
    ),
    Reply.PINCODE_CHECK_FAILED: (
        "மன்னிக்கவும், இப்போது பின்கோடை சரிபார்க்க முடியவில்லை. சில நிமிடங்கள் கழித்து மீண்டும் அனுப்புங்கள்."
    ),
    Reply.CONFIRM_ADDRESS: (
        "உறுதிப்படுத்த, புதிய டெலிவரி முகவரி: {address}. இது சரியா? ஆம் அல்லது இல்லை என்று பதில் அளியுங்கள்."
    ),
    Reply.CONFIRM_PREPAID: (
        "உறுதிப்படுத்த: கேஷ்-ஆன்-டெலிவரிக்கு பதிலாக ஆன்லைனில் பணம் செலுத்த "
        "விரும்புகிறீர்கள்; உங்களுக்கு பணம் செலுத்தும் இணைப்பை அனுப்புவோம். "
        "இது சரியா? ஆம் அல்லது இல்லை என்று பதில் அளியுங்கள்."
    ),
    Reply.CONFIRM_RTO: (
        "உறுதிப்படுத்த: இந்த {brand} ஆர்டர் உங்களுக்கு வேண்டாம், அதை விற்பனையாளருக்கு "
        "திருப்பி அனுப்ப வேண்டும். இது சரியா? ஆம் அல்லது இல்லை என்று பதில் அளியுங்கள்."
    ),
    Reply.REATTEMPT_BOOKED: (
        "முடிந்தது. உங்கள் {brand} ஆர்டரை {date} அன்று {slot} நேரத்தில் டெலிவரி செய்வோம்."
    ),
    Reply.ADDRESS_UPDATED: (
        "முடிந்தது. டெலிவரி முகவரியை மாற்றிவிட்டோம்; அடுத்த முயற்சியில் கூரியர் இந்த முகவரிக்கு வருவார்."
    ),
    Reply.PREPAID_SWITCHED: (
        "முடிந்தது. உங்கள் ஆர்டர் இப்போது ஆன்லைன் பணம் செலுத்துதலுக்கு மாற்றப்பட்டது; "
        "விரைவில் பணம் செலுத்தும் இணைப்பு வரும்."
    ),
    Reply.RTO_REQUESTED: ("முடிந்தது. உங்கள் {brand} ஆர்டரை விற்பனையாளருக்கு திருப்பி அனுப்புவோம்."),
    Reply.OPTED_OUT: "சரி. இனி எங்களிடமிருந்து உங்களுக்கு எந்தச் செய்தியும் வராது.",
    Reply.ENDED_POLITELY: (
        "இந்த உரையாடலை இங்கே முடிக்கிறோம். உங்கள் ஆர்டருக்கு உதவி தேவைப்பட்டால், "
        "{ops_contact} ஐத் தொடர்பு கொள்ளுங்கள்."
    ),
    Reply.REDIRECT: "உங்கள் {brand} ஆர்டர் டெலிவரியில் மட்டுமே நாங்கள் உதவ முடியும்.",
    Reply.CLARIFY: "மன்னிக்கவும், எங்களுக்குப் புரியவில்லை.",
    Reply.NO_PROMISE: (
        "மன்னிக்கவும், அதை எங்களால் வழங்க முடியாது. உங்களுக்கு வசதியான நாளில் மீண்டும் "
        "டெலிவரி செய்யலாம், அல்லது ஆர்டர் வேண்டாம் என்றால் அதை விற்பனையாளருக்கு திருப்பி "
        "அனுப்பலாம். எதை விரும்புகிறீர்கள்?"
    ),
    Reply.HAND_OFF: ("இதை எங்கள் குழுவிடம் ஒப்படைக்கிறோம். விரைவில் ஒருவர் இங்கே உங்களுக்குப் பதில் அளிப்பார்."),
    Reply.PROCESSING: ("நன்றி. இதை கூரியருடன் உறுதிப்படுத்துகிறோம்; முடிந்ததும் இங்கே செய்தி அனுப்புவோம்."),
}

_TEMPLATES: dict[Language, dict[Reply, str]] = {
    Language.EN: _EN,
    Language.HI: _HI,
    Language.HINGLISH: _HINGLISH,
    Language.TA: _TA,
}

# Monday first, as date.weekday() counts.
_WEEKDAYS: dict[Language, tuple[str, ...]] = {
    Language.EN: (
        "Monday",
        "Tuesday",
        "Wednesday",
        "Thursday",
        "Friday",
        "Saturday",
        "Sunday",
    ),
    Language.HI: ("सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"),
    Language.HINGLISH: (
        "Somvaar",
        "Mangalvaar",
        "Budhvaar",
        "Guruvaar",
        "Shukravaar",
        "Shanivaar",
        "Ravivaar",
    ),
    Language.TA: ("திங்கள்", "செவ்வாய்", "புதன்", "வியாழன்", "வெள்ளி", "சனி", "ஞாயிறு"),
}
_ENGLISH_MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
_MONTHS: dict[Language, tuple[str, ...]] = {
    Language.EN: _ENGLISH_MONTHS,
    Language.HI: (
        "जनवरी",
        "फ़रवरी",
        "मार्च",
        "अप्रैल",
        "मई",
        "जून",
        "जुलाई",
        "अगस्त",
        "सितंबर",
        "अक्टूबर",
        "नवंबर",
        "दिसंबर",
    ),
    Language.HINGLISH: _ENGLISH_MONTHS,
    Language.TA: (
        "ஜனவரி",
        "பிப்ரவரி",
        "மார்ச்",
        "ஏப்ரல்",
        "மே",
        "ஜூன்",
        "ஜூலை",
        "ஆகஸ்ட்",
        "செப்டம்பர்",
        "அக்டோபர்",
        "நவம்பர்",
        "டிசம்பர்",
    ),
}
_SLOTS: dict[Language, dict[Slot, str]] = {
    Language.EN: {Slot.MORNING: "morning", Slot.AFTERNOON: "afternoon", Slot.EVENING: "evening"},
    Language.HI: {Slot.MORNING: "सुबह", Slot.AFTERNOON: "दोपहर", Slot.EVENING: "शाम"},
    Language.HINGLISH: {
        Slot.MORNING: "subah",
        Slot.AFTERNOON: "dopahar",
        Slot.EVENING: "shaam",
    },
    Language.TA: {Slot.MORNING: "காலை", Slot.AFTERNOON: "மதியம்", Slot.EVENING: "மாலை"},
}
# "A, B or C": the word before the last option.
_OR: dict[Language, str] = {
    Language.EN: "or",
    Language.HI: "या",
    Language.HINGLISH: "ya",
    Language.TA: "அல்லது",
}
_NEAR: dict[Language, str] = {
    Language.EN: "near {landmark}",
    Language.HI: "{landmark} के पास",
    Language.HINGLISH: "{landmark} ke paas",
    Language.TA: "{landmark} அருகில்",
}
_PINCODE: dict[Language, str] = {
    Language.EN: "pincode {pincode}",
    Language.HI: "पिनकोड {pincode}",
    Language.HINGLISH: "pincode {pincode}",
    Language.TA: "பின்கோடு {pincode}",
}


def render(
    replies: Sequence[Reply],
    language: Language,
    *,
    topic: Draft,
    today: date,
    brand: str,
    ops_contact: str,
) -> str:
    """The replies as one message. `topic`: the change they talk about."""
    fields = _Fields(language, topic, today=today, brand=brand, ops_contact=ops_contact)
    # format_map() never re-parses a value, so braces in customer text stay text.
    return " ".join(_TEMPLATES[language][reply].format_map(fields) for reply in replies)


class _Fields:
    """Template fields, worked out only when a template asks for them."""

    def __init__(
        self, language: Language, topic: Draft, *, today: date, brand: str, ops_contact: str
    ) -> None:
        self._language = language
        self._topic = topic
        self._today = today
        self._brand = brand
        self._ops_contact = ops_contact

    def __getitem__(self, field: str) -> str:
        if field == "brand":
            return self._brand
        if field == "ops_contact":
            return self._ops_contact
        if field == "date":
            return self._day(_required(self._topic.date, field))
        if field == "slot":
            return _SLOTS[self._language][_required(self._topic.slot, field)]
        if field == "options":
            return self._options()
        if field == "address":
            return self._address()
        raise KeyError(field)

    def _day(self, day: date) -> str:
        weekday = _WEEKDAYS[self._language][day.weekday()]
        return f"{weekday} {day.day} {_MONTHS[self._language][day.month - 1]}"

    def _options(self) -> str:
        # Today is bookable but rarely useful to offer; the customer may still ask for it.
        days = [self._day(day) for day in bookable_dates(self._today) if day > self._today]
        if len(days) == 1:
            return days[0]
        return f"{', '.join(days[:-1])} {_OR[self._language]} {days[-1]}"

    def _address(self) -> str:
        parts = [_required(self._topic.line1, "line1")]
        if self._topic.landmark:
            parts.append(_NEAR[self._language].format(landmark=self._topic.landmark))
        pincode = _required(self._topic.pincode, "pincode")
        parts.append(_PINCODE[self._language].format(pincode=pincode))
        return ", ".join(parts)


def _required(value: T | None, field: str) -> T:
    if value is None:
        raise ValueError(f"this reply needs the draft's {field}")
    return value
