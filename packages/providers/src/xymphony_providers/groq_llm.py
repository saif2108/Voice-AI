"""Groq LLM adapter. Uses OpenAI SDK with Groq API endpoint."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

from openai import (
    APIConnectionError,
    APIStatusError,
    AsyncOpenAI,
    AuthenticationError,
    OpenAI,
    RateLimitError,
)

from xymphony_contracts.enums import UsageUnit
from xymphony_contracts.llm import (
    CancellationToken,
    LLMRequest,
    LLMStreamChunk,
    LLMToolCall,
    ProviderError,
    ProviderErrorCode,
)
from xymphony_contracts.usage import Usage

_GROQ_PROVIDER_KEY = "groq"
_GROQ_BASE_URL = "https://api.groq.com/openai/v1"
logger = logging.getLogger(__name__)


def groq_model_available(*, model: str, api_key: str) -> bool:
    """Check the models accessible to this Groq account before publishing."""
    if not api_key:
        return False
    client = OpenAI(api_key=api_key, base_url=_GROQ_BASE_URL, timeout=8.0, max_retries=0)
    try:
        return any(item.id == model for item in client.models.list().data)
    finally:
        client.close()


@dataclass
class _ToolCallAccumulator:
    """Accumulates streamed tool-call deltas for a single tool call."""

    id: str = ""
    name: str = ""
    arguments: str = ""


@dataclass
class _ToolCallCollector:
    """Collects all tool-call accumulators across streamed chunks."""

    _accumulators: dict[int, _ToolCallAccumulator] = field(default_factory=dict)

    def feed_delta(self, tool_call_delta: Any) -> None:
        """Process one tool-call delta from a Groq streamed chunk."""
        index: int = getattr(tool_call_delta, "index", 0)
        acc = self._accumulators.get(index)
        if acc is None:
            acc = _ToolCallAccumulator()
            self._accumulators[index] = acc

        tc_id = getattr(tool_call_delta, "id", None)
        if tc_id:
            acc.id = tc_id

        func = getattr(tool_call_delta, "function", None)
        if func is not None:
            fn_name = getattr(func, "name", None)
            if fn_name:
                acc.name += fn_name
            fn_args = getattr(func, "arguments", None)
            if fn_args:
                acc.arguments += fn_args

    def to_tool_calls(self) -> tuple[LLMToolCall, ...]:
        """Convert accumulated deltas to provider-neutral LLMToolCall objects."""
        if not self._accumulators:
            return ()
        result: list[LLMToolCall] = []
        for _index in sorted(self._accumulators):
            acc = self._accumulators[_index]
            result.append(
                LLMToolCall(
                    id=acc.id or f"call_{_index}",
                    name=acc.name,
                    arguments=acc.arguments or "{}",
                )
            )
        return tuple(result)

    @property
    def has_tool_calls(self) -> bool:
        return bool(self._accumulators)


class GroqLLMProvider:
    def __init__(self, *, model: str, api_key: str, client: AsyncOpenAI | None = None) -> None:
        if not api_key:
            raise ValueError("GROQ_API_KEY is required for Groq LLM provider")
        self._model = model
        self._owns_client = client is None
        self._client = client or AsyncOpenAI(
            timeout=30.0, max_retries=0, api_key=api_key, base_url=_GROQ_BASE_URL
        )

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.close()

    @property
    def provider_key(self) -> str:
        return _GROQ_PROVIDER_KEY

    async def stream(
        self,
        request: LLMRequest,
        *,
        cancel: CancellationToken,
    ) -> AsyncIterator[LLMStreamChunk]:
        messages = _to_groq_messages(request)
        kwargs: dict[str, Any] = {
            "model": request.model or self._model,
            "messages": messages,
            "stream": True,
        }
        temperature = request.temperature
        if temperature is None:
            raw_temp = request.params.get("temperature")
            if isinstance(raw_temp, int | float) and not isinstance(raw_temp, bool):
                temperature = float(raw_temp)
        if temperature is not None:
            kwargs["temperature"] = temperature

        top_p = request.top_p
        if top_p is None:
            raw_top_p = request.params.get("top_p")
            if isinstance(raw_top_p, int | float) and not isinstance(raw_top_p, bool):
                top_p = float(raw_top_p)
        if top_p is not None:
            kwargs["top_p"] = top_p

        max_output_tokens = request.max_output_tokens
        if max_output_tokens is None:
            raw_tokens = (
                request.params.get("max_output_tokens")
                or request.params.get("max_completion_tokens")
                or request.params.get("max_tokens")
            )
            if isinstance(raw_tokens, int) and not isinstance(raw_tokens, bool) and raw_tokens >= 1:
                max_output_tokens = raw_tokens
        if max_output_tokens is not None:
            kwargs["max_completion_tokens"] = max_output_tokens

        if request.tools:
            kwargs["tools"] = _to_groq_tools(request)

        tool_collector = _ToolCallCollector()

        stream = None
        try:
            stream = await self._client.chat.completions.create(**kwargs)
            async for chunk in stream:
                if cancel.cancelled:
                    return
                choice = chunk.choices[0] if chunk.choices else None
                if choice is None:
                    continue

                # Accumulate tool-call deltas if present
                delta_tool_calls = getattr(choice.delta, "tool_calls", None)
                if delta_tool_calls:
                    for tc_delta in delta_tool_calls:
                        tool_collector.feed_delta(tc_delta)

                delta = choice.delta.content or ""
                finish_reason = choice.finish_reason

                if delta or finish_reason:
                    # Attach accumulated tool calls on the final chunk
                    completed_tools = tool_collector.to_tool_calls() if finish_reason else ()
                    yield LLMStreamChunk(
                        delta=delta,
                        finish_reason=finish_reason,
                        tool_calls=completed_tools,
                    )
                elif delta_tool_calls and not delta and not finish_reason:
                    # Tool-call-only delta chunk (no text, no finish) — continue accumulating
                    continue
        except Exception as exc:
            normalized = _normalize_groq_error(exc)
            vendor_code = getattr(exc, "code", None)
            safe_code = (
                vendor_code
                if isinstance(vendor_code, str)
                and vendor_code in {
                    "tool_use_failed",
                    "rate_limit_exceeded",
                    "model_not_found",
                    "invalid_api_key",
                    "invalid_request_error",
                    "context_length_exceeded",
                    "server_error",
                }
                else getattr(exc, "status_code", None)
            )
            logger.warning(
                "groq_stream_failed",
                extra={
                    "provider_key": _GROQ_PROVIDER_KEY,
                    "code": normalized.code.value,
                    "exception_type": type(exc).__name__,
                    "cause_code": safe_code,
                },
            )
            raise normalized from exc
        finally:
            if stream is not None and hasattr(stream, "close"):
                await stream.close()


def _to_groq_messages(request: LLMRequest) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    if request.system:
        messages.append({"role": "system", "content": request.system})
    for message in request.messages:
        translated: dict[str, Any] = {
            "role": message.role.value,
            "content": message.content,
        }
        if message.tool_call_id is not None:
            translated["tool_call_id"] = message.tool_call_id
        if message.tool_calls:
            translated["tool_calls"] = [
                {
                    "id": tool_call.id,
                    "type": "function",
                    "function": {
                        "name": tool_call.name,
                        "arguments": tool_call.arguments,
                    },
                }
                for tool_call in message.tool_calls
            ]
        messages.append(translated)
    return messages


def _to_groq_tools(request: LLMRequest) -> list[dict[str, Any]]:
    """Translate provider-neutral LLMToolDefinition to OpenAI-compatible tool format."""
    tools: list[dict[str, Any]] = []
    for tool_def in request.tools:
        tools.append(
            {
                "type": "function",
                "function": {
                    "name": tool_def.name,
                    "description": tool_def.description,
                    "parameters": tool_def.parameters,
                },
            }
        )
    return tools


def _normalize_groq_error(exc: Exception) -> ProviderError:
    if isinstance(exc, AuthenticationError):
        return ProviderError(
            code=ProviderErrorCode.AUTH,
            message="authentication failed",
            provider_key=_GROQ_PROVIDER_KEY,
            retryable=False,
        )
    if isinstance(exc, RateLimitError):
        return ProviderError(
            code=ProviderErrorCode.RATE_LIMIT,
            message="rate limit exceeded",
            provider_key=_GROQ_PROVIDER_KEY,
            retryable=True,
        )
    if isinstance(exc, APIConnectionError):
        return ProviderError(
            code=ProviderErrorCode.TIMEOUT,
            message="connection failed",
            provider_key=_GROQ_PROVIDER_KEY,
            retryable=True,
        )
    if isinstance(exc, APIStatusError):
        return ProviderError(
            code=ProviderErrorCode.PROVIDER,
            message=f"provider error status={exc.status_code}",
            provider_key=_GROQ_PROVIDER_KEY,
            retryable=exc.status_code >= 500,
        )
    return ProviderError(
        code=ProviderErrorCode.UNKNOWN,
        message="provider request failed",
        provider_key=_GROQ_PROVIDER_KEY,
        retryable=False,
    )


def usage_from_groq(usage: Any) -> Usage | None:
    if usage is None:
        return None
    prompt = getattr(usage, "prompt_tokens", None)
    completion = getattr(usage, "completion_tokens", None)
    if prompt is None or completion is None:
        return None
    return Usage(input_units=int(prompt), output_units=int(completion), unit=UsageUnit.TOKENS)
