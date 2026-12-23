"""The configured LlmClient, or None when no LLM is set up."""

import httpx2

from app.core.config import Settings
from app.integrations.llm.base import LlmClient
from app.integrations.llm.gemini import GeminiClient


def build_llm_client(settings: Settings, *, http: httpx2.AsyncClient) -> LlmClient | None:
    """None without a key: the agent then decides on its rules alone.

    `http` belongs to the caller, who closes it on shutdown.
    """
    # Settings guarantees a model whenever there is a key; both checks narrow the types.
    if settings.gemini_api_key is None or not settings.llm_model:
        return None
    return GeminiClient(
        api_key=settings.gemini_api_key,
        model=settings.llm_model,
        http=http,
        timeout_seconds=settings.llm_timeout_seconds,
        max_attempts=settings.llm_max_attempts,
    )
