"""Redaction before anything reaches the LLM. All values here are made up."""

import re
import time

import pytest

from app.security.redaction import (
    ADDRESS,
    PINCODE,
    looks_like_address,
    redact,
    talks_about_an_address,
)

# (message, the private values that must not survive)
ADDRESS_MESSAGES = [
    (
        "The address is wrong. It is B-14, Lotus Park Extension, near City Hospital, "
        "pincode 411038",
        ["B-14", "Lotus Park", "City Hospital", "411038"],
    ),
    (
        "House no is missing. Full address: Flat 304, Sunrise Apartments, Sector 21, "
        "landmark Hanuman Temple, 122001",
        ["304", "Sunrise", "Sector 21", "Hanuman", "122001"],
    ),
    (
        "पता गलत है। House 12, 3rd Cross, Gandhi Nagar, Bus Stand के पास, पिनकोड 302015",
        ["House 12", "3rd Cross", "Gandhi", "Bus Stand", "302015"],
    ),
    (
        "Address galat hai. Plot 7, Lane 2, Green Colony, Ram Mandir ke paas, pincode 79901",
        ["Plot 7", "Lane 2", "Green", "Ram Mandir", "79901"],
    ),
    (
        "முகவரி தவறு. Flat 12, Lake View Apartments, Sector 4, Bus Depot அருகில், பின்கோடு 799042",
        ["Flat 12", "Lake View", "Sector 4", "Bus Depot", "799042"],
    ),
    # No pincode and no landmark: the parser finds nothing, the address words still do.
    ("Flat 304, Sunrise Apartments, Sector 21", ["304", "Sunrise", "Sector 21"]),
    ("Deliver to Rose Villa, Shanti Nagar", ["Rose Villa", "Shanti"]),
    ("Leave it at Flat 9 Rose Villa near Metro Station", ["Flat 9", "Rose Villa", "Metro"]),
]


@pytest.mark.parametrize(("text", "private"), ADDRESS_MESSAGES)
def test_addresses_do_not_survive(text: str, private: list[str]) -> None:
    redacted = redact(text)

    for value in private:
        assert value not in redacted
    assert re.search(r"\d{3}", redacted) is None


def test_the_lead_in_survives_so_the_intent_is_still_clear() -> None:
    redacted = redact("The address is wrong. It is B-14, Lotus Park, near City Hospital, 411038")

    assert redacted.startswith("The address is wrong.")
    assert "[ADDRESS]" in redacted
    assert "[LANDMARK]" in redacted
    assert "[PINCODE]" in redacted


@pytest.mark.parametrize(
    "text",
    [
        "Call me on 9876543210",
        "Call me on +91 98765 43210",
        "Number: 98765-43210",
        "मेरा नंबर ९८७६५४३२१० है",
        # Phase 18: Tamil, with ASCII digits and with Tamil digits.
        "என் நம்பர் 98765 43210, அழைக்கவும்",
        "என் நம்பர் \u0bef\u0bee\u0bed\u0bec\u0beb\u0bea\u0be9\u0be8\u0be7\u0be6",
    ],
)
def test_phone_numbers(text: str) -> None:
    redacted = redact(text)

    assert "[PHONE]" in redacted
    assert not any(ch.isdigit() for ch in redacted)


def test_a_pincode_correction() -> None:
    assert redact("Sorry, it is 411038") == "Sorry, it is [PINCODE]"


def test_emails() -> None:
    assert redact("Mail me at ravi.k+orders@example.com please") == "Mail me at [EMAIL] please"


def test_known_names_whole_and_in_part() -> None:
    names = ["Ravi Kumar"]

    assert redact("This is Ravi Kumar here", names=names) == "This is [NAME] here"
    assert redact("ravi bol raha hoon", names=names) == "[NAME] bol raha hoon"
    # A name inside another word is not the name.
    assert redact("Kumari will take it", names=names) == "Kumari will take it"


def test_known_identifiers() -> None:
    assert redact("Where is dlv1234567?", identifiers=["DLV1234567"]) == "Where is [ID]?"


def test_other_long_numbers() -> None:
    assert redact("I can pay 1500 online") == "I can pay [NUMBER] online"


