"""Shared test fixtures.

Unit tests must never read the developer's real `.env` or shell variables,
otherwise a local setting (e.g. ENABLE_EVAL_ENDPOINTS=true) silently changes
what the tests assert. Every Settings object here is built from explicit values.
"""

from collections.abc import Callable
from typing import Any

import pytest

from app.core.config import Settings

# Fake but well-formed values. Nothing here is a real credential.
VALID_SETTINGS: dict[str, str] = {
    "app_env": "test",
    "database_url": "postgresql+asyncpg://tester:db-password-123@localhost:5432/rescueflow_test",
    "redis_url": "redis://localhost:6379/15",
    "tms_base_url": "https://tms.example.test",
    "secret_key": "test-secret-key-that-is-long-enough-0123456789",
    "pii_hash_key": "test-pii-hash-key-that-is-long-enough-987654",
    "frontend_url": "http://localhost:3000",
}

SETTINGS_ENV_VARS = (
    "APP_ENV",
    "DATABASE_URL",
    "REDIS_URL",
    "TMS_BASE_URL",
    "TMS_API_KEY",
    "TMS_REQUESTS_PER_MINUTE",
    "TMS_LOW_PRIORITY_REQUESTS_PER_MINUTE",
    "TMS_MAX_ATTEMPTS",
    "TMS_TIMEOUT_SECONDS",
    "TMS_MAX_WAIT_SECONDS",
    "ENABLE_EMBEDDED_WORKER",
    "NDR_POLL_INTERVAL_SECONDS",
    "NDR_FULL_SCAN_INTERVAL_MINUTES",
    "NO_REPLY_REMINDER_AFTER_MINUTES",
    "NO_REPLY_HAND_OFF_AFTER_MINUTES",
    "LLM_PROVIDER",
    "GEMINI_API_KEY",
    "GROQ_API_KEY",
    "LLM_MODEL",
    "LLM_TIMEOUT_SECONDS",
    "LLM_MAX_ATTEMPTS",
    "LLM_MAX_CALLS_PER_CONVERSATION",
    "LLM_INR_PER_MILLION_INPUT_TOKENS",
    "LLM_INR_PER_MILLION_OUTPUT_TOKENS",
    "OPS_CONTACT",
    "OPS_SESSION_TTL_HOURS",
    "LOGIN_MAX_FAILURES",
    "LOGIN_LOCKOUT_MINUTES",
    "CHAT_LINK_TTL_DAYS",
    "CHAT_MAX_MESSAGES_PER_MINUTE",
    "PERSONAL_DATA_RETENTION_DAYS",
    "LANGSMITH_TRACING",
    "LANGSMITH_TRACING_V2",
    "LANGCHAIN_TRACING",
    "LANGCHAIN_TRACING_V2",
    "ENABLE_EVAL_ENDPOINTS",
    "EVAL_MAX_MESSAGES_PER_MINUTE",
    "EVAL_MAX_STARTS_PER_MINUTE",
    "SECRET_KEY",
    "PII_HASH_KEY",
    "FRONTEND_URL",
    "BACKEND_URL",
    "LOG_LEVEL",
)


# marker -> (opt-in flag, why it is opt-in)
_LIVE_MARKERS = {
    "tms_live": ("--run-tms-live", "calls the real TMS sandbox"),
    "llm_live": ("--run-llm-live", "calls the configured real LLM API (billed)"),
}


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--run-tms-live",
        action="store_true",
        default=False,
        help="also run tests that call the real TMS sandbox (each run creates a throwaway tenant)",
    )
    parser.addoption(
        "--run-llm-live",
        action="store_true",
        default=False,
        help="also run tests that call the configured real LLM API (a few billed requests)",
    )


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    # Opt-in, not just a marker: `-m "not integration"` must never reach the internet,
    # and a normal run must not spend the TMS's rate budget or LLM credit.
    for marker, (flag, reason) in _LIVE_MARKERS.items():
        if config.getoption(flag):
            continue
        skip = pytest.mark.skip(reason=f"{reason}; run with {flag}")
        for item in items:
            if marker in item.keywords:
                item.add_marker(skip)


@pytest.fixture(scope="session")
def anyio_backend() -> str:
    # The app runs on asyncio (uvicorn); don't also run every async test on trio.
    # Session scope lets session-scoped async fixtures (the migrated test schema)
    # share one event loop with the tests.
    return "asyncio"


@pytest.fixture(autouse=True)
def _isolate_settings_env(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    # Integration tests deliberately use the real environment (CI injects it as env vars).
    if request.node.get_closest_marker("integration"):
        return
    for name in SETTINGS_ENV_VARS:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def make_settings() -> Callable[..., Settings]:
    def _make(**overrides: Any) -> Settings:
        values: dict[str, Any] = {**VALID_SETTINGS, **overrides}
        return Settings(_env_file=None, **values)

    return _make
