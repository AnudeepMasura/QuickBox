"""The configured LlmClient, or None when no LLM is set up."""

import httpx2

from app.core.config import Settings
from app.integrations.llm.base import LlmClient
from app.integrations.llm.gemini import GeminiClient
from app.integrations.llm.groq import GroqClient


def build_llm_client(settings: Settings, *, http: httpx2.AsyncClient) -> LlmClient | None:
    """None without a key: the agent then decides on its rules alone.

    `http` belongs to the caller, who closes it on shutdown.
    """
    model = settings.effective_llm_model
    key = settings.groq_api_key if settings.llm_provider == "groq" else settings.gemini_api_key
    if key is None or not model:
        return None
    client = GroqClient if settings.llm_provider == "groq" else GeminiClient
    return client(
        api_key=key,
        model=model,
        http=http,
        timeout_seconds=settings.llm_timeout_seconds,
        max_attempts=settings.llm_max_attempts,
    )
