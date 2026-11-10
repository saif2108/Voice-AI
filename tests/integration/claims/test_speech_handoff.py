"""Disposable SQL claim fixture, real adapters, mocked provider SDKs only."""

import asyncio
import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from tests.integration.claims.test_runtime import bound as bound
from tests.unit.runtime.bridge_helpers import bridge_transport_config
from tests.unit.runtime.test_assemblyai_handoff import (
    ANSWER,
    start_speech,
    wait_complete,
)
from tests.unit.runtime.test_assemblyai_handoff import handoff as handoff

from xymphony_api.claims.access_models import ClaimEventRow
from xymphony_api.claims.runtime_adapter import register_claim_tool
from xymphony_api.claims.service import ClaimService
from xymphony_api.models import ConversationMessageRow, TurnReceiptRow
from xymphony_api.persistence.scoped import ScopedConversationRepository
from xymphony_api.turn_receipts import PostgresTurnBoundary
from xymphony_runtime import RuntimeContext
from xymphony_tools import ToolExecutor, ToolRegistry


@pytest.mark.parametrize("turn_count", [3, 8])
async def test_three_speech_turns_use_real_sarvam_decoder_and_persist_correction(
    bound, handoff, monkeypatch, turn_count
):
    import httpx

    from xymphony_providers.sarvam_tts import SarvamTTSProvider
    from xymphony_runtime import TTSRuntimeConfig

    factory, actor, project, claim, row, adapter = bound
    h = handoff
    h.runtime._context = RuntimeContext(
        session_id=row.id,
        organization_id=row.organization_id,
        project_id=project,
        agent_id=row.agent_id,
        agent_version_id=row.agent_version_id,
        config_hash=row.config_hash,
    )
    boundary = PostgresTurnBoundary(factory, session_id=row.id, project_id=project)
    h.runtime._turn_boundary = boundary
    h.runtime._domain_context = adapter.context
    catalog = ToolRegistry()
    register_claim_tool(catalog, adapter)
    h.runtime._tool_registry = catalog
    h.runtime._tool_executor = ToolExecutor(catalog)
    h.runtime._conversation_repository = ScopedConversationRepository(
        factory, complete=boundary.complete
    )
    synthesis = []

    def speech_response(request):
        synthesis.append(json.loads(request.content))
        return httpx.Response(
            200, content=b"\x01\x02" * 16000, headers={"content-type": "audio/pcm"}
        )

    sarvam = SarvamTTSProvider(
        api_key="offline-only", transport=httpx.MockTransport(speech_response)
    )
    h.runtime._tts_provider = sarvam
    h.runtime._tts_config = TTSRuntimeConfig(
        provider_key="sarvam",
        voice_ref="simran_en_customer",
        params={"streaming": True, "language_code": "en-IN"},
    )
    h.bridge._tts_output_resolver = sarvam
    phrases = [
        "Fictional front bumper damage around 6 PM.",
        "At Synthetic Cedar Road.",
        "Correction: fictional rear bumper damage around 6 PM.",
    ]
    proposals = [
        [{"field_id": "incidentDescription", "value": phrases[0]}],
        [{"field_id": "incidentLocation", "value": "Synthetic Cedar Road"}],
        [{"field_id": "incidentDescription", "value": phrases[2]}],
    ]
    if turn_count == 8:
        phrases.extend(
            [
                "The fictional incident date was 4 November 2026.",
                "The fictional repair estimate is 125 dollars and 50 cents.",
                "The rear bumper and tail light were damaged.",
                "Correction: the location was Synthetic Birch Road.",
                "The rear bumper was damaged while the fictional car was parked.",
            ]
        )
        proposals.extend(
            [
                [{"field_id": "incidentDate", "value": "2026-11-04"}],
                [{"field_id": "estimatedDamageAmount", "value": "125.50"}],
                [{"field_id": "incidentDescription", "value": phrases[5]}],
                [{"field_id": "incidentLocation", "value": "Synthetic Birch Road"}],
                [{"field_id": "incidentDescription", "value": phrases[7]}],
            ]
        )
    index = 0
    # Eight fixture turns execute in milliseconds, unlike spoken answers. Keep
    # real admission enabled while representing twenty seconds between answers.
    # Patch this adapter's clock only; asyncio deadlines retain the real clock.
    provider_clock = [1000.0]
    if turn_count == 8:
        monkeypatch.setattr(
            "xymphony_providers.assemblyai_stt.time",
            SimpleNamespace(monotonic=lambda: provider_clock[0]),
        )

    async def create(**kwargs):
        assert kwargs["parallel_tool_calls"] is False
        assert kwargs["model"] == "openai/gpt-oss-20b"

        async def chunks():
            if kwargs["messages"][-1]["role"] != "tool":
                args = json.dumps({"proposals": proposals[index]})
                for part, fragment in enumerate([args[:17], args[17:]]):
                    call = SimpleNamespace(
                        index=0,
                        id=f"call-{index}" if part == 0 else None,
                        function=SimpleNamespace(
                            name="propose_claim_fields" if part == 0 else None, arguments=fragment
                        ),
                    )
                    yield SimpleNamespace(
                        choices=[
                            SimpleNamespace(
                                delta=SimpleNamespace(content=None, tool_calls=[call]),
                                finish_reason=None,
                            )
                        ]
                    )
                yield SimpleNamespace(
                    choices=[
                        SimpleNamespace(
                            delta=SimpleNamespace(content=None, tool_calls=None),
                            finish_reason="tool_calls",
                        )
                    ]
                )
            else:
                yield SimpleNamespace(
                    choices=[
                        SimpleNamespace(
                            delta=SimpleNamespace(
                                content="Please continue with the fictional claim.", tool_calls=None
                            ),
                            finish_reason="stop",
                        )
                    ]
                )

        return chunks()

    h.completion.side_effect = create
    running = asyncio.create_task(h.bridge.run(bridge_transport_config()))
    await asyncio.sleep(0)
    try:
        for index, phrase in enumerate(phrases):
            provider_clock[0] += 20
            monkeypatch.setattr("tests.unit.runtime.test_assemblyai_handoff.USER_TEXT", phrase)
            await start_speech(h, repeat=True)
            await wait_complete(h)
            # Wait for bounded media playout, not just text completion.
            await h.bridge._wait_for_tts_output()
            with factory() as sql:
                messages = list(
                    sql.scalars(
                        select(ConversationMessageRow).where(
                            ConversationMessageRow.session_id == row.id
                        )
                    )
                )
                assert len(messages) == (index + 1) * 2
                receipt = sql.scalar(
                    select(TurnReceiptRow).where(TurnReceiptRow.id == h.runtime.turns[-1].id)
                )
                assert receipt.status == "completed"
        with factory() as sql:
            snapshot = ClaimService(sql, project, actor).get(claim)
            assert snapshot.form.fields["incidentDescription"].value == phrases[-1]
            assert snapshot.form.fields["incidentLocation"].value == (
                "Synthetic Birch Road" if turn_count == 8 else "Synthetic Cedar Road"
            )
            assert snapshot.form.fields["policyNumber"].value is None
            assert snapshot.form.fields["incidentDescription"].status == "awaiting_confirmation"
            assert snapshot.form.form_revision == turn_count + 1
            events = list(sql.scalars(select(ClaimEventRow).where(ClaimEventRow.claim_id == claim)))
            assert set(range(2, turn_count + 2)) <= {e.payload.get("form_revision") for e in events}
        assert len(synthesis) == turn_count and h.completion.await_count == turn_count * 2
        assert h.transport.published_output_frames
        assert not any(e["type"] == "Error" for e in h.transport.events)
    finally:
        await h.bridge.shutdown()
        await running
        await sarvam.aclose()


