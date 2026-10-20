"""GPT-OSS on Groq: actual adapter/SDK contracts with offline streamed responses."""

import json
from unittest.mock import AsyncMock, MagicMock

import pytest
from openai.types.chat import ChatCompletionChunk

from tests.helpers import make_agent_version as make_version
from tests.unit.providers.test_groq_llm import _FakeStream
from xymphony_api.claims.contracts import ProposalBatch
from xymphony_api.errors import ConflictError
from xymphony_api.model_capabilities import validate_strategy
from xymphony_contracts.intelligence import IntelligencePolicy, ModelStrategy
from xymphony_contracts.llm import LLMMessage, LLMRequest, LLMRole, LLMToolDefinition
from xymphony_contracts.providers import LLMBinding
from xymphony_providers.groq_llm import GroqLLMProvider
from xymphony_providers.registry import create_llm_provider
from xymphony_runtime.cancellation import EventCancellationToken

MODEL = "openai/gpt-oss-20b"


def chunk(delta, finish=None):
    return ChatCompletionChunk.model_validate(
        {
            "id": "offline",
            "created": 0,
            "object": "chat.completion.chunk",
            "model": MODEL,
            "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
        }
    )


def test_model_namespace_does_not_select_openai_provider(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "offline-key")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    provider = create_llm_provider("groq", model=MODEL)
    assert isinstance(provider, GroqLLMProvider)
    assert str(provider._client.base_url).startswith("https://api.groq.com/")


def test_primary_strategy_must_also_be_switched():
    groq = LLMBinding(provider_key="groq", model=MODEL)
    old = LLMBinding(provider_key="openai", model="gpt-4o-mini")
    version = make_version(
        llm=groq, intelligence=IntelligencePolicy(models=ModelStrategy(primary=old))
    )
    assert version.response_llm() == old
    updated = version.model_copy(
        update={
            "intelligence": IntelligencePolicy(
                models=ModelStrategy(primary=groq, required_capabilities=("tools", "streaming")),
            )
        }
    )
    assert updated.response_llm() == groq
    assert validate_strategy(updated)[0].model == MODEL


def test_strict_structured_outputs_fail_closed_for_streaming_adapter():
    version = make_version(
        llm=LLMBinding(provider_key="groq", model=MODEL),
        intelligence=IntelligencePolicy(
            models=ModelStrategy(
                required_capabilities=("structured_output",),
            )
        ),
    )
    with pytest.raises(ConflictError) as error:
        validate_strategy(version)
    assert error.value.code == "capability_unsupported"


@pytest.mark.asyncio
async def test_streamed_claim_tool_roundtrip_preserves_arguments_and_call_id():
    payload = '{"proposals":[{"field_id":"incidentLocation","value":"Synthetic Test Street"}]}'
    client = MagicMock()
    client.chat.completions.create = AsyncMock(
        side_effect=[
            _FakeStream(
                [
                    chunk(
                        {
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "id": "claim-call-1",
                                    "type": "function",
                                    "function": {
                                        "name": "propose_claim_fields",
                                        "arguments": payload[:30],
                                    },
                                }
                            ]
                        }
                    ),
                    chunk({"tool_calls": [{"index": 0, "function": {"arguments": payload[30:]}}]}),
                    chunk({}, "tool_calls"),
                ]
            ),
            _FakeStream([chunk({"content": "I saved the location."}, "stop")]),
        ]
    )
    provider = GroqLLMProvider(model=MODEL, api_key="offline-key", client=client)
    request = LLMRequest(
        provider_key="groq",
        model=MODEL,
        messages=(LLMMessage(role=LLMRole.USER, content="Synthetic Test Street"),),
        tools=(
            LLMToolDefinition(
                name="propose_claim_fields",
                description="Propose facts",
                parameters=ProposalBatch.model_json_schema(),
            ),
        ),
    )
    result = [c async for c in provider.stream(request, cancel=EventCancellationToken())]
    call = result[-1].tool_calls[0]
    validated = ProposalBatch.model_validate_json(call.arguments)
    assert validated.proposals[0].field_id == "incidentLocation"
    assert call.id == "claim-call-1" and call.name == "propose_claim_fields"
    second = request.model_copy(
        update={
            "messages": request.messages
            + (
                LLMMessage(role=LLMRole.ASSISTANT, tool_calls=(call,)),
                LLMMessage(
                    role=LLMRole.TOOL, tool_call_id=call.id, content=json.dumps({"saved": True})
                ),
            )
        }
    )
    final = [c async for c in provider.stream(second, cancel=EventCancellationToken())]
    assert final[-1].delta == "I saved the location."
    sent = client.chat.completions.create.call_args_list[1].kwargs
    assert sent["model"] == MODEL and sent["stream"] is True
    assert sent["messages"][-2]["tool_calls"][0]["id"] == call.id
    assert sent["messages"][-1]["tool_call_id"] == call.id
    assert "response_format" not in sent


def test_malformed_claim_tool_payload_cannot_pass_contract():
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        ProposalBatch.model_validate_json('{"proposals":[{"field_id":"incidentDate","value":{}}]}')
