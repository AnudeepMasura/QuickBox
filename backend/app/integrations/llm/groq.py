"""Groq chat completions behind the provider-neutral LLM contract."""

import logging
from typing import Any

import anyio
import httpx2
from pydantic import BaseModel, ConfigDict, SecretStr, ValidationError

from app.integrations.llm.base import (
    LlmBadOutput,
    LlmRejected,
    LlmResult,
    LlmUnavailable,
    LlmUsage,
    OutputT,
)

logger = logging.getLogger(__name__)
_ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"
_TRANSIENT_STATUSES = frozenset({408, 429})
_RETRY_DELAY_SECONDS = 0.5


def _strict_schema(
    schema: dict[str, Any], *, _definitions: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Adapt a Pydantic schema to Groq's strict mode, including nested objects."""
    definitions = schema.get("$defs", {}) if _definitions is None else _definitions
    result = dict(schema)
    result.pop("default", None)
    for key in ("properties", "$defs", "definitions"):
        if key in result:
            result[key] = {
                name: _strict_schema(value, _definitions=definitions)
                for name, value in result[key].items()
            }
    for key in ("anyOf", "oneOf", "allOf"):
        if key in result:
            result[key] = [_strict_schema(value, _definitions=definitions) for value in result[key]]
    union = result.get("anyOf", [])
    enum_refs = {
        f"#/$defs/{name}": definition
        for name, definition in definitions.items()
        if "enum" in definition
    }
    if any(branch.get("type") == "null" for branch in union) and any(
        branch.get("$ref") in enum_refs for branch in union
    ):
        # Groq cannot disambiguate a nullable enum hidden behind a $ref.
        # Inline the enum and give the null branch an explicit singleton enum.
        branches = []
        for branch in union:
            target = enum_refs.get(branch.get("$ref", ""))
            if target:
                branch = {**target, **{k: v for k, v in branch.items() if k != "$ref"}}
            elif branch.get("type") == "null":
                branch = {**branch, "enum": [None]}
            branches.append(branch)
        result["anyOf"] = branches
    if isinstance(result.get("items"), dict):
        result["items"] = _strict_schema(result["items"], _definitions=definitions)
    if result.get("type") == "object" and "properties" in result:
        result["required"] = list(result["properties"])
        result["additionalProperties"] = False
    return result


class _ResponseModel(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)


class _Message(_ResponseModel):
    content: str | None = None
    refusal: str | None = None


class _Choice(_ResponseModel):
    message: _Message
    finish_reason: str | None = None


class _TokenDetails(_ResponseModel):
    reasoning_tokens: int = 0


class _Usage(_ResponseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    completion_tokens_details: _TokenDetails | None = None


class _Completion(_ResponseModel):
    choices: list[_Choice]
    model: str | None = None
    usage: _Usage | None = None


class GroqClient:
    def __init__(
        self,
        *,
        api_key: SecretStr,
        model: str,
        http: httpx2.AsyncClient,
        timeout_seconds: float,
        max_attempts: int,
        retry_delay_seconds: float = _RETRY_DELAY_SECONDS,
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._http = http
        self._timeout_seconds = timeout_seconds
        self._max_attempts = max_attempts
        self._retry_delay_seconds = retry_delay_seconds

    @property
    def model(self) -> str:
        return self._model

    async def generate(
        self, *, instructions: str, prompt: str, schema: type[OutputT]
    ) -> LlmResult[OutputT]:
        body = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": instructions},
                {"role": "user", "content": prompt},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": schema.__name__,
                    "strict": True,
                    "schema": _strict_schema(schema.model_json_schema()),
                },
            },
        }
        for attempt in range(1, self._max_attempts + 1):
            try:
                response = await self._http.post(
                    _ENDPOINT,
                    headers={"Authorization": f"Bearer {self._api_key.get_secret_value()}"},
                    json=body,
                    timeout=self._timeout_seconds,
                    follow_redirects=False,
                )
            except httpx2.TransportError:
                failure = LlmUnavailable("LLM unreachable")
            else:
                if response.status_code in _TRANSIENT_STATUSES or response.status_code >= 500:
                    failure = LlmUnavailable(
                        "LLM temporarily unavailable", status=response.status_code
                    )
                elif not 200 <= response.status_code < 300:
                    raise LlmRejected("LLM rejected the request", status=response.status_code)
                else:
                    return _result(response, schema, self._model)
            if attempt == self._max_attempts:
                raise failure from None
            logger.warning(
                "LLM call failed, retrying",
                extra={"llm_status": failure.status, "llm_attempt": attempt},
            )
            await anyio.sleep(self._retry_delay_seconds * attempt)
        raise AssertionError("unreachable: the last attempt returns or raises")


def _result(
    response: httpx2.Response, schema: type[OutputT], requested_model: str
) -> LlmResult[OutputT]:
    try:
        completion = _Completion.model_validate_json(response.content)
        if not completion.choices:
            raise LlmBadOutput("LLM returned no answer")
        choice = completion.choices[0]
        if choice.finish_reason not in (None, "stop") or choice.message.refusal:
            raise LlmBadOutput("LLM returned an incomplete or refused answer")
        if not choice.message.content:
            raise LlmBadOutput("LLM returned no answer")
        output = schema.model_validate_json(choice.message.content)
    except ValidationError:
        # Validation errors and provider bodies may contain customer text.
        raise LlmBadOutput("LLM answer does not match the schema") from None
    usage = LlmUsage()
    if completion.usage is not None:
        meta = completion.usage
        thinking = (
            meta.completion_tokens_details.reasoning_tokens if meta.completion_tokens_details else 0
        )
        usage = LlmUsage(
            prompt_tokens=meta.prompt_tokens,
            output_tokens=max(0, meta.completion_tokens - thinking),
            thinking_tokens=thinking,
            total_tokens=meta.total_tokens,
        )
    return LlmResult(output=output, usage=usage, model=completion.model or requested_model)
