"""Ops sign-in: argon2id passwords, opaque session tokens stored as hashes, a
per-username lockout in Redis, and the role read live on every request."""

import asyncio
import hashlib
import logging
import secrets
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import anyio
import httpx
import pytest
from argon2 import PasswordHasher
from fastapi import Depends
from redis.asyncio import Redis
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.api.auth import require_role
from app.api.deps import get_ops_auth_service
from app.core.config import Settings
from app.core.database import violated_constraint
from app.main import create_app
from app.models import OpsSession, OpsUser
from app.models.enums import OpsRole
from app.security.passwords import hash_password, verify_password
from app.services.login_throttle import LoginThrottle
from app.services.ops_auth import (
    InvalidUsernameError,
    OpsAuthService,
    SignInRefusedError,
    SignInThrottledError,
    UnknownOpsUserError,
    UsernameTakenError,
    WeakPasswordError,
    create_ops_user,
    reset_ops_user_password,
    set_ops_user_active,
)

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

Sessions = async_sessionmaker[AsyncSession]

NOW = datetime(2026, 12, 23, 4, 30, tzinfo=UTC)
SESSION_TTL = timedelta(hours=12)
MAX_FAILURES = 3
LOCKOUT = timedelta(minutes=15)
# Fresh synthetic credentials every run: nothing to leak, nothing hard-coded.
PASSWORD = secrets.token_urlsafe(18)
WRONG = secrets.token_urlsafe(18)


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


class World:
    def __init__(self, sessions: Sessions, redis: Redis, settings: Settings) -> None:
        self.sessions = sessions
        self.clock = Clock()
        self.throttle = LoginThrottle(redis, max_failures=MAX_FAILURES, lockout=LOCKOUT)
        self.auth = OpsAuthService(
            sessions,
            throttle=self.throttle,
            session_ttl=SESSION_TTL,
            hash_limiter=anyio.CapacityLimiter(2),
            clock=self.clock,
        )
        self.app = create_app(settings)
        self.app.dependency_overrides[get_ops_auth_service] = lambda: self.auth
        # In the test's own event loop (unlike TestClient): the session factory's
        # connection belongs to it.
        self.http = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app), base_url="http://test"
        )
        self.usernames: list[str] = []

    def new_username(self) -> str:
        # Unique per test: the Redis lockout keys outlive the throwaway schema.
        name = f"desk.{uuid.uuid4().hex[:10]}"
        self.usernames.append(name)
        return name

    async def user(self, role: OpsRole = OpsRole.DESK, *, username: str | None = None) -> str:
        username = username or self.new_username()
        await create_ops_user(self.sessions, username=username, password=PASSWORD, role=role)
        return username.lower()

    async def sign_in(self, username: str, password: str = PASSWORD) -> httpx.Response:
        return await self.http.post(
            "/api/v1/auth/login", json={"username": username, "password": password}
        )

    async def token(self, username: str) -> str:
        response = await self.sign_in(username)
        assert response.status_code == 200
        return str(response.json()["token"])

    async def me(self, token: str) -> httpx.Response:
        return await self.http.get("/api/v1/auth/me", headers=bearer(token))

    async def set_user(self, username: str, **values: Any) -> None:
        async with self.sessions.begin() as session:
            await session.execute(
                update(OpsUser).where(OpsUser.username == username).values(**values)
            )

    async def session_rows(self, username: str) -> list[OpsSession]:
        async with self.sessions() as session:
            query = select(OpsSession).join(OpsUser).where(OpsUser.username == username)
            return list((await session.scalars(query)).all())


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def without_request_id(body: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in body["error"].items() if key != "request_id"}


@pytest.fixture
async def world(
    db_sessions: Sessions, redis: Redis, make_settings: Callable[..., Settings]
) -> AsyncIterator[World]:
    w = World(db_sessions, redis, make_settings())
    try:
        yield w
    finally:
        await w.http.aclose()
        for name in w.usernames:
            await w.throttle.succeeded(name)


# ---------- users ----------


