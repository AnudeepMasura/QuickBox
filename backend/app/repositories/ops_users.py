"""Ops users and their sessions. Never commits: the caller owns the transaction."""

import uuid
from datetime import datetime

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import OpsSession, OpsUser
from app.models.enums import OpsRole


class OpsUserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def by_username(self, username: str) -> OpsUser | None:
        return await self._session.scalar(select(OpsUser).where(OpsUser.username == username))

    async def locked(self, user_id: uuid.UUID) -> OpsUser | None:
        """The row as it is now, locked until the transaction ends (FOR UPDATE)."""
        query = (
            select(OpsUser)
            .where(OpsUser.id == user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return await self._session.scalar(query)

    async def add(self, *, username: str, password_hash: str, role: OpsRole) -> OpsUser:
        user = OpsUser(username=username, password_hash=password_hash, role=role)
        self._session.add(user)
        await self._session.flush()
        return user

    async def set_password_hash(self, user_id: uuid.UUID, password_hash: str) -> None:
        await self._session.execute(
            update(OpsUser).where(OpsUser.id == user_id).values(password_hash=password_hash)
        )

    async def set_active(self, user_id: uuid.UUID, *, active: bool) -> None:
        await self._session.execute(
            update(OpsUser).where(OpsUser.id == user_id).values(is_active=active)
        )


class OpsSessionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, *, user_id: uuid.UUID, token_hash: str, expires_at: datetime) -> None:
        self._session.add(OpsSession(user_id=user_id, token_hash=token_hash, expires_at=expires_at))
        await self._session.flush()

    async def live_user(self, token_hash: str, *, now: datetime) -> OpsUser | None:
        """The active user behind an unexpired session, or None."""
        query = (
            select(OpsUser)
            .join(OpsSession, OpsSession.user_id == OpsUser.id)
            .where(
                OpsSession.token_hash == token_hash,
                OpsSession.expires_at > now,
                OpsUser.is_active,
            )
        )
        return await self._session.scalar(query)

    async def remove(self, token_hash: str) -> None:
        await self._session.execute(delete(OpsSession).where(OpsSession.token_hash == token_hash))

    async def remove_all(self, user_id: uuid.UUID) -> None:
        """Signs the user out of every browser."""
        await self._session.execute(delete(OpsSession).where(OpsSession.user_id == user_id))

    async def remove_expired(self, user_id: uuid.UUID, *, now: datetime) -> None:
        await self._session.execute(
            delete(OpsSession).where(OpsSession.user_id == user_id, OpsSession.expires_at <= now)
        )

    async def remove_every_expired(self, *, now: datetime) -> int:
        """Retention: every user's dead sessions, also of users who never sign in again."""
        deleted = await self._session.execute(
            delete(OpsSession).where(OpsSession.expires_at <= now).returning(OpsSession.id)
        )
        return len(deleted.all())
