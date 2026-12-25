"""The desk list's page cursor: opaque to the browser, strict when it comes back."""

import base64
import re
import uuid
from datetime import UTC, datetime, timedelta, timezone

import pytest

from app.schemas.ops import MAX_CURSOR_LENGTH, InvalidCursorError, PageCursor

AT = datetime(2026, 12, 24, 9, 15, 30, 123456, tzinfo=UTC)
ID = uuid.UUID("3f1c2a7e-9b4d-4e8a-a1c2-5d6e7f8091a2")
URL_SAFE = re.compile(r"[A-Za-z0-9_-]+")


def _encoded(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def test_a_cursor_comes_back_as_it_left() -> None:
    cursor = PageCursor(last_message_at=AT, conversation_id=ID)

    assert PageCursor.decode(cursor.encode()) == cursor


def test_a_cursor_keeps_the_instant_whatever_the_time_zone() -> None:
    ist = timezone(timedelta(hours=5, minutes=30))
    cursor = PageCursor(last_message_at=AT.astimezone(ist), conversation_id=ID)

    assert PageCursor.decode(cursor.encode()).last_message_at == AT


def test_a_cursor_is_safe_in_a_url_as_it_is() -> None:
    encoded = PageCursor(last_message_at=AT, conversation_id=ID).encode()

    assert URL_SAFE.fullmatch(encoded)
    assert len(encoded) <= MAX_CURSOR_LENGTH


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "not base64!",
        _encoded("nonsense"),
        _encoded(f"{AT.isoformat()}|not-a-uuid"),
        _encoded(f"yesterday|{ID}"),
        _encoded(f"{AT.replace(tzinfo=None).isoformat()}|{ID}"),  # no time zone
        _encoded(f"{AT.isoformat()}|{ID}|extra"),
        "A" * (MAX_CURSOR_LENGTH + 1),
        base64.urlsafe_b64encode(b"\xff\xfe|x").decode(),
    ],
)
def test_anything_else_is_refused(raw: str) -> None:
    with pytest.raises(InvalidCursorError):
        PageCursor.decode(raw)
