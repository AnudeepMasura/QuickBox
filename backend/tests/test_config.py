from collections.abc import Callable
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.core.config import PLACEHOLDER_MARKER, Settings
from tests.conftest import VALID_SETTINGS


def test_loads_values_from_environment_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    for key, value in VALID_SETTINGS.items():
        monkeypatch.setenv(key.upper(), value)

    settings = Settings(_env_file=None)

    assert settings.app_env == "test"
    assert settings.database_url.get_secret_value() == VALID_SETTINGS["database_url"]
    assert settings.redis_url.get_secret_value() == VALID_SETTINGS["redis_url"]


def test_optional_values_default_to_safe_settings() -> None:
    required_only = {k: v for k, v in VALID_SETTINGS.items() if k != "app_env"}

    settings = Settings(_env_file=None, **required_only)

    assert settings.app_env == "development"
    assert settings.enable_eval_endpoints is False
    assert settings.tms_api_key is None
    assert settings.gemini_api_key is None
    assert settings.llm_provider == "gemini"


def test_blank_env_values_count_as_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    # `.env.example` ships `TMS_API_KEY=` and `LLM_MODEL=`; blank must mean "not configured".
    for key, value in VALID_SETTINGS.items():
        monkeypatch.setenv(key.upper(), value)
    monkeypatch.setenv("TMS_API_KEY", "")
    monkeypatch.setenv("LLM_MODEL", "")

    settings = Settings(_env_file=None)

    assert settings.tms_api_key is None
    assert settings.llm_model is None


def test_missing_required_value_fails_fast() -> None:
    without_db = {k: v for k, v in VALID_SETTINGS.items() if k != "database_url"}

    with pytest.raises(ValidationError, match="database_url"):
        Settings(_env_file=None, **without_db)


def test_missing_pii_hash_key_fails_fast() -> None:
    without_key = {k: v for k, v in VALID_SETTINGS.items() if k != "pii_hash_key"}

    with pytest.raises(ValidationError, match="pii_hash_key"):
        Settings(_env_file=None, **without_key)


@pytest.mark.parametrize("app_env", ["staging", "production"])
@pytest.mark.parametrize(
    "weak_key",
    ["short-key", "change-me-generate-a-long-random-value-0123456789"],
)
def test_deployed_environments_reject_weak_pii_hash_key(
    make_settings: Callable[..., Settings], app_env: str, weak_key: str
) -> None:
    with pytest.raises(ValidationError, match="PII_HASH_KEY"):
        make_settings(app_env=app_env, secret_key="x" * 48, pii_hash_key=weak_key)


def test_database_url_must_use_asyncpg_driver(make_settings: Callable[..., Settings]) -> None:
    with pytest.raises(ValidationError, match="postgresql\\+asyncpg"):
        make_settings(database_url="postgresql://user:pw@localhost:5432/db")


@pytest.mark.parametrize("app_env", ["staging", "production"])
@pytest.mark.parametrize(
    "weak_key",
    ["short-key", "change-me-generate-a-long-random-value-0123456789"],
)
def test_deployed_environments_reject_weak_secret_key(
    make_settings: Callable[..., Settings], app_env: str, weak_key: str
) -> None:
    with pytest.raises(ValidationError, match="SECRET_KEY"):
        make_settings(app_env=app_env, secret_key=weak_key)


def test_production_accepts_strong_keys(make_settings: Callable[..., Settings]) -> None:
    settings = make_settings(app_env="production", secret_key="x" * 48, pii_hash_key="y" * 48)

    assert settings.app_env == "production"


def test_development_tolerates_placeholder_secret_key(
    make_settings: Callable[..., Settings],
) -> None:
    settings = make_settings(app_env="development", secret_key=PLACEHOLDER_MARKER)

    assert settings.secret_key.get_secret_value() == PLACEHOLDER_MARKER


def test_secrets_are_hidden_from_repr(make_settings: Callable[..., Settings]) -> None:
    settings = make_settings(
        tms_api_key="tms-key-abc", gemini_api_key="gem-key-xyz", llm_model="gemini-x"
    )

    rendered = repr(settings) + str(settings.model_dump())

    secrets = (
        "db-password-123",
        "tms-key-abc",
        "gem-key-xyz",
        VALID_SETTINGS["secret_key"],
        VALID_SETTINGS["pii_hash_key"],
    )
    for secret in secrets:
        assert secret not in rendered