@pytest.mark.parametrize(
    "text",
    [
        "Yes I want it. tomorrow morning works",
        "Kal shaam ko aana",
        "Deliver tomorrow at 5 pm",
        "நாளை காலை வாருங்கள்",
        "Main ghar pe nahi tha, kal aana",
        # An address word without a number is ordinary speech.
        "I was stuck on the road, come tomorrow",
        # An @ that joins nothing is not a handle.
        "Come @ 5 pm",
        "STOP",
        "",
    ],
)
def test_messages_without_private_data_are_unchanged(text: str) -> None:
    assert redact(text) == text


def test_redacting_twice_changes_nothing_more() -> None:
    once = redact("Flat 304, Sunrise Apartments, near City Mall, 411038. Call 9876543210")

    assert redact(once) == once


# ---------- security review 2026-12-23 ----------


@pytest.mark.parametrize(
    ("text", "private"),
    [
        # One-word localities: the suffix gives them away.
        ("Deliver to Lotus Park, Tulsinagar", "Tulsinagar"),
        ("गांधीनगर में", "गांधीनगर"),
        # A street word after a name, even without a number.
        ("Deliver at Church Street please", "Church Street"),
        ("Shanti Marg, opposite the school", "Shanti Marg"),
        # House-number shapes.
        ("B-14 is my house", "B-14"),
        ("It is #42 upstairs", "#42"),
        # Slash house numbers. A date written 12/4 is withheld too: fail closed.
        ("12/4 Lotus Park, pay online", "Lotus Park"),
        ("Lotus Park 3 / 21, can I pay online", "Lotus Park"),
        # A landmark cue in any clause, even one the address parser cut as a lead-in.
        ("Near City Mall. Come at 5 pm", "City Mall"),
        # ... and when the cue is abbreviated: its full stop is not a clause break.
        ("Opp. City Mall. Come at 5 pm", "City Mall"),
        ("Nr. City Mall. Come at 5 pm", "City Mall"),
    ],
)
def test_the_wider_net(text: str, private: str) -> None:
    assert private not in redact(text)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Send the link to ravi.k@okaxis", "Send the link to [UPI_ID]"),
        ("pay@ybl par bhej do", "[UPI_ID] par bhej do"),
        ("Mail ravi@example.com", "Mail [EMAIL]"),
    ],
)
def test_upi_ids_and_emails(text: str, expected: str) -> None:
    assert redact(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # Phase 18: a name the TMS spells another way (another script, or a relative's).
        ("मैं सुनीता शर्मा बोल रही हूँ", "मैं [NAME] बोल रही हूँ"),
        ("main Sunita bol rahi hoon", "main [NAME] bol rahi hoon"),
        (
            "My name is Tanvika, the order is for my husband",
            "My name is [NAME], the order is for my husband",
        ),
        (
            "my name is Tanvika Rao and I want it tomorrow",
            "my name is [NAME] and I want it tomorrow",
        ),
        ("mera naam Tanvika hai, Ravi ki wife", "mera naam [NAME] hai, [NAME] ki wife"),
        ("मेरा नाम तन्विका है", "मेरा नाम [NAME] है"),
        ("என் பெயர் தன்விகா", "என் பெயர் [NAME]"),
        ("நான் முருகன் பேசுகிறேன்", "நான் [NAME] பேசுகிறேன்"),
        ("this is Tanvika here, the sister", "this is [NAME] here, the sister"),
    ],
)
def test_a_name_the_customer_gives_is_redacted_in_any_script(text: str, expected: str) -> None:
    assert redact(text, names=["Ravi Kumar"]) == expected


@pytest.mark.parametrize(
    "text",
    [
        "my name is wrong on the parcel",
        "mera naam galat likha hai",
        "मेरा नाम गलत लिखा है",
        "என் பெயர் தவறு",
        "this is wrong",
        "main kal bol dunga",
        "main abhi bol raha hoon, kal aao",
    ],
)
def test_talk_about_a_name_without_one_is_left_alone(text: str) -> None:
    assert redact(text) == text


# The size of the hostile inputs above: a quadratic pattern would still blow up here.
@pytest.mark.parametrize("text", ["my name is " * 5_000, "main x " * 5_000, "this is " * 5_000])
def test_the_name_cues_stay_linear_on_a_flood(text: str) -> None:
    started = time.perf_counter()
    redact(text)
    assert time.perf_counter() - started < 1.0


def test_names_match_whatever_unicode_form_they_were_typed_in() -> None:
    # U+095B (ज़, precomposed) becomes ज + nukta under NFC. The message is
    # normalised, so the known name must be too.
    precomposed = "\u095b\u0948\u0928\u092c"

    redacted = redact(f"मैं {precomposed} हूँ", names=[precomposed])

    assert "[NAME]" in redacted
    assert "\u0948\u0928\u092c" not in redacted


