"""Grounding proposals traverse retrieval, real runtime validation and events."""

import asyncio
import json
from hashlib import sha256
from uuid import uuid4

import pytest
from tests.unit.runtime.test_observability import Recorder
from tests.unit.runtime.test_rag_retrieval import FakeRetriever, make_context, make_llm_config

from xymphony_contracts.enums import EventType
from xymphony_contracts.intelligence import GroundingPolicy
from xymphony_contracts.llm import LLMToolCall
from xymphony_providers.fake_llm import FakeLLMProvider, FakeLLMResponse
from xymphony_runtime import AgentRuntime, RetrievalResult, RuntimeInput
from xymphony_runtime.execution_control import ExecutionControlError
from xymphony_runtime.grounding import validate_grounded_response
from xymphony_tools import Tool, ToolRegistry

FACT = (
    "ORCHID-FJORD-482; amount 128.75; version v5.9; "
    '2026-10-09T08:15:00Z; name "Aurora"; path C:\\facts'
)


class SourceRepository:
    """Test source store; production renderer is unchanged, no provider policing."""

    def __init__(self, results):
        self.results = results
        self.sources = ()
        self.manifest = None

    def record(self, context, request_id, sources):
        self.sources = sources

    def complete(self, context, turn_id, answer, required, request_id=None):
        from uuid import UUID

        rendered, self.manifest = validate_grounded_response(
            answer, self.sources, {UUID(r.chunk_id): r.content for r in self.results}
        )
        return rendered


def result(content=FACT):
    return RetrievalResult(
        content=content,
        score=0.99,
        document_id=str(uuid4()),
        chunk_id=str(uuid4()),
        generation_id=str(uuid4()),
    )


def proposal(source, text=FACT):
    return json.dumps({"quotes": [{"source_id": source.chunk_id, "text": text}]})


async def execute(sources, responses, **options):
    provider = FakeLLMProvider(
        responses=[
            r if isinstance(r, FakeLLMResponse) else FakeLLMResponse(chunks=[r]) for r in responses
        ]
    )
    repository = SourceRepository(sources)
    retriever = FakeRetriever(results=sources)
    runtime = AgentRuntime(
        make_context(),
        llm_provider=provider,
        llm_config=make_llm_config(),
        retriever=retriever,
        grounding_policy=GroundingPolicy(citations_required=True),
        grounding_repository=repository,
        **options,
    )
    await runtime.start()
    await runtime.handle_input(RuntimeInput.text_input("Return the exact source facts"))
    return runtime, provider, repository, retriever


@pytest.mark.asyncio
async def test_exact_structured_values_and_source_offsets_reach_response():
    source = result()
    runtime, provider, repo, _ = await execute([source], [proposal(source)])
    answers = [e.payload.text for e in runtime.admitted_events if e.type == EventType.LLM_RESPONSE]
    assert answers == [f"{FACT} [source:{source.chunk_id}]"]
    assert len(provider.requests) == 1
    assert repo.manifest.answer_sha256 == sha256(answers[0].encode()).hexdigest()
    support = repo.manifest.quote_support[0]
    assert FACT[support.source_start : support.source_end] == FACT
    assert not any(e.type == EventType.LLM_TOKEN for e in runtime.admitted_events)


@pytest.mark.parametrize(
    "bad",
    [
        "ORCHID‑FJORD‑482",
        "ORCHID-FJORD",
        "128.7",
        "129.75",
        "v5.8",
        "2026-10-09T08:15:01Z",
        "Invented fact",
        "Auror",
        " ",
    ],
)
@pytest.mark.asyncio
async def test_mutated_or_partial_values_cannot_commit_and_repair_is_bounded(bad):
    source = result()
    runtime, provider, _, retriever = await execute([source], [proposal(source, bad)])
    assert len(provider.requests) == 2
    assert retriever.call_count == 1
    assert not any(e.type == EventType.LLM_RESPONSE for e in runtime.admitted_events)
    assert runtime.turns[0].error_code == "knowledge_unavailable"
    assert not provider.requests[1].tools


@pytest.mark.parametrize("kind", ["unicode_hyphen", "missing_citation", "invalid_citation"])
@pytest.mark.asyncio
async def test_recorded_failure_shapes_repair_once_without_loosening_validator(kind):
    source = result()
    first = {
        "unicode_hyphen": f"ORCHID‑FJORD‑482 [source:{source.chunk_id}]",
        "missing_citation": "ORCHID-FJORD-482",
        "invalid_citation": "ORCHID-FJORD-482 [source:made-up]",
    }[kind]
    runtime, provider, _, retriever = await execute(
        [source], [first, proposal(source, "ORCHID-FJORD-482")]
    )
    answers = [e.payload.text for e in runtime.admitted_events if e.type == EventType.LLM_RESPONSE]
    assert answers == [f"ORCHID-FJORD-482 [source:{source.chunk_id}]"]
    assert len(provider.requests) == 2 and retriever.call_count == 1
    assert provider.requests[0].model == provider.requests[1].model
    assert len(runtime.turns) == 1


@pytest.mark.asyncio
async def test_quote_must_resolve_to_the_selected_chunk_not_another_chunk():
    first, second = result("Alpha-123"), result("Beta-456")
    runtime, provider, _, _ = await execute([first, second], [proposal(first, "Beta-456")])
    assert len(provider.requests) == 2
    assert not any(e.type == EventType.LLM_RESPONSE for e in runtime.admitted_events)
    runtime, _, repo, _ = await execute([first, second], [proposal(second, "Beta-456")])
    assert str(repo.manifest.citations[0].source_id) == second.chunk_id
    assert any(e.type == EventType.LLM_RESPONSE for e in runtime.admitted_events)


