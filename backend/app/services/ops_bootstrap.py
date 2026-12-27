"""One-time initialization of the first ops head after migrations.

The completion marker survives account deactivation or deletion. Bootstrap
never updates an existing account, including an account with the same name.
"""

from enum import StrEnum

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import OpsAdminBootstrap, OpsUser
from app.models.enums import OpsRole
from app.services.ops_auth import UsernameTakenError, add_ops_user, normalize_username


class BootstrapResult(StrEnum):
    DISABLED = "disabled"
    CREATED = "created"
    ALREADY_COMPLETE = "already_complete"
    EXISTING_ADMIN = "existing_admin"


class BootstrapConfigurationError(ValueError):
    """Both bootstrap environment variables must be supplied together."""


class BootstrapConflictError(ValueError):
    """The requested username belongs to an existing account."""


async def bootstrap_ops_admin(
    sessions: async_sessionmaker[AsyncSession], *, username: str, password: str
) -> BootstrapResult:
    async with sessions.begin() as session:
        if await session.get(OpsAdminBootstrap, 1) is not None:
            return BootstrapResult.ALREADY_COMPLETE

        # Serialize bootstrap instances and ordinary ops-user writes. The lock
        # lasts until commit/rollback and is released if the process dies.
        await session.execute(text("LOCK TABLE ops_users IN SHARE ROW EXCLUSIVE MODE"))
        if await session.get(OpsAdminBootstrap, 1) is not None:
            return BootstrapResult.ALREADY_COMPLETE

        # An existing head, even a disabled one, closes the bootstrap window.
        head = await session.scalar(
            select(OpsUser.id).where(OpsUser.role == OpsRole.OPS_HEAD).limit(1)
        )
        if head is not None:
            session.add(OpsAdminBootstrap(id=1))
            return BootstrapResult.EXISTING_ADMIN

        existing = await session.scalar(
            select(OpsUser.id).where(OpsUser.username == normalize_username(username)).limit(1)
        )
        if existing is not None:
            raise BootstrapConflictError("bootstrap username already belongs to an account")
        try:
            await add_ops_user(session, username=username, password=password, role=OpsRole.OPS_HEAD)
        except UsernameTakenError:
            raise BootstrapConflictError(
                "bootstrap username already belongs to an account"
            ) from None
        # The user and marker commit together. A failed transaction leaves neither.
        session.add(OpsAdminBootstrap(id=1))
        return BootstrapResult.CREATED
