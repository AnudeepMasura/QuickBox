"""Security headers on every API response (OWASP REST cheat sheet)."""

from collections.abc import Callable

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app

EXPECTED = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "no-referrer",
    "cache-control": "no-store",
    "content-security-policy": "frame-ancestors 'none'",
}


def _get(settings: Settings, path: str) -> dict[str, str]:
    app = create_app(settings)

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("synthetic failure")

    with TestClient(app, raise_server_exceptions=False) as client:
        return dict(client.get(path).headers)


def test_every_response_carries_the_security_headers(
    make_settings: Callable[..., Settings],
) -> None:
    for path in ("/health", "/no-such-path", "/boom"):
        headers = _get(make_settings(), path)
        assert {name: headers.get(name) for name in EXPECTED} == EXPECTED, path


def test_hsts_only_where_tls_terminates_in_front_of_us(
    make_settings: Callable[..., Settings],
) -> None:
    assert "strict-transport-security" not in _get(make_settings(), "/health")

    deployed = make_settings(
        app_env="staging",
        secret_key="s" * 40,
        pii_hash_key="p" * 40,
    )
    assert _get(deployed, "/health")["strict-transport-security"].startswith("max-age=")
