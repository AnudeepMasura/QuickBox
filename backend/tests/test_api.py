import re
from collections.abc import Callable, Iterator, Mapping

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from app import SERVICE_NAME, __version__
from app.api.deps import get_health_service
from app.core.config import Settings
from app.core.errors import CodedHTTPException
from app.main import MAX_REQUEST_BODY_BYTES, create_app
from app.services.conversation import ConversationService
from app.services.health import HealthCheck, HealthService

FRONTEND_ORIGIN = "http://localhost:3000"
CHECK_TIMEOUT_SECONDS = 0.5


async def ok_check() -> None:
    return None


async def down_check() -> None:
    raise ConnectionError("redis://:secretpw@cache-host:6379 refused")


def _app_with_checks(settings: Settings, checks: Mapping[str, HealthCheck]) -> FastAPI:
    app = create_app(settings)
    app.dependency_overrides[get_health_service] = lambda: HealthService(
        checks, timeout_seconds=CHECK_TIMEOUT_SECONDS
    )
    return app


@pytest.fixture
def settings(make_settings: Callable[..., Settings]) -> Settings:
    return make_settings()


@pytest.fixture
def healthy_client(settings: Settings) -> TestClient:
    app = _app_with_checks(settings, {"database": ok_check, "redis": ok_check})
    with TestClient(app) as client:
        yield client


# --- Liveness ---------------------------------------------------------------


def test_liveness_reports_ok_without_touching_dependencies(settings: Settings) -> None:
    app = _app_with_checks(settings, {"database": down_check, "redis": down_check})

    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": SERVICE_NAME, "version": __version__}


# --- Readiness --------------------------------------------------------------


def test_readiness_reports_ok_when_dependencies_are_up(healthy_client: TestClient) -> None:
    response = healthy_client.get("/api/v1/health")

    body = response.json()
    assert response.status_code == 200
    assert body["status"] == "ok"
    assert body["service"] == SERVICE_NAME
    assert body["version"] == __version__
    assert body["environment"] == "test"
    assert set(body["checks"]) == {"database", "redis"}
    assert "checked_at" in body


def test_readiness_returns_503_and_degraded_when_a_dependency_is_down(
    settings: Settings,
) -> None:
    app = _app_with_checks(settings, {"database": ok_check, "redis": down_check})

    with TestClient(app) as client:
        response = client.get("/api/v1/health")

    body = response.json()
    assert response.status_code == 503
    assert body["status"] == "degraded"
    assert body["checks"]["redis"] == {
        "status": "error",
        "latency_ms": body["checks"]["redis"]["latency_ms"],
        "error": "unavailable",
    }


def test_health_responses_never_expose_credentials(settings: Settings) -> None:
    app = _app_with_checks(settings, {"database": ok_check, "redis": down_check})

    with TestClient(app) as client:
        combined = client.get("/health").text + client.get("/api/v1/health").text

    for secret in (
        "secretpw",
        "cache-host",
        "db-password-123",
        settings.secret_key.get_secret_value(),
        "postgresql",
        "redis://",
    ):
        assert secret not in combined


# --- Request IDs -----------------------------------------------------------


def test_generates_request_id_when_client_sends_none(healthy_client: TestClient) -> None:
    response = healthy_client.get("/health")

    assert re.fullmatch(r"[0-9a-f]{32}", response.headers["x-request-id"])


def test_echoes_a_well_formed_client_request_id(healthy_client: TestClient) -> None:
    response = healthy_client.get("/health", headers={"X-Request-ID": "trace-abc_123.4"})

    assert response.headers["x-request-id"] == "trace-abc_123.4"


@pytest.mark.parametrize(
    "bad_id", ["has spaces", "x" * 200, 'forged"}{"level":"ERROR', "../../etc", ""]
)
def test_replaces_malformed_client_request_id(healthy_client: TestClient, bad_id: str) -> None:
    response = healthy_client.get("/health", headers={"X-Request-ID": bad_id})

    assert re.fullmatch(r"[0-9a-f]{32}", response.headers["x-request-id"])


# --- Error envelope --------------------------------------------------------


def test_unknown_route_returns_json_error_envelope(healthy_client: TestClient) -> None:
    response = healthy_client.get("/does-not-exist")

    assert response.status_code == 404
    error = response.json()["error"]
    assert error["code"] == "not_found"
    assert error["message"] == "Not Found"
    assert error["request_id"] == response.headers["x-request-id"]


def test_validation_error_lists_fields_without_echoing_input(settings: Settings) -> None:
    app = create_app(settings)

    @app.get("/items/{item_id}")
    async def read_item(item_id: int) -> dict[str, int]:
        return {"item_id": item_id}

    with TestClient(app) as client:
        response = client.get("/items/9876543210-not-a-number")

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert error["details"][0]["loc"] == ["path", "item_id"]
    assert "9876543210" not in response.text


