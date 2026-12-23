"""The limiter's Redis bucket is named after the TMS key, without revealing it."""

from pydantic import SecretStr

from app.integrations.tms.rate_limiter import rate_limit_bucket


def test_bucket_is_stable_per_key_and_does_not_contain_the_key() -> None:
    key = SecretStr("synthetic-tms-key-123")

    assert rate_limit_bucket(key) == rate_limit_bucket(SecretStr("synthetic-tms-key-123"))
    assert "synthetic-tms-key-123" not in rate_limit_bucket(key)


def test_different_keys_get_different_buckets() -> None:
    # OBS: the TMS limit is per key, so a new key starts with a fresh budget.
    assert rate_limit_bucket(SecretStr("key-a")) != rate_limit_bucket(SecretStr("key-b"))
