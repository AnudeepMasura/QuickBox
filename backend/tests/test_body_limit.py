"""BodySizeLimitMiddleware on its own: what it refuses before anything is read."""

import pytest
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import Message, Receive, Scope, Send

from app.core.middleware import BodySizeLimitMiddleware

pytestmark = pytest.mark.anyio

MAX_BYTES = 10


async def reads_the_body(scope: Scope, receive: Receive, send: Send) -> None:
    await receive()


async def nothing_may_be_read() -> Message:
    raise AssertionError("the body was read")


async def no_answer(message: Message) -> None:
    raise AssertionError("an answer was sent")


def request_declaring(content_length: str) -> Scope:
    return {"type": "http", "headers": [(b"content-length", content_length.encode())]}


@pytest.mark.parametrize(
    "content_length",
    [
        str(MAX_BYTES + 1),
        # int() refuses a string of more than 4300 digits: that must be a 413, not a crash.
        "9" * 5000,
    ],
    ids=["one-byte-over", "thousands-of-digits"],
)
async def test_a_declared_length_over_the_cap_is_refused_before_anything_is_read(
    content_length: str,
) -> None:
    middleware = BodySizeLimitMiddleware(reads_the_body, max_bytes=MAX_BYTES)

    with pytest.raises(StarletteHTTPException) as refused:
        await middleware(request_declaring(content_length), nothing_may_be_read, no_answer)

    assert refused.value.status_code == 413


async def test_a_declared_length_at_the_cap_is_read() -> None:
    received: list[Message] = []

    async def receive() -> Message:
        message: Message = {"type": "http.request", "body": b"a" * MAX_BYTES, "more_body": False}
        received.append(message)
        return message

    middleware = BodySizeLimitMiddleware(reads_the_body, max_bytes=MAX_BYTES)

    await middleware(request_declaring(str(MAX_BYTES)), receive, no_answer)

    assert len(received) == 1