def test_an_error_can_name_its_own_code(settings: Settings) -> None:
    # Two 409s can mean different things to a client ("busy" vs "not yours").
    app = create_app(settings)

    @app.post("/thing")
    async def thing() -> None:
        raise CodedHTTPException(409, "thing_busy", "Try again in a moment")

    with TestClient(app) as client:
        response = client.post("/thing")

    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "thing_busy"
    assert error["message"] == "Try again in a moment"
    assert error["request_id"] == response.headers["x-request-id"]


def test_unhandled_exception_returns_generic_500_without_internals(settings: Settings) -> None:
    app = create_app(settings)

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("db password=hunter2 at 10.0.0.5")

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/boom")

    assert response.status_code == 500
    error = response.json()["error"]
    assert error["code"] == "internal_error"
    assert error["message"] == "Internal server error"
    assert error["request_id"]
    assert "hunter2" not in response.text
    assert "RuntimeError" not in response.text
    assert response.headers["x-request-id"] == error["request_id"]


# --- CORS ------------------------------------------------------------------


def test_cors_allows_the_configured_frontend_origin(healthy_client: TestClient) -> None:
    response = healthy_client.options(
        "/api/v1/health",
        headers={"Origin": FRONTEND_ORIGIN, "Access-Control-Request-Method": "GET"},
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == FRONTEND_ORIGIN


def test_cors_rejects_unknown_origins(healthy_client: TestClient) -> None:
    response = healthy_client.options(
        "/api/v1/health",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
    )

    assert "access-control-allow-origin" not in response.headers


def test_cors_exposes_request_id_to_the_browser(healthy_client: TestClient) -> None:
    response = healthy_client.get("/health", headers={"Origin": FRONTEND_ORIGIN})

    assert "x-request-id" in response.headers["access-control-expose-headers"].lower()


# --- API docs --------------------------------------------------------------


# --- Request size (Phase 13) --------------------------------------------------


def test_a_body_too_large_is_refused_before_the_chat_link_is_checked(settings: Settings) -> None:
    # FastAPI reads a JSON body before it runs dependencies such as open_chat:
    # without a cap, anyone could make the API read any amount with a made-up link.
    body = '{"text": "' + "a" * MAX_REQUEST_BODY_BYTES + '"}'

    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/v1/chat/messages",
            content=body,
            headers={"Content-Type": "application/json", "X-Chat-Token": "made-up"},
        )

    assert response.status_code == 413
    error = response.json()["error"]
    assert error["code"] == "content_too_large"
    assert error["request_id"] == response.headers["x-request-id"]


def test_a_body_with_no_declared_length_is_cut_off_at_the_cap(settings: Settings) -> None:
    app = create_app(settings)
    chunk = b"a" * 1024

    @app.post("/upload")
    async def upload(request: Request) -> dict[str, int]:
        return {"size": len(await request.body())}

    def chunks() -> Iterator[bytes]:
        for _ in range(MAX_REQUEST_BODY_BYTES // len(chunk) + 1):
            yield chunk

    with TestClient(app) as client:
        response = client.post("/upload", content=chunks())

    assert "content-length" not in response.request.headers  # sent chunked
    assert response.status_code == 413


def test_a_body_at_the_cap_is_accepted(settings: Settings) -> None:
    app = create_app(settings)

    @app.post("/upload")
    async def upload(request: Request) -> dict[str, int]:
        return {"size": len(await request.body())}

    with TestClient(app) as client:
        response = client.post("/upload", content=b"a" * MAX_REQUEST_BODY_BYTES)

    assert (response.status_code, response.json()) == (200, {"size": MAX_REQUEST_BODY_BYTES})


def test_api_docs_available_outside_production(healthy_client: TestClient) -> None:
    assert healthy_client.get("/openapi.json").status_code == 200


@pytest.mark.parametrize("app_env", ["staging", "production"])
def test_api_docs_disabled_where_deployed(
    make_settings: Callable[..., Settings], app_env: str
) -> None:
    # A deployed environment is reachable from outside: no map of the API there.
    app = create_app(make_settings(app_env=app_env, secret_key="p" * 48))

    with TestClient(app) as client:
        assert client.get("/docs").status_code == 404
        assert client.get("/openapi.json").status_code == 404


def test_with_a_tms_key_the_api_answers_chat_messages_itself(
    make_settings: Callable[..., Settings],
) -> None:
    app = create_app(make_settings(tms_api_key="test-tms-api-key"))

    with TestClient(app):
        assert isinstance(app.state.conversations, ConversationService)


def test_without_a_tms_key_the_api_still_starts_and_chat_waits_for_the_worker(
    make_settings: Callable[..., Settings],
) -> None:
    app = create_app(make_settings())

    with TestClient(app) as client:
        assert app.state.conversations is None
        assert client.get("/health").status_code == 200
