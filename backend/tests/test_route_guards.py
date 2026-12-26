"""Every route needs a signed-in ops user, unless it is listed here: public, open to
whoever holds a conversation's signed chat link, or (only when switched on) open to
the evaluator's key."""

import re
from collections.abc import Callable

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.deps import get_health_service
from app.core.config import Settings
from app.main import create_app
from app.services.health import HealthService
from tests.conftest import VALID_SETTINGS

# Each one public on purpose: probes, and the sign-in itself.
PUBLIC = {("GET", "/health"), ("GET", "/api/v1/health"), ("POST", "/api/v1/auth/login")}
# The customer chat: no sign-in, but the conversation's signed link in X-Chat-Token.
# Without a valid one they answer 404, as if they did not exist.
CHAT_LINK = {("GET", "/api/v1/chat/conversation"), ("POST", "/api/v1/chat/messages")}
MADE_UP_LINK = "A" * 43
# Evaluator routes (Phase 10): they exist only with ENABLE_EVAL_ENDPOINTS, and answer
# 401 without EVAL_API_KEY as a bearer token.
EVAL = {
    ("POST", "/api/v1/eval/ndr-events"),
    ("GET", "/api/v1/eval/cases/{case_id}"),
    ("POST", "/api/v1/eval/cases/{case_id}/messages"),
    ("GET", "/api/v1/eval/metrics"),
}
EVAL_KEY = "synthetic-eval-key-for-tests-0123456789"  # made up
_PATH_PARAMETER = re.compile(r"\{[^}]+\}")
# Stands in for any path parameter: a token check must come before reading it.
_ANY_ID = "00000000-0000-0000-0000-000000000000"


def eval_settings(make_settings: Callable[..., Settings]) -> Settings:
    return make_settings(
        enable_eval_endpoints=True, eval_api_key=EVAL_KEY, tms_api_key="synthetic-tms-key"
    )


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


def test_evaluator_routes_exist_only_when_switched_on(
    make_settings: Callable[..., Settings],
) -> None:
    off = operations_of(create_app(make_settings()))
    on = operations_of(create_app(eval_settings(make_settings)))

    assert [path for _, path in off if "/eval" in path] == []
    assert {(method, path) for method, path in on if path.startswith("/api/v1/eval")} == EVAL


def test_evaluator_routes_are_404_when_switched_off(make_settings: Callable[..., Settings]) -> None:
    with TestClient(create_app(make_settings())) as client:
        answers = [
            client.request(
                method,
                _PATH_PARAMETER.sub(_ANY_ID, path),
                headers={"Authorization": f"Bearer {EVAL_KEY}"},
                json={"text": "hello"},
            ).status_code
            for method, path in EVAL
        ]

    assert answers == [404] * len(EVAL)


@pytest.mark.parametrize(
    "authorization",
    [
        None,
        "Bearer " + "x" * len(EVAL_KEY),  # wrong key, same length
        "Bearer " + EVAL_KEY[:-1],
        "Basic " + EVAL_KEY,
        "Bearer " + VALID_SETTINGS["secret_key"],
    ],
    ids=["none", "wrong", "truncated", "not-bearer", "another-secret"],
)
def test_evaluator_routes_need_the_evaluator_key(
    make_settings: Callable[..., Settings], authorization: str | None
) -> None:
    headers = {} if authorization is None else {"Authorization": authorization}
    with TestClient(create_app(eval_settings(make_settings))) as client:
        answers = [
            client.request(
                method, _PATH_PARAMETER.sub(_ANY_ID, path), headers=headers, json={"text": "hi"}
            )
            for method, path in EVAL
        ]

    for answer in answers:
        assert answer.status_code == 401
        assert answer.headers["www-authenticate"] == "Bearer"
        assert answer.json()["error"]["code"] == "unauthorized"


def test_no_token_is_a_401_in_the_error_envelope(make_settings: Callable[..., Settings]) -> None:
    with TestClient(create_app(make_settings())) as client:
        response = client.get("/api/v1/auth/me")
        malformed = client.get("/api/v1/auth/me", headers={"Authorization": "Basic abc"})

    for answer in (response, malformed):
        assert answer.status_code == 401
        assert answer.headers["www-authenticate"] == "Bearer"
        assert answer.json()["error"]["code"] == "unauthorized"
