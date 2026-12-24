"""Every route needs a signed-in ops user, unless it is listed here: public, or open
to whoever holds a conversation's signed chat link."""

import re
from collections.abc import Callable

from fastapi.testclient import TestClient

from app.api.deps import get_health_service
from app.core.config import Settings
from app.main import create_app
from app.services.health import HealthService

# Each one public on purpose: probes, and the sign-in itself.
PUBLIC = {("GET", "/health"), ("GET", "/api/v1/health"), ("POST", "/api/v1/auth/login")}
# The customer chat: no sign-in, but the conversation's signed link in X-Chat-Token.
# Without a valid one they answer 404, as if they did not exist.
CHAT_LINK = {("GET", "/api/v1/chat/conversation"), ("POST", "/api/v1/chat/messages")}
MADE_UP_LINK = "A" * 43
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

    assert len(operations) > len(PUBLIC | CHAT_LINK)  # the schema lists the guarded routes
    assert answered == PUBLIC | CHAT_LINK


def test_chat_routes_answer_404_without_a_valid_link(
    make_settings: Callable[..., Settings],
) -> None:
    with TestClient(create_app(make_settings())) as client:
        answers = [
            client.request(method, path, headers=headers, json={"text": "hello"}).status_code
            for method, path in CHAT_LINK
            for headers in ({}, {"X-Chat-Token": MADE_UP_LINK})
        ]

    assert answers == [404] * (2 * len(CHAT_LINK))


def test_no_token_is_a_401_in_the_error_envelope(make_settings: Callable[..., Settings]) -> None:
    with TestClient(create_app(make_settings())) as client:
        response = client.get("/api/v1/auth/me")
        malformed = client.get("/api/v1/auth/me", headers={"Authorization": "Basic abc"})

    for answer in (response, malformed):
        assert answer.status_code == 401
        assert answer.headers["www-authenticate"] == "Bearer"
        assert answer.json()["error"]["code"] == "unauthorized"
