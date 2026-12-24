"""Who is calling: the signed-in ops user behind a bearer token.

Every route depends on current_ops_user (itself or through require_role) unless it
is public on purpose: tests/test_route_guards.py holds that short list and fails
on any other route without it.
"""

from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.api.deps import OpsAuthServiceDep
from app.models.enums import OpsRole
from app.services.ops_auth import OpsIdentity

# auto_error off: a missing or non-Bearer header gets our own 401 envelope.
_bearer = HTTPBearer(auto_error=False, description="Token from POST /api/v1/auth/login")
BearerDep = Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]


def unauthorized() -> HTTPException:
    return HTTPException(
        status.HTTP_401_UNAUTHORIZED, "Sign in first", headers={"WWW-Authenticate": "Bearer"}
    )


async def current_ops_user(credentials: BearerDep, auth: OpsAuthServiceDep) -> OpsIdentity:
    if credentials is None:
        raise unauthorized()
    user = await auth.authenticate(credentials.credentials)
    if user is None:
        raise unauthorized()  # unknown, expired, signed out or switched off: one answer
    return user


CurrentOpsUser = Annotated[OpsIdentity, Depends(current_ops_user)]


async def current_session_token(credentials: BearerDep, _user: CurrentOpsUser) -> str:
    # current_ops_user has accepted these credentials already (FastAPI runs it once).
    if credentials is None:
        raise unauthorized()
    return credentials.credentials


SessionToken = Annotated[str, Depends(current_session_token)]


def require_role(*roles: OpsRole) -> Callable[[OpsIdentity], Awaitable[OpsIdentity]]:
    """A dependency that lets only `roles` through: Depends(require_role(...))."""
    allowed = frozenset(roles)

    async def has_role(user: CurrentOpsUser) -> OpsIdentity:
        if user.role not in allowed:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Your role may not do this")
        return user

    return has_role
