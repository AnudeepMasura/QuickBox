"""Readiness probe: "can this instance serve real traffic?" Checks Postgres and Redis."""

from datetime import UTC, datetime

from fastapi import APIRouter, Response, status

from app import SERVICE_NAME, __version__
from app.api.deps import HealthServiceDep, SettingsDep
from app.schemas.health import ReadinessResponse

router = APIRouter(tags=["health"])


@router.get(
    "/health",
    summary="Readiness probe with dependency checks",
    responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ReadinessResponse}},
)
async def readiness(
    response: Response, settings: SettingsDep, health: HealthServiceDep
) -> ReadinessResponse:
    report = await health.run()
    if report.status != "ok":
        # 503 is the readiness contract: load balancers and compose healthchecks
        # read the status code, not the body, to stop routing traffic here.
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return ReadinessResponse(
        status=report.status,
        service=SERVICE_NAME,
        version=__version__,
        environment=settings.app_env,
        checked_at=datetime.now(UTC),
        checks=report.checks,
    )
