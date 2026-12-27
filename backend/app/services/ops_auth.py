"""Ops sign-in: who may open the dashboard (Phase 7).

- Passwords are argon2id hashes (app/security/passwords.py). Hashing runs in a
  worker thread behind `hash_limiter`: each hash takes 64 MiB and some CPU, so a
  flood of sign-ins can neither stall the event loop nor exhaust memory.
- A session is an opaque random token. The browser keeps it; we keep only its
  SHA-256, so a leaked table signs nobody in.
- The role and is_active are read from the database on every request: a change
  takes effect at once, with no token to revoke.
- Wrong username, wrong password and a switched-off account get one answer, and
  take as long as each other (verify_nothing), so neither tells which usernames
  exist. Each attempt is counted before its verify (LoginThrottle.reserve), so a
  burst of concurrent guesses gets no more tries than a slow one.
"""

import hashlib
import logging
import re
import secrets
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import anyio
from pydantic import BaseModel, ConfigDict, SecretStr
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.database import violated_constraint
from app.models import OpsUser
from app.models.enums import OpsRole
from app.models.ops_user import USERNAME_PATTERN
from app.repositories.ops_users import OpsSessionRepository, OpsUserRepository
from app.security.passwords import (
    hash_password,
    needs_rehash,
    password_problem,
    verify_nothing,
    verify_password,
)
from app.services.login_throttle import LoginThrottle

logger = logging.getLogger(__name__)

# 256 random bits: far past OWASP's 64-bit floor for session ids.
TOKEN_BYTES = 32
_USERNAME = re.compile(USERNAME_PATTERN)
_USERNAME_TAKEN = "uq_ops_users_username"


