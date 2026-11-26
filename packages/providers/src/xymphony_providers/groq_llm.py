"""Groq LLM adapter. Uses OpenAI SDK with Groq API endpoint."""

from __future__ import annotations

import json
import logging
import math
import re
from asyncio import CancelledError
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from hashlib import sha256
from time import monotonic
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
_TOOL_NAME = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
_SAFE_REQUEST_ID = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
_SEQUENTIAL_MODELS = {"openai/gpt-oss-20b", "openai/gpt-oss-120b", "openai/gpt-oss-safeguard-20b"}
_REASONING_MODELS = {"openai/gpt-oss-20b", "openai/gpt-oss-120b"}


def _invalid_tool_call() -> ProviderError:
    return ProviderError(
        code=ProviderErrorCode.PROVIDER,
        message="The language model returned an incomplete or invalid tool call.",
        provider_key=_GROQ_PROVIDER_KEY,
        category="invalid_tool_call",
        retryable=False,
    )


def _argument_object(arguments: str) -> dict[str, Any]:
    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in items:
            if key in result:
                raise ValueError("Duplicate JSON property")
            result[key] = value
        return result

    def invalid_constant(_: str) -> None:
        raise ValueError("Non-JSON number")

    value = json.loads(arguments, object_pairs_hook=pairs, parse_constant=invalid_constant)
    if not isinstance(value, dict):
        raise ValueError("Arguments must be an object")
    return value


def _tool_failure_diagnostics(
    request: LLMRequest, collector: _ToolCallCollector, exc: Exception | None
) -> list[dict[str, Any]]:
    try:
        return _collect_tool_diagnostics(request, collector, exc)
    except Exception:
        return [{"diagnostics_unavailable": True}]


