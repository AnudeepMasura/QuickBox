"""Gemini behind LlmClient, through the google-genai SDK.

The SDK does not retry by default, so retries are ours, on the same terms as
the TMS client: transient failures only, a bounded number of attempts.
The HTTP client is injected so its lifetime belongs to the caller and tests can
swap the transport.
"""

import logging

import anyio
import httpx2
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import SecretStr, ValidationError

from app.integrations.llm.base import (
    LlmBadOutput,
    LlmError,
    LlmRejected,
    LlmResult,
    LlmUnavailable,
    LlmUsage,
    OutputT,
)

logger = logging.getLogger(__name__)

RETRY_DELAY_SECONDS = 0.5
_MS_PER_SECOND = 1000
# Request timeout and rate limit: worth another try. Other 4xx mean the request
# itself is wrong (key, model id, payload).
_TRANSIENT_CLIENT_STATUSES = frozenset({408, 429})
_JSON = "application/json"


class GeminiClient:
    def __init__(
        self,
        *,
        api_key: SecretStr,
        model: str,
        http: httpx2.AsyncClient,
        timeout_seconds: float,
        max_attempts: int,
        retry_delay_seconds: float = RETRY_DELAY_SECONDS,
    ) -> None:
        self._model = model
        self._max_attempts = max_attempts
        self._retry_delay_seconds = retry_delay_seconds
        # vertexai=False and an explicit key: GOOGLE_GENAI_USE_VERTEXAI or
        # GOOGLE_API_KEY in the environment must not redirect our traffic.
        self._client = genai.Client(
            vertexai=False,
            api_key=api_key.get_secret_value(),
            http_options=types.HttpOptions(
                timeout=round(timeout_seconds * _MS_PER_SECOND), httpx_async_client=http
            ),
        )

    @property
    def model(self) -> str:
        return self._model

    async def generate(
        self, *, instructions: str, prompt: str, schema: type[OutputT]
    ) -> LlmResult[OutputT]:
        # No temperature: current Flash models ignore sampling settings.
        config = types.GenerateContentConfig(
            system_instruction=instructions,
            response_mime_type=_JSON,
            response_json_schema=schema.model_json_schema(),
        )
        for attempt in range(1, self._max_attempts + 1):
            try:
                response = await self._client.aio.models.generate_content(
                    model=self._model, contents=prompt, config=config
                )
            except LlmError:
                raise
            except Exception as error:
                failure = _classify(error)
                if isinstance(failure, LlmUnavailable) and attempt < self._max_attempts:
                    logger.warning(
                        "LLM call failed, retrying",
                        extra={"llm_status": failure.status, "llm_attempt": attempt},
                    )
                    await anyio.sleep(self._retry_delay_seconds * attempt)
                    continue
                # The cause keeps the SDK's error type for debugging; our log
                # formatter redacts its message (it can echo the request).
                raise failure from error
            return _result(response, schema, self._model)
        raise AssertionError("unreachable: the last attempt returns or raises")


def _classify(error: Exception) -> LlmError:
    if isinstance(error, genai_errors.ServerError):
        return LlmUnavailable("LLM server error", status=error.code)
    if isinstance(error, genai_errors.ClientError):
        if error.code in _TRANSIENT_CLIENT_STATUSES:
            return LlmUnavailable("LLM rate limited or timed out", status=error.code)
        return LlmRejected("LLM rejected the request", status=error.code)
    if isinstance(error, httpx2.TransportError):
        return LlmUnavailable(f"LLM unreachable ({type(error).__name__})")
    return LlmError(f"LLM call failed ({type(error).__name__})")


def _result(
    response: types.GenerateContentResponse, schema: type[OutputT], requested_model: str
) -> LlmResult[OutputT]:
    text = response.text
    if not text:
        raise LlmBadOutput("LLM returned no answer")
    try:
        output = schema.model_validate_json(text)
    except ValidationError:
        # from None: a ValidationError can quote the model's text.
        raise LlmBadOutput("LLM answer does not match the schema") from None
    meta = response.usage_metadata
    usage = (
        LlmUsage(
            prompt_tokens=meta.prompt_token_count or 0,
            output_tokens=meta.candidates_token_count or 0,
            thinking_tokens=meta.thoughts_token_count or 0,
            total_tokens=meta.total_token_count or 0,
        )
        if meta is not None
        else LlmUsage()
    )
    return LlmResult(output=output, usage=usage, model=response.model_version or requested_model)
