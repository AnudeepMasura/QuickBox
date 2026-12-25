"""The CLI that adds or removes synthetic demo cases (local demos, browser tests)."""

from collections.abc import Callable

import pytest

from app.cli import demo_data as cli
from app.core.config import Settings

# Strong enough for the deployed environments' checks; never a real secret.
DEPLOYED_SECRETS = {"secret_key": "x" * 48, "pii_hash_key": "y" * 48}


@pytest.mark.parametrize("app_env", ["staging", "production"])
def test_demo_data_never_touches_a_deployed_database(
    app_env: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    make_settings: Callable[..., Settings],
) -> None:
    touched: list[str] = []

    async def fake_create(_: Settings) -> list[str]:
        touched.append("create")
        return []

    async def fake_remove(_: Settings) -> int:
        touched.append("remove")
        return 0

    monkeypatch.setattr(cli, "_create", fake_create)
    monkeypatch.setattr(cli, "_remove", fake_remove)
    settings = make_settings(app_env=app_env, **DEPLOYED_SECRETS)

    codes = [cli.main([command], settings=settings) for command in ("create", "remove")]

    assert codes == [2, 2]
    assert touched == []
    assert "APP_ENV" in capsys.readouterr().err


def test_create_prints_the_demo_awbs_and_remove_how_many_went(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    make_settings: Callable[..., Settings],
) -> None:
    async def fake_create(_: Settings) -> list[str]:
        return ["AWBDEMO00000001", "AWBDEMO00000002"]

    async def fake_remove(_: Settings) -> int:
        return 2

    monkeypatch.setattr(cli, "_create", fake_create)
    monkeypatch.setattr(cli, "_remove", fake_remove)
    settings = make_settings()

    assert cli.main(["create"], settings=settings) == 0
    assert capsys.readouterr().out.splitlines() == ["AWBDEMO00000001", "AWBDEMO00000002"]
    assert cli.main(["remove"], settings=settings) == 0
    assert capsys.readouterr().out.strip() == "demo cases removed: 2"