class OpsIdentity(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: uuid.UUID
    username: str
    role: OpsRole


class SignedIn(BaseModel):
    model_config = ConfigDict(frozen=True)

    token: SecretStr  # shown once, to the browser that signed in
    expires_at: datetime
    user: OpsIdentity


class InvalidUsernameError(ValueError):
    pass


class WeakPasswordError(ValueError):
    pass


class UsernameTakenError(ValueError):
    pass


class UnknownOpsUserError(ValueError):
    pass


class SignInRefusedError(Exception):
    """Wrong username or password, or a switched-off account: one error for all."""


class SignInThrottledError(Exception):
    def __init__(self, retry_after: int) -> None:
        super().__init__("too many failed sign-ins")
        self.retry_after = retry_after


def normalize_username(username: str) -> str:
    return username.strip().lower()


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _refused() -> SignInRefusedError:
    logger.info("ops sign-in failed")  # no username: it may be a mistyped password
    return SignInRefusedError()


def _identity(user: OpsUser) -> OpsIdentity:
    return OpsIdentity(id=user.id, username=user.username, role=user.role)


async def create_ops_user(
    sessions: async_sessionmaker[AsyncSession], *, username: str, password: str, role: OpsRole
) -> OpsIdentity:
    """Add an ops user (the CLI's job: there are no default accounts)."""
    async with sessions.begin() as session:
        return await add_ops_user(session, username=username, password=password, role=role)


async def add_ops_user(
    session: AsyncSession, *, username: str, password: str, role: OpsRole
) -> OpsIdentity:
    """Validate, hash and add a user in the caller's transaction."""
    username = normalize_username(username)
    if not _USERNAME.fullmatch(username):
        raise InvalidUsernameError("a username is 3 to 64 of a-z, 0-9, '.', '_' and '-'")
    problem = password_problem(password)
    if problem is not None:
        raise WeakPasswordError(problem)
    password_hash = await anyio.to_thread.run_sync(hash_password, password)
    try:
        user = await OpsUserRepository(session).add(
            username=username, password_hash=password_hash, role=role
        )
        return _identity(user)
    except IntegrityError as error:
        if violated_constraint(error) == _USERNAME_TAKEN:
            raise UsernameTakenError(f"the username {username} is taken") from None
        raise


async def set_ops_user_active(
    sessions: async_sessionmaker[AsyncSession], *, username: str, active: bool
) -> None:
    """Switch a user off (every session ends at once) or back on (the CLI's job)."""
    async with sessions.begin() as session:
        user = await _existing_user(session, username)
        await OpsUserRepository(session).set_active(user.id, active=active)
        if not active:
            await OpsSessionRepository(session).remove_all(user.id)


async def reset_ops_user_password(
    sessions: async_sessionmaker[AsyncSession], *, username: str, password: str
) -> None:
    """A new password; every session signed in with the old one ends (the CLI's job)."""
    problem = password_problem(password)
    if problem is not None:
        raise WeakPasswordError(problem)
    async with sessions.begin() as session:
        user = await _existing_user(session, username)
    password_hash = await anyio.to_thread.run_sync(hash_password, password)
    async with sessions.begin() as session:
        await OpsUserRepository(session).set_password_hash(user.id, password_hash)
        await OpsSessionRepository(session).remove_all(user.id)


async def _existing_user(session: AsyncSession, username: str) -> OpsUser:
    user = await OpsUserRepository(session).by_username(normalize_username(username))
    if user is None:
        raise UnknownOpsUserError(f"no ops user is called {normalize_username(username)}")
    return user


class OpsAuthService:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        *,
        throttle: LoginThrottle,
        session_ttl: timedelta,
        hash_limiter: anyio.CapacityLimiter,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._sessions = sessions
        self._throttle = throttle
        self._session_ttl = session_ttl
        self._hash_limiter = hash_limiter
        self._clock = clock

    async def sign_in(self, username: str, password: str) -> SignedIn:
        username = normalize_username(username)
        wait = await self._throttle.reserve(username)
        if wait is not None:
            logger.warning("ops sign-in refused: the username is locked")
            raise SignInThrottledError(wait)
        # A short read, closed before the slow verify: a flood of sign-ins must not
        # hold database connections while it waits for the hash limiter.
        async with self._sessions() as session:
            found = await OpsUserRepository(session).by_username(username)
            account = (
                (_identity(found), found.password_hash)
                if found is not None and found.is_active
                else None
            )
        if account is None:
            await anyio.to_thread.run_sync(verify_nothing, password, limiter=self._hash_limiter)
            raise _refused()
        user, stored_hash = account
        matches = await anyio.to_thread.run_sync(
            verify_password, stored_hash, password, limiter=self._hash_limiter
        )
        if not matches:
            raise _refused()  # already counted by reserve()
        upgraded = None
        if needs_rehash(stored_hash):
            upgraded = await anyio.to_thread.run_sync(
                hash_password, password, limiter=self._hash_limiter
            )
        now = self._clock()
        token = secrets.token_urlsafe(TOKEN_BYTES)
        expires_at = now + self._session_ttl
        async with self._sessions.begin() as session:
            # The verify ran on a copy read earlier. A new password or a switch-off since
            # then must win: the CLI locks this row before it ends the sessions, so the
            # two take turns and neither undoes the other.
            current = await OpsUserRepository(session).locked(user.id)
            if current is None or not current.is_active or current.password_hash != stored_hash:
                raise _refused()
            ops_sessions = OpsSessionRepository(session)
            # Keeps the table to live sessions without a cleanup job.
            await ops_sessions.remove_expired(user.id, now=now)
            await ops_sessions.add(
                user_id=user.id, token_hash=token_digest(token), expires_at=expires_at
            )
            if upgraded is not None:
                await OpsUserRepository(session).set_password_hash(user.id, upgraded)
        await self._throttle.succeeded(username)
        logger.info("ops user signed in", extra={"ops_user_id": str(user.id)})
        return SignedIn(token=SecretStr(token), expires_at=expires_at, user=user)

    async def authenticate(self, token: str) -> OpsIdentity | None:
        async with self._sessions() as session:
            user = await OpsSessionRepository(session).live_user(
                token_digest(token), now=self._clock()
            )
            return _identity(user) if user is not None else None

    async def sign_out(self, token: str) -> None:
        async with self._sessions.begin() as session:
            await OpsSessionRepository(session).remove(token_digest(token))