def test_validation_errors_do_not_quote_the_settings(
    make_settings: Callable[..., Settings],
) -> None:
    # Startup errors end up in logs; the input holds the database password and keys.
    with pytest.raises(ValidationError) as caught:
        make_settings(
            database_url="postgresql://tester:db-password-123@db/x", tms_api_key="tms-key-abc"
        )

    assert "db-password-123" not in str(caught.value)
    assert "tms-key-abc" not in str(caught.value)


def test_cors_origins_come_from_frontend_url_without_trailing_slash(
    make_settings: Callable[..., Settings],
) -> None:
    settings = make_settings(frontend_url="http://localhost:3000/")

    assert settings.cors_origins == ["http://localhost:3000"]


def test_tms_client_defaults_stay_inside_the_observed_limit(
    make_settings: Callable[..., Settings],
) -> None:
    settings = make_settings()

    # OBS: 30 requests per window. Two spare for latency jitter between clocks.
    assert settings.tms_requests_per_minute == 28
    assert settings.tms_low_priority_requests_per_minute == 20
    assert settings.tms_max_attempts == 3
    assert settings.tms_timeout_seconds == 10.0
    assert settings.tms_max_wait_seconds == 15.0


def test_tms_rate_above_the_documented_limit_is_rejected(
    make_settings: Callable[..., Settings],
) -> None:
    with pytest.raises(ValidationError, match="tms_requests_per_minute"):
        make_settings(tms_requests_per_minute=31)


def test_tms_low_priority_share_cannot_exceed_the_total(
    make_settings: Callable[..., Settings],
) -> None:
    with pytest.raises(ValidationError, match="TMS_LOW_PRIORITY_REQUESTS_PER_MINUTE"):
        make_settings(tms_requests_per_minute=20, tms_low_priority_requests_per_minute=21)


@pytest.mark.parametrize(
    "override",
    [
        {"tms_max_attempts": 0},
        {"tms_timeout_seconds": 0},
        {"tms_max_wait_seconds": -1},
        {"tms_low_priority_requests_per_minute": 0},
    ],
)
def test_tms_client_settings_reject_nonsense(
    make_settings: Callable[..., Settings], override: dict[str, float]
) -> None:
    with pytest.raises(ValidationError):
        make_settings(**override)


def test_worker_timing_defaults(make_settings: Callable[..., Settings]) -> None:
    settings = make_settings()

    # R-01 allows 30 minutes to first contact; polling every minute leaves room.
    assert settings.ndr_poll_interval_seconds == 60.0
    assert settings.ndr_full_scan_interval_minutes == 30
    # Q2's proposed defaults until the client decides.
    assert settings.no_reply_reminder_after_minutes == 30
    assert settings.no_reply_hand_off_after_minutes == 30


def test_worker_timings_can_be_tuned(make_settings: Callable[..., Settings]) -> None:
    settings = make_settings(no_reply_reminder_after_minutes=45, ndr_poll_interval_seconds=30)

    assert (settings.no_reply_reminder_after_minutes, settings.ndr_poll_interval_seconds) == (
        45,
        30.0,
    )


@pytest.mark.parametrize(
    "override",
    [
        {"ndr_poll_interval_seconds": 0},
        {"ndr_full_scan_interval_minutes": 0},
        {"no_reply_reminder_after_minutes": 0},
        {"no_reply_hand_off_after_minutes": 0},
    ],
)
def test_worker_timings_reject_nonsense(
    make_settings: Callable[..., Settings], override: dict[str, float]
) -> None:
    with pytest.raises(ValidationError):
        make_settings(**override)


def test_llm_defaults(make_settings: Callable[..., Settings]) -> None:
    settings = make_settings()

    # No key: the agent runs on its rules alone.
    assert (settings.gemini_api_key, settings.llm_model) == (None, None)
    # A customer is waiting in the chat: fail fast, retry once.
    assert settings.llm_timeout_seconds == 10.0
    assert settings.llm_max_attempts == 2


