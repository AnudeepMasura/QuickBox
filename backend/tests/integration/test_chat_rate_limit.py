"""ChatRateLimit against the real Redis: messages per conversation per window."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from datetime import timedelta

import anyio
import pytest
from redis.asyncio import Redis

from app.services.chat_rate_limit import ChatRateLimit

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

MAX_MESSAGES = 3
# Short, so a test can wait it out; the wait below leaves a second for clock jitter.
WINDOW = timedelta(seconds=1)
WINDOW_PASSED_SECONDS = 2.0
LONG_WINDOW_SECONDS = 10
TIME_PASSES_SECONDS = 1.5


@pytest.fixture
async def limit(redis: Redis) -> ChatRateLimit:
    return ChatRateLimit(redis, max_messages=MAX_MESSAGES, window=WINDOW)


@pytest.fixture
async def conversations(redis: Redis) -> AsyncIterator[list[uuid.UUID]]:
    ids = [uuid.uuid4(), uuid.uuid4()]
    yield ids
    await redis.delete(*(ChatRateLimit.key_for(i) for i in ids))


async def test_messages_past_the_limit_are_refused(
    limit: ChatRateLimit, conversations: list[uuid.UUID]
) -> None:
    conversation = conversations[0]
    allowed = [await limit.reserve(conversation) for _ in range(MAX_MESSAGES)]
    refused = await limit.reserve(conversation)

    assert allowed == [None] * MAX_MESSAGES
    assert refused is not None and 1 <= refused <= WINDOW.total_seconds()


async def test_concurrent_messages_cannot_pass_the_limit(
    limit: ChatRateLimit, conversations: list[uuid.UUID]
) -> None:
    answers = await asyncio.gather(*(limit.reserve(conversations[0]) for _ in range(10)))

    assert answers.count(None) == MAX_MESSAGES


async def test_each_conversation_has_its_own_budget(
    limit: ChatRateLimit, conversations: list[uuid.UUID]
) -> None:
    busy, quiet = conversations
    for _ in range(MAX_MESSAGES + 1):
        await limit.reserve(busy)

    assert await limit.reserve(quiet) is None


async def test_the_budget_comes_back_after_the_window(
    limit: ChatRateLimit, conversations: list[uuid.UUID]
) -> None:
    conversation = conversations[0]
    for _ in range(MAX_MESSAGES + 2):
        await limit.reserve(conversation)  # refused ones must not stretch the window

    await anyio.sleep(WINDOW_PASSED_SECONDS)

    assert await limit.reserve(conversation) is None


async def test_refused_messages_do_not_stretch_the_window(
    redis: Redis, conversations: list[uuid.UUID]
) -> None:
    # A long window, read through its TTL: no race with the clock.
    limit = ChatRateLimit(redis, max_messages=1, window=timedelta(seconds=LONG_WINDOW_SECONDS))
    conversation = conversations[0]
    await limit.reserve(conversation)
    await anyio.sleep(TIME_PASSES_SECONDS)

    assert await limit.reserve(conversation) is not None
    assert await redis.ttl(ChatRateLimit.key_for(conversation)) < LONG_WINDOW_SECONDS


async def test_the_key_names_the_conversation_only(conversations: list[uuid.UUID]) -> None:
    assert ChatRateLimit.key_for(conversations[0]) == f"rf:chat-messages:{conversations[0]}"


async def test_a_count_with_its_own_prefix_is_kept_apart(
    redis: Redis, conversations: list[uuid.UUID]
) -> None:
    # Phase 15: the evaluator API counts its messages apart from the customer chat's.
    conversation = conversations[0]
    chat = ChatRateLimit(redis, max_messages=1, window=WINDOW)
    evaluator = ChatRateLimit(redis, max_messages=1, window=WINDOW, key_prefix="rf:test-eval:")
    try:
        assert await chat.reserve(conversation) is None
        assert await evaluator.reserve(conversation) is None  # not spent by the chat
        assert await evaluator.reserve(conversation) is not None
    finally:
        await redis.delete(ChatRateLimit.key_for(conversation, prefix="rf:test-eval:"))