@pytest.mark.asyncio
async def test_required_empty_retrieval_fails_before_provider_request():
    runtime, provider, _, _ = await execute([], ["unsupported"])
    assert provider.requests == []
    assert runtime.turns[0].error_code == "knowledge_unavailable"


class ModelBudget:
    def __init__(self, limit=2, expired=False):
        self.limit = limit
        self.expired = expired
        self.reservations = []
        self.settlements = []
        self.turn = None

    def begin(self, turn_id):
        self.turn = turn_id

    def reserve_model(self, turn_id, request_id, input_estimate, output_reserve):
        assert turn_id == self.turn
        if len(self.reservations) >= self.limit:
            raise ExecutionControlError("model_calls budget exceeded")
        if self.expired and self.reservations:
            raise ExecutionControlError("Execution deadline exceeded")
        self.reservations.append((turn_id, request_id))
        return 10.0

    def settle_model(self, turn_id, request_id, output_estimate, completed):
        self.settlements.append((turn_id, request_id, completed))


@pytest.mark.asyncio
async def test_repair_has_same_execution_two_distinct_budgeted_requests_and_trace():
    source = result()
    control, recorder = ModelBudget(), Recorder()
    runtime, provider, _, _ = await execute(
        [source],
        ["missing citation", proposal(source)],
        execution_control=control,
        operation_recorder=recorder,
    )
    assert len(provider.requests) == len(control.reservations) == len(control.settlements) == 2
    assert {r[0] for r in control.reservations} == {runtime.turns[0].id}
    assert len({r[1] for r in control.reservations}) == 2
    repairs = [r for r in recorder.items if r.kind == "grounding.repair"]
    assert len(repairs) == 1
    assert repairs[0].turn_id == runtime.turns[0].id
    assert repairs[0].attributes == {"attempt": 1, "reason": "invalid_or_missing_citation"}
    assert FACT not in str(recorder.items)


@pytest.mark.parametrize("control", [ModelBudget(limit=1), ModelBudget(expired=True)])
@pytest.mark.asyncio
async def test_budget_or_expired_execution_blocks_repair_before_second_dispatch(control):
    source = result()
    runtime, provider, _, _ = await execute(
        [source],
        ["missing citation", proposal(source)],
        execution_control=control,
    )
    assert len(provider.requests) == 1
    assert runtime.turns[0].error_code == "execution_control_rejected"
    assert not any(e.type == EventType.LLM_RESPONSE for e in runtime.admitted_events)


@pytest.mark.parametrize("repair_tool_call", [False, True])
@pytest.mark.asyncio
async def test_grounding_repair_does_not_reexecute_a_completed_tool(repair_tool_call):
    calls = []
    registry = ToolRegistry()

    def action():
        calls.append("executed")
        return {"amount": 128.75}

    registry.register(
        Tool(
            name="lookup",
            description="Lookup a value",
            parameters={"type": "object", "properties": {}},
            handler=action,
        )
    )
    source = result()
    runtime, provider, _, retriever = await execute(
        [source],
        [
            FakeLLMResponse(
                tool_calls=(LLMToolCall(id="lookup-once", name="lookup", arguments="{}"),)
            ),
            "missing citation",
            (
                FakeLLMResponse(
                    tool_calls=(LLMToolCall(id="forbidden-repeat", name="lookup", arguments="{}"),)
                )
                if repair_tool_call
                else proposal(source)
            ),
        ],
        tool_registry=registry,
    )
    assert calls == ["executed"]
    assert len(provider.requests) == 3
    assert not provider.requests[-1].tools
    assert retriever.call_count == 1
    assert (
        any(e.type == EventType.LLM_RESPONSE for e in runtime.admitted_events)
        is not repair_tool_call
    )


@pytest.mark.asyncio
async def test_cancel_during_regeneration_does_not_admit_or_persist_an_answer():
    source = result()
    entered = asyncio.Event()

    class DelayedRepair(FakeLLMProvider):
        async def stream(self, request, *, cancel):
            if self.requests:
                entered.set()
            async for chunk in super().stream(request, cancel=cancel):
                yield chunk

    llm = DelayedRepair(
        responses=[
            FakeLLMResponse(chunks=["missing citation"]),
            FakeLLMResponse(chunks=[proposal(source)], delay_seconds=1),
        ]
    )
    from xymphony_runtime import InMemoryConversationRepository

    conversation = InMemoryConversationRepository()
    context = make_context()
    runtime = AgentRuntime(
        context,
        llm_provider=llm,
        llm_config=make_llm_config(),
        retriever=FakeRetriever(results=[source]),
        grounding_policy=GroundingPolicy(citations_required=True),
        grounding_repository=SourceRepository([source]),
        conversation_repository=conversation,
    )
    await runtime.start()
    task = asyncio.create_task(runtime.handle_input(RuntimeInput.text_input("Exact identifier?")))
    await asyncio.wait_for(entered.wait(), timeout=2)
    await runtime.handle_input(RuntimeInput.cancel_turn())
    await task
    assert len(llm.requests) == 2
    assert not any(e.type == EventType.LLM_RESPONSE for e in runtime.admitted_events)
    assert not conversation.list_messages(
        context.session_id, organization_id=context.organization_id
    )
