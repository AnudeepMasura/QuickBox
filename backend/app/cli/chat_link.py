"""Print the customer chat link for a shipment's conversations.

    uv run python -m app.cli.chat_link --awb <AWB>

A real deployment would send this link to the customer by SMS or a WhatsApp
template; the pilot has no such channel, so an operator (or a demo) opens it here.
Treat a link like a password: whoever holds it can read and write that chat until
it expires (CHAT_LINK_TTL_DAYS).
"""

import argparse
import asyncio
import sys
import uuid

from app.core.config import Settings, get_settings
from app.core.database import create_db_engine, create_session_factory
from app.models.enums import CaseStatus
from app.repositories.conversations import ConversationRepository
from app.security.chat_links import ChatLinkSigner, chat_link_url


async def _find(settings: Settings, awb: str) -> list[tuple[uuid.UUID, CaseStatus]]:
    engine = create_db_engine(settings)
    try:
        async with create_session_factory(engine)() as session:
            return await ConversationRepository(session).for_awb(awb)
    finally:
        await engine.dispose()


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Print the customer chat link for a shipment.")
    parser.add_argument("--awb", required=True, help="the shipment's AWB")
    return parser


def main(argv: list[str] | None = None, *, settings: Settings | None = None) -> int:
    args = _parser().parse_args(argv)
    settings = settings or get_settings()
    found = asyncio.run(_find(settings, args.awb.strip()))
    if not found:
        print("error: no conversation for that AWB yet", file=sys.stderr)
        return 1
    signer = ChatLinkSigner(settings.secret_key)
    for conversation_id, case_status in found:
        url = chat_link_url(str(settings.frontend_url), signer.token_for(conversation_id))
        print(f"{url}  ({case_status.value})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
