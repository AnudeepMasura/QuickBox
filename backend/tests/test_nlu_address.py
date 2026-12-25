"""Address parsing. All addresses here are made up."""

import time

import pytest

from app.nlu.address import AddressParse, parse_address


@pytest.mark.parametrize(
    ("text", "line1", "landmark", "pincode"),
    [
        (
            "The address is wrong. It is B-14, Lotus Park Extension, near City Hospital, "
            "pincode 411038",
            "B-14, Lotus Park Extension",
            "City Hospital",
            "411038",
        ),
        (
            "House no is missing. Full address: Flat 304, Sunrise Apartments, Sector 21, "
            "landmark Hanuman Temple, 122001",
            "Flat 304, Sunrise Apartments, Sector 21",
            "Hanuman Temple",
            "122001",
        ),
        (
            "पता गलत है। House 12, 3rd Cross, Gandhi Nagar, Bus Stand के पास, पिनकोड 302015",
            "House 12, 3rd Cross, Gandhi Nagar",
            "Bus Stand",
            "302015",
        ),
        (
            "Address galat hai. Plot 7, Lane 2, Green Colony, Ram Mandir ke paas, pincode 799010",
            "Plot 7, Lane 2, Green Colony",
            "Ram Mandir",
            "799010",
        ),
        (
            "Ghar ka number missing tha. House 45, 2nd Cross, Shanti Nagar, "
            "landmark Post Office, pin 800001",
            "House 45, 2nd Cross, Shanti Nagar",
            "Post Office",
            "800001",
        ),
        (
            "முகவரி தவறு. Flat 12, Lake View Apartments, Sector 4, Bus Depot அருகில், "
            "பின்கோடு 799042",
            "Flat 12, Lake View Apartments, Sector 4",
            "Bus Depot",
            "799042",
        ),
        # No lead-in, no pincode cue word.
        (
            "Flat 9, Rose Villa, near Metro Station, 799034",
            "Flat 9, Rose Villa",
            "Metro Station",
            "799034",
        ),
        # "H.No." is an abbreviation, not the end of a lead-in sentence.
        ("H.No. 12, Lake Road, near SBI Bank, 560001", "H.No. 12, Lake Road", "SBI Bank", "560001"),
        # A pincode typed with a space.
        (
            "Flat 9, Rose Villa, near Metro Station, 799 034",
            "Flat 9, Rose Villa",
            "Metro Station",
            "799034",
        ),
        # Opposite/behind say where, so the word stays in the landmark.
        (
            "Flat 2, Palm Court, opposite City Mall, 560001",
            "Flat 2, Palm Court",
            "opposite City Mall",
            "560001",
        ),
        # A landmark cue inside a segment splits it.
        (
            "Flat 9 Rose Villa near Metro Station, 799034",
            "Flat 9 Rose Villa",
            "Metro Station",
            "799034",
        ),
        # Places after the landmark still belong to the address.
        (
            "My new address is Flat 9, Rose Villa, near Metro Station, Koramangala, 799034",
            "Flat 9, Rose Villa, Koramangala",
            "Metro Station",
            "799034",
        ),
        # A long house number comes first; the pincode is the last number.
        (
            "Flat 12345, Rose Villa, near Metro Station, 799034",
            "Flat 12345, Rose Villa",
            "Metro Station",
            "799034",
        ),
        # A trailing "hai" after the pincode is not part of the address.
        (
            "Address galat hai. Plot 7, Green Colony, pincode 799010 hai",
            "Plot 7, Green Colony",
            None,
            "799010",
        ),
        # Phase 12: lead-ins without a colon, in every language.
        (
            "new address Flat 21, Palm Court, near City Hospital, 799034",
            "Flat 21, Palm Court",
            "City Hospital",
            "799034",
        ),
        (
            "mera address hai Flat 8, Green Park, school ke paas, 799034",
            "Flat 8, Green Park",
            "school",
            "799034",
        ),
        ("naya pata Plot 4, Shanti Nagar, 799034", "Plot 4, Shanti Nagar", None, "799034"),
        (
            "मेरा पता फ्लैट 5, नेहरू नगर, बस स्टैंड के पास, 799034",
            "फ्लैट 5, नेहरू नगर",
            "बस स्टैंड",
            "799034",
        ),
        ("एड्रेस है मकान 9, राम गली, 799034", "मकान 9, राम गली", None, "799034"),
        (
            "என் முகவரி 12, காந்தி சாலை, கோயில் அருகில், 799034",
            "12, காந்தி சாலை",
            "கோயில்",
            "799034",
        ),
        ("புதிய அட்ரஸ் 3, நேரு தெரு, 799034", "3, நேரு தெரு", None, "799034"),
    ],
)
def test_full_address(text: str, line1: str, landmark: str | None, pincode: str) -> None:
    assert parse_address(text) == AddressParse(line1=line1, landmark=landmark, pincode=pincode)


@pytest.mark.parametrize(
    "text",
    [
        "Address galat hai. Plot 7, Lane 2, Green Colony, Ram Mandir ke paas, pincode 79901",
        "Flat 9, Rose Villa, near Metro Station, pincode 7990341",
    ],
)
def test_a_pincode_of_the_wrong_length_is_rejected_and_not_kept(text: str) -> None:
    parsed = parse_address(text)

    assert parsed is not None
    assert parsed.pincode is None
    assert parsed.invalid_pincode
    assert parsed.line1 is not None


@pytest.mark.parametrize(
    "text",
    [
        "Sorry, it is 411038",
        "माफ़ कीजिए, 302015 है",
        "Sorry, 799010 hai",
        "மன்னிக்கவும், 799042",
        "Pincode is 411038",
    ],
)
def test_a_pincode_correction_has_only_the_pincode(text: str) -> None:
    parsed = parse_address(text)

    assert parsed is not None
    assert (parsed.line1, parsed.landmark) == (None, None)
    assert parsed.pincode is not None
    assert len(parsed.pincode) == 6


@pytest.mark.parametrize("text", ["पिनकोड ३०२०१५", "பின்கோடு ௩௦௨௦௧௫"])
def test_native_digits_become_ascii(text: str) -> None:
    # The TMS takes [0-9]{6}; phone keyboards in Hindi or Tamil can type native digits.
    assert parse_address(text) == AddressParse(pincode="302015")


@pytest.mark.parametrize(
    "text",
    [
        "Yes, correct",
        "Deliver tomorrow evening",
        "I will pay 1500 online",
        # A phone number is not a pincode.
        "Call me on 9876543210",
        # Spaced or dashed phone numbers have pincode-sized groups.
        "Call me on +91 98765 43210",
        "My number is 98765-43210, deliver tomorrow",
        "My AWB is DLV1234567",
        "",
    ],
)
def test_no_address(text: str) -> None:
    assert parse_address(text) is None


def test_the_repr_hides_the_address() -> None:
    parsed = parse_address("Flat 9, Rose Villa, near Metro Station, 799034")

    assert "Rose" not in repr(parsed)
    assert "799034" not in repr(parsed)


@pytest.mark.parametrize(
    "text",
    [
        "a" + " " * 20000 + "b ke paas",
        "x. " * 5000 + "Flat 9, 799034",
        "my new address" + " " * 20000 + "x Flat 9, 799034",
        "mera naya pata " * 2000 + "Flat 9, 799034",
    ],
    ids=["whitespace-run", "many-sentences", "lead-in-whitespace", "repeated-lead-in"],
)
def test_hostile_input_stays_fast(text: str) -> None:
    started = time.perf_counter()
    parse_address(text)
    assert time.perf_counter() - started < 1.0
