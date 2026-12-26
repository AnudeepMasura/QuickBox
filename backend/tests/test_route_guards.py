"""Every route needs a signed-in ops user, unless it is listed here: public, open to
whoever holds a conversation's signed chat link, or (only when switched on) open to
the evaluator (whose own TMS sandbox key is the credential)."""

import re
from collections.abc import Callable

import pytest
from fastapi import FastAPI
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
# The evaluator API (Phase 15): the challenge's exact contract. Exists only with
# ENABLE_EVAL_ENDPOINTS; no token of ours. A start needs a TMS sandbox key the TMS
# accepts; a reply needs an evaluator conversation's id (random, ours), and any other id
# answers 404 (tests/integration/test_evaluator_api.py).
EVAL = {
    ("POST", "/api/eval/conversations"),
    ("POST", "/api/eval/conversations/{conversation_id}/messages"),
}
_PATH_PARAMETER = re.compile(r"\{[^}]+\}")
# Stands in for any path parameter: a token check must come before reading it.
_ANY_ID = "00000000-0000-0000-0000-000000000000"


def eval_settings(make_settings: Callable[..., Settings]) -> Settings:
    return make_settings(enable_eval_endpoints=True, tms_api_key="synthetic-tms-key")


def operations_of(app: FastAPI) -> list[tuple[str, str]]:
    return [
        (method.upper(), path) for path, item in app.openapi()["paths"].items() for method in item
    ]


@pytest.mark.parametrize("evaluator", [False, True], ids=["evaluator-off", "evaluator-on"])
def test_only_the_listed_routes_answer_without_a_sign_in(
    make_settings: Callable[..., Settings], evaluator: bool
) -> None:
    app = create_app(eval_settings(make_settings) if evaluator else make_settings())
    app.dependency_overrides[get_health_service] = lambda: HealthService({})

    with TestClient(app) as client:
        operations = operations_of(app)
        answered = {
            (method, path)
            for method, path in operations
            if client.request(method, _PATH_PARAMETER.sub(_ANY_ID, path)).status_code != 401
        }

    assert len(operations) > len(PUBLIC | CHAT_LINK)  # the schema lists the guarded routes
    assert answered == PUBLIC | CHAT_LINK | (EVAL if evaluator else set())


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


def test_evaluator_routes_exist_only_when_switched_on(
    make_settings: Callable[..., Settings],
) -> None:
    off = operations_of(create_app(make_settings()))
    on = operations_of(create_app(eval_settings(make_settings)))

    assert [path for _, path in off if "/eval" in path] == []
    assert {(method, path) for method, path in on if "/eval" in path} == EVAL


def test_evaluator_routes_are_404_when_switched_off(make_settings: Callable[..., Settings]) -> None:
    with TestClient(create_app(make_settings())) as client:
        answers = [
            client.request(
                method, _PATH_PARAMETER.sub(_ANY_ID, path), json={"text": "hello"}
            ).status_code
            for method, path in EVAL
        ]

    assert answers == [404] * len(EVAL)


def test_the_old_evaluator_routes_are_gone(make_settings: Callable[..., Settings]) -> None:
    # Phase 10's own proposal, replaced by the challenge's contract (Phase 15).
    paths = {path for _, path in operations_of(create_app(eval_settings(make_settings)))}

    assert not any(path.startswith("/api/v1/eval") for path in paths)


def test_no_token_is_a_401_in_the_error_envelope(make_settings: Callable[..., Settings]) -> None:
    with TestClient(create_app(make_settings())) as client:
        response = client.get("/api/v1/auth/me")
        malformed = client.get("/api/v1/auth/me", headers={"Authorization": "Basic abc"})

    for answer in (response, malformed):
        assert answer.status_code == 401
        assert answer.headers["www-authenticate"] == "Bearer"
        assert answer.json()["error"]["code"] == "unauthorized"
