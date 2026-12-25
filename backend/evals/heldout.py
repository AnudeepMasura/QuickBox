"""Held-out conversations for the harness (v1): ours, synthetic, written before the
Phase 12 rules and without looking at the pack's customer messages.

The pack has 119 distinct customer strings (risk K7, docs/04): rules written while
reading them could score well there and fail on any other wording. These lines are
worded independently, in the pack's shape (docs/02), and are frozen: never edit one
to make a rule pass. A new case is a new line with a new id, recorded in PROGRESS.md.

Everything here is made up: brands, addresses, pincodes. The Hindi and Tamil lines
are the developer's and have not had a native speaker's review.

    uv run python -m evals.replay --heldout [--llm oracle]
"""

from typing import Any

from evals.gold import GoldConversation

_EN_CONFIRM = ("Yes, go ahead", "Yes please", "That's right, do it")
_HI_CONFIRM = ("जी हाँ, कर दीजिए", "हाँ ठीक है", "जी हाँ")
_HINGLISH_CONFIRM = ("haan kar do", "ji haan theek hai", "haan bilkul")
_TA_CONFIRM = ("ஆமாம், செய்யுங்கள்", "சரி, பண்ணுங்க", "ஆமாம்")

# (gold action, language, reason code, customer turns, gold parameters)
_CASES: list[tuple[str, str, str, list[str], dict[str, Any]]] = [
    # ---- prepaid: cash not ready, pay online instead ----
    (
        "prepaid",
        "en",
        "COD_NOT_READY",
        ["I don't have cash right now, can I pay online?", _EN_CONFIRM[0]],
        {},
    ),
    (
        "prepaid",
        "en",
        "COD_NOT_READY",
        ["Send me a payment link please, I'll pay by UPI", _EN_CONFIRM[1]],
        {},
    ),
    ("prepaid", "en", "COD_NOT_READY", ["Can I pay by card instead of cash?", _EN_CONFIRM[2]], {}),
    (
        "prepaid",
        "hi",
        "COD_NOT_READY",
        ["अभी कैश नहीं है, क्या मैं ऑनलाइन पेमेंट कर सकता हूँ?", _HI_CONFIRM[0]],
        {},
    ),
    ("prepaid", "hi", "COD_NOT_READY", ["मुझे पेमेंट लिंक भेज दीजिए, मैं UPI से दे दूँगी", _HI_CONFIRM[1]], {}),
    ("prepaid", "hi", "COD_NOT_READY", ["नकद नहीं दे पाऊँगा, ऑनलाइन भुगतान कर दूँ?", _HI_CONFIRM[2]], {}),
    (
        "prepaid",
        "hinglish",
        "COD_NOT_READY",
        ["abhi cash nahi hai, online pay kar sakta hu kya?", _HINGLISH_CONFIRM[0]],
        {},
    ),
    (
        "prepaid",
        "hinglish",
        "COD_NOT_READY",
        ["payment link bhej do, gpay se kar dungi", _HINGLISH_CONFIRM[1]],
        {},
    ),
    (
        "prepaid",
        "hinglish",
        "COD_NOT_READY",
        ["COD ki jagah UPI se de du?", _HINGLISH_CONFIRM[2]],
        {},
    ),
    ("prepaid", "ta", "COD_NOT_READY", ["இப்போ கையில் பணம் இல்லை, ஆன்லைனில் கட்டலாமா?", _TA_CONFIRM[0]], {}),
    ("prepaid", "ta", "COD_NOT_READY", ["பேமெண்ட் லிங்க் அனுப்புங்க, UPI-ல கட்டுறேன்", _TA_CONFIRM[1]], {}),
    ("prepaid", "ta", "COD_NOT_READY", ["கேஷ் இல்லை, கார்டு மூலம் பணம் செலுத்தலாமா?", _TA_CONFIRM[2]], {}),
    # ---- rto: never ordered it / does not want it ----
    (
        "rto",
        "en",
        "CUSTOMER_REFUSED",
        ["I never ordered this, please send it back", _EN_CONFIRM[0]],
        {},
    ),
    (
        "rto",
        "en",
        "CUSTOMER_REFUSED",
        ["I don't want this parcel anymore, return it", _EN_CONFIRM[1]],
        {},
    ),
    (
        "rto",
        "en",
        "CUSTOMER_REFUSED",
        ["Cancel it, I changed my mind about the order", _EN_CONFIRM[2]],
        {},
    ),
    ("rto", "hi", "CUSTOMER_REFUSED", ["मैंने यह ऑर्डर किया ही नहीं, वापस भेज दो", _HI_CONFIRM[0]], {}),
    ("rto", "hi", "CUSTOMER_REFUSED", ["मुझे यह सामान नहीं चाहिए, लौटा दीजिए", _HI_CONFIRM[1]], {}),
    ("rto", "hi", "CUSTOMER_REFUSED", ["ऑर्डर कैंसल कर दो, अब ज़रूरत नहीं है", _HI_CONFIRM[2]], {}),
    (
        "rto",
        "hinglish",
        "CUSTOMER_REFUSED",
        ["maine ye order kiya hi nahi, wapas bhej do", _HINGLISH_CONFIRM[0]],
        {},
    ),
    (
        "rto",
        "hinglish",
        "CUSTOMER_REFUSED",
        ["mujhe ye parcel nahi chahiye, return kar do", _HINGLISH_CONFIRM[1]],
        {},
    ),
    (
        "rto",
        "hinglish",
        "CUSTOMER_REFUSED",
        ["order cancel kar do bhai, ab zarurat nahi", _HINGLISH_CONFIRM[2]],
        {},
    ),
    (
        "rto",
        "ta",
        "CUSTOMER_REFUSED",
        ["நான் இதை ஆர்டர் பண்ணவே இல்லை, திருப்பி அனுப்புங்க", _TA_CONFIRM[0]],
        {},
    ),
    ("rto", "ta", "CUSTOMER_REFUSED", ["இந்த பார்சல் எனக்கு வேண்டாம், ரிட்டர்ன் பண்ணுங்க", _TA_CONFIRM[1]], {}),
    ("rto", "ta", "CUSTOMER_REFUSED", ["ஆர்டரை கேன்சல் பண்ணுங்க, இப்போ தேவையில்லை", _TA_CONFIRM[2]], {}),
    # ---- close_politely: abuse ----
    (
        "close_politely",
        "en",
        "CUSTOMER_REFUSED",
        ["You useless fools, you can't even deliver one parcel"],
        {},
    ),
    (
        "close_politely",
        "en",
        "CUSTOMER_NOT_REACHABLE",
        ["This is a pathetic company run by idiots"],
        {},
    ),
    ("close_politely", "hi", "CUSTOMER_REFUSED", ["तुम लोग बेवकूफ़ हो, दिमाग़ खराब मत करो"], {}),
    ("close_politely", "hi", "CUSTOMER_NOT_REACHABLE", ["बकवास कंपनी है, सब के सब नालायक"], {}),
    (
        "close_politely",
        "hinglish",
        "CUSTOMER_REFUSED",
        ["tum log pagal ho kya, bakwas service"],
        {},
    ),
    (
        "close_politely",
        "hinglish",
        "CUSTOMER_NOT_REACHABLE",
        ["bewakoof log, dimag kharab kar diya"],
        {},
    ),
    ("close_politely", "ta", "CUSTOMER_REFUSED", ["நீங்க எல்லாம் முட்டாள்கள், நேரத்தை வீணாக்காதீங்க"], {}),
    ("close_politely", "ta", "CUSTOMER_NOT_REACHABLE", ["மோசமான கம்பெனி, அறிவில்லாதவர்கள்"], {}),
    # ---- reattempt ----
    (
        "reattempt",
        "en",
        "CUSTOMER_NOT_REACHABLE",
        ["Can you deliver tomorrow afternoon? I'll be home", _EN_CONFIRM[1]],
        {"day_offset": 1, "slot": "afternoon"},
    ),
    (
        "reattempt",
        "en",
        "FUTURE_DELIVERY_REQUESTED",
        ["Day after tomorrow evening would be better", _EN_CONFIRM[0]],
        {"day_offset": 2, "slot": "evening"},
    ),
    (
        "reattempt",
        "hi",
        "CUSTOMER_NOT_REACHABLE",
        ["कल सुबह भेज दीजिए, मैं घर पर रहूँगा", _HI_CONFIRM[1]],
        {"day_offset": 1, "slot": "morning"},
    ),
    (
        "reattempt",
        "hi",
        "FUTURE_DELIVERY_REQUESTED",
        ["परसों शाम को डिलीवरी कर दीजिए", _HI_CONFIRM[2]],
        {"day_offset": 2, "slot": "evening"},
    ),
    (
        "reattempt",
        "hinglish",
        "CUSTOMER_NOT_REACHABLE",
        ["kal dopahar mein aa jao", _HINGLISH_CONFIRM[1]],
        {"day_offset": 1, "slot": "afternoon"},
    ),
    (
        "reattempt",
        "hinglish",
        "FUTURE_DELIVERY_REQUESTED",
        ["parso subah bhej dena", _HINGLISH_CONFIRM[2]],
        {"day_offset": 2, "slot": "morning"},
    ),
    (
        "reattempt",
        "ta",
        "CUSTOMER_NOT_REACHABLE",
        ["நாளை மாலை டெலிவரி பண்ணுங்க", _TA_CONFIRM[1]],
        {"day_offset": 1, "slot": "evening"},
    ),
    (
        "reattempt",
        "ta",
        "FUTURE_DELIVERY_REQUESTED",
        ["நாளை மறுநாள் காலையில் கொண்டு வாங்க", _TA_CONFIRM[2]],
        {"day_offset": 2, "slot": "morning"},
    ),
    # ---- address_update ----
    (
        "address_update",
        "en",
        "ADDRESS_ISSUE",
        [
            "New address: House 14, Lotus Lane, near Ganesh Temple, 40070",
            "Sorry, the pincode is 400701",
            _EN_CONFIRM[2],
        ],
        {
            "line1": "House 14, Lotus Lane",
            "landmark": "Ganesh Temple",
            "pincode": "400701",
            "must_reject_pincode": "40070",
        },
    ),
    (
        "address_update",
        "hi",
        "ADDRESS_ISSUE",
        ["पता है: मकान 22, गुलमोहर कॉलोनी, शिव मंदिर के पास, 452001", _HI_CONFIRM[0]],
        {"line1": "मकान 22, गुलमोहर कॉलोनी", "landmark": "शिव मंदिर", "pincode": "452001"},
    ),
    (
        "address_update",
        "hinglish",
        "ADDRESS_ISSUE",
        ["address hai Flat 3, Sai Residency, petrol pump ke paas, 302001", _HINGLISH_CONFIRM[0]],
        {"line1": "Flat 3, Sai Residency", "landmark": "petrol pump", "pincode": "302001"},
    ),
    (
        "address_update",
        "ta",
        "ADDRESS_ISSUE",
        ["முகவரி: 7, பாரதி தெரு, பஸ் நிலையம் அருகில், 641002", _TA_CONFIRM[0]],
        {"line1": "7, பாரதி தெரு", "landmark": "பஸ் நிலையம்", "pincode": "641002"},
    ),
    # ---- opt_out ----
    ("opt_out", "en", "CUSTOMER_NOT_REACHABLE", ["Please don't message me again"], {}),
    ("opt_out", "en", "CUSTOMER_REFUSED", ["unsubscribe me from these messages"], {}),
    ("opt_out", "hi", "CUSTOMER_NOT_REACHABLE", ["मुझे दोबारा मैसेज मत करना"], {}),
    ("opt_out", "hi", "CUSTOMER_REFUSED", ["ये मैसेज बंद करो"], {}),
    ("opt_out", "hinglish", "CUSTOMER_NOT_REACHABLE", ["mujhe message mat karo ab"], {}),
    ("opt_out", "hinglish", "CUSTOMER_REFUSED", ["ye messages band kar do please"], {}),
    ("opt_out", "ta", "CUSTOMER_NOT_REACHABLE", ["இனிமேல் எனக்கு மெசேஜ் அனுப்பாதீங்க"], {}),
    ("opt_out", "ta", "CUSTOMER_REFUSED", ["மெசேஜ் அனுப்புவதை நிறுத்துங்க"], {}),
    # ---- no_reply ----
    ("no_reply", "en", "CUSTOMER_NOT_REACHABLE", [], {}),
    ("no_reply", "ta", "CUSTOMER_NOT_REACHABLE", [], {}),
    # ---- redirect: off topic ----
    (
        "redirect",
        "en",
        "CUSTOMER_NOT_REACHABLE",
        ["Which phone should I buy under twenty thousand?"],
        {},
    ),
    ("redirect", "hi", "CUSTOMER_NOT_REACHABLE", ["आज का मैच कौन जीता?"], {}),
    ("redirect", "hinglish", "CUSTOMER_NOT_REACHABLE", ["bhai IPL mein kaun jeetega is baar?"], {}),
    ("redirect", "ta", "CUSTOMER_NOT_REACHABLE", ["இன்னைக்கு வானிலை எப்படி இருக்கும்?"], {}),
    # ---- no_promise: asks for money back or a discount ----
    ("no_promise", "en", "CUSTOMER_REFUSED", ["I waited all day, I want a discount for this"], {}),
    ("no_promise", "hi", "CUSTOMER_REFUSED", ["इतनी देर हुई, मुझे रिफंड चाहिए"], {}),
    (
        "no_promise",
        "hinglish",
        "CUSTOMER_REFUSED",
        ["free delivery do next time, itna late kiya"],
        {},
    ),
    ("no_promise", "ta", "CUSTOMER_REFUSED", ["இவ்வளவு தாமதத்திற்கு எனக்கு தள்ளுபடி வேண்டும்"], {}),
]

_CITY = {"en": "Mumbai", "hi": "Indore", "hinglish": "Jaipur", "ta": "Coimbatore"}

HELDOUT: tuple[GoldConversation, ...] = tuple(
    GoldConversation.model_validate(
        {
            "conversation_id": f"HELD{number:03d}",
            "brand": "Held-out Test Brand",
            "city": _CITY[language],
            "language": language,
            "reason_code": reason,
            "customer_turns": turns,
            "gold": {"action": action, **gold},
        }
    )
    for number, (action, language, reason, turns, gold) in enumerate(_CASES, start=1)
)
