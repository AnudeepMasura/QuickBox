"""Liveness probe: "is the process up?" Deliberately touches no dependency,
so a Postgres outage doesn't make an orchestrator restart a healthy process."""

from fastapi import APIRouter

from app import SERVICE_NAME, __version__
from app.schemas.health import LivenessResponse

router = APIRouter(tags=["health"])


@router.get("/health", summary="Liveness probe")
async def liveness() -> LivenessResponse:
    return LivenessResponse(service=SERVICE_NAME, version=__version__)