async def test_a_user_is_stored_with_an_argon2id_hash_only(world: World) -> None:
    username = await world.user()

    async with world.sessions() as session:
        user = await session.scalar(select(OpsUser).where(OpsUser.username == username))
    assert user is not None
    assert user.password_hash.startswith("$argon2id$")
    assert PASSWORD not in user.password_hash
    assert (user.role, user.is_active) == (OpsRole.DESK, True)


async def test_usernames_are_case_insensitive(world: World) -> None:
    mixed = world.new_username().replace("desk", "Desk")
    username = await world.user(username=mixed)

    assert username == mixed.lower()
    assert (await world.sign_in(mixed.upper())).status_code == 200


async def test_a_taken_username_is_refused(world: World) -> None:
    username = await world.user()

    with pytest.raises(UsernameTakenError):
        await create_ops_user(
            world.sessions, username=username.upper(), password=PASSWORD, role=OpsRole.OPS_HEAD
        )


@pytest.mark.parametrize(
    ("username", "password", "error"),
    [
        ("ab", PASSWORD, InvalidUsernameError),  # too short
        ("desk user", PASSWORD, InvalidUsernameError),  # a space
        ("désk", PASSWORD, InvalidUsernameError),  # not ASCII
        ("desk.weak", "short", WeakPasswordError),
        ("desk.blank", " " * 20, WeakPasswordError),
    ],
)
async def test_a_bad_username_or_weak_password_is_refused(
    world: World, username: str, password: str, error: type[Exception]
) -> None:
    with pytest.raises(error):
        await create_ops_user(
            world.sessions, username=username, password=password, role=OpsRole.DESK
        )

    async with world.sessions() as session:
        assert await session.scalar(select(OpsUser).where(OpsUser.username == username)) is None


async def test_the_database_refuses_a_malformed_username(world: World) -> None:
    with pytest.raises(IntegrityError) as caught:
        async with world.sessions.begin() as session:
            session.add(
                OpsUser(
                    username="Not Valid", password_hash=hash_password(PASSWORD), role=OpsRole.DESK
                )
            )

    assert violated_constraint(caught.value) == "ck_ops_users_username_format"


# ---------- signing in ----------


async def test_sign_in_returns_a_token_that_is_stored_only_as_its_hash(world: World) -> None:
    username = await world.user(OpsRole.OPS_HEAD)

    response = await world.sign_in(username)

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"token", "expires_at", "user"}
    assert body["user"] == {"username": username, "role": "ops_head"}
    assert datetime.fromisoformat(body["expires_at"]) == NOW + SESSION_TTL
    (row,) = await world.session_rows(username)
    assert row.token_hash == hashlib.sha256(body["token"].encode()).hexdigest()
    assert body["token"] not in repr(vars(row))


async def test_a_wrong_password_and_an_unknown_user_get_the_same_answer(world: World) -> None:
    username = await world.user()

    wrong = await world.sign_in(username, WRONG)
    unknown = await world.sign_in(world.new_username())

    assert (wrong.status_code, unknown.status_code) == (401, 401)
    assert without_request_id(wrong.json()) == without_request_id(unknown.json())
    assert await world.session_rows(username) == []


async def test_neither_the_password_nor_the_token_is_logged(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    username = await world.user()
    caplog.set_level(logging.DEBUG)

    await world.sign_in(username, WRONG)
    token = await world.token(username)
    await world.me(token)

    assert PASSWORD not in caplog.text and WRONG not in caplog.text
    assert token not in caplog.text


async def test_a_long_password_is_refused_without_echoing_it(world: World) -> None:
    response = await world.sign_in(world.new_username(), "y" * 500)

    assert response.status_code == 422
    assert "y" * 500 not in response.text


async def test_an_unexpected_field_is_refused(world: World) -> None:
    response = await world.http.post(
        "/api/v1/auth/login", json={"username": "a", "password": "b", "role": "ops_head"}
    )

    assert response.status_code == 422


async def test_an_old_hash_is_upgraded_on_sign_in(world: World) -> None:
    username = await world.user()
    weak = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1).hash(PASSWORD)
    await world.set_user(username, password_hash=weak)

    assert (await world.sign_in(username)).status_code == 200

    async with world.sessions() as session:
        stored = await session.scalar(
            select(OpsUser.password_hash).where(OpsUser.username == username)
        )
    assert stored is not None and stored != weak
    assert not PasswordHasher().check_needs_rehash(stored)


