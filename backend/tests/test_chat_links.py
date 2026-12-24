"""The customer's chat link: an unguessable token per conversation, signed with SECRET_KEY."""

import base64
import hashlib
import hmac
import uuid

import pytest
from pydantic import SecretStr

from app.security.chat_links import TOKEN_LENGTH, ChatLinkSigner, chat_link_url

KEY = SecretStr("test-chat-link-key-that-is-long-enough-0123")
OTHER_KEY = SecretStr("another-chat-link-key-that-is-long-enough-99")
CONVERSATION = uuid.UUID("6f1c2a9e-3b7d-4c55-9a10-2e8f4b6d7c01")


def flip(token: str, index: int) -> str:
    replacement = "A" if token[index] != "A" else "B"
    return token[:index] + replacement + token[index + 1 :]


def test_a_token_leads_back_to_its_conversation() -> None:
    signer = ChatLinkSigner(KEY)

    assert signer.conversation_for(signer.token_for(CONVERSATION)) == CONVERSATION


def test_a_token_is_url_safe_and_unpadded() -> None:
    token = ChatLinkSigner(KEY).token_for(CONVERSATION)

    assert len(token) == TOKEN_LENGTH
    assert set(token) <= set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")


def test_the_same_conversation_always_gets_the_same_token() -> None:
    # The desk and the CLI can show the link again without storing it.
    assert ChatLinkSigner(KEY).token_for(CONVERSATION) == ChatLinkSigner(KEY).token_for(
        CONVERSATION
    )


def test_each_conversation_gets_its_own_token() -> None:
    signer = ChatLinkSigner(KEY)

    assert signer.token_for(CONVERSATION) != signer.token_for(uuid.uuid4())


def test_a_token_signed_with_another_key_is_refused() -> None:
    token = ChatLinkSigner(OTHER_KEY).token_for(CONVERSATION)

    assert ChatLinkSigner(KEY).conversation_for(token) is None


@pytest.mark.parametrize("index", [0, 10, 21, 30, 41])
def test_a_token_changed_anywhere_is_refused(index: int) -> None:
    signer = ChatLinkSigner(KEY)

    assert signer.conversation_for(flip(signer.token_for(CONVERSATION), index)) is None


def test_a_token_for_another_conversation_cannot_be_made_from_ones_own() -> None:
    # The conversation id sits in the clear inside the token; the signature does not
    # follow it when it is swapped.
    signer = ChatLinkSigner(KEY)
    raw = base64.urlsafe_b64decode(signer.token_for(CONVERSATION) + "=")
    forged = base64.urlsafe_b64encode(uuid.uuid4().bytes + raw[16:]).decode().rstrip("=")

    assert signer.conversation_for(forged) is None


@pytest.mark.parametrize(
    "token",
    [
        "",
        "short",
        "A" * (TOKEN_LENGTH - 1),
        "A" * (TOKEN_LENGTH + 1),
        "A" * 1000,
        "!" * TOKEN_LENGTH,
        "+" * TOKEN_LENGTH,  # standard base64, not the URL-safe alphabet
        " " + "A" * (TOKEN_LENGTH - 1),
        "A" * (TOKEN_LENGTH - 1) + "=",
        "A" * (TOKEN_LENGTH - 1) + "\n",
        "\uff21" * TOKEN_LENGTH,  # full-width A: a letter to str.isalnum(), not to base64
    ],
)
def test_anything_that_is_not_a_token_is_refused(token: str) -> None:
    assert ChatLinkSigner(KEY).conversation_for(token) is None


def test_a_second_spelling_of_the_same_bytes_is_refused() -> None:
    # 43 characters carry 258 bits for 256: the last one has two spare bits, so four
    # spellings decode alike. Only the canonical one is the link.
    signer = ChatLinkSigner(KEY)
    token = signer.token_for(CONVERSATION)
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
    last = alphabet.index(token[-1])
    twin = token[:-1] + alphabet[last ^ 1]

    assert base64.urlsafe_b64decode(twin + "=") == base64.urlsafe_b64decode(token + "=")
    assert signer.conversation_for(twin) is None


@pytest.mark.parametrize("frontend_url", ["http://localhost:3000", "http://localhost:3000/"])
def test_the_link_carries_the_token_in_the_fragment(frontend_url: str) -> None:
    # A browser never sends the fragment to a server: not to ours, not to a proxy's
    # access log, not in a Referer header.
    assert chat_link_url(frontend_url, "TOKEN") == "http://localhost:3000/chat#TOKEN"


def test_a_plain_hmac_made_with_the_same_key_is_not_a_link() -> None:
    # The links have a key of their own, derived for this one purpose: a MAC that
    # another feature makes with SECRET_KEY over the same 16 bytes never opens a chat.
    mac = hmac.new(KEY.get_secret_value().encode(), CONVERSATION.bytes, hashlib.sha256).digest()
    lookalike = base64.urlsafe_b64encode(CONVERSATION.bytes + mac[:16]).decode().rstrip("=")

    assert ChatLinkSigner(KEY).conversation_for(lookalike) is None
