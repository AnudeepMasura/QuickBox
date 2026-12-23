"""Redis client factory and connectivity probe."""

from redis.asyncio import Redis

from app.core.config import Settings

# Without these, a black-holed Redis host blocks the caller indefinitely.
REDIS_SOCKET_TIMEOUT_SECONDS = 5


def create_redis_client(settings: Settings) -> Redis:
    # from_url does not connect; the first command does.
    return Redis.from_url(
        settings.redis_url.get_secret_value(),
        socket_connect_timeout=REDIS_SOCKET_TIMEOUT_SECONDS,
        socket_timeout=REDIS_SOCKET_TIMEOUT_SECONDS,
    )


async def ping_redis(client: Redis) -> None:
    await client.ping()