# ---------- the lockout ----------


async def test_failed_sign_ins_lock_the_username_even_for_the_right_password(
    world: World,
) -> None:
    username = await world.user()
    other = await world.user()

    for _ in range(MAX_FAILURES):
        assert (await world.sign_in(username, WRONG)).status_code == 401
    locked = await world.sign_in(username)

    assert locked.status_code == 429
    assert 1 <= int(locked.headers["retry-after"]) <= LOCKOUT.total_seconds()
    assert locked.json()["error"]["code"] == "too_many_requests"
    assert (await world.sign_in(other)).status_code == 200  # only that username


async def test_an_unknown_username_locks_too(world: World) -> None:
    # Otherwise the lockout itself would tell real usernames from made-up ones.
    ghost = world.new_username()

    for _ in range(MAX_FAILURES):
        await world.sign_in(ghost, WRONG)

    assert (await world.sign_in(ghost, WRONG)).status_code == 429


async def test_a_successful_sign_in_resets_the_count(world: World) -> None:
    username = await world.user()

    for _ in range(MAX_FAILURES - 1):
        await world.sign_in(username, WRONG)
    assert (await world.sign_in(username)).status_code == 200
    for _ in range(MAX_FAILURES - 1):
        await world.sign_in(username, WRONG)

    assert (await world.sign_in(username)).status_code == 200


# ---------- sessions ----------


async def test_me_answers_with_the_user_and_nothing_else(world: World) -> None:
    username = await world.user()

    response = await world.me(await world.token(username))

    assert response.status_code == 200
    assert response.json() == {"username": username, "role": "desk"}


async def test_a_session_ends_when_it_expires(world: World) -> None:
    username = await world.user()
    token = await world.token(username)

    world.clock.now = NOW + SESSION_TTL - timedelta(seconds=1)
    assert (await world.me(token)).status_code == 200
    world.clock.now = NOW + SESSION_TTL
    assert (await world.me(token)).status_code == 401


async def test_expired_sessions_are_cleared_on_the_next_sign_in(world: World) -> None:
    username = await world.user()
    await world.token(username)

    world.clock.now = NOW + SESSION_TTL + timedelta(minutes=1)
    await world.token(username)

    (row,) = await world.session_rows(username)
    assert row.expires_at == world.clock.now + SESSION_TTL


async def test_sign_out_ends_the_session(world: World) -> None:
    username = await world.user()
    token = await world.token(username)
    still_signed_in = await world.token(username)  # another browser

    response = await world.http.post("/api/v1/auth/logout", headers=bearer(token))

    assert response.status_code == 204
    assert (await world.me(token)).status_code == 401
    assert (await world.me(still_signed_in)).status_code == 200


async def test_a_deactivated_user_is_out_at_once(world: World) -> None:
    username = await world.user()
    token = await world.token(username)

    await world.set_user(username, is_active=False)

    assert (await world.me(token)).status_code == 401
    assert (await world.sign_in(username)).status_code == 401


async def test_the_role_is_read_from_the_database_on_every_request(world: World) -> None:
    username = await world.user()
    token = await world.token(username)

    await world.set_user(username, role=OpsRole.OPS_HEAD)

    assert (await world.me(token)).json()["role"] == "ops_head"


async def test_a_route_for_one_role_refuses_the_other(world: World) -> None:
    @world.app.get("/test-only/kpis", dependencies=[Depends(require_role(OpsRole.OPS_HEAD))])
    async def kpis() -> dict[str, str]:
        return {"ok": "yes"}

    desk = await world.token(await world.user(OpsRole.DESK))
    head = await world.token(await world.user(OpsRole.OPS_HEAD))

    refused = await world.http.get("/test-only/kpis", headers=bearer(desk))
    allowed = await world.http.get("/test-only/kpis", headers=bearer(head))

    assert (refused.status_code, refused.json()["error"]["code"]) == (403, "forbidden")
    assert allowed.status_code == 200
    assert (await world.http.get("/test-only/kpis")).status_code == 401


async def test_a_made_up_token_is_refused(world: World) -> None:
    assert (await world.me("not-a-real-token")).status_code == 401
    with pytest.raises(SignInRefusedError):
        await world.auth.sign_in(world.new_username(), PASSWORD)


