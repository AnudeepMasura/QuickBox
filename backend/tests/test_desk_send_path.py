"""K5 for people: a desk message is stored in one place, after the opt-out list."""

import re
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"
# Storing a message with sender=desk, however it is spelled.
_STORES_A_DESK_MESSAGE = re.compile(r"sender\s*=\s*MessageSender\.DESK\b")


def test_only_the_desk_service_stores_a_desk_message() -> None:
    senders = sorted(
        path.relative_to(APP).as_posix()
        for path in APP.rglob("*.py")
        if _STORES_A_DESK_MESSAGE.search(path.read_text(encoding="utf-8"))
    )
    assert senders == ["services/desk.py"]