async def test_vendor_final_handoff_commits_claim_conversation_and_turn_receipt(
    bound, handoff, monkeypatch
):
    factory, actor, project, claim, row, adapter = bound
    h = handoff
    utterance = (
        "I'm reporting a car accident. It happened yesterday around 6 PM India time. "
        "My car was damaged on the front bumper."
    )
    monkeypatch.setattr("tests.unit.runtime.test_assemblyai_handoff.USER_TEXT", utterance)
    description = "Car accident around 6 PM India time. Front bumper damaged."
    expected_date = None
    # Use the actual claim binding, immutable agent/version and SQL boundary.
    h.runtime._context = RuntimeContext(
        session_id=row.id,
        organization_id=row.organization_id,
        project_id=project,
        agent_id=row.agent_id,
        agent_version_id=row.agent_version_id,
        config_hash=row.config_hash,
    )
    boundary = PostgresTurnBoundary(factory, session_id=row.id, project_id=project)
    h.runtime._turn_boundary = boundary
    h.runtime._domain_context = adapter.context
    catalog = ToolRegistry()
    register_claim_tool(catalog, adapter)
    h.runtime._tool_registry = catalog
    h.runtime._tool_executor = ToolExecutor(catalog)
    h.runtime._conversation_repository = ScopedConversationRepository(
        factory,
        complete=boundary.complete,
    )
    create = h.completion.side_effect

    async def inspect_admission(**kwargs):
        nonlocal expected_date
        assert kwargs["parallel_tool_calls"] is False
        with factory() as sql:
            receipt = sql.scalar(select(TurnReceiptRow).where(TurnReceiptRow.session_id == row.id))
            assert receipt is not None and receipt.status == "running" and receipt.input_hash
        # Canonical claim context must have been assembled before Groq dispatch.
        assert any('"form_revision"' in message["content"] for message in kwargs["messages"])
        claim_context = next(
            message["content"]
            for message in kwargs["messages"]
            if '"reference_time_utc"' in message["content"]
        )
        reference = datetime.fromisoformat(
            json.loads(claim_context.split("\n", 1)[1])["reference_time_utc"]
        )
        assert reference.tzinfo == UTC
        assert "If the local calendar date is ambiguous" in claim_context
        assert "Save usable facts from the current answer" in claim_context
        if not any(message["role"] == "tool" for message in kwargs["messages"]):
            from datetime import timedelta
            from zoneinfo import ZoneInfo

            incident_date = reference.astimezone(ZoneInfo("Asia/Kolkata")).date() - timedelta(
                days=1
            )
            expected_date = incident_date.isoformat()

            async def proposals():
                arguments = json.dumps(
                    {
                        "proposals": [
                            {"field_id": "incidentDate", "value": incident_date.isoformat()},
                            {"field_id": "incidentDescription", "value": description},
                        ]
                    }
                )
                call = SimpleNamespace(
                    index=0,
                    id="proposal1",
                    function=SimpleNamespace(
                        name="propose_claim_fields",
                        arguments=arguments[:30],
                    ),
                )
                yield SimpleNamespace(
                    choices=[
                        SimpleNamespace(
                            delta=SimpleNamespace(content=None, tool_calls=[call]),
                            finish_reason=None,
                        )
                    ]
                )
                yield SimpleNamespace(
                    choices=[
                        SimpleNamespace(
                            delta=SimpleNamespace(
                                content=None,
                                tool_calls=[
                                    SimpleNamespace(
                                        index=0,
                                        id=None,
                                        function=SimpleNamespace(
                                            name=None, arguments=arguments[30:]
                                        ),
                                    )
                                ],
                            ),
                            finish_reason="tool_calls",
                        )
                    ]
                )

            return proposals()
        return await create(**kwargs)

    h.completion.side_effect = inspect_admission
    running = asyncio.create_task(h.bridge.run(bridge_transport_config()))
    await asyncio.sleep(0)
    try:
        await start_speech(h, repeat=True)
        await wait_complete(h)
        with factory() as sql:
            messages = list(
                sql.scalars(
                    select(ConversationMessageRow)
                    .where(
                        ConversationMessageRow.session_id == row.id,
                    )
                    .order_by(ConversationMessageRow.sequence)
                )
            )
            receipt = sql.scalar(select(TurnReceiptRow).where(TurnReceiptRow.session_id == row.id))
            assert [message.role for message in messages] == ["user", "assistant"]
            assert all(message.organization_id == row.organization_id for message in messages)
            assert all(message.status == "committed" for message in messages)
            assert messages[0].parts[0]["payload"]["text"] == utterance
            assert messages[1].parts[0]["payload"]["text"] == ANSWER
            assert receipt.status == "completed" and receipt.project_id == project
            assert messages[0].turn_id == messages[1].turn_id == receipt.id
            form = ClaimService(sql, project, actor).get(claim).form
            assert form.form_revision == 2
            assert form.fields["incidentDescription"].value == description
            assert expected_date and form.fields["incidentDate"].value == expected_date
            assert form.fields["incidentDate"].status == "awaiting_confirmation"
            assert form.fields["incidentLocation"].value is None
            events = sql.scalars(select(ClaimEventRow).where(ClaimEventRow.claim_id == claim)).all()
            assert any(
                event.payload["form_revision"] == form.form_revision
                and {"incidentDate", "incidentDescription"}
                <= set(event.payload["changed_field_ids"])
                for event in events
            )
        assert h.completion.await_count == 2
        assert len(h.tts.requests) == 1
        assert h.transport.published_output_frames
    finally:
        await h.bridge.shutdown()
        await running
        await h.runtime.aclose()