def test_a_gemini_key_needs_a_model(make_settings: Callable[..., Settings]) -> None:
    # Model ids change every few months, so none is baked in as a default.
    with pytest.raises(ValidationError, match="LLM_MODEL"):
        make_settings(gemini_api_key="fake-gemini-key-0123456789")

    settings = make_settings(gemini_api_key="fake-gemini-key-0123456789", llm_model="gemini-x")
    assert settings.llm_model == "gemini-x"


@pytest.mark.parametrize("override", [{"llm_timeout_seconds": 0}, {"llm_max_attempts": 0}])
def test_llm_settings_reject_nonsense(
    make_settings: Callable[..., Settings], override: dict[str, float]
) -> None:
    with pytest.raises(ValidationError):
        make_settings(**override)


@pytest.mark.parametrize(
    "env_name",
    ["LANGSMITH_TRACING", "LANGSMITH_TRACING_V2", "LANGCHAIN_TRACING", "LANGCHAIN_TRACING_V2"],
)
def test_langsmith_tracing_is_refused(monkeypatch: pytest.MonkeyPatch, env_name: str) -> None:
    # LangGraph would send every graph state, customer messages included, to LangSmith.
    for key, value in VALID_SETTINGS.items():
        monkeypatch.setenv(key.upper(), value)
    monkeypatch.setenv(env_name, "true")

    with pytest.raises(ValidationError, match="tracing"):
        Settings(_env_file=None)


def test_unit_tests_clear_every_setting_from_the_environment() -> None:
    # A field missing from SETTINGS_ENV_VARS lets a developer's .env change unit tests.
    from tests.conftest import SETTINGS_ENV_VARS

    assert {name.upper() for name in Settings.model_fields} <= set(SETTINGS_ENV_VARS)


def test_ops_auth_defaults(make_settings: Callable[..., Settings]) -> None:
    settings = make_settings()

    assert settings.ops_session_ttl_hours == 12  # one shift
    assert settings.login_max_failures == 5
    assert settings.login_lockout_minutes == 15


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("ops_session_ttl_hours", 0),
        ("ops_session_ttl_hours", 24 * 7 + 1),
        ("login_max_failures", 0),
        ("login_lockout_minutes", 0),
    ],
)
def test_ops_auth_settings_reject_nonsense(
    make_settings: Callable[..., Settings], field: str, value: int
) -> None:
    with pytest.raises(ValidationError):
        make_settings(**{field: value})


def test_customer_chat_defaults(make_settings: Callable[..., Settings]) -> None:
    settings = make_settings()

    assert settings.chat_link_ttl_days == 7
    assert settings.chat_max_messages_per_minute == 8


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("chat_link_ttl_days", 0),
        ("chat_link_ttl_days", 31),
        ("chat_max_messages_per_minute", 0),
    ],
)
def test_customer_chat_settings_reject_nonsense(
    make_settings: Callable[..., Settings], field: str, value: int
) -> None:
    with pytest.raises(ValidationError):
        make_settings(**{field: value})


def test_llm_prices_are_unset_by_default(make_settings: Callable[..., Settings]) -> None:
    # No made-up price: without one the dashboard shows tokens, not rupees.
    settings = make_settings()

    assert settings.llm_inr_per_million_input_tokens is None
    assert settings.llm_inr_per_million_output_tokens is None


def test_llm_prices_keep_their_exact_value(make_settings: Callable[..., Settings]) -> None:
    settings = make_settings(
        llm_inr_per_million_input_tokens="25.5", llm_inr_per_million_output_tokens="212.75"
    )

    assert settings.llm_inr_per_million_input_tokens == Decimal("25.5")
    assert settings.llm_inr_per_million_output_tokens == Decimal("212.75")


