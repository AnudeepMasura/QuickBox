"""Local requests (Phase 12): pay online, send it back, abuse. Precision first.

Prepaid and return are read back before any write, so a false hit costs a turn.
Abuse ends the conversation, so only unmistakable insults count.
"""

import time

import pytest

from app.nlu.requests import Request, local_request


@pytest.mark.parametrize(
    "text",
    [
        "Is online payment possible?",
        "Please share the payment link",
        "I'll pay via GPay",
        "can i pay with my debit card",
        "online payment ho jayega kya",
        "link bhejo main paytm kar dunga",
        "card se pay karunga",
        "क्या ऑनलाइन भुगतान हो सकता है",
        "पेमेंट लिंक भेजिए",
        "मैं यूपीआई से पैसे दूँगा",
        "ஆன்லைன் பேமெண்ட் செய்யலாமா",
        "ஜிபே மூலம் பணம் அனுப்புகிறேன்",
    ],
)
def test_asking_to_pay_online(text: str) -> None:
    assert local_request(text) is Request.PAY_ONLINE


@pytest.mark.parametrize(
    "text",
    [
        "I did not order anything, return the package",
        "not interested, cancel my order",
        "please send this back to the seller",
        "I don't want the order",
        "mujhe nahi chahiye ye order",
        "vapas bhej do isko",
        "cancel kar do order",
        "यह पार्सल वापस भेज दीजिए",
        "मुझे नहीं चाहिए",
        "ऑर्डर रद्द कर दीजिए",
        "எனக்கு வேண்டாம், திருப்பி அனுப்பிடுங்க",
        "ஆர்டர் கேன்சல் செய்யுங்கள்",
    ],
)
def test_asking_to_send_it_back(text: str) -> None:
    assert local_request(text) is Request.RETURN


@pytest.mark.parametrize(
    "text",
    [
        "you are a bunch of idiots",
        "ullu ke patthe ho tum",
        "kamine log ho tum",
        "तुम सब गधे हो",
        "नालायक लोग",
        "முட்டாள் கம்பெனி",
        "அறிவில்லாத ஆட்கள்",
        # A whole-word insult as the last word: the padding lets it end the message.
        "you people are fools",
        "tu gadha",
        # The speaker is only in another clause: still aimed at us.
        "You idiots, I already told you twice",
    ],
)
def test_unmistakable_abuse(text: str) -> None:
    assert local_request(text) is Request.ABUSE


@pytest.mark.parametrize(
    "text",
    [
        # Payment words that ask for nothing.
        "I ordered it online last week",
        "I don't want to pay online",
        "online payment nahi karna",
        "my card got blocked yesterday",
        # A return turned down.
        "Don't send it back, I want it",
        "wapas mat bhejna",
        "please don't return it",
        "திருப்பி அனுப்ப வேண்டாம்",  # don't send it back
        # Complaints are not abuse; borderline words go to the LLM.
        "your service is really bad",
        "the delivery guy was rude",
        "Pagal ho kya, baar baar message kyun",
        "stupid people, can't do one job",  # "stupid" is said of things too often
        "Is this a foolproof process?",
        "Can you deliver to Gadhada tomorrow?",  # a town, not "gadha"
        # Two requests at once: the LLM decides.
        "idiots, send it back",
        "I don't want to pay cash, can I pay online or return it",
        # Nothing of the kind.
        "Deliver tomorrow evening",
        "Yes, correct",
        "",
    ],
)
def test_anything_else_is_not_settled_here(text: str) -> None:
    assert local_request(text) is None


@pytest.mark.parametrize(
    "text",
    [
        # Said of a thing.
        "Sorry, my stupid phone was switched off",
        "The network here is so dumb",
        # A verb.
        "Don't try to fool me, the parcel never came",
        "You can't fool customers like this",
        # Said of oneself.
        "I'm such an idiot, I gave the wrong pincode",
        "main bhi kitna bewakoof hoon",
        "मैं भी कितना बेवकूफ हूँ",
        "நான் ஒரு முட்டாள், தப்பான நேரம் சொன்னேன்",  # I'm a fool, I gave the wrong time
    ],
)
def test_insult_words_not_aimed_at_anyone_else_go_to_the_llm(text: str) -> None:
    # Abuse ends the conversation, so a customer cursing their phone or themselves
    # must never lose the rescue: the LLM reads these.
    assert local_request(text) is None


@pytest.mark.parametrize(
    "text",
    ["upi " * 5000, " " * 20000 + "x", "dont " * 5000 + "send it back", "idiot," * 5000],
    ids=["repeated-phrase", "whitespace-run", "many-blockers", "many-clauses"],
)
def test_hostile_input_stays_fast(text: str) -> None:
    started = time.perf_counter()
    local_request(text)
    assert time.perf_counter() - started < 1.0
