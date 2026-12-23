"""The TMS re-attempt window: today to +3 days in IST, never Sunday (DOC + OBS)."""

from datetime import UTC, date, datetime, timedelta

import pytest

from app.integrations.tms.reattempt_window import bookable_dates, is_bookable, ist_today

WEDNESDAY = date(2026, 12, 23)
THURSDAY = date(2026, 12, 24)
SATURDAY = date(2026, 12, 26)
SUNDAY = date(2026, 12, 27)


def days(first: date, *offsets: int) -> list[date]:
    return [first + timedelta(days=offset) for offset in offsets]


@pytest.mark.parametrize(
    ("today", "expected"),
    [
        # Observed on 2026-12-23: "date must be between 2026-12-23 and 2026-12-26".
        (WEDNESDAY, days(WEDNESDAY, 0, 1, 2, 3)),
        # Sunday drops out; the window does NOT stretch to Monday to make up for it.
        (THURSDAY, days(THURSDAY, 0, 1, 2)),
        (SATURDAY, days(SATURDAY, 0, 2, 3)),
        (SUNDAY, days(SUNDAY, 1, 2, 3)),
    ],
)
def test_bookable_dates_cover_today_to_three_days_ahead_except_sunday(
    today: date, expected: list[date]
) -> None:
    assert bookable_dates(today) == expected


@pytest.mark.parametrize(
    ("day", "bookable"),
    [
        (WEDNESDAY - timedelta(days=1), False),
        (WEDNESDAY, True),
        (WEDNESDAY + timedelta(days=3), True),
        (WEDNESDAY + timedelta(days=4), False),  # also a Sunday
        (WEDNESDAY + timedelta(days=5), False),
    ],
)
def test_is_bookable(day: date, bookable: bool) -> None:
    assert is_bookable(day, today=WEDNESDAY) is bookable


def test_sunday_is_never_bookable_even_inside_the_window() -> None:
    assert not is_bookable(SUNDAY, today=THURSDAY)


@pytest.mark.parametrize(
    ("utc_instant", "expected"),
    [
        # IST is UTC+5:30, so the Indian day starts at 18:30 UTC the evening before.
        (datetime(2026, 12, 23, 18, 29, 59, tzinfo=UTC), WEDNESDAY),
        (datetime(2026, 12, 23, 18, 30, 0, tzinfo=UTC), THURSDAY),
    ],
)
def test_ist_today_uses_the_indian_calendar_day(utc_instant: datetime, expected: date) -> None:
    assert ist_today(utc_instant) == expected


def test_ist_today_rejects_naive_datetimes() -> None:
    # A naive datetime would silently be read as the server's local time.
    with pytest.raises(ValueError, match="timezone"):
        ist_today(datetime(2026, 12, 23, 12, 0))
