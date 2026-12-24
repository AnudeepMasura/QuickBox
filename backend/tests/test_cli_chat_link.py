"""The CLI that prints a conversation's chat link (for demos and the ops desk)."""

import uuid
from collections.abc import Callable

import pytest

from app.cli import chat_link as cli
from app.core.config import Settings
from app.models.enums import CaseStatus
from app.security.chat_links import ChatLinkSigner

NEWER = uuid.UUID("0b6f7c1e-2d3a-4e5f-8a9b-1c2d3e4f5a6b")
OLDER = uuid.UUID("9a8b7c6d-5e4f-4a3b-9c2d-1e0f9a8b7c6d")
AWB = "AWBTEST00000001"


def test_main_prints_one_link_per_conversation_newest_first(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    make_settings: Callable[..., Settings],
) -> None:
    settings = make_settings()
    asked: list[str] = []

    async def fake_find(_: Settings, awb: str) -> list[tuple[uuid.UUID, CaseStatus]]:
        asked.append(awb)
        return [(NEWER, CaseStatus.IN_PROGRESS), (OLDER, CaseStatus.CLOSED)]

    monkeypatch.setattr(cli, "_find", fake_find)

    code = cli.main(["--awb", f"  {AWB} "], settings=settings)

    signer = ChatLinkSigner(settings.secret_key)
    assert code == 0
    assert asked == [AWB]
    lines = capsys.readouterr().out.splitlines()
    assert lines == [
        f"http://localhost:3000/chat#{signer.token_for(NEWER)}  (in_progress)",
        f"http://localhost:3000/chat#{signer.token_for(OLDER)}  (closed)",
    ]


def test_main_reports_an_awb_without_a_conversation(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    make_settings: Callable[..., Settings],
) -> None:
    async def fake_find(_: Settings, awb: str) -> list[tuple[uuid.UUID, CaseStatus]]:
        return []

    monkeypatch.setattr(cli, "_find", fake_find)

    code = cli.main(["--awb", AWB], settings=make_settings())

    assert code == 1
    out = capsys.readouterr()
    assert out.out == ""
    assert "no conversation" in out.err