def _collect_tool_diagnostics(
    request: LLMRequest, collector: _ToolCallCollector, exc: Exception | None
) -> list[dict[str, Any]]:
    """Only schema-owned names and value types may leave this boundary."""
    schemas = {tool.name: tool.parameters for tool in request.tools}
    calls: list[tuple[Any, Any, Any]] = [
        (acc.name, acc.id, acc.arguments) for acc in collector._accumulators.values()
    ]
    body = getattr(exc, "body", None)
    if isinstance(body, dict):
        error = body.get("error", body)
        raw = error.get("failed_generation") if isinstance(error, dict) else None
        if isinstance(raw, str) and len(raw) <= 32000:
            try:
                failed = json.loads(raw)
            except (ValueError, RecursionError):
                failed = None
                match = re.fullmatch(
                    r"<function=([a-zA-Z0-9_-]{1,64})>(.*)</function>", raw, flags=re.DOTALL
                )
                if match:
                    calls.append((match[1], None, match[2]))
            if isinstance(failed, dict):
                candidates = failed.get("tool_calls", [])
                if isinstance(candidates, list):
                    for call in candidates[:16]:
                        if isinstance(call, dict) and isinstance(call.get("function"), dict):
                            fn = call["function"]
                            calls.append((fn.get("name"), call.get("id"), fn.get("arguments")))

    def shape(value: Any, schema: Any, root: Any, depth: int = 0) -> Any:
        if depth > 4:
            return "nested"
        if isinstance(schema, dict) and "$ref" in schema:
            ref = schema["$ref"]
            schema = root.get("$defs", {}).get(ref.removeprefix("#/$defs/"), {})
        if isinstance(value, dict):
            properties = schema.get("properties", {}) if isinstance(schema, dict) else {}
            return {
                key if key in properties else "<other>": shape(
                    item, properties.get(key, {}), root, depth + 1
                )
                for key, item in list(value.items())[:32]
            }
        if isinstance(value, list):
            items = schema.get("items", {}) if isinstance(schema, dict) else {}
            return [shape(item, items, root, depth + 1) for item in value[:4]]
        return "null" if value is None else type(value).__name__

    diagnostics = []
    for name, call_id, arguments in calls[:16]:
        schema = schemas.get(name, {}) if isinstance(name, str) else {}
        complete, structure = False, None
        if isinstance(arguments, str):
            try:
                parsed = _argument_object(arguments)
                complete, structure = True, shape(parsed, schema, schema)
            except (ValueError, TypeError, RecursionError):
                pass
        diagnostics.append(
            {
                "tool_name": name if isinstance(name, str) and name in schemas else "<unknown>",
                "tool_call_id_hash": sha256(call_id.encode()).hexdigest()[:16]
                if isinstance(call_id, str)
                else None,
                "argument_json_complete": complete,
                "argument_structure": structure,
            }
        )
    return diagnostics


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
    delta_count: int = 0

    def feed_delta(self, tool_call_delta: Any) -> None:
        """Process one tool-call delta from a Groq streamed chunk."""
        raw_index = getattr(tool_call_delta, "index", None)
        if (
            isinstance(raw_index, bool)
            or not isinstance(raw_index, int)
            or not 0 <= raw_index < 16
        ):
            raise _invalid_tool_call()
        index = raw_index
        self.delta_count += 1
        acc = self._accumulators.get(index)
        if acc is None:
            acc = _ToolCallAccumulator()
            self._accumulators[index] = acc

        tc_id = getattr(tool_call_delta, "id", None)
        if tc_id:
            if not isinstance(tc_id, str) or len(tc_id) > 128:
                raise _invalid_tool_call()
            if acc.id and acc.id != tc_id:
                raise _invalid_tool_call()
            acc.id = tc_id

        func = getattr(tool_call_delta, "function", None)
        if func is not None:
            fn_name = getattr(func, "name", None)
            if fn_name:
                if not isinstance(fn_name, str):
                    raise _invalid_tool_call()
                acc.name += fn_name
            fn_args = getattr(func, "arguments", None)
            if fn_args:
                if not isinstance(fn_args, str):
                    raise _invalid_tool_call()
                acc.arguments += fn_args
            if len(acc.arguments) > 16000 or len(acc.name) > 64:
                raise _invalid_tool_call()

    def to_tool_calls(self) -> tuple[LLMToolCall, ...]:
        """Convert accumulated deltas to provider-neutral LLMToolCall objects."""
        if not self._accumulators:
            return ()
        result: list[LLMToolCall] = []
        for _index in sorted(self._accumulators):
            acc = self._accumulators[_index]
            if not acc.id or len(acc.id) > 128 or not _TOOL_NAME.fullmatch(acc.name):
                raise _invalid_tool_call()
            try:
                _argument_object(acc.arguments)
            except (ValueError, TypeError, RecursionError):
                raise _invalid_tool_call() from None
            result.append(
                LLMToolCall(
                    id=acc.id,
                    name=acc.name,
                    arguments=acc.arguments,
                )
            )
        if len({call.id for call in result}) != len(result):
            raise _invalid_tool_call()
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
        self._cooldown_until = 0.0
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
        if cancel.cancelled:
            return
        remaining = self._cooldown_until - monotonic()
        if remaining > 0:
            # Respect an explicit vendor delay without replaying any prior turn,
            # tool call or network operation. Cancellation/ownership stays with runtime.
            raise ProviderError(
                code=ProviderErrorCode.RATE_LIMIT,
                message="Language model is temporarily rate limited.",
                provider_key=_GROQ_PROVIDER_KEY,
                retryable=True,
                status=429,
                retry_after_seconds=min(remaining, 86400),
            )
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

        effort = request.params.get("reasoning_effort")
        if effort is not None:
            if (
                kwargs["model"] not in _REASONING_MODELS
                or not isinstance(effort, str)
                or effort not in {"low", "medium", "high"}
            ):
                raise ProviderError(
                    code=ProviderErrorCode.INVALID_REQUEST,
                    provider_key=_GROQ_PROVIDER_KEY,
                    category="invalid_configuration",
                    message="Unsupported reasoning effort for the configured model.",
                    retryable=False,
                )
            kwargs["reasoning_effort"] = effort

        if request.tools:
            kwargs["tools"] = _to_groq_tools(request)
            kwargs["tool_choice"] = "auto"
            if kwargs["model"] in _SEQUENTIAL_MODELS:
                kwargs["parallel_tool_calls"] = False
            logger.info(
                "groq_tool_request",
                extra={
                    "provider_key": _GROQ_PROVIDER_KEY,
                    "model": kwargs["model"],
                    "correlation_id": request.correlation_id,
                    "state": "sequential_tools"
                    if kwargs.get("parallel_tool_calls") is False
                    else "model_default_tools",
                },
            )

        tool_collector = _ToolCallCollector()

        stream = None
        stream_failed = False
        stream_cancelled = False
        tool_calls_completed = False
        finish_reason = None
        content_chars = 0
        has_answer = False
        reasoning_chars = 0
        completion_tokens = None
        reported_usage: Usage | None = None
        terminal_seen = False
        try:
            stream = await self._client.chat.completions.create(**kwargs)
            async for chunk in stream:
                if cancel.cancelled:
                    return
                usage = getattr(chunk, "usage", None)
                if usage is None:
                    extra = getattr(chunk, "x_groq", None)
                    usage = (
                        extra.get("usage")
                        if isinstance(extra, dict)
                        else getattr(extra, "usage", None)
                    )
                candidate_usage = usage_from_groq(usage)
                if candidate_usage is not None:
                    # Groq streams usage in a terminal usage-only chunk. Retain
                    # one snapshot and emit it once after the stream completes.
                    reported_usage = candidate_usage
                count = (
                    usage.get("completion_tokens")
                    if isinstance(usage, dict)
                    else getattr(usage, "completion_tokens", None)
                )
                if isinstance(count, int) and not isinstance(count, bool):
                    completion_tokens = count
                choice = chunk.choices[0] if chunk.choices else None
                if choice is None:
                    continue

                # Accumulate tool-call deltas if present
                delta_tool_calls = getattr(choice.delta, "tool_calls", None)
                if delta_tool_calls:
                    if tool_calls_completed:
                        raise _invalid_tool_call()
                    for tc_delta in delta_tool_calls:
                        tool_collector.feed_delta(tc_delta)

                delta = choice.delta.content or ""
                content_chars += len(delta)
                has_answer = has_answer or bool(delta.strip())
                reasoning = getattr(choice.delta, "reasoning", None)
                if isinstance(reasoning, str):
                    reasoning_chars += len(reasoning)
                if choice.finish_reason:
                    finish_reason = choice.finish_reason
                    terminal_seen = True
                if finish_reason == "length":
                    raise ProviderError(
                        code=ProviderErrorCode.PROVIDER,
                        provider_key=_GROQ_PROVIDER_KEY,
                        category="output_limit",
                        message="The model reached its output budget before finishing.",
                        retryable=False,
                    )

                if delta or finish_reason:
                    # Attach accumulated tool calls on the final chunk
                    completed_tools: tuple[LLMToolCall, ...] = ()
                    if finish_reason and tool_collector.has_tool_calls:
                        if finish_reason != "tool_calls" or tool_calls_completed:
                            raise _invalid_tool_call()
                        completed_tools = tool_collector.to_tool_calls()
                        allowed = {tool.name for tool in request.tools}
                        if any(call.name not in allowed for call in completed_tools):
                            raise _invalid_tool_call()
                        tool_calls_completed = True
                        logger.info(
                            "groq_tool_calls_assembled",
                            extra={
                                "provider_key": _GROQ_PROVIDER_KEY,
                                "model": kwargs["model"],
                                "correlation_id": request.correlation_id,
                                "stream_finish_reason": finish_reason,
                                "tool_call_delta_count": tool_collector.delta_count,
                                "argument_parsing_completed": True,
                                "runtime_dispatch_began": False,
                                "tool_diagnostics": _tool_failure_diagnostics(
                                    request, tool_collector, None
                                ),
                            },
                        )
                    elif finish_reason == "tool_calls":
                        raise _invalid_tool_call()
                    yield LLMStreamChunk(
                        delta=delta,
                        finish_reason=finish_reason,
                        tool_calls=completed_tools,
                    )
                elif delta_tool_calls and not delta and not finish_reason:
                    # Tool-call-only delta chunk (no text, no finish) — continue accumulating
                    continue
            if not cancel.cancelled and not terminal_seen:
                raise ProviderError(
                    code=ProviderErrorCode.PROVIDER,
                    provider_key=_GROQ_PROVIDER_KEY,
                    category="incomplete_stream",
                    message="The model stream ended before a complete response was received.",
                    retryable=False,
                )
            if tool_collector.has_tool_calls and not tool_calls_completed:
                raise _invalid_tool_call()
            if not cancel.cancelled and (
                not terminal_seen or (not has_answer and not tool_calls_completed)
            ):
                raise ProviderError(
                    code=ProviderErrorCode.PROVIDER,
                    provider_key=_GROQ_PROVIDER_KEY,
                    category="incomplete_stream" if not terminal_seen else "empty_response",
                    message="The model did not return a complete answer or tool call.",
                    retryable=False,
                )
            if reported_usage is not None and not cancel.cancelled:
                yield LLMStreamChunk(delta="", usage=reported_usage)
        except CancelledError:
            stream_cancelled = True
            raise
        except Exception as exc:
            stream_failed = True
            normalized = exc if isinstance(exc, ProviderError) else _normalize_groq_error(exc)
            if normalized.code == ProviderErrorCode.RATE_LIMIT and normalized.retry_after_seconds:
                self._cooldown_until = max(
                    self._cooldown_until, monotonic() + normalized.retry_after_seconds
                )
            diagnostics = _tool_failure_diagnostics(request, tool_collector, exc)
            vendor_code = getattr(exc, "code", None)
            safe_code: str | int | None = (
                vendor_code
                if isinstance(vendor_code, str)
                and vendor_code
                in {
                    "tool_use_failed",
                    "rate_limit_exceeded",
                    "model_not_found",
                    "invalid_api_key",
                    "invalid_request_error",
                    "context_length_exceeded",
                    "server_error",
                }
                else None
            )
            raw_status = getattr(exc, "status_code", None)
            provider_status = (
                raw_status if isinstance(raw_status, int) and 100 <= raw_status <= 599 else None
            )
            if safe_code is None:
                safe_code = provider_status
            raw_request_id = getattr(exc, "request_id", None)
            provider_request_id = (
                raw_request_id
                if isinstance(raw_request_id, str) and _SAFE_REQUEST_ID.fullmatch(raw_request_id)
                else None
            )
            raw_type = getattr(exc, "type", None)
            provider_error_type = (
                raw_type
                if isinstance(raw_type, str)
                and re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", raw_type)
                else type(exc).__name__
            )
            logger.warning(
                "groq_stream_failed",
                extra={
                    "provider_key": _GROQ_PROVIDER_KEY,
                    "model": kwargs["model"],
                    "correlation_id": request.correlation_id,
                    "code": normalized.code.value,
                    "exception_type": type(exc).__name__,
                    "provider_error_type": provider_error_type,
                    "cause_code": safe_code,
                    "failure_category": normalized.category,
                    "status": normalized.status or provider_status,
                    "provider_request_id": provider_request_id,
                    "retryable": normalized.retryable,
                    "retry_after_seconds": normalized.retry_after_seconds,
                    "stream_finish_reason": finish_reason
                    if finish_reason in {"stop", "length", "tool_calls", "content_filter"}
                    else None,
                    "runtime_dispatch_began": False,
                    "tool_calls_present": tool_collector.has_tool_calls or bool(diagnostics),
                    "tool_call_delta_count": tool_collector.delta_count,
                    "argument_parsing_completed": bool(diagnostics)
                    and all(item.get("argument_json_complete") is True for item in diagnostics),
                    "tool_diagnostics": diagnostics,
                },
            )
            raise normalized from exc
        finally:
            logger.info(
                "groq_stream_summary",
                extra={
                    "provider_key": _GROQ_PROVIDER_KEY,
                    "model": kwargs["model"],
                    "correlation_id": request.correlation_id,
                    "tool_calls_present": tool_collector.has_tool_calls,
                    "tool_call_delta_count": tool_collector.delta_count,
                    "argument_parsing_completed": tool_calls_completed,
                    "stream_finish_reason": finish_reason
                    if finish_reason in {"stop", "length", "tool_calls", "content_filter"}
                    else None,
                    "content_chars": content_chars,
                    "reasoning_chars": reasoning_chars,
                    "completion_tokens": completion_tokens,
                    "max_completion_tokens": kwargs.get("max_completion_tokens"),
                    "reasoning_effort": kwargs.get("reasoning_effort"),
                    "state": "cancelled"
                    if cancel.cancelled or stream_cancelled
                    else "failed"
                    if stream_failed
                    else "completed"
                    if terminal_seen
                    else "closed",
                },
            )
            if stream is not None and hasattr(stream, "close"):
                try:
                    await stream.close()
                except Exception as exc:
                    logger.warning(
                        "groq_stream_cleanup_failed",
                        extra={
                            "exception_type": type(exc).__name__,
                            "provider_key": _GROQ_PROVIDER_KEY,
                        },
                    )
                    if not stream_failed and not cancel.cancelled and not stream_cancelled:
                        raise _normalize_groq_error(exc) from None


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
        if not _TOOL_NAME.fullmatch(tool_def.name):
            raise _invalid_tool_call()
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
    if getattr(exc, "code", None) == "tool_use_failed":
        return ProviderError(
            code=ProviderErrorCode.PROVIDER,
            message="The language model could not generate a valid tool call.",
            provider_key=_GROQ_PROVIDER_KEY,
            category="tool_use_failed",
            retryable=False,
        )
    if isinstance(exc, AuthenticationError):
        return ProviderError(
            code=ProviderErrorCode.AUTH,
            message="authentication failed",
            provider_key=_GROQ_PROVIDER_KEY,
            retryable=False,
        )
    if isinstance(exc, RateLimitError):
        headers = getattr(getattr(exc, "response", None), "headers", {})
        raw_delay = headers.get("retry-after")
        retry_after = None
        if isinstance(raw_delay, str):
            try:
                delay = float(raw_delay)
                if math.isfinite(delay) and 0 <= delay <= 86400:
                    retry_after = delay
            except ValueError:
                pass
        return ProviderError(
            code=ProviderErrorCode.RATE_LIMIT,
            message="rate limit exceeded",
            provider_key=_GROQ_PROVIDER_KEY,
            retryable=True,
            status=429,
            retry_after_seconds=retry_after,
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
    if isinstance(usage, dict):
        prompt = usage.get("prompt_tokens")
        completion = usage.get("completion_tokens")
    else:
        prompt = getattr(usage, "prompt_tokens", None)
        completion = getattr(usage, "completion_tokens", None)
    if (
        isinstance(prompt, bool)
        or not isinstance(prompt, int)
        or isinstance(completion, bool)
        or not isinstance(completion, int)
        or prompt < 0
        or completion < 0
    ):
        return None
    return Usage(input_units=prompt, output_units=completion, unit=UsageUnit.TOKENS)
