from collections.abc import Callable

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
    settings = make_settings(tms_api_key="tms-key-abc", gemini_api_key="gem-key-xyz")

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


def test_cors_origins_come_from_frontend_url_without_trailing_slash(
    make_settings: Callable[..., Settings],
) -> None:
    settings = make_settings(frontend_url="http://localhost:3000/")

    assert settings.cors_origins == ["http://localhost:3000"]