@pytest.mark.parametrize(
    "field", ["llm_inr_per_million_input_tokens", "llm_inr_per_million_output_tokens"]
)
def test_llm_prices_cannot_be_negative(make_settings: Callable[..., Settings], field: str) -> None:
    # Both set, so the pair rule is satisfied: only the sign can be the problem.
    prices = {"llm_inr_per_million_input_tokens": "10", "llm_inr_per_million_output_tokens": "10"}
    with pytest.raises(ValidationError, match="greater than or equal to 0"):
        make_settings(**{**prices, field: "-1"})


@pytest.mark.parametrize(
    "field", ["llm_inr_per_million_input_tokens", "llm_inr_per_million_output_tokens"]
)
def test_one_llm_price_without_the_other_is_a_mistake(
    make_settings: Callable[..., Settings], field: str
) -> None:
    # The cost would silently stay unknown; say so at start-up instead.
    with pytest.raises(ValidationError, match="both"):
        make_settings(**{field: "10"})


# ---------- evaluator endpoints (Phase 10) ----------

# Made up, long enough to pass; nothing here is a real key.
EVAL_KEY = "synthetic-eval-key-for-tests-0123456789"
EVAL_ON = {"enable_eval_endpoints": True, "eval_api_key": EVAL_KEY, "tms_api_key": "tms-key-abc"}


def test_eval_endpoints_are_off_and_keyless_by_default(
    make_settings: Callable[..., Settings],
) -> None:
    settings = make_settings()

    assert settings.enable_eval_endpoints is False
    assert settings.eval_api_key is None


def test_eval_endpoints_start_with_a_strong_key_and_a_tms_key(
    make_settings: Callable[..., Settings],
) -> None:
    settings = make_settings(**EVAL_ON)

    assert settings.enable_eval_endpoints is True
    assert settings.eval_api_key is not None
    assert settings.eval_api_key.get_secret_value() == EVAL_KEY


@pytest.mark.parametrize(
    "key", [None, "too-short-0123456789", f"{PLACEHOLDER_MARKER}-but-long-enough-0123456789"]
)
def test_eval_endpoints_refuse_a_missing_or_weak_key(
    make_settings: Callable[..., Settings], key: str | None
) -> None:
    with pytest.raises(ValidationError, match="EVAL_API_KEY"):
        make_settings(**{**EVAL_ON, "eval_api_key": key})


@pytest.mark.parametrize("reused", ["secret_key", "pii_hash_key"])
def test_eval_key_must_not_reuse_another_secret(
    make_settings: Callable[..., Settings], reused: str
) -> None:
    # The key is handed to an outside evaluator: SECRET_KEY would let them sign chat links.
    with pytest.raises(ValidationError, match="EVAL_API_KEY"):
        make_settings(**{**EVAL_ON, "eval_api_key": VALID_SETTINGS[reused]})


def test_eval_endpoints_need_a_tms_key(make_settings: Callable[..., Settings]) -> None:
    # The evaluator's messages are answered while it waits: that needs the TMS.
    with pytest.raises(ValidationError, match="TMS_API_KEY"):
        make_settings(**{**EVAL_ON, "tms_api_key": None})


def test_a_weak_eval_key_is_harmless_while_the_switch_is_off(
    make_settings: Callable[..., Settings],
) -> None:
    settings = make_settings(eval_api_key="short")

    assert settings.enable_eval_endpoints is False
    assert settings.eval_api_key is not None  # kept for when the switch goes on


def test_the_eval_key_never_appears_in_repr_or_errors(
    make_settings: Callable[..., Settings],
) -> None:
    settings = make_settings(**EVAL_ON)
    with pytest.raises(ValidationError) as caught:
        make_settings(**{**EVAL_ON, "tms_api_key": None})

    assert EVAL_KEY not in repr(settings) + str(settings.model_dump())
    assert EVAL_KEY not in str(caught.value)


def test_eval_endpoints_are_refused_in_production(make_settings: Callable[..., Settings]) -> None:
    # A key holder writes as customers and causes TMS writes: never next to real shipments.
    with pytest.raises(ValidationError, match="production"):
        make_settings(app_env="production", **EVAL_ON)


def test_eval_endpoints_may_run_in_staging(make_settings: Callable[..., Settings]) -> None:
    settings = make_settings(app_env="staging", **EVAL_ON)

    assert settings.enable_eval_endpoints is True