@pytest.mark.parametrize(
    "text",
    [
        "a" + " " * 20000 + "b ke paas",
        "a" * 20000,
        "x. " * 5000 + "Flat 9, 799034",
        "a@" * 10000,
        "a" * 20000 + "@okaxis",
        "a." * 10000,
        "1 " * 10000,
        "1 " * 10000 + "@",
        "1-" * 10000 + "x",
        # Customers may type our exact placeholders; a run of them is one handle run.
        "[PHONE]" * 10000,
        "[ID]" * 10000,
        # A run of characters outside \w (Hindi vowel signs) with no @ in it.
        "\u093e" * 20000,
    ],
    ids=[
        "whitespace-run",
        "long-word",
        "many-sentences",
        "many-at-signs",
        "long-handle",
        "dots",
        "spaced-digits",
        "spaced-digits-then-at",
        "hyphenated-digits",
        "placeholder-run",
        "identifier-run",
        "vowel-sign-run",
    ],
)
def test_hostile_input_stays_fast(text: str) -> None:
    started = time.perf_counter()
    redact(text)
    assert time.perf_counter() - started < 1.0


# ---------- security review 2 (2026-12-23) ----------


@pytest.mark.parametrize(
    "text",
    [
        "Lotus Nashik-799038",
        "Pin-799038",
        "pincode799038",
        # A mistyped pincode (5 or 7 digits) is still a sign of an address.
        "Nashik-79903",
        "pincode7990388",
    ],
)
def test_a_pincode_glued_to_letters_or_a_hyphen_is_still_a_pincode(text: str) -> None:
    assert PINCODE in redact(text)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # The name is part of the handle: the handle must go first, whole.
        ("Pay to rk.sharma@okaxis please", "Pay to [UPI_ID] please"),
        ("Mail rk.sharma@example.com", "Mail [EMAIL]"),
        # ... or a phone number: the handle must go before phone numbers too.
        ("Pay to rk.sharma-9876543210@okaxis", "Pay to [UPI_ID]"),
        ("Mail sharma.9876543210@example.com", "Mail [EMAIL]"),
        # ... or a phone number written with spaces, on either side of the @.
        ("Pay to 98 76 54 32 10@ybl", "Pay to [UPI_ID]"),
        ("Pay me@98 76 54 32 10", "Pay [UPI_ID]"),
        ("Pay to 98765 43210@ybl", "Pay to [UPI_ID]"),
        # ... with more handle text after or before the spaced phone number.
        ("Mail 98765 43210-ravi@example.com", "Mail [EMAIL]"),
        ("Pay to 98765 43210.ravi@okaxis", "Pay to [UPI_ID]"),
        ("Pay to +91 9876543210-ravi@okaxis", "Pay to [UPI_ID]"),
        ("Pay to ravi-98765 43210@ybl", "Pay to [UPI_ID]"),
        # ... and at the end of a sentence, or with a domain after the phone number.
        ("Pay me@98 76 54 32 10.", "Pay [UPI_ID]"),
        ("Mail me@98 76 54 32 10.com", "Mail [EMAIL]"),
    ],
)
def test_a_handle_holding_the_name_is_redacted_whole(text: str, expected: str) -> None:
    assert redact(text, names=["Ravi Sharma"]) == expected


def test_a_handle_longer_than_the_rfc_limit_is_still_redacted() -> None:
    # Customers do not follow RFC 5321; a length limit must not let a handle through.
    assert redact("pay to " + "a" * 100 + "@okaxis") == "pay to [UPI_ID]"


def test_customer_brackets_cannot_pass_for_our_placeholders() -> None:
    # Only our own placeholders are ignored when looking for an address, so a
    # customer's "[CITYMALL]" must not look like one.
    assert "CITYMALL" not in redact("near [CITYMALL]. Come at 5 pm")
    assert looks_like_address("near [CITYMALL]")
    assert redact("[CITYMALL] [x]") == "(CITYMALL) (x)"


