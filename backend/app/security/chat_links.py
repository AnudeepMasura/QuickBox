"""The customer's chat link (Phase 8): who holds it may read and write one conversation.

A token is the conversation id followed by a truncated HMAC of it, in URL-safe
base64. Derived, not stored: the same conversation always gets the same token, so
the desk can show the link again, and there is no table of live links to leak.
The price: one link cannot be revoked alone. It stops working when it expires
(CHAT_LINK_TTL_DAYS, checked by the chat service) or when SECRET_KEY is rotated,
which ends every link at once (docs/09-customer-chat.md).
"""

import base64
import hashlib
import hmac
import re
import uuid

from pydantic import SecretStr

# Keys the link MACs with a key of their own, so a MAC made for any other use of
# SECRET_KEY can never pass as a chat link. Bump the version to end every link.
CHAT_LINK_PURPOSE = b"rescueflow:chat-link:v1"
# 128 bits: guessing one is out of reach, and the link stays short.
MAC_BYTES = 16
UUID_BYTES = 16
# 32 bytes in unpadded base64.
TOKEN_LENGTH = 43
_TOKEN = re.compile(rf"[A-Za-z0-9_-]{{{TOKEN_LENGTH}}}")
# The customer chat page in the frontend (frontend/src/app/chat).
CHAT_PAGE_PATH = "/chat"


class ChatLinkSigner:
    def __init__(self, secret: SecretStr) -> None:
        self._key = hmac.new(
            secret.get_secret_value().encode(), CHAT_LINK_PURPOSE, hashlib.sha256
        ).digest()

    def token_for(self, conversation_id: uuid.UUID) -> str:
        raw = conversation_id.bytes + self._mac(conversation_id.bytes)
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    def conversation_for(self, token: str) -> uuid.UUID | None:
        """The conversation the token opens, or None for anything we did not sign."""
        # Checked first: the decoder skips characters outside its alphabet.
        if not _TOKEN.fullmatch(token):
            return None
        conversation_id = uuid.UUID(bytes=base64.urlsafe_b64decode(token + "=")[:UUID_BYTES])
        # The whole token made again and compared in constant time: a wrong MAC and
        # a second spelling of the right bytes both fail here.
        if not hmac.compare_digest(self.token_for(conversation_id), token):
            return None
        return conversation_id

    def _mac(self, conversation_bytes: bytes) -> bytes:
        return hmac.new(self._key, conversation_bytes, hashlib.sha256).digest()[:MAC_BYTES]


def chat_link_url(frontend_url: str, token: str) -> str:
    """The link a customer opens. The token goes in the fragment, which a browser
    never sends to a server: it stays out of access logs and Referer headers."""
    return f"{frontend_url.rstrip('/')}{CHAT_PAGE_PATH}#{token}"
