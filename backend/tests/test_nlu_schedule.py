"""Relative day and delivery slot from a customer message (R-10)."""

import pytest

from app.integrations.tms.schemas import Slot
from app.nlu.schedule import day_offset, slot


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Please come tomorrow evening.", 1),
        ("Deliver day after tomorrow in the evening please", 2),
        ("can you come today", 0),
        ("tmrw morning", 1),
        ("kal subah mein aa jao bhaiya", 1),
        ("parso shaam ko bhej do", 2),
        ("Main ghar pe nahi tha, parson dopahar theek hai", 2),
        ("कल शाम को भेज दीजिए।", 1),
        ("परसों दोपहर में आ जाइए।", 2),
        ("ஆம் வேண்டும். நாளை காலை வாருங்கள்.", 1),
        ("நாளை மறுநாள் மாலை வாருங்கள்.", 2),
        ("நாளைக்கு வாருங்கள்", 1),  # Tamil suffixes attach to the word
    ],
)
def test_finds_the_relative_day(text: str, expected: int) -> None:
    assert day_offset(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "Can I pay online instead?",
        "Not tomorrow, day after tomorrow",  # two different days: ask, don't guess
        "मैं कलकत्ता में हूँ",  # Kolkata is not "kal"
        "",
    ],
)
def test_no_single_day_means_none(text: str) -> None:
    assert day_offset(text) is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Please come tomorrow evening.", Slot.EVENING),
        ("Deliver tomorrow in the afternoon please", Slot.AFTERNOON),
        ("tomorrow morning works", Slot.MORNING),
        ("kal subah mein aa jao", Slot.MORNING),
        ("parso dopahar theek hai", Slot.AFTERNOON),
        ("parso shaam ko bhej do", Slot.EVENING),
        ("कल सुबह में आ जाइए।", Slot.MORNING),
        ("परसों शाम में आ जाइए।", Slot.EVENING),
        ("நாளை மதியம் அனுப்புங்கள்.", Slot.AFTERNOON),
        ("நாளை மாலை வாருங்கள்.", Slot.EVENING),
        ("Good morning! Please deliver tomorrow evening", Slot.EVENING),  # a greeting
    ],
)
def test_finds_the_slot(text: str, expected: Slot) -> None:
    assert slot(text) is expected


@pytest.mark.parametrize(
    "text", ["tomorrow", "morning or evening, either is fine", "Good evening", ""]
)
def test_no_single_slot_means_none(text: str) -> None:
    assert slot(text) is None