@pytest.mark.parametrize(
    "text",
    [
        # Text glued to a handle by a comma, a full stop, a hyphen or a plus: the
        # handle must never swallow the address sign there, or the agent sends the
        # rest of the address to the LLM. With the sign kept, it withholds the message.
        "Pay ravi@okaxis,Flat 9 Rose Garden",
        "B-14,ravi@okaxis Lotus Park",
        "Pay ravi@okaxis.Flat 9 Rose Garden",
        "Pay ravi@okaxis-B-14 Lotus Park",
        "B-14.ravi@okaxis Lotus Park",
        "Pay ravi@okaxis+Flat 9 Rose Garden",
    ],
)
def test_a_handle_never_swallows_an_address_sign(text: str) -> None:
    redacted = redact(text)

    assert "[ADDRESS]" in redacted
    assert "ravi" not in redacted
    assert "okaxis" not in redacted


@pytest.mark.parametrize(
    ("text", "private"),
    [
        # Characters the handle pattern does not know still leave no handle behind.
        ("Pay ravi\u200b@okaxis", "ravi"),
        ("Pay \u0930\u093e\u092e\u0942@okaxis", "\u0930\u093e\u092e"),
        # ... also inside the handle: no pattern may take only the part after it.
        ("Pay ravi\u200bk@okaxis", "ravi"),
        ("Pay \u0930\u093e\u091c\u0947\u0936@okaxis", "\u0930\u093e\u091c"),
    ],
)
def test_a_handle_the_pattern_cannot_read_is_still_redacted(text: str, private: str) -> None:
    redacted = redact(text)

    assert private not in redacted
    assert "okaxis" not in redacted


def test_the_customers_own_name_is_not_an_address_sign() -> None:
    # "Nagar" is a common surname as well as a locality word.
    redacted = redact("I am Ravi Nagar, can I pay online", names=["Ravi Nagar"])

    assert redacted == "I am [NAME], can I pay online"


def test_a_pincode_inside_a_handle_survives_as_a_pincode() -> None:
    # Address signs become placeholders before any handle is replaced.
    assert "[PINCODE]" in redact("Lotus ravi@okaxis.799038")


@pytest.mark.parametrize("text", ["Lotus Park Nashik-799038", "Lotus Park ravi@okaxis.799038"])
def test_a_place_name_with_a_glued_pincode_is_withheld_whole(text: str) -> None:
    # Phase 18: "Park" after a name is a place, so the whole clause is an address.
    redacted = redact(text)

    assert ADDRESS in redacted
    assert not any(character.isdigit() for character in redacted)
    assert "ravi" not in redacted


def test_the_handle_backstop_never_swallows_a_placeholder() -> None:
    # "Flat 9" is redacted first; the unreadable handle next to it must not take
    # that [ADDRESS] with it, or "Lotus Park" goes out without the message being withheld.
    redacted = redact("Lotus Park ravi\u200b@okaxis,Flat 9")

    assert "[ADDRESS]" in redacted
    assert "ravi" not in redacted


# ---------- security review 8 (2026-12-23) ----------


@pytest.mark.parametrize(
    ("text", "name"),
    [
        # A part of the name ("Nagar") next to another word is a locality, not the name.
        ("Deliver to Lotus Park, Champak Nagar", "Ravi Nagar"),
        ("Lotus Park, Nagar Road", "Ravi Nagar"),
    ],
)
def test_only_the_customers_full_name_is_no_address_sign(text: str, name: str) -> None:
    # The [ADDRESS] is what makes the agent withhold the whole message ("Lotus Park"
    # alone looks like nothing, so only the withholding keeps it from the LLM).
    assert "[ADDRESS]" in redact(text, names=[name])


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # A known id glued to a handle, before or after the @: the handle goes whole.
        ("Pay ravi.DLV12345@okaxis", "Pay [UPI_ID]"),
        ("Pay DLV12345.ravi@okaxis", "Pay [UPI_ID]"),
        ("Mail tarun@DLV12345.com", "Mail [EMAIL]"),
        ("Pay tarun@DLV12345", "Pay [UPI_ID]"),
    ],
)
def test_a_handle_holding_an_identifier_is_redacted_whole(text: str, expected: str) -> None:
    assert redact(text, identifiers=["DLV12345"]) == expected


# ---------- Phase 13 audit: an address with no sign the redactor knows ----------

# Every one of these reached the LLM word for word before Phase 13.
ADDRESS_TALK = [
    "Wrong address. Deliver to 14 Lotus Park, Mysore",
    "my new address is 14 Lotus Park",
    "address galat hai, 14 Lotus Park Mysore bhejo",
    "please deliver to 3, Rose Garden",
    "deliver at 22 Hill View please",
    "deliver to 14 lotus park",  # typed in lower case
    "I have shifted to Lotus Park, Mysore",
    "we moved to 5 Palm Grove",
    "mera naya pata 14 Lotus Park hai",
    "Change the address to Lotus Park, Mysore",
    "send it to my office, 14 Lotus Park",
    "मेरा पता 14 लोटस पार्क है",
    "नया पता लोटस पार्क है",
    "என் முகவரி 14 லோட்டஸ் பார்க்",
]


