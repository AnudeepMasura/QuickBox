"""Redaction before anything reaches the LLM. All values here are made up."""

import re

import pytest

from app.security.redaction import redact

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
        "STOP",
        "",
    ],
)
def test_messages_without_private_data_are_unchanged(text: str) -> None:
    assert redact(text) == text


def test_redacting_twice_changes_nothing_more() -> None:
    once = redact("Flat 304, Sunrise Apartments, near City Mall, 411038. Call 9876543210")

    assert redact(once) == once
