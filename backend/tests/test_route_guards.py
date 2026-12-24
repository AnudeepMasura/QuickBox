"""Every route needs a signed-in ops user, unless it is listed here as public."""

import re
from collections.abc import Callable

from fastapi.testclient import TestClient

from app.api.deps import get_health_service
from app.core.config import Settings
from app.main import create_app
from app.services.health import HealthService

# Each one public on purpose: probes, and the sign-in itself.
PUBLIC = {("GET", "/health"), ("GET", "/api/v1/health"), ("POST", "/api/v1/auth/login")}
_PATH_PARAMETER = re.compile(r"\{[^}]+\}")
# Stands in for any path parameter: a token check must come before reading it.
_ANY_ID = "00000000-0000-0000-0000-000000000000"


def test_only_the_listed_routes_answer_without_a_sign_in(
    make_settings: Callable[..., Settings],
) -> None:
    app = create_app(make_settings())
    app.dependency_overrides[get_health_service] = lambda: HealthService({})

    with TestClient(app) as client:
        operations = [
            (method.upper(), path)
            for path, item in app.openapi()["paths"].items()
            for method in item
        ]
        answered = {
            (method, path)
            for method, path in operations
            if client.request(method, _PATH_PARAMETER.sub(_ANY_ID, path)).status_code != 401
        }

    assert len(operations) > len(PUBLIC)  # the schema really lists the guarded routes
    assert answered == PUBLIC


def test_no_token_is_a_401_in_the_error_envelope(make_settings: Callable[..., Settings]) -> None:
    with TestClient(create_app(make_settings())) as client:
        response = client.get("/api/v1/auth/me")
        malformed = client.get("/api/v1/auth/me", headers={"Authorization": "Basic abc"})

    for answer in (response, malformed):
        assert answer.status_code == 401
        assert answer.headers["www-authenticate"] == "Bearer"
        assert answer.json()["error"]["code"] == "unauthorized"
