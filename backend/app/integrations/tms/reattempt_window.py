"""Which dates the TMS accepts for a re-attempt.

DOC: "Re-attempt dates: today to 3 days ahead (IST), not Sunday."
OBS: on Wednesday 2026-12-23 the TMS answered "date must be between 2026-12-23 and
2026-12-26", so the window is today..today+3 inclusive and does not stretch past a
skipped Sunday.
"""

from datetime import date, datetime, timedelta, timezone

# India has a single zone and no daylight saving, so a fixed offset is exact and
# needs no tz database (Windows ships none).
IST = timezone(timedelta(hours=5, minutes=30), "IST")
REATTEMPT_DAYS_AHEAD = 3
_SUNDAY = 6  # date.weekday(): Monday is 0


def ist_today(now: datetime) -> date:
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    return now.astimezone(IST).date()


def bookable_dates(today: date) -> list[date]:
    window = (today + timedelta(days=offset) for offset in range(REATTEMPT_DAYS_AHEAD + 1))
    return [day for day in window if day.weekday() != _SUNDAY]


def is_bookable(day: date, *, today: date) -> bool:
    return day in bookable_dates(today)
