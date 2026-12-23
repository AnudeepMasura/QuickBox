"""Health endpoint contracts.

These shapes are public: the frontend and Docker/K8s probes read them.
They intentionally carry no hostnames, URLs or exception text.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

ComponentStatus = Literal["ok", "error"]
# A fixed vocabulary instead of exception text, so a failing check can't echo
# connection strings or credentials back to an unauthenticated caller.
ComponentError = Literal["timeout", "unavailable"]
OverallStatus = Literal["ok", "degraded"]


class ComponentHealth(BaseModel):
    status: ComponentStatus
    latency_ms: float = Field(ge=0)
    error: ComponentError | None = None


class HealthReport(BaseModel):
    status: OverallStatus
    checks: dict[str, ComponentHealth]


class LivenessResponse(BaseModel):
    status: Literal["ok"] = "ok"
    service: str
    version: str


class ReadinessResponse(BaseModel):
    status: OverallStatus
    service: str
    version: str
    environment: str
    checked_at: datetime
    checks: dict[str, ComponentHealth]
