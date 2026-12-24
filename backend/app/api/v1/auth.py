"""Ops sign-in, sign-out and "who am I" (Phase 7). HTTP only: logic is in OpsAuthService."""

from fastapi import APIRouter, HTTPException, Response, status

from app.api.auth import CurrentOpsUser, SessionToken, unauthorized
from app.api.deps import OpsAuthServiceDep
from app.schemas.auth import LoginRequest, LoginResponse, OpsUserOut
from app.services.ops_auth import SignInRefusedError, SignInThrottledError

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login")
async def login(body: LoginRequest, auth: OpsAuthServiceDep) -> LoginResponse:
    try:
        signed_in = await auth.sign_in(body.username, body.password.get_secret_value())
    except SignInThrottledError as locked:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many failed sign-ins: try again later",
            headers={"Retry-After": str(locked.retry_after)},
        ) from None
    except SignInRefusedError:
        error = unauthorized()
        error.detail = "Wrong username or password"
        raise error from None
    user = signed_in.user
    return LoginResponse(
        token=signed_in.token.get_secret_value(),
        expires_at=signed_in.expires_at,
        user=OpsUserOut(username=user.username, role=user.role),
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(token: SessionToken, auth: OpsAuthServiceDep) -> Response:
    await auth.sign_out(token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me")
async def me(user: CurrentOpsUser) -> OpsUserOut:
    return OpsUserOut(username=user.username, role=user.role)