@pytest.mark.parametrize("text", ADDRESS_TALK)
def test_a_message_about_an_address_is_recognised(text: str) -> None:
    assert talks_about_an_address(text)


@pytest.mark.parametrize(
    "text",
    [
        # "pata" and "पता" also mean "know".
        "mujhe pata nahi kab ghar pe hoon",
        "पता नहीं, कल बताऊंगा",
        # A number before a date, a time or a count is no house number.
        "Deliver on 24 December",
        "Come on 3 Jan in the Evening",
        "Come at 5 Evening",
        "Deliver on 24 December Morning",
        "Come on 26 Saturday Evening",
        "deliver at 5:30 pm",
        "deliver at 6 pm tomorrow",
        "send it to me after 2 days",
        "I ordered 2 Shirts",
        "Please come tomorrow evening",
        "Can it be moved to Friday?",
        "Yes, correct",
        "",
        # Phase 18: the wider net still lets these through.
        "send it to me as soon as possible",
        "please deliver to me on Friday",
        "bring it to my house, I am home now",
        "postpone it to friday",
        "I will pay C.O.D., no problem",
        "office me hoon, shaam ko aao",  # at the office: a time, not a new place
        "deliver to me at 5 pm",
        "please deliver to me in the evening",
        "send it to me in 2 days",
        "send it to me at home",
        "send it to me at the earliest",
        "mujhe pata nahi, post kab aayega",
        # Security review: what may follow "to me" without naming a place.
        "send it to me tomorrow morning please",
        "deliver to me before 6",
        "send it to me, thanks",
        "send it to me only",
        "deliver it to me by Friday",
        "send it to me at 5:30",
        "send it to me in 2-3 days",
        "send it to me kal subah",
        "Send it to me.",
    ],
)
def test_other_messages_are_not_about_an_address(text: str) -> None:
    assert not talks_about_an_address(text)


@pytest.mark.parametrize(
    "text",
    [
        "address " * 20_000,
        "14 Lotus " * 20_000,
        "deliver to " * 20_000 + "5 pm",
        "send it to " * 20_000 + "me",
        "c / " * 20_000,
        "office pe " * 20_000,
        "send it to me at " * 20_000,
        "send it to my home, " * 20_000,
        "send it to me - " * 20_000,
        "send it to me\n" * 20_000,
        "deliver to me at 1 " * 20_000,
        "send it to me please " * 20_000,
        "send it to me" + "," * 100_000,
        "send it to me" + " please" * 20_000,
    ],
)
def test_the_address_talk_check_stays_linear_on_a_flood(text: str) -> None:
    started = time.perf_counter()
    talks_about_an_address(text)
    assert time.perf_counter() - started < 0.5


# ---------- Phase 13 audit: phone numbers typed in short groups ----------


@pytest.mark.parametrize(
    "text",
    [
        "call me on 98.76.54.32.10",
        "call 98,76,54,32,10 please",
        "98_76_54_32_10",
        "+91.98.76.54.32.10",
        "9.8.7.6.5.4.3.2.1.0",
        "९८.७६.५४.३२.१०",
    ],
)
def test_a_phone_number_typed_in_short_groups_is_redacted(text: str) -> None:
    redacted = redact(text)

    assert "[PHONE]" in redacted
    assert not any(ch.isdigit() for ch in redacted)


def test_a_phone_number_typed_with_slashes_is_withheld_as_a_house_number() -> None:
    # "12/4" is a house number: its clause goes, and the agent withholds the message.
    assert redact("call 98/76/54/32/10") == "[ADDRESS]"


def test_numbers_split_by_commas_stay_an_address_sign() -> None:
    # The address net reads these as digits first: a pincode must stay a pincode.
    assert PINCODE in redact("B 12, 101, 799034")


@pytest.mark.parametrize("text", ["1." * 10000 + "a", "1_" * 10000, "1, " * 10000 + "x"])
def test_short_digit_groups_stay_fast(text: str) -> None:
    started = time.perf_counter()
    redact(text)
    assert time.perf_counter() - started < 1.0
