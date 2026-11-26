"""Stage 1: real claim persistence + simulated AgentRuntime; no provider calls."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from threading import Event
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker
from tests.helpers import llm_binding, stt_binding, tts_binding
from tests.unit.runtime.pipeline_helpers import pipeline_llm_config

from xymphony_api.claims.access_models import CustomerAttestationRow
from xymphony_api.claims.contracts import AttemptCreate, FieldUpdate, ProposalBatch, Registration
from xymphony_api.claims.models import ClaimOperationRow, ClaimSessionRow
from xymphony_api.claims.runtime_adapter import (
    RuntimeClaimAdapter,
    customer_browser_tool_bindings,
    register_claim_tool,
)
from xymphony_api.claims.service import ClaimService
from xymphony_api.errors import AppError
from xymphony_api.models import AgentRow, AgentVersionRow, MembershipRow, SessionRow, TurnReceiptRow
from xymphony_api.persistence.scoped import ScopedConversationRepository
from xymphony_api.turn_receipts import PostgresTurnBoundary
from xymphony_contracts import AgentToolBinding
from xymphony_contracts.intelligence import ExecutionPolicy, ToolCapabilityPolicy
from xymphony_contracts.llm import LLMToolCall
from xymphony_providers.fake_llm import FakeLLMProvider, FakeLLMResponse
from xymphony_runtime import AgentRuntime, RuntimeContext, RuntimeInput
from xymphony_runtime.cancellation import EventCancellationToken
from xymphony_tools import ToolRegistry
from xymphony_tools.domain import ToolExecutionContext
from xymphony_tools.errors import ToolExecutionFailure


@pytest.fixture
def bound(test_engine, identity):
    actor, project = identity
    factory = sessionmaker(test_engine, expire_on_commit=False)
    with factory.begin() as sql:
        service = ClaimService(sql, project, actor)
        registered = service.register(
            Registration(
                requester_name="Fictional Claimant",
                contact_phone="+14155550128",
                assistance_mode="immediate",
            ),
            uuid4().hex,
        )
        claim = registered.snapshot.claim
        agent = AgentRow(
            id=uuid4(), organization_id=claim.organization_id, project_id=project, name="Intake"
        )
        sql.add(agent)
        sql.flush()
        version = AgentVersionRow(
            id=uuid4(),
            organization_id=claim.organization_id,
            project_id=project,
            agent_id=agent.id,
            version_n=1,
            status="published",
            published_at=datetime.now(UTC),
            instructions="Collect answers",
            llm=llm_binding().model_dump(mode="json"),
            stt=stt_binding().model_dump(mode="json"),
            tts=tts_binding().model_dump(mode="json"),
            config_hash="a" * 64,
            tools=[{"tool_name": "propose_claim_fields", "enabled": True}],
        )
        sql.add(version)
        sql.flush()
        runtime = SessionRow(
            id=uuid4(),
            organization_id=claim.organization_id,
            project_id=project,
            agent_id=agent.id,
            agent_version_id=version.id,
            config_hash=version.config_hash,
            status="active",
            channel="playground",
        )
        sql.add(runtime)
        sql.flush()
        result = service.create_attempt(
            claim.claim_id,
            AttemptCreate(
                expected_claim_revision=claim.revision,
                runtime_session_id=runtime.id,
            ),
            uuid4().hex,
        )
    adapter = RuntimeClaimAdapter(factory, project, runtime.id)
    return factory, actor, project, result.snapshot.claim.claim_id, runtime, adapter


async def admitted(bound):
    factory, _, project, _, runtime, adapter = bound
    turn = uuid4()
    boundary = PostgresTurnBoundary(factory, session_id=runtime.id, project_id=project)
    boundary.begin(turn)
    boundary.running(turn, "At Fictional Oak Street. Estimated damage 125.50")
    await adapter.context(turn)
    context = ToolExecutionContext(
        session_id=str(runtime.id), project_id=str(project), turn_id=str(turn), tool_call_id="call1"
    )
    return turn, boundary, context


def answers():
    return [
        {"field_id": "incidentLocation", "value": "Fictional Oak Street"},
        {"field_id": "estimatedDamageAmount", "value": "125.50"},
    ]


@pytest.mark.asyncio
async def test_atomic_batch_receipt_replay_and_canonical_reload(bound):
    factory, actor, project, claim, runtime, adapter = bound
    turn, _, context = await admitted(bound)
    first = await adapter.propose(answers(), context=context, cancel=EventCancellationToken())
    again = await adapter.propose(
        answers(),
        context=context.model_copy(update={"tool_call_id": "regenerated-id"}),
        cancel=EventCancellationToken(),
    )
    assert first == again
    assert first["form_revision"] == 2
    for key in ("incidentLocation", "estimatedDamageAmount"):
        assert first["fields"][key]["status"] == "awaiting_confirmation"
        assert first["fields"][key]["confirmation"] is None
    with factory.begin() as sql:
        rows = sql.scalars(
            select(ClaimOperationRow).where(
                ClaimOperationRow.claim_id == claim, ClaimOperationRow.action == "runtime_proposed"
            )
        ).all()
        assert len(rows) == 1 and rows[0].actor_id is None
        assert sql.scalar(
            select(CustomerAttestationRow.id).where(CustomerAttestationRow.claim_id == claim)
        ) is None
        change = rows[0].result["operation"]["change"]
        assert change["actor_kind"] == "runtime" and change["turn_id"] == str(turn)
        assert change["runtime_session_id"] == str(runtime.id)
        snapshot = ClaimService(sql, project, actor).get(claim)
        assert snapshot.form.form_revision == 2
        assert not snapshot.form.progress.ready_for_review
    with pytest.raises(ToolExecutionFailure, match="claim_idempotency_conflict"):
        await adapter.propose([answers()[0]], context=context, cancel=EventCancellationToken())


def test_browser_runtime_hides_telephone_assistance_without_changing_telephone_bindings(bound):
    factory, _, project, _, runtime, _ = bound
    bindings = (
        AgentToolBinding(tool_name="propose_claim_fields"),
        AgentToolBinding(tool_name="request_human_assistance"),
    )
    browser = RuntimeClaimAdapter(factory, project, runtime.id, customer_session_id=uuid4())
    catalog = ToolRegistry()
    register_claim_tool(catalog, browser)
    assert catalog.has("propose_claim_fields")
    assert not catalog.has("request_human_assistance")
    assert tuple(binding.tool_name for binding in customer_browser_tool_bindings(
        bindings, customer_browser=True
    )) == ("propose_claim_fields",)
    assert customer_browser_tool_bindings(bindings, customer_browser=False) == bindings

    telephone_catalog = ToolRegistry()
    register_claim_tool(telephone_catalog)
    assert telephone_catalog.has("request_human_assistance")


@pytest.mark.parametrize(
    "proposals",
    [
        [{"field_id": "inventedField", "value": "x"}],
        [answers()[0], {"field_id": "estimatedDamageAmount", "value": "not money"}],
        [{"field_id": "policyNumber", "value": "staff-only"}],
        [{"field_id": "incidentLocation", "value": "x", "status": "confirmed"}],
        [answers()[0], answers()[0]],
    ],
)
@pytest.mark.asyncio
async def test_invalid_or_duplicate_output_is_atomic(bound, proposals):
    factory, actor, project, claim, _, adapter = bound
    _, _, context = await admitted(bound)
    with pytest.raises((ToolExecutionFailure, ValidationError)):
        await adapter.propose(proposals, context=context, cancel=EventCancellationToken())
    with factory.begin() as sql:
        snapshot = ClaimService(sql, project, actor).get(claim)
        assert snapshot.form.form_revision == 1
        assert snapshot.form.fields["incidentLocation"].value is None


@pytest.mark.asyncio
async def test_correction_after_context_load_wins(bound):
    factory, actor, project, claim, _, adapter = bound
    _, _, context = await admitted(bound)
    with factory.begin() as sql:
        ClaimService(sql, project, actor).mutate_field(
            claim,
            "incidentLocation",
            FieldUpdate(
                expected_form_revision=1,
                expected_field_revision=1,
                action="corrected",
                value="Newer operator correction",
            ),
            uuid4().hex,
            "corrected",
        )
    with pytest.raises(ToolExecutionFailure, match="claim_revision_conflict"):
        await adapter.propose(answers(), context=context, cancel=EventCancellationToken())
    with factory.begin() as sql:
        assert (
            ClaimService(sql, project, actor).get(claim).form.fields["incidentLocation"].value
            == "Newer operator correction"
        )


async def test_current_manual_correction_survives_a_later_turn_with_fresh_revision(bound):
    factory, actor, project, claim, _, adapter = bound
    with factory.begin() as sql:
        ClaimService(sql, project, actor).mutate_field(
            claim,
            "incidentLocation",
            FieldUpdate(
                expected_form_revision=1,
                expected_field_revision=1,
                action="corrected",
                value="Manual corrected location",
            ),
            uuid4().hex,
            "corrected",
        )
    _, _, context = await admitted(bound)
    result = await adapter.propose(
        [
            {"field_id": "incidentLocation", "value": "Stale model suggestion"},
            {"field_id": "incidentDescription", "value": "Fictional rear bumper damage"},
        ],
        context=context,
        cancel=EventCancellationToken(),
    )
    assert result["fields"]["incidentLocation"]["value"] == "Manual corrected location"
    with factory() as sql:
        snapshot = ClaimService(sql, project, actor).get(claim)
        assert snapshot.form.fields["incidentLocation"].value == "Manual corrected location"
        assert snapshot.form.fields["incidentDescription"].value == "Fictional rear bumper damage"
        assert snapshot.form.form_revision == 3


async def test_failed_provider_receipt_preserves_reason_without_enabling_replay(bound):
    factory, _, project, _, row, _ = bound
    boundary = PostgresTurnBoundary(factory, session_id=row.id, project_id=project)
    turn = uuid4()
    boundary.begin(turn)
    boundary.running(turn, "Synthetic input")
    boundary.finish_failure(turn, cancelled=False, error_code="llm_output_limit")
    with factory() as sql:
        receipt = sql.get(TurnReceiptRow, turn)
        assert receipt.status == "uncertain"
        assert receipt.error_category == "llm_output_limit"
        assert receipt.response is None


@pytest.mark.asyncio
async def test_interruption_before_write_blocks_and_after_commit_preserves(bound):
    factory, actor, project, claim, _, adapter = bound
    turn, boundary, context = await admitted(bound)
    cancelled = EventCancellationToken()
    cancelled.cancel()
    with pytest.raises(ToolExecutionFailure, match="claim_turn_interrupted"):
        await adapter.propose(answers(), context=context, cancel=cancelled)
    await adapter.propose(answers(), context=context, cancel=EventCancellationToken())
    boundary.finish_failure(turn, cancelled=True)
    with pytest.raises(ToolExecutionFailure, match="claim_turn_unavailable"):
        await adapter.propose(answers(), context=context, cancel=EventCancellationToken())
    with factory.begin() as sql:
        assert ClaimService(sql, project, actor).get(claim).form.form_revision == 2


@pytest.mark.parametrize("failure", ["expired", "ended", "unapproved", "revoked", "attempt_ended"])
@pytest.mark.asyncio
async def test_authority_rechecked_at_write(bound, failure):
    factory, actor, _, claim, runtime, adapter = bound
    turn, _, context = await admitted(bound)
    with factory.begin() as sql:
        if failure == "expired":
            sql.get(TurnReceiptRow, turn).lease_expires_at = datetime.now(UTC) - timedelta(
                seconds=1
            )
        elif failure == "ended":
            sql.get(SessionRow, runtime.id).status = "completed"
        elif failure == "unapproved":
            sql.get(AgentVersionRow, runtime.agent_version_id).tools = []
        elif failure == "revoked":
            sql.scalar(select(MembershipRow).where(MembershipRow.user_id == actor)).role = "viewer"
        else:
            sql.scalar(
                select(ClaimSessionRow).where(ClaimSessionRow.claim_id == claim)
            ).status = "disconnected"
    with pytest.raises(ToolExecutionFailure):
        await adapter.propose(answers(), context=context, cancel=EventCancellationToken())


@pytest.mark.asyncio
async def test_cross_project_and_unbound_session_rejected(bound):
    factory, _, project, _, runtime, adapter = bound
    turn, _, context = await admitted(bound)
    wrong = RuntimeClaimAdapter(factory, uuid4(), runtime.id)
    with pytest.raises(AppError):
        await wrong.context(turn)
    with pytest.raises(ValueError, match="scope mismatch"):
        await adapter.propose(
            answers(),
            context=context.model_copy(update={"session_id": str(uuid4())}),
            cancel=EventCancellationToken(),
        )
    with factory.begin() as sql:
        sql.scalar(
            select(ClaimSessionRow).where(ClaimSessionRow.runtime_session_id == runtime.id)
        ).runtime_session_id = None
    with pytest.raises(AppError, match="No active claim attempt"):
        await RuntimeClaimAdapter(factory, project, runtime.id).context(turn)


@pytest.mark.asyncio
async def test_simulated_conversation_runs_real_runtime_tool_and_persists(bound):
    factory, actor, project, claim, row, adapter = bound
    provider = FakeLLMProvider(
        responses=[
            FakeLLMResponse(
                tool_calls=(
                    LLMToolCall(
                        id="proposal1",
                        name="propose_claim_fields",
                        arguments=json.dumps({"proposals": answers()}),
                    ),
                )
            ),
            FakeLLMResponse(chunks=["I saved those answers for operator review."]),
            FakeLLMResponse(chunks=["The location is Fictional Oak Street."]),
        ]
    )
    catalog = ToolRegistry()
    register_claim_tool(catalog, adapter)
    boundary = PostgresTurnBoundary(factory, session_id=row.id, project_id=project)
    runtime = AgentRuntime(
        RuntimeContext(
            session_id=row.id,
            organization_id=row.organization_id,
            project_id=project,
            agent_id=row.agent_id,
            agent_version_id=row.agent_version_id,
            config_hash=row.config_hash,
        ),
        llm_provider=provider,
        llm_config=pipeline_llm_config(),
        tool_registry=catalog,
        domain_context=adapter.context,
        turn_boundary=boundary,
        conversation_repository=ScopedConversationRepository(factory, complete=boundary.complete),
    )
    await runtime.start()
    await runtime.handle_input(RuntimeInput.text_input("At Fictional Oak Street. Damage is 125.50"))
    await runtime.handle_input(RuntimeInput.text_input("Where did I say it happened?"))
    with factory.begin() as sql:
        from xymphony_api.models import ConversationMessageRow

        messages = sql.scalars(
            select(ConversationMessageRow).where(ConversationMessageRow.session_id == row.id)
        ).all()
        assert len(messages) == 4
        assert (
            ClaimService(sql, project, actor).get(claim).form.fields["incidentLocation"].value
            == "Fictional Oak Street"
        )
    assert any(
        "form_revision" in m.content and '"form_revision": 2' in m.content
        for m in provider.requests[-1].messages
    )
    assert len(provider.requests) == 3
    await runtime.stop()


@pytest.mark.asyncio
async def test_incident_date_tool_turn_persists_canonical_unconfirmed_value(bound):
    factory, actor, project, claim, row, adapter = bound
    provider = FakeLLMProvider(
        responses=[
            FakeLLMResponse(
                tool_calls=(
                    LLMToolCall(
                        id="location-proposal-1",
                        name="propose_claim_fields",
                        arguments=json.dumps(
                            {
                                "proposals": [
                                    {
                                        "field_id": "incidentLocation",
                                        "value": "Synthetic Orchard Road",
                                    }
                                ]
                            }
                        ),
                    ),
                )
            ),
            FakeLLMResponse(
                chunks=["I recorded the location for review. What date did it happen?"]
            ),
            FakeLLMResponse(
                tool_calls=(
                    LLMToolCall(
                        id="date-proposal-2",
                        name="propose_claim_fields",
                        arguments=json.dumps(
                            {"proposals": [{"field_id": "incidentDate", "value": "2026-11-20"}]}
                        ),
                    ),
                )
            ),
            FakeLLMResponse(chunks=["I recorded that date for review; it is not confirmed."]),
        ]
    )
    catalog = ToolRegistry()
    register_claim_tool(catalog, adapter)
    boundary = PostgresTurnBoundary(factory, session_id=row.id, project_id=project)
    policy = ExecutionPolicy(
        tools=(ToolCapabilityPolicy(tool_name="propose_claim_fields", risk="write"),)
    )
    runtime = AgentRuntime(
        RuntimeContext(
            session_id=row.id,
            organization_id=row.organization_id,
            project_id=project,
            agent_id=row.agent_id,
            agent_version_id=row.agent_version_id,
            config_hash=row.config_hash,
        ),
        llm_provider=provider,
        llm_config=pipeline_llm_config(),
        tool_registry=catalog,
        execution_policy=policy,
        domain_context=adapter.context,
        turn_boundary=boundary,
        conversation_repository=ScopedConversationRepository(factory, complete=boundary.complete),
    )
    await runtime.start()
    await runtime.handle_input(RuntimeInput.text_input("It happened on Synthetic Orchard Road."))
    await runtime.handle_input(RuntimeInput.text_input("It was 20th November 2026."))
    with factory.begin() as sql:
        snapshot = ClaimService(sql, project, actor).get(claim)
        date_state = snapshot.form.fields["incidentDate"]
        location_state = snapshot.form.fields["incidentLocation"]
        assert date_state.value == "2026-11-20"
        assert date_state.status == "awaiting_confirmation" and date_state.confirmation is None
        assert location_state.value == "Synthetic Orchard Road"
        assert (
            location_state.status == "awaiting_confirmation"
            and location_state.confirmation is None
        )
        assert snapshot.form.form_revision == 3
        assert snapshot.claim.status == "registered"
    assert len(provider.requests) == 4
    assert provider.requests[0].tools[0].name == "propose_claim_fields"
    assert provider.requests[2].tools[0].name == "propose_claim_fields"
    assert provider.requests[-1].messages[-1].role.value == "tool"
    await runtime.stop()


@pytest.mark.asyncio
async def test_voice_tool_cannot_propose_staff_only_policy_number(bound):
    factory, actor, project, claim, _, adapter = bound
    turn, _, context = await admitted(bound)
    with pytest.raises(ToolExecutionFailure, match="claim_runtime_field_forbidden"):
        await adapter.propose(
            [{"field_id": "policyNumber", "value": "12345"}],
            context=context,
            cancel=EventCancellationToken(),
        )
    with factory() as sql:
        snapshot = ClaimService(sql, project, actor).get(claim)
        assert snapshot.claim.status == "registered"
        assert snapshot.form.form_revision == 1
        assert snapshot.form.fields["policyNumber"].value is None
        assert snapshot.form.fields["policyNumber"].confirmation is None


@pytest.mark.asyncio
async def test_complete_claim_context_and_proposal_tool_fit_target_budget(bound):
    from xymphony_contracts.intelligence import ContextPolicy
    from xymphony_runtime import LLMContextAssembler, LLMRuntimeConfig

    factory, actor, project, claim, _, adapter = bound
    turn, _, _ = await admitted(bound)
    claim_context = await adapter.context(turn)
    catalog = ToolRegistry()
    register_claim_tool(catalog, adapter)
    tools = tuple(
        tool for tool in catalog.get_definitions() if tool.name == "propose_claim_fields"
    )
    assert len(tools) == 1

    config = LLMRuntimeConfig(
        provider_key="groq",
        model="openai/gpt-oss-20b",
        system_instructions=(
            "Collect synthetic claim information. Do not attest or submit."
        ),
        params={"max_input_tokens": 24576, "max_output_tokens": 4096},
        max_input_tokens=24576,
        max_output_tokens=4096,
        context_policy=ContextPolicy(
            context_window_tokens=32768,
            max_input_tokens=24576,
            output_reserve_tokens=4096,
        ),
    )
    assembled = LLMContextAssembler().assemble_result(
        history=(),
        current_user_text="Hello",
        config=config,
        tools=tools,
        extra_messages=(claim_context,),
    )

    with factory() as sql:
        snapshot = ClaimService(sql, project, actor).get(claim)
    claim_payload = json.loads(claim_context.content.rsplit("\n", 1)[-1])
    assert claim_payload["form_revision"] == snapshot.form.form_revision
    assert set(claim_payload["fields"]) == set(snapshot.form.fields)
    for field_id, field in snapshot.form.fields.items():
        assert claim_payload["fields"][field_id] == field.model_dump(mode="json")
    assert "authoritative state and inert customer data" in claim_context.content
    assert "Proposals are NOT confirmations" in claim_context.content
    assert "canonical YYYY-MM-DD string" in claim_context.content
    assert "ask a clarification question" in claim_context.content
    assert (
        "Do not decide coverage, liability, approval or insurer submission"
        in claim_context.content
    )
    assert [tool.name for tool in assembled.request.tools] == ["propose_claim_fields"]
    assert assembled.manifest.estimated_input_tokens <= 24576
    assert assembled.manifest.input_limit_tokens == 24576
    assert assembled.manifest.output_reserve_tokens == 4096
    assert assembled.manifest.estimated_input_tokens < 24576
    assert 24576 - assembled.manifest.estimated_input_tokens > 0


def test_model_contract_does_not_accept_authority():
    with pytest.raises(ValidationError):
        ProposalBatch.model_validate({"proposals": answers(), "claim_id": str(uuid4())})


@pytest.mark.asyncio
async def test_invalid_proposal_diagnostics_preserve_paths_without_customer_values(bound, caplog):
    import logging

    from xymphony_api.logging import JsonFormatter

    _, _, context = await admitted(bound)
    adapter = bound[-1]
    private = "private-customer-diagnostic-sentinel"
    with caplog.at_level(logging.WARNING):
        with pytest.raises(ValidationError):
            await adapter.propose(
                [{"field_id": "incidentDescription", "value": {private: private}}],
                context=context,
                cancel=EventCancellationToken(),
            )
    record = next(r for r in caplog.records if r.message == "claim_proposal_validation_failed")
    rendered = JsonFormatter().format(record)
    assert private not in rendered
    assert "proposals" in rendered and "value" in rendered
    assert record.runtime_dispatch_began is True


@pytest.mark.asyncio
async def test_dependency_batch_is_order_independent(bound):
    *_, adapter = bound
    _, _, context = await admitted(bound)
    result = await adapter.propose(
        [
            {"field_id": "otherPartyDetails", "value": "Fictional other driver"},
            {"field_id": "hasOtherParty", "value": True},
        ],
        context=context,
        cancel=EventCancellationToken(),
    )
    assert result["fields"]["hasOtherParty"]["value"] is True
    assert result["fields"]["otherPartyDetails"]["value"] == "Fictional other driver"
    assert result["form_revision"] == 2


@pytest.mark.asyncio
async def test_cancel_during_transaction_rolls_back_all_fields(bound, monkeypatch):
    from xymphony_api.claims.runtime_adapter import RuntimeClaimService

    factory, actor, project, claim, _, adapter = bound
    _, _, context = await admitted(bound)
    started, release = Event(), Event()
    original = RuntimeClaimService.propose_batch

    def blocked(self, *args, **kwargs):
        result = original(self, *args, **kwargs)
        started.set()
        assert release.wait(3)
        return result

    monkeypatch.setattr(RuntimeClaimService, "propose_batch", blocked)
    token = EventCancellationToken()
    task = asyncio.create_task(adapter.propose(answers(), context=context, cancel=token))
    try:
        assert await asyncio.to_thread(started.wait, 3)
        token.cancel()
    finally:
        release.set()
    with pytest.raises(ToolExecutionFailure, match="claim_turn_interrupted"):
        await task
    with factory.begin() as sql:
        assert ClaimService(sql, project, actor).get(claim).form.form_revision == 1
        assert not sql.scalar(
            select(ClaimOperationRow.id).where(
                ClaimOperationRow.claim_id == claim, ClaimOperationRow.action == "runtime_proposed"
            )
        )


@pytest.mark.asyncio
async def test_voice_worker_generation_is_fenced_at_write(bound):
    from xymphony_api.models import WorkerAssignmentRow
    from xymphony_api.worker_coordination import WorkerCoordinator

    factory, _, project, _, runtime, _ = bound
    coordinator = WorkerCoordinator(factory)
    worker = coordinator.register(
        organization_id=runtime.organization_id, project_id=project, identity="claims-test"
    )
    assert coordinator.claim(worker, runtime.id)
    generation = coordinator.generation(worker, runtime.id)

    def guard(sql):
        coordinator.assert_owner(sql, worker, runtime.id, generation)

    adapter = RuntimeClaimAdapter(factory, project, runtime.id, guard)
    with factory.begin() as sql:
        sql.get(SessionRow, runtime.id).livekit_room = "isolated-claims-test-room"
    turn = uuid4()
    boundary = PostgresTurnBoundary(factory, session_id=runtime.id, project_id=project, guard=guard)
    boundary.begin(turn)
    boundary.running(turn, "Customer answer")
    await adapter.context(turn)
    with factory.begin() as sql:
        sql.get(WorkerAssignmentRow, runtime.id).generation += 1
    with pytest.raises(RuntimeError, match="ownership lost"):
        await adapter.propose(
            answers(),
            context=ToolExecutionContext(
                session_id=str(runtime.id), project_id=str(project), turn_id=str(turn)
            ),
            cancel=EventCancellationToken(),
        )
    with pytest.raises(AppError, match="fenced worker"):
        await RuntimeClaimAdapter(factory, project, runtime.id).context(turn)


@pytest.mark.asyncio
async def test_concurrent_operator_correction_commits_before_proposal(bound):
    factory, actor, project, claim, _, adapter = bound
    _, _, context = await admitted(bound)
    started, release = Event(), Event()

    def correct():
        with factory.begin() as sql:
            ClaimService(sql, project, actor).mutate_field(
                claim,
                "incidentLocation",
                FieldUpdate(
                    expected_form_revision=1,
                    expected_field_revision=1,
                    action="corrected",
                    value="Concurrent correction",
                ),
                uuid4().hex,
                "corrected",
            )
            started.set()
            assert release.wait(3)

    correcting = asyncio.create_task(asyncio.to_thread(correct))
    try:
        assert await asyncio.to_thread(started.wait, 3)
        proposing = asyncio.create_task(
            adapter.propose(answers(), context=context, cancel=EventCancellationToken())
        )
    finally:
        release.set()
    await correcting
    with pytest.raises(ToolExecutionFailure, match="claim_revision_conflict"):
        await proposing
    with factory.begin() as sql:
        snapshot = ClaimService(sql, project, actor).get(claim)
        assert snapshot.form.fields["incidentLocation"].value == "Concurrent correction"
        assert snapshot.form.fields["estimatedDamageAmount"].value is None


@pytest.mark.asyncio
async def test_production_text_composition_uses_claim_binding(bound, test_settings, monkeypatch):
    from xymphony_api import text_turn

    factory, actor, project, claim, row, _ = bound
    provider = FakeLLMProvider(
        responses=[
            FakeLLMResponse(
                tool_calls=(
                    LLMToolCall(
                        id="text-proposal",
                        name="propose_claim_fields",
                        arguments=json.dumps({"proposals": answers()}),
                    ),
                )
            ),
            FakeLLMResponse(chunks=["Saved for operator review."]),
        ]
    )
    monkeypatch.setattr(text_turn, "get_settings", lambda: test_settings)
    monkeypatch.setattr(text_turn, "get_session_factory", lambda _: factory)
    monkeypatch.setattr(text_turn, "create_llm_provider", lambda *a, **kw: provider)
    with factory() as sql:
        response = await text_turn.run_text_turn(
            sql,
            project_id=project,
            session_id=row.id,
            content="At Fictional Oak Street. Damage is 125.50",
            idempotency_key="first-turn",
        )
    assert response == "Saved for operator review."
    assert any(t.name == "propose_claim_fields" for t in provider.requests[0].tools)
    with factory.begin() as sql:
        assert ClaimService(sql, project, actor).get(claim).form.form_revision == 2


@pytest.mark.asyncio
async def test_worker_bootstrap_composes_claim_tools(bound, test_settings, monkeypatch):
    from xymphony_api.worker_coordination import WorkerCoordinator
    from xymphony_providers.fake_stt import FakeSTTProvider
    from xymphony_providers.fake_tts import FakeTTSProvider
    from xymphony_realtime import FakeMediaTransport
    from xymphony_runtime_worker import bootstrap

    factory, actor, project, claim, row, _ = bound
    coordinator = WorkerCoordinator(factory)
    worker = coordinator.register(
        organization_id=row.organization_id, project_id=project, identity="bootstrap-test"
    )
    assert coordinator.claim(worker, row.id)
    generation = coordinator.generation(worker, row.id)

    def guard(sql):
        coordinator.assert_owner(sql, worker, row.id, generation)

    provider = FakeLLMProvider(
        responses=[
            FakeLLMResponse(
                tool_calls=(
                    LLMToolCall(
                        id="worker-proposal",
                        name="propose_claim_fields",
                        arguments=json.dumps({"proposals": answers()}),
                    ),
                )
            ),
            FakeLLMResponse(chunks=["Saved for review."]),
        ]
    )
    # The execution gate still applies with fake media/providers. Supply a
    # non-routable synthetic transport configuration, never local credentials.
    offline_settings = test_settings.model_copy(
        update={
            "livekit_url": "wss://example.invalid",
            "livekit_api_key": "test-key",
            "livekit_api_secret": "test-signing-secret-32-characters-minimum",
        }
    )
    monkeypatch.setattr(bootstrap, "get_settings", lambda: offline_settings)
    monkeypatch.setattr(bootstrap, "get_session_factory", lambda _: factory)
    with factory() as sql:
        components = bootstrap.build_voice_worker_from_db(
            sql,
            row.id,
            transport=FakeMediaTransport(),
            llm_provider=provider,
            stt_provider=FakeSTTProvider(),
            tts_provider=FakeTTSProvider(),
            guard=guard,
        )
    await components.runtime.start()
    await components.runtime.handle_input(
        RuntimeInput.text_input("At Fictional Oak Street. Damage is 125.50")
    )
    with factory.begin() as sql:
        assert ClaimService(sql, project, actor).get(claim).form.form_revision == 2
    await components.runtime.stop()


@pytest.mark.asyncio
async def test_new_attempt_recovers_form_after_interruption(bound):
    factory, actor, project, claim, old, adapter = bound
    turn, boundary, context = await admitted(bound)
    await adapter.propose(answers(), context=context, cancel=EventCancellationToken())
    boundary.finish_failure(turn, cancelled=True)
    with factory.begin() as sql:
        previous = sql.scalar(
            select(ClaimSessionRow).where(ClaimSessionRow.runtime_session_id == old.id)
        )
        previous.status = "disconnected"
        previous.ended_at = datetime.now(UTC)
        sql.get(SessionRow, old.id).status = "completed"
        replacement = SessionRow(
            id=uuid4(),
            organization_id=old.organization_id,
            project_id=project,
            agent_id=old.agent_id,
            agent_version_id=old.agent_version_id,
            config_hash=old.config_hash,
            status="active",
            channel="playground",
        )
        sql.add(replacement)
        sql.flush()
        service = ClaimService(sql, project, actor)
        created = service.create_attempt(
            claim,
            AttemptCreate(
                expected_claim_revision=service.get(claim).claim.revision,
                runtime_session_id=replacement.id,
            ),
            uuid4().hex,
        )
        assert created.claim_session.attempt_number == 2
    next_adapter = RuntimeClaimAdapter(factory, project, replacement.id)
    next_turn = uuid4()
    next_boundary = PostgresTurnBoundary(factory, session_id=replacement.id, project_id=project)
    next_boundary.begin(next_turn)
    next_boundary.running(next_turn, "Continue my intake")
    message = await next_adapter.context(next_turn)
    assert "Fictional Oak Street" in message.content and '"form_revision": 2' in message.content
    with pytest.raises(ToolExecutionFailure):
        await adapter.propose(answers(), context=context, cancel=EventCancellationToken())
