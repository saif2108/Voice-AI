"""Groq adapter normalization tests (mocked SDK, no network)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from openai import (
    APIConnectionError,
    APIError,
    APIStatusError,
    AuthenticationError,
    RateLimitError,
)

from xymphony_api.logging import JsonFormatter
from xymphony_contracts.llm import (
    LLMMessage,
    LLMRequest,
    LLMRole,
    LLMToolCall,
    LLMToolDefinition,
    ProviderError,
    ProviderErrorCode,
)
from xymphony_providers.groq_llm import (
    GroqLLMProvider,
    _normalize_groq_error,
    _to_groq_messages,
    _to_groq_tools,
    _tool_failure_diagnostics,
    _ToolCallCollector,
)
from xymphony_providers.registry import create_llm_provider
from xymphony_runtime.cancellation import EventCancellationToken

_SECRET = "gsk-test-secret-do-not-log"


class _FakeStream:
    def __init__(self, chunks: list[object]) -> None:
        self._chunks = chunks

    def __aiter__(self) -> _FakeStream:
        return self

    async def __anext__(self) -> object:
        if not self._chunks:
            raise StopAsyncIteration
        return self._chunks.pop(0)


def _simple_request(**overrides: object) -> LLMRequest:
    defaults = {
        "provider_key": "groq",
        "model": "llama-3.3-70b-versatile",
        "messages": (LLMMessage(role=LLMRole.USER, content="hi"),),
    }
    defaults.update(overrides)
    return LLMRequest(**defaults)  # type: ignore[arg-type]


def test_groq_provider_key() -> None:
    client = MagicMock()
    provider = GroqLLMProvider(model="llama-3.3-70b-versatile", api_key=_SECRET, client=client)
    assert provider.provider_key == "groq"


def test_groq_missing_api_key_raises() -> None:
    with pytest.raises(ValueError, match="GROQ_API_KEY is required"):
        GroqLLMProvider(model="llama-3.3-70b-versatile", api_key="")


def test_groq_default_client_base_url() -> None:
    provider = GroqLLMProvider(model="llama-3.3-70b-versatile", api_key=_SECRET)
    # The AsyncOpenAI client base_url should point to Groq's OpenAI-compatible endpoint
    assert str(provider._client.base_url).rstrip("/").endswith("api.groq.com/openai/v1")


def test_registry_creates_groq_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", _SECRET)
    monkeypatch.delenv("GROQ_MODEL", raising=False)
    provider = create_llm_provider("groq", model="llama-3.3-70b-versatile")
    assert isinstance(provider, GroqLLMProvider)
    assert provider.provider_key == "groq"
    assert provider._model == "llama-3.3-70b-versatile"


def test_registry_groq_missing_key_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(ValueError, match="GROQ_API_KEY"):
        create_llm_provider("groq", model="llama-3.3-70b-versatile")


def test_registry_preserves_published_model_despite_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GROQ_API_KEY", _SECRET)
    monkeypatch.setenv("GROQ_MODEL", "mixtral-8x7b-32768")
    provider = create_llm_provider("groq", model="llama-3.3-70b-versatile")
    assert isinstance(provider, GroqLLMProvider)
    assert provider._model == "llama-3.3-70b-versatile"


@pytest.mark.asyncio
async def test_groq_stream_normalizes_text_chunks() -> None:
    client = MagicMock()
    client.chat.completions.create = AsyncMock(
        return_value=_FakeStream(
            [
                SimpleNamespace(
                    choices=[
                        SimpleNamespace(
                            delta=SimpleNamespace(content="Hel", tool_calls=None),
                            finish_reason=None,
                        )
                    ]
                ),
                SimpleNamespace(
                    choices=[
                        SimpleNamespace(
                            delta=SimpleNamespace(content="lo", tool_calls=None),
                            finish_reason="stop",
                        )
                    ]
                ),
            ]
        )
    )
    provider = GroqLLMProvider(model="llama-3.3-70b-versatile", api_key=_SECRET, client=client)
    request = _simple_request()
    chunks = [chunk async for chunk in provider.stream(request, cancel=EventCancellationToken())]
    assert [chunk.delta for chunk in chunks] == ["Hel", "lo"]
    assert chunks[-1].finish_reason == "stop"
    assert chunks[-1].tool_calls == ()


@pytest.mark.asyncio
async def test_groq_stream_passes_generation_parameters() -> None:
    client = MagicMock()
    client.chat.completions.create = AsyncMock(
        return_value=_FakeStream(
            [
                SimpleNamespace(
                    choices=[
                        SimpleNamespace(
                            delta=SimpleNamespace(content="ok", tool_calls=None),
                            finish_reason="stop",
                        )
                    ]
                )
            ]
        )
    )
    provider = GroqLLMProvider(model="llama-3.3-70b-versatile", api_key=_SECRET, client=client)
    request = _simple_request(
        temperature=0.7,
        top_p=0.9,
        max_output_tokens=256,
    )
    _ = [chunk async for chunk in provider.stream(request, cancel=EventCancellationToken())]

    assert client.chat.completions.create.call_count == 1
    call_kwargs = client.chat.completions.create.call_args.kwargs
    assert call_kwargs["temperature"] == 0.7
    assert call_kwargs["top_p"] == 0.9
    assert call_kwargs["max_completion_tokens"] == 256


@pytest.mark.asyncio
async def test_groq_stream_params_fallback() -> None:
    client = MagicMock()
    client.chat.completions.create = AsyncMock(
        return_value=_FakeStream(
            [
                SimpleNamespace(
                    choices=[
                        SimpleNamespace(
                            delta=SimpleNamespace(content="Answer", tool_calls=None),
                            finish_reason="stop",
                        )
                    ]
                )
            ]
        )
    )
    provider = GroqLLMProvider(model="llama-3.3-70b-versatile", api_key=_SECRET, client=client)
    request = _simple_request(
        params={
            "temperature": 0.5,
            "top_p": 0.8,
            "max_output_tokens": 128,
        }
    )
    _ = [chunk async for chunk in provider.stream(request, cancel=EventCancellationToken())]

    call_kwargs = client.chat.completions.create.call_args.kwargs
    assert call_kwargs["temperature"] == 0.5
    assert call_kwargs["top_p"] == 0.8
    assert call_kwargs["max_completion_tokens"] == 128


@pytest.mark.asyncio
async def test_groq_stream_cancellation() -> None:
    client = MagicMock()
    stream_chunks = [
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    delta=SimpleNamespace(content="A", tool_calls=None),
                    finish_reason=None,
                )
            ]
        ),
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    delta=SimpleNamespace(content="B", tool_calls=None),
                    finish_reason="stop",
                )
            ]
        ),
    ]
    client.chat.completions.create = AsyncMock(return_value=_FakeStream(stream_chunks))
    provider = GroqLLMProvider(model="llama-3.3-70b-versatile", api_key=_SECRET, client=client)
    cancel = EventCancellationToken()
    cancel.cancel()

    collected = [chunk async for chunk in provider.stream(_simple_request(), cancel=cancel)]
    assert len(collected) == 0


def test_groq_message_translation() -> None:
    request = LLMRequest(
        provider_key="groq",
        model="llama-3.3-70b-versatile",
        system="You are a helpful assistant.",
        messages=(
            LLMMessage(role=LLMRole.USER, content="Hello"),
            LLMMessage(role=LLMRole.ASSISTANT, content="Hi there"),
        ),
    )
    messages = _to_groq_messages(request)
    assert len(messages) == 3
    assert messages[0] == {"role": "system", "content": "You are a helpful assistant."}
    assert messages[1] == {"role": "user", "content": "Hello"}
    assert messages[2] == {"role": "assistant", "content": "Hi there"}


def test_groq_message_translation_preserves_tool_call_cycle() -> None:
    request = _simple_request(
        messages=(
            LLMMessage(
                role=LLMRole.ASSISTANT,
                content="",
                tool_calls=(
                    LLMToolCall(
                        id="call_calculate_1",
                        name="calculate",
                        arguments='{"expression":"2 + 3"}',
                    ),
                ),
            ),
            LLMMessage(
                role=LLMRole.TOOL,
                content="5",
                tool_call_id="call_calculate_1",
            ),
        )
    )

    messages = _to_groq_messages(request)

    assert messages == [
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "call_calculate_1",
                    "type": "function",
                    "function": {
                        "name": "calculate",
                        "arguments": '{"expression":"2 + 3"}',
                    },
                }
            ],
        },
        {"role": "tool", "content": "5", "tool_call_id": "call_calculate_1"},
    ]


def test_groq_tool_definition_translation() -> None:
    tool_def = LLMToolDefinition(
        name="get_weather",
        description="Get weather for city",
        parameters={
            "type": "object",
            "properties": {"city": {"type": "string"}},
            "required": ["city"],
        },
    )
    request = _simple_request(tools=(tool_def,))
    tools = _to_groq_tools(request)
    assert len(tools) == 1
    assert tools[0]["type"] == "function"
    assert tools[0]["function"]["name"] == "get_weather"
    assert tools[0]["function"]["description"] == "Get weather for city"
    assert tools[0]["function"]["parameters"] == tool_def.parameters


def test_registered_tools_preserve_required_optional_and_claim_schema():
    from xymphony_api.claims.contracts import ProposalBatch
    from xymphony_api.claims.runtime_adapter import register_claim_tool
    from xymphony_tools import ToolRegistry, register_builtin_tools

    catalog = ToolRegistry()
    register_builtin_tools(catalog)
    register_claim_tool(catalog)
    definitions = catalog.get_definitions()
    serialized = _to_groq_tools(_simple_request(tools=definitions))
    assert len(serialized) == len(definitions)
    for original, tool in zip(definitions, serialized, strict=True):
        assert tool["function"]["name"] == original.name
        schema = tool["function"]["parameters"]
        assert schema == original.parameters
        assert set(schema.get("required", [])) <= set(schema.get("properties", {}))
    claim = next(t for t in serialized if t["function"]["name"] == "propose_claim_fields")
    assert claim["function"]["parameters"] == ProposalBatch.model_json_schema()
    assert claim["function"]["parameters"]["required"] == ["proposals"]
    item = claim["function"]["parameters"]["$defs"]["FieldProposal"]
    assert item["required"] == ["field_id", "value"]
    assert {branch["type"] for branch in item["properties"]["value"]["anyOf"]} == {
        "string",
        "integer",
        "boolean",
        "null",
    }
    assert item["additionalProperties"] is False


def test_interleaved_fragmented_function_names_and_arguments_preserve_call_identity():
    collector = _ToolCallCollector()
    collector.feed_delta(_tool_delta('{"x":', name="tool_", call_id="call-b", index=1))
    collector.feed_delta(_tool_delta('{"y":', name="tool_", call_id="call-a", index=0))
    collector.feed_delta(_tool_delta("2}", name="b", call_id=None, index=1))
    collector.feed_delta(_tool_delta("1}", name="a", call_id=None, index=0))
    calls = collector.to_tool_calls()
    assert [(c.id, c.name, c.arguments) for c in calls] == [
        ("call-a", "tool_a", '{"y":1}'),
        ("call-b", "tool_b", '{"x":2}'),
    ]
    assert collector.delta_count == 4


@pytest.mark.parametrize(
    "deltas",
    [
        [
            SimpleNamespace(
                index=0,
                id="same",
                function=SimpleNamespace(name="tool", arguments='{"a":1}'),
            ),
            SimpleNamespace(
                index=1,
                id="same",
                function=SimpleNamespace(name="tool", arguments='{"b":2}'),
            ),
        ],
        [SimpleNamespace(id="call", function=SimpleNamespace(name="tool", arguments="{}"))],
    ],
)
def test_duplicate_ids_and_missing_indices_are_not_dispatchable(deltas):
    collector = _ToolCallCollector()
    with pytest.raises(ProviderError) as failure:
        for delta in deltas:
            collector.feed_delta(delta)
        collector.to_tool_calls()
    assert failure.value.category == "invalid_tool_call"


def _tool_delta(arguments, *, name="propose_claim_fields", call_id="synthetic-call", index=0):
    return SimpleNamespace(
        index=index, id=call_id, function=SimpleNamespace(name=name, arguments=arguments)
    )


def _tool_chunk(deltas=None, finish=None):
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                delta=SimpleNamespace(content=None, tool_calls=deltas), finish_reason=finish
            )
        ]
    )


@pytest.mark.asyncio
async def test_gpt_oss_request_disables_unsupported_parallel_calls():
    client = MagicMock()
    client.chat.completions.create = AsyncMock(
        return_value=_FakeStream(
            [
                _tool_chunk([_tool_delta('{"proposals":[')]),
                _tool_chunk(
                    [_tool_delta('{"field_id":"incidentLocation",', name=None, call_id=None)]
                ),
                _tool_chunk([_tool_delta('"value":"Synthetic Road"}]}', name=None, call_id=None)]),
                _tool_chunk(finish="tool_calls"),
            ]
        )
    )
    from xymphony_api.claims.contracts import ProposalBatch

    request = _simple_request(
        model="openai/gpt-oss-20b",
        tools=(
            LLMToolDefinition(
                name="propose_claim_fields", parameters=ProposalBatch.model_json_schema()
            ),
        ),
    )
    provider = GroqLLMProvider(model=request.model, api_key=_SECRET, client=client)
    chunks = [c async for c in provider.stream(request, cancel=EventCancellationToken())]
    assert client.chat.completions.create.call_args.kwargs["parallel_tool_calls"] is False
    assert client.chat.completions.create.call_args.kwargs["tool_choice"] == "auto"
    assert chunks[-1].tool_calls[0].name == "propose_claim_fields"
    assert (
        ProposalBatch.model_validate_json(chunks[-1].tool_calls[0].arguments).proposals[0].value
        == "Synthetic Road"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "arguments,call_id,finish",
    [
        ("", "call", "tool_calls"),
        ('{"proposals":', "call", "tool_calls"),
        ('{"proposals":[]}', None, "tool_calls"),
        ('{"proposals":[]}', "call", "length"),
        ('{"proposals":[]}', "call", None),
        ('{"x":1,"x":2}', "call", "tool_calls"),
        ('{"x":NaN}', "call", "tool_calls"),
    ],
)
async def test_incomplete_calls_never_become_dispatchable(arguments, call_id, finish):
    client = MagicMock()
    chunks = [_tool_chunk([_tool_delta(arguments, call_id=call_id)])]
    if finish:
        chunks.append(_tool_chunk(finish=finish))
    client.chat.completions.create = AsyncMock(return_value=_FakeStream(chunks))
    provider = GroqLLMProvider(model="openai/gpt-oss-20b", api_key=_SECRET, client=client)
    emitted = []
    with pytest.raises(ProviderError) as failure:
        async for chunk in provider.stream(
            _simple_request(tools=(LLMToolDefinition(name="propose_claim_fields"),)),
            cancel=EventCancellationToken(),
        ):
            emitted.append(chunk)
    expected = (
        "output_limit"
        if finish == "length"
        else "incomplete_stream"
        if finish is None
        else "invalid_tool_call"
    )
    assert failure.value.category == expected
    assert not any(chunk.tool_calls for chunk in emitted)


def test_rejected_generation_diagnostics_redact_values_names_and_ids():
    import json
    import logging

    from xymphony_api.claims.contracts import ProposalBatch
    from xymphony_api.logging import JsonFormatter

    secret = "private-customer-value"
    request = _simple_request(
        tools=(
            LLMToolDefinition(
                name="propose_claim_fields", parameters=ProposalBatch.model_json_schema()
            ),
        )
    )
    body = {
        "failed_generation": json.dumps(
            {
                "tool_calls": [
                    {
                        "id": secret,
                        "function": {
                            "name": "propose_claim_fields",
                            "arguments": json.dumps(
                                {
                                    "proposals": [{"field_id": secret, "value": secret}],
                                    secret: secret,
                                }
                            ),
                        },
                    }
                ]
            }
        )
    }
    details = _tool_failure_diagnostics(request, _ToolCallCollector(), SimpleNamespace(body=body))
    record = logging.LogRecord(
        "xymphony_providers.groq_llm", logging.WARNING, "", 0, "groq_stream_failed", (), None
    )
    record.tool_diagnostics = details
    rendered = JsonFormatter().format(record)
    assert secret not in rendered
    assert "propose_claim_fields" in rendered
    assert details[0]["argument_json_complete"] is True
    assert details[0]["argument_structure"]["proposals"] == [{"field_id": "str", "value": "str"}]


@pytest.mark.asyncio
async def test_stream_cleanup_failure_preserves_tool_rejection_category(caplog):
    class RejectedStream:
        def __aiter__(self):
            return self

        async def __anext__(self):
            raise APIError(
                "private-provider-diagnostic",
                request=MagicMock(),
                body={"code": "tool_use_failed"},
            )

        async def close(self):
            raise RuntimeError("private-cleanup-detail")

    client = MagicMock()
    client.chat.completions.create = AsyncMock(return_value=RejectedStream())
    provider = GroqLLMProvider(model="openai/gpt-oss-20b", api_key=_SECRET, client=client)
    with pytest.raises(ProviderError) as failure:
        _ = [c async for c in provider.stream(_simple_request(), cancel=EventCancellationToken())]
    assert failure.value.category == "tool_use_failed"
    assert "private-provider-diagnostic" not in caplog.text
    assert "private-cleanup-detail" not in caplog.text


@pytest.mark.asyncio
async def test_tool_rejection_logs_redacted_provider_diagnostics(caplog):
    import json
    import logging

    class ProviderRejected(Exception):
        code = "tool_use_failed"
        type = "invalid_request_error"
        status_code = 400
        request_id = "req_safe-123"
        body = {
            "failed_generation": json.dumps(
                {
                    "tool_calls": [
                        {
                            "id": "private-call-id",
                            "function": {
                                "name": "propose_claim_fields",
                                "arguments": json.dumps(
                                    {
                                        "proposals": [
                                            {"field_id": "incidentDate", "value": "PRIVATE-DATE"}
                                        ]
                                    }
                                ),
                            },
                        }
                    ]
                }
            )
        }

    class RejectedStream:
        def __aiter__(self):
            return self

        async def __anext__(self):
            raise ProviderRejected("private provider body")

    from xymphony_api.claims.contracts import ProposalBatch

    client = MagicMock()
    client.chat.completions.create = AsyncMock(return_value=RejectedStream())
    provider = GroqLLMProvider(model="openai/gpt-oss-20b", api_key=_SECRET, client=client)
    request = _simple_request(
        model="openai/gpt-oss-20b",
        correlation_id="corr-0123456789abcdef",
        tools=(
            LLMToolDefinition(
                name="propose_claim_fields", parameters=ProposalBatch.model_json_schema()
            ),
        ),
    )
    with caplog.at_level(logging.WARNING):
        with pytest.raises(ProviderError) as failure:
            _ = [c async for c in provider.stream(request, cancel=EventCancellationToken())]
    assert failure.value.category == "tool_use_failed"
    record = next(r for r in caplog.records if r.message == "groq_stream_failed")
    rendered = JsonFormatter().format(record)
    assert record.provider_key == "groq"
    assert record.model == "openai/gpt-oss-20b"
    assert record.correlation_id == "corr-0123456789abcdef"
    assert record.status == 400 and record.cause_code == "tool_use_failed"
    assert record.provider_request_id == "req_safe-123"
    assert record.provider_error_type == "invalid_request_error"
    assert record.tool_calls_present is True
    assert record.argument_parsing_completed is True
    assert record.runtime_dispatch_began is False
    assert "correlation_id" not in client.chat.completions.create.call_args.kwargs
    for sensitive in (_SECRET, "PRIVATE-DATE", "private-call-id", "private provider body"):
        assert sensitive not in rendered
    assert '"field_id": "str"' in rendered


@pytest.mark.asyncio
async def test_groq_stream_single_tool_call() -> None:
    client = MagicMock()
    stream_chunks = [
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    delta=SimpleNamespace(
                        content=None,
                        tool_calls=[
                            SimpleNamespace(
                                index=0,
                                id="call_groq_1",
                                function=SimpleNamespace(
                                    name="get_weather",
                                    arguments='{"city":',
                                ),
                            )
                        ],
                    ),
                    finish_reason=None,
                )
            ]
        ),
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    delta=SimpleNamespace(
                        content=None,
                        tool_calls=[
                            SimpleNamespace(
                                index=0,
                                id=None,
                                function=SimpleNamespace(
                                    name=None,
                                    arguments='"Paris"}',
                                ),
                            )
                        ],
                    ),
                    finish_reason=None,
                )
            ]
        ),
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    delta=SimpleNamespace(content=None, tool_calls=None),
                    finish_reason="tool_calls",
                )
            ]
        ),
    ]
    client.chat.completions.create = AsyncMock(return_value=_FakeStream(stream_chunks))
    provider = GroqLLMProvider(model="llama-3.3-70b-versatile", api_key=_SECRET, client=client)
    request = _simple_request(
        tools=(
            LLMToolDefinition(
                name="get_weather",
                description="Get weather",
                parameters={"type": "object", "properties": {"city": {"type": "string"}}},
            ),
        )
    )

    chunks = [chunk async for chunk in provider.stream(request, cancel=EventCancellationToken())]
    final = chunks[-1]
    assert final.finish_reason == "tool_calls"
    assert len(final.tool_calls) == 1
    tc = final.tool_calls[0]
    assert isinstance(tc, LLMToolCall)
    assert tc.id == "call_groq_1"
    assert tc.name == "get_weather"
    assert tc.arguments == '{"city":"Paris"}'


@pytest.mark.asyncio
async def test_groq_stream_multiple_tool_calls() -> None:
    client = MagicMock()
    stream_chunks = [
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    delta=SimpleNamespace(
                        content=None,
                        tool_calls=[
                            SimpleNamespace(
                                index=0,
                                id="call_1",
                                function=SimpleNamespace(
                                    name="tool_a",
                                    arguments='{"x": 1}',
                                ),
                            ),
                            SimpleNamespace(
                                index=1,
                                id="call_2",
                                function=SimpleNamespace(
                                    name="tool_b",
                                    arguments='{"y": 2}',
                                ),
                            ),
                        ],
                    ),
                    finish_reason=None,
                )
            ]
        ),
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    delta=SimpleNamespace(content=None, tool_calls=None),
                    finish_reason="tool_calls",
                )
            ]
        ),
    ]
    client.chat.completions.create = AsyncMock(return_value=_FakeStream(stream_chunks))
    provider = GroqLLMProvider(model="llama-3.3-70b-versatile", api_key=_SECRET, client=client)
    request = _simple_request(
        tools=(
            LLMToolDefinition(name="tool_a"),
            LLMToolDefinition(name="tool_b"),
        )
    )
    chunks = [chunk async for chunk in provider.stream(request, cancel=EventCancellationToken())]
    final = chunks[-1]
    assert final.finish_reason == "tool_calls"
    assert len(final.tool_calls) == 2
    assert final.tool_calls[0].name == "tool_a"
    assert final.tool_calls[1].name == "tool_b"


def test_normalize_auth_error() -> None:
    err = AuthenticationError(
        message=f"invalid key {_SECRET}",
        response=MagicMock(status_code=401, request=MagicMock()),
        body=None,
    )
    normalized = _normalize_groq_error(err)
    assert normalized.code == ProviderErrorCode.AUTH
    assert normalized.provider_key == "groq"
    assert normalized.retryable is False
    assert _SECRET not in normalized.message


def test_normalize_rate_limit_error() -> None:
    err = RateLimitError(
        message="rate limit reached",
        response=MagicMock(status_code=429, request=MagicMock()),
        body=None,
    )
    normalized = _normalize_groq_error(err)
    assert normalized.code == ProviderErrorCode.RATE_LIMIT
    assert normalized.provider_key == "groq"
    assert normalized.retryable is True


@pytest.mark.parametrize(
    "header,expected", [("23.5", 23.5), ("nan", None), ("-2", None), ("90000", None)]
)
def test_groq_rate_limit_preserves_bounded_retry_metadata(header, expected):
    err = RateLimitError(
        message=_SECRET,
        response=SimpleNamespace(
            status_code=429, request=MagicMock(), headers={"retry-after": header}
        ),
        body=None,
    )
    error = _normalize_groq_error(err)
    assert error.status == 429
    assert error.retry_after_seconds == expected
    assert _SECRET not in error.message


@pytest.mark.asyncio
async def test_groq_cooldown_blocks_new_network_calls_then_recovers(monkeypatch):
    import importlib

    module = importlib.import_module("xymphony_providers.groq_llm")
    clock = [100.0]
    monkeypatch.setattr(module, "monotonic", lambda: clock[0], raising=False)
    client = MagicMock()
    client.chat.completions.create = AsyncMock(side_effect=[
        RateLimitError(message="Synthetic rejection", response=SimpleNamespace(
            status_code=429, request=MagicMock(), headers={"retry-after": "23"}), body=None),
        _FakeStream([SimpleNamespace(choices=[SimpleNamespace(
            delta=SimpleNamespace(content="Recovered.", tool_calls=None), finish_reason="stop")])]),
    ])
    provider = GroqLLMProvider(model="synthetic", api_key=_SECRET, client=client)
    for expected in [23, 23]:
        with pytest.raises(ProviderError) as raised:
            _ = [chunk async for chunk in provider.stream(
                _simple_request(), cancel=EventCancellationToken()
            )]
        assert raised.value.retry_after_seconds == expected
        assert client.chat.completions.create.await_count == 1
    clock[0] += 24
    chunks = [chunk async for chunk in provider.stream(
        _simple_request(), cancel=EventCancellationToken()
    )]
    assert chunks[0].delta == "Recovered."
    assert client.chat.completions.create.await_count == 2


def test_normalize_connection_error() -> None:
    err = APIConnectionError(request=MagicMock())
    normalized = _normalize_groq_error(err)
    assert normalized.code == ProviderErrorCode.TIMEOUT
    assert normalized.provider_key == "groq"
    assert normalized.retryable is True


def test_normalize_api_status_error() -> None:
    response = MagicMock(status_code=503, request=MagicMock())
    err = APIStatusError(message="service unavailable", response=response, body=None)
    normalized = _normalize_groq_error(err)
    assert normalized.code == ProviderErrorCode.PROVIDER
    assert normalized.provider_key == "groq"
    assert normalized.retryable is True


def test_normalize_unknown_error() -> None:
    err = RuntimeError("something unexpected")
    normalized = _normalize_groq_error(err)
    assert normalized.code == ProviderErrorCode.UNKNOWN
    assert normalized.provider_key == "groq"
    assert normalized.retryable is False
    assert normalized.message == "provider request failed"


@pytest.mark.asyncio
async def test_groq_stream_raises_normalized_error() -> None:
    client = MagicMock()
    client.chat.completions.create = AsyncMock(
        side_effect=AuthenticationError(
            message="unauthorized",
            response=MagicMock(status_code=401, request=MagicMock()),
            body=None,
        )
    )
    provider = GroqLLMProvider(model="llama-3.3-70b-versatile", api_key=_SECRET, client=client)
    with pytest.raises(ProviderError) as exc_info:
        async for _ in provider.stream(_simple_request(), cancel=EventCancellationToken()):
            pass
    assert exc_info.value.code == ProviderErrorCode.AUTH
    assert exc_info.value.provider_key == "groq"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "content,reasoning,finish,category",
    [
        (None, "synthetic hidden reasoning", "length", "output_limit"),
        (None, "synthetic hidden reasoning", "stop", "empty_response"),
        (" \n", None, "stop", "empty_response"),
        ("partial answer", None, None, "incomplete_stream"),
        ("partial answer", None, "length", "output_limit"),
    ],
)
async def test_reasoning_and_incomplete_output_fail_without_retry(
    content, reasoning, finish, category, caplog
):
    import logging

    client = MagicMock()
    client.chat.completions.create = AsyncMock(
        return_value=_FakeStream(
            [
                SimpleNamespace(
                    choices=[
                        SimpleNamespace(
                            delta=SimpleNamespace(
                                content=content, reasoning=reasoning, tool_calls=None
                            ),
                            finish_reason=finish,
                        )
                    ],
                    usage=SimpleNamespace(completion_tokens=512),
                ),
            ]
        )
    )
    provider = GroqLLMProvider(model="openai/gpt-oss-20b", api_key=_SECRET, client=client)
    with caplog.at_level(logging.INFO), pytest.raises(ProviderError) as failure:
        _ = [
            chunk
            async for chunk in provider.stream(_simple_request(), cancel=EventCancellationToken())
        ]
    assert failure.value.category == category
    assert failure.value.retryable is False
    assert client.chat.completions.create.await_count == 1
    summary = next(r for r in caplog.records if r.message == "groq_stream_summary")
    assert summary.stream_finish_reason == finish
    assert summary.completion_tokens == 512
    assert summary.content_chars == len(content or "")
    assert summary.reasoning_chars == len(reasoning or "")
    assert "synthetic hidden reasoning" not in caplog.text


@pytest.mark.asyncio
async def test_reasoning_is_not_spoken_and_usage_tail_preserves_finish():
    client = MagicMock()
    client.chat.completions.create = AsyncMock(
        return_value=_FakeStream(
            [
                SimpleNamespace(
                    choices=[
                        SimpleNamespace(
                            delta=SimpleNamespace(
                                content=None, reasoning="private reasoning", tool_calls=None
                            ),
                            finish_reason=None,
                        )
                    ]
                ),
                SimpleNamespace(
                    choices=[
                        SimpleNamespace(
                            delta=SimpleNamespace(content="Usable answer", tool_calls=None),
                            finish_reason="stop",
                        )
                    ]
                ),
                SimpleNamespace(
                    choices=[],
                    usage=SimpleNamespace(prompt_tokens=41, completion_tokens=123),
                ),
            ]
        )
    )
    provider = GroqLLMProvider(model="openai/gpt-oss-20b", api_key=_SECRET, client=client)
    result = [
        chunk
        async for chunk in provider.stream(
            _simple_request(model="openai/gpt-oss-20b", params={"reasoning_effort": "low"}),
            cancel=EventCancellationToken(),
        )
    ]
    assert "".join(c.delta for c in result) == "Usable answer"
    assert next(chunk for chunk in result if chunk.finish_reason).finish_reason == "stop"
    assert result[-1].usage is not None
    assert (result[-1].usage.input_units, result[-1].usage.output_units) == (41, 123)
    assert client.chat.completions.create.call_args.kwargs["reasoning_effort"] == "low"


def test_groq_usage_requires_actual_nonnegative_integer_metadata():
    from xymphony_providers.groq_llm import usage_from_groq

    assert usage_from_groq({"prompt_tokens": 7, "completion_tokens": 3}).input_units == 7
    assert usage_from_groq({"prompt_tokens": 7}) is None
    assert usage_from_groq({"prompt_tokens": True, "completion_tokens": 3}) is None
    assert usage_from_groq({"prompt_tokens": -1, "completion_tokens": 3}) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("effort", ["none", "unbounded", {}, False])
async def test_invalid_reasoning_configuration_never_contacts_provider(effort):
    client = MagicMock()
    client.chat.completions.create = AsyncMock()
    provider = GroqLLMProvider(model="openai/gpt-oss-20b", api_key=_SECRET, client=client)
    with pytest.raises(ProviderError) as failure:
        _ = [
            chunk
            async for chunk in provider.stream(
                _simple_request(model="openai/gpt-oss-20b", params={"reasoning_effort": effort}),
                cancel=EventCancellationToken(),
            )
        ]
    assert failure.value.category == "invalid_configuration"
    client.chat.completions.create.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("cooldown", [0, 23])
async def test_cancelled_request_skips_network_and_cooldown_error(monkeypatch, cooldown):
    monkeypatch.setattr("xymphony_providers.groq_llm.monotonic", lambda: 100.0)
    client = MagicMock()
    client.chat.completions.create = AsyncMock(return_value=_FakeStream([]))
    provider = GroqLLMProvider(model="synthetic", api_key=_SECRET, client=client)
    provider._cooldown_until = 100.0 + cooldown
    cancel = EventCancellationToken()
    cancel.cancel()

    assert [c async for c in provider.stream(_simple_request(), cancel=cancel)] == []
    client.chat.completions.create.assert_not_called()
    assert provider._cooldown_until == 100.0 + cooldown


@pytest.mark.asyncio
async def test_task_cancellation_survives_stream_cleanup_failure():
    started = asyncio.Event()

    class BlockedStream:
        def __aiter__(self):
            return self

        async def __anext__(self):
            started.set()
            await asyncio.Event().wait()

        close = AsyncMock(side_effect=RuntimeError("private-cleanup-detail"))

    stream = BlockedStream()
    client = MagicMock()
    client.chat.completions.create = AsyncMock(return_value=stream)
    provider = GroqLLMProvider(model="synthetic", api_key=_SECRET, client=client)

    async def consume():
        return [
            c async for c in provider.stream(_simple_request(), cancel=EventCancellationToken())
        ]

    task = asyncio.create_task(consume())
    try:
        await asyncio.wait_for(started.wait(), timeout=2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, timeout=2)
        assert task.cancelled()
        stream.close.assert_awaited_once()
        client.chat.completions.create.assert_awaited_once()
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "header", [None, "Wed, 21 Oct 2015 07:28:00 GMT", "Wed, 21 Oct 2099 07:28:00 GMT", "5"]
)
async def test_repeated_stream_rate_limits_do_not_replay_or_leak_tools(monkeypatch, header):
    clock = [100.0]
    monkeypatch.setattr("xymphony_providers.groq_llm.monotonic", lambda: clock[0])
    delay = 5 if header == "5" else None

    class RejectedStream(_FakeStream):
        def __init__(self, chunks):
            super().__init__(chunks)
            self.close = AsyncMock()

        async def __anext__(self):
            if self._chunks:
                return await super().__anext__()
            raise RateLimitError(
                message=_SECRET,
                response=SimpleNamespace(
                    status_code=429, request=MagicMock(),
                    headers={} if header is None else {"retry-after": header},
                ),
                body=None,
            )

    streams = [
        RejectedStream([_tool_chunk([_tool_delta('{"proposals":')])]) for _ in range(2)
    ]
    recovered = _FakeStream([_tool_chunk(finish="stop")])
    recovered._chunks[0].choices[0].delta.content = "Recovered."
    client = MagicMock()
    client.chat.completions.create = AsyncMock(side_effect=[*streams, recovered])
    provider = GroqLLMProvider(model="synthetic", api_key=_SECRET, client=client)
    request = _simple_request(tools=(LLMToolDefinition(name="propose_claim_fields"),))

    for attempt in range(2):
        emitted = []
        with pytest.raises(ProviderError) as failure:
            async for chunk in provider.stream(request, cancel=EventCancellationToken()):
                emitted.append(chunk)
        assert failure.value.code == ProviderErrorCode.RATE_LIMIT
        assert failure.value.retryable is True
        assert failure.value.status == 429
        assert failure.value.retry_after_seconds == delay
        assert not any(c.tool_calls for c in emitted)
        assert client.chat.completions.create.await_count == attempt + 1
        streams[attempt].close.assert_awaited_once()
        if delay:
            clock[0] += 2
            with pytest.raises(ProviderError) as blocked:
                _ = [c async for c in provider.stream(request, cancel=EventCancellationToken())]
            assert blocked.value.retry_after_seconds == 3
            assert client.chat.completions.create.await_count == attempt + 1
            clock[0] += 3

    result = [c async for c in provider.stream(request, cancel=EventCancellationToken())]
    assert "".join(c.delta for c in result) == "Recovered."
    assert not any(c.tool_calls for c in result)
    assert client.chat.completions.create.await_count == 3
