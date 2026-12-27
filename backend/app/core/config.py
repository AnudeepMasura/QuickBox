"""Typed application settings, loaded from environment variables / `.env`.

Settings are validated once at startup so a missing or malformed value stops
the app immediately instead of failing on the first request that needs it.
"""

from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AnyHttpUrl, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_BACKEND_DIR = Path(__file__).resolve().parents[2]
_REPO_ROOT = _BACKEND_DIR.parent

ASYNC_POSTGRES_SCHEME = "postgresql+asyncpg://"

# A signing key shorter than 32 chars (256 bits of ASCII) is brute-forceable.
MIN_SECRET_KEY_LENGTH = 32
# .env.example placeholders contain this marker; they must never reach a deployment.
PLACEHOLDER_MARKER = "change-me"
DEPLOYED_ENVIRONMENTS = frozenset({"staging", "production"})
# DOC: "30 requests per minute per key (429 + Retry-After)".
TMS_DOCUMENTED_REQUESTS_PER_MINUTE = 30
DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"

# A stolen token stays useful until it expires: never longer than a week.
MAX_OPS_SESSION_HOURS = 24 * 7
# A forwarded or leaked chat link reads the conversation until it expires.
MAX_CHAT_LINK_DAYS = 30

AppEnv = Literal["development", "test", "staging", "production"]
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # Repo-root .env is shared with Docker Compose; backend/.env can override
        # it for native development. Missing files are ignored.
        env_file=(_REPO_ROOT / ".env", _BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        # `KEY=` in .env means "not configured": fall back to the default (or
        # fail if required) instead of silently becoming an empty secret.
        env_ignore_empty=True,
        # The shared .env also holds frontend/compose-only keys.
        extra="ignore",
        # Startup errors are logged, and the input holds the database password and
        # API keys: name the field, never quote the value.
        hide_input_in_errors=True,
    )

    app_env: AppEnv = "development"
    log_level: LogLevel = "INFO"

    database_url: SecretStr
    redis_url: SecretStr

    tms_base_url: AnyHttpUrl
    tms_api_key: SecretStr | None = None
    # OBS (docs/03-tms-api.md): 30 requests per window per key, 5xx included.
    # Default 28 leaves two spare for latency jitter between our clock and theirs.
    tms_requests_per_minute: int = Field(default=28, ge=1, le=TMS_DOCUMENTED_REQUESTS_PER_MINUTE)
    # Background polling may use only this share; the rest stays free for
    # customer-facing writes and pincode checks.
    tms_low_priority_requests_per_minute: int = Field(default=20, ge=1)
    tms_max_attempts: int = Field(default=3, ge=1)
    tms_timeout_seconds: float = Field(default=10.0, gt=0)
    # Longest a caller queues for a rate-limit slot before giving up (a
    # customer is usually waiting on the other end).
    tms_max_wait_seconds: float = Field(default=15.0, ge=0)

    # Workers (Phase 4). New NDRs are found within one poll interval (R-01: first
    # contact within 30 minutes); the full scan is the safety net (R-03).
    enable_embedded_worker: bool = False
    ndr_poll_interval_seconds: float = Field(default=60.0, gt=0)
    ndr_full_scan_interval_minutes: int = Field(default=30, ge=1)
    # R-04 timings: Q2's proposed defaults until the client decides.
    no_reply_reminder_after_minutes: int = Field(default=30, ge=1)
    no_reply_hand_off_after_minutes: int = Field(default=30, ge=1)

    # Conversations (Phase 6). Offered to abusive customers (R-22). Q5: the client
    # has not named a real contact yet, so this is a neutral placeholder.
    ops_contact: str = Field(default="the Dellivery support team", min_length=1, max_length=200)

    # LLM (Phase 5). Without a key the agent runs on its rules alone.
    llm_provider: Literal["gemini", "groq"] = "gemini"
    gemini_api_key: SecretStr | None = None
    groq_api_key: SecretStr | None = None
    # Gemini requires an explicit model. Groq defaults to DEFAULT_GROQ_MODEL.
    llm_model: str | None = None
    # A customer is waiting in the chat: fail fast and retry once.
    llm_timeout_seconds: float = Field(default=10.0, gt=0)
    llm_max_attempts: int = Field(default=2, ge=1)
    # K8: LLM calls one conversation may use. A gold conversation needs at most 4
    # (one per customer turn the rules cannot settle); past this the rules decide
    # alone, so an endless chat ends at the desk instead of costing more.
    llm_max_calls_per_conversation: int = Field(default=8, ge=0)
    # What the provider charges, for the cost per rescued shipment (R-33, Q4). No
    # default: prices change, and a made-up one would be a wrong number on the ops
    # head's screen. Unset, the dashboard shows token counts instead. Thinking
    # tokens are billed at the output price.
    llm_inr_per_million_input_tokens: Decimal | None = Field(default=None, ge=0)
    llm_inr_per_million_output_tokens: Decimal | None = Field(default=None, ge=0)
    # LangSmith, LangGraph's tracing service, reads these from the environment and
    # would receive every graph state, customer messages included. Declared only
    # so that turning one on fails at startup.
    langsmith_tracing: bool = False
    langsmith_tracing_v2: bool = False
    langchain_tracing: bool = False
    langchain_tracing_v2: bool = False

    # Ops sign-in (Phase 7). A session lasts one shift, then the desk signs in again.
    ops_session_ttl_hours: int = Field(default=12, ge=1, le=MAX_OPS_SESSION_HOURS)
    # Failed sign-ins per username before it is locked for the lockout window.
    login_max_failures: int = Field(default=5, ge=1)
    login_lockout_minutes: int = Field(default=15, ge=1)

    # Customer chat (Phase 8). A case is settled within days; a link that outlives
    # that only widens what a forwarded link can read (docs/09-customer-chat.md).
    chat_link_ttl_days: int = Field(default=7, ge=1, le=MAX_CHAT_LINK_DAYS)
    # Days after a case closes before the customer's name, the courier's remark and the
    # message text are removed (app/services/retention.py). The phone hash stays, for the
    # opt-out list. A policy choice to confirm: 90 days leaves room for a dispute.
    personal_data_retention_days: int = Field(default=90, ge=1)
    # Per conversation. A person types a few lines a minute; 8 leaves room for an
    # address sent line by line, while a script cannot spend the shared TMS budget
    # (pincode checks) or the LLM.
    chat_max_messages_per_minute: int = Field(default=8, ge=1)

    # The evaluator API (Phase 15, docs/13-evaluator-api.md): the challenge's contract.
    # Public routes (an evaluator's own TMS sandbox key is the credential): opt-in only.
    enable_eval_endpoints: bool = False
    # Per evaluator conversation. A scripted evaluator sends turns as fast as we answer;
    # each can cost a pincode check on their own key and an LLM call on ours.
    eval_max_messages_per_minute: int = Field(default=30, ge=1)
    # Across all evaluators. Each start reads the TMS and stores a case: a cap on what an
    # anonymous caller holding a free sandbox key can make us do.
    eval_max_starts_per_minute: int = Field(default=60, ge=1)

    secret_key: SecretStr
    # Keys the HMAC of customer phone numbers (opt-out list). Separate from
    # SECRET_KEY because rotating it orphans every stored hash, so it must
    # outlive routine SECRET_KEY rotations.
    pii_hash_key: SecretStr
    frontend_url: AnyHttpUrl

    @field_validator("database_url")
    @classmethod
    def _require_async_driver(cls, value: SecretStr) -> SecretStr:
        # A bare postgresql:// URL makes SQLAlchemy load psycopg2, which is not
        # installed, and the failure only shows up on the first DB query.
        if not value.get_secret_value().startswith(ASYNC_POSTGRES_SCHEME):
            raise ValueError(f"DATABASE_URL must start with {ASYNC_POSTGRES_SCHEME}")
        return value

    @model_validator(mode="after")
    def _low_priority_share_fits_the_budget(self) -> "Settings":
        if self.tms_low_priority_requests_per_minute > self.tms_requests_per_minute:
            raise ValueError(
                "TMS_LOW_PRIORITY_REQUESTS_PER_MINUTE cannot exceed TMS_REQUESTS_PER_MINUTE"
            )
        return self

    @model_validator(mode="after")
    def _llm_key_needs_a_model(self) -> "Settings":
        if self.llm_provider == "gemini" and self.gemini_api_key is not None and not self.llm_model:
            raise ValueError("LLM_MODEL is required when GEMINI_API_KEY is set")
        return self

    @property
    def effective_llm_model(self) -> str | None:
        return self.llm_model or (DEFAULT_GROQ_MODEL if self.llm_provider == "groq" else None)

    @model_validator(mode="after")
    def _llm_prices_come_in_pairs(self) -> "Settings":
        prices = (self.llm_inr_per_million_input_tokens, self.llm_inr_per_million_output_tokens)
        if (prices[0] is None) != (prices[1] is None):
            raise ValueError(
                "set both LLM_INR_PER_MILLION_INPUT_TOKENS and LLM_INR_PER_MILLION_OUTPUT_TOKENS,"
                " or neither"
            )
        return self

    @model_validator(mode="after")
    def _no_third_party_tracing(self) -> "Settings":
        if any(
            (
                self.langsmith_tracing,
                self.langsmith_tracing_v2,
                self.langchain_tracing,
                self.langchain_tracing_v2,
            )
        ):
            raise ValueError(
                "LangSmith tracing must stay off: it would send customer messages to a third party"
            )
        return self

    @model_validator(mode="after")
    def _require_strong_keys_in_deployments(self) -> "Settings":
        if self.app_env not in DEPLOYED_ENVIRONMENTS:
            return self
        for env_name, secret in (
            ("SECRET_KEY", self.secret_key),
            ("PII_HASH_KEY", self.pii_hash_key),
        ):
            key = secret.get_secret_value()
            if len(key) < MIN_SECRET_KEY_LENGTH or PLACEHOLDER_MARKER in key:
                raise ValueError(
                    f"{env_name} must be a random value of at least {MIN_SECRET_KEY_LENGTH} "
                    f"characters in {self.app_env}"
                )
        return self

    @model_validator(mode="after")
    def _eval_endpoints_stay_out_of_production(self) -> "Settings":
        if not self.enable_eval_endpoints:
            return self
        if self.app_env == "production":
            # Anyone with a sandbox key writes as a customer: never beside real customers.
            raise ValueError(
                "ENABLE_EVAL_ENDPOINTS is refused in production: run evaluations on a staging "
                "deployment with its own database"
            )
        if self.tms_api_key is None:
            raise ValueError(
                "ENABLE_EVAL_ENDPOINTS needs TMS_API_KEY: evaluator messages are answered at once"
            )
        return self

    @property
    def cors_origins(self) -> list[str]:
        # Browsers send Origin without a trailing slash; AnyHttpUrl adds one.
        return [str(self.frontend_url).rstrip("/")]


@lru_cache
def get_settings() -> Settings:
    return Settings()
