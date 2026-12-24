"""K4: the bot never promises a refund, a discount or free delivery, in any language."""

import re
from pathlib import Path

import pytest

from app.security.promises import PROMISE_WORDS, reads_as_a_promise

APP = Path(__file__).resolve().parents[1] / "app"
# Storing a message with sender=bot, however it is spelled.
_STORES_A_BOT_MESSAGE = re.compile(r"sender\s*=\s*MessageSender\.BOT\b")


@pytest.mark.parametrize(
    "text",
    [
        "We will refund you today.",
        "You get a DISCOUNT on this order.",
        "Free delivery next time!",
        "Aapko paise wapas mil jayenge.",
        "हम आपको रिफंड देंगे।",
        "अगली बार डिलीवरी मुफ्त होगी।",
        "உங்களுக்கு இலவச டெலிவரி.",
    ],
)
def test_a_promise_is_recognised_in_every_language(text: str) -> None:
    assert reads_as_a_promise(text)


@pytest.mark.parametrize(
    "text",
    [
        "We can book a new delivery for tomorrow evening.",
        "Your order will reach you on Thursday 24 December.",
        "कल शाम को डिलीवरी हो जाएगी।",
    ],
)
def test_an_ordinary_reply_is_not_a_promise(text: str) -> None:
    assert not reads_as_a_promise(text)


def test_the_list_covers_all_four_languages() -> None:
    must_have = {"refund", "discount", "free", "muft", "रिफंड", "मुफ्त", "இலவச", "தள்ளுபடி"}
    assert must_have <= set(PROMISE_WORDS)


def test_only_the_send_path_stores_a_bot_message() -> None:
    # K4 + K5 hold for every bot message only if there is one way to send one.
    senders = sorted(
        path.relative_to(APP).as_posix()
        for path in APP.rglob("*.py")
        if _STORES_A_BOT_MESSAGE.search(path.read_text(encoding="utf-8"))
    )
    assert senders == ["services/bot_messages.py"]