async def test_an_unknown_user_costs_a_verify_like_a_real_one(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Same work either way: the response time must not tell which usernames exist.
    spent: list[str] = []
    monkeypatch.setattr("app.services.ops_auth.verify_nothing", lambda pw: spent.append(pw))

    assert (await world.sign_in(world.new_username())).status_code == 401

    assert spent == [PASSWORD]


async def test_concurrent_wrong_guesses_cannot_pass_the_limit(
    world: World, db_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Each sign-in on its own connection, so they really overlap (db_sessions shares one).
    sessions = async_sessionmaker(db_engine, expire_on_commit=False)
    auth = OpsAuthService(
        sessions,
        throttle=world.throttle,
        session_ttl=SESSION_TTL,
        hash_limiter=anyio.CapacityLimiter(2),
        clock=world.clock,
    )
    username = world.new_username()
    await create_ops_user(sessions, username=username, password=PASSWORD, role=OpsRole.DESK)
    verified: list[bool] = []

    def counting_verify(hashed: str, password: str) -> bool:
        verified.append(True)
        return verify_password(hashed, password)

    monkeypatch.setattr("app.services.ops_auth.verify_password", counting_verify)
    attempts = 4 * MAX_FAILURES
    try:
        results = await asyncio.gather(
            *(auth.sign_in(username, WRONG) for _ in range(attempts)), return_exceptions=True
        )
    finally:
        async with sessions.begin() as session:
            await session.execute(delete(OpsUser).where(OpsUser.username == username))

    # Anything else (e.g. a connection error) would show up here with its cause.
    expected = (SignInRefusedError, SignInThrottledError)
    assert [r for r in results if not isinstance(r, expected)] == []
    # Every attempt is counted before its verify: concurrency buys no extra guesses.
    assert len(verified) == MAX_FAILURES
    refused = [r for r in results if isinstance(r, SignInRefusedError)]
    throttled = [r for r in results if isinstance(r, SignInThrottledError)]
    assert (len(refused), len(throttled)) == (MAX_FAILURES, attempts - MAX_FAILURES)


# ---------- switching users off, resetting passwords (Phase 9) ----------


async def test_switching_a_user_off_ends_every_session(world: World) -> None:
    username = await world.user()
    token = await world.token(username)

    await set_ops_user_active(world.sessions, username=username, active=False)

    assert (await world.me(token)).status_code == 401
    assert await world.session_rows(username) == []
    assert (await world.sign_in(username)).status_code == 401


async def test_a_user_switched_back_on_can_sign_in_again(world: World) -> None:
    username = await world.user()
    await set_ops_user_active(world.sessions, username=username, active=False)

    await set_ops_user_active(world.sessions, username=username.upper(), active=True)

    assert (await world.sign_in(username)).status_code == 200


async def test_a_new_password_ends_every_session_and_replaces_the_old_one(world: World) -> None:
    username = await world.user()
    token = await world.token(username)
    new_password = secrets.token_urlsafe(18)

    await reset_ops_user_password(world.sessions, username=username, password=new_password)

    assert (await world.me(token)).status_code == 401
    assert (await world.sign_in(username)).status_code == 401
    assert (await world.sign_in(username, new_password)).status_code == 200


async def test_a_weak_new_password_changes_nothing(world: World) -> None:
    username = await world.user()
    token = await world.token(username)

    with pytest.raises(WeakPasswordError):
        await reset_ops_user_password(
            world.sessions,
            username=username,
            password=secrets.token_urlsafe(6),  # 8 characters
        )

    assert (await world.me(token)).status_code == 200


def _during_the_verify(
    monkeypatch: pytest.MonkeyPatch, change: Callable[[], Awaitable[None]]
) -> None:
    """`change` runs to the end while sign_in waits for its (slow) password verify."""

    def verify_then_change(hashed: str, password: str) -> bool:
        matches = verify_password(hashed, password)
        anyio.from_thread.run(change)
        return matches

    monkeypatch.setattr("app.services.ops_auth.verify_password", verify_then_change)


async def test_a_new_password_set_during_a_sign_in_refuses_the_old_one(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    username = await world.user()
    new_password = secrets.token_urlsafe(18)
    _during_the_verify(
        monkeypatch,
        lambda: reset_ops_user_password(world.sessions, username=username, password=new_password),
    )

    with pytest.raises(SignInRefusedError):
        await world.auth.sign_in(username, PASSWORD)

    assert await world.session_rows(username) == []


async def test_switching_a_user_off_during_a_sign_in_leaves_no_session(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A session left behind would come back to life if the user were switched on again.
    username = await world.user()
    _during_the_verify(
        monkeypatch,
        lambda: set_ops_user_active(world.sessions, username=username, active=False),
    )

    with pytest.raises(SignInRefusedError):
        await world.auth.sign_in(username, PASSWORD)

    assert await world.session_rows(username) == []


async def test_an_upgrade_during_a_sign_in_never_brings_back_the_old_password(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    username = await world.user()
    weak = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1).hash(PASSWORD)
    await world.set_user(username, password_hash=weak)  # sign_in will want to upgrade it
    new_password = secrets.token_urlsafe(18)
    _during_the_verify(
        monkeypatch,
        lambda: reset_ops_user_password(world.sessions, username=username, password=new_password),
    )

    with pytest.raises(SignInRefusedError):
        await world.auth.sign_in(username, PASSWORD)

    async with world.sessions() as session:
        stored = await session.scalar(
            select(OpsUser.password_hash).where(OpsUser.username == username)
        )
    assert stored is not None and verify_password(stored, new_password)


async def test_a_sign_in_waits_for_a_new_password_being_set_then_refuses(
    world: World, db_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Real connections: the row lock only shows when two transactions overlap
    # (db_sessions shares one). The reset has ended the sessions but not committed when
    # the sign-in reaches its last step; without the lock it would add a session the
    # reset never sees.
    sessions = async_sessionmaker(db_engine, expire_on_commit=False)
    auth = OpsAuthService(
        sessions,
        throttle=world.throttle,
        session_ttl=SESSION_TTL,
        hash_limiter=anyio.CapacityLimiter(2),
        clock=world.clock,
    )
    username = world.new_username()
    user = await create_ops_user(sessions, username=username, password=PASSWORD, role=OpsRole.DESK)
    new_hash = hash_password(secrets.token_urlsafe(18))
    reset = await db_engine.connect()
    try:
        reset_tx = await reset.begin()

        async def start_reset() -> None:
            await reset.execute(
                update(OpsUser).where(OpsUser.id == user.id).values(password_hash=new_hash)
            )
            await reset.execute(delete(OpsSession).where(OpsSession.user_id == user.id))

        async def commit_reset_later() -> None:
            await anyio.sleep(0.3)
            await reset_tx.commit()

        async with anyio.create_task_group() as tasks:

            def verify_then_start_reset(hashed: str, password: str) -> bool:
                matches = verify_password(hashed, password)
                anyio.from_thread.run(start_reset)
                anyio.from_thread.run_sync(tasks.start_soon, commit_reset_later)
                return matches

            monkeypatch.setattr("app.services.ops_auth.verify_password", verify_then_start_reset)
            # Asserted after the task group: a failed assertion inside it would break the
            # test runner's own task, and the fixtures' clean-up with it.
            refused = False
            try:
                await auth.sign_in(username, PASSWORD)
            except SignInRefusedError:
                refused = True
    finally:
        await reset.close()
        async with sessions() as session:
            left = await session.scalar(
                select(func.count()).select_from(OpsSession).where(OpsSession.user_id == user.id)
            )
        async with sessions.begin() as session:
            await session.execute(delete(OpsSession).where(OpsSession.user_id == user.id))
            await session.execute(delete(OpsUser).where(OpsUser.id == user.id))
    assert refused
    assert left == 0


async def test_an_unknown_user_cannot_be_changed(world: World) -> None:
    with pytest.raises(UnknownOpsUserError):
        await set_ops_user_active(world.sessions, username="nobody.here", active=False)
    with pytest.raises(UnknownOpsUserError):
        await reset_ops_user_password(
            world.sessions, username="nobody.here", password=secrets.token_urlsafe(18)
        )
