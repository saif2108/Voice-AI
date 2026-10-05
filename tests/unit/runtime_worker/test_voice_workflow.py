"""Voice transcript uses the same workflow executor and persisted session identity."""

import asyncio
from uuid import UUID

import pytest
from tests.helpers import make_agent_version, make_session
from tests.unit.runtime.bridge_helpers import bridge_transport_config

from xymphony_contracts import CreateSessionRequest
from xymphony_contracts.stt import STTTranscriptChunk
from xymphony_contracts.workflow import (
    WorkflowEdge,
    WorkflowGraph,
    WorkflowNode,
    WorkflowRun,
    WorkflowRunStatus,
)
from xymphony_providers.fake_llm import FakeLLMProvider
from xymphony_providers.fake_stt import FakeSTTProvider
from xymphony_providers.fake_tts import FakeTTSProvider
from xymphony_realtime import FakeMediaTransport
from xymphony_runtime import InMemoryConversationRepository, InMemorySessionRepository
from xymphony_runtime_worker.bootstrap import build_voice_worker


class Store:
    def __init__(self) -> None:
        self.runs: dict[UUID, WorkflowRun] = {}

    def active_run(self, session_id: UUID, workflow_version_id: UUID) -> WorkflowRun | None:
        return next(
            (
                run
                for run in self.runs.values()
                if run.session_id == session_id
                and run.workflow_version_id == workflow_version_id
                and run.status == WorkflowRunStatus.PAUSED
            ),
            None,
        )

    def save(self, run: WorkflowRun) -> None:
        self.runs[run.id] = run


@pytest.mark.asyncio
async def test_voice_transcript_executes_workflow_and_speaks_response() -> None:
    original = make_session()
    sessions = InMemorySessionRepository()
    seeded = sessions.create_session(
        CreateSessionRequest(
            session_id=original.id,
            organization_id=original.organization_id,
            project_id=original.project_id,
            agent_id=original.agent_id,
            agent_version_id=original.agent_version_id,
            config_hash=original.config_hash,
        )
    )
    workflow_version_id = UUID(int=42)
    session = seeded.model_copy(update={"workflow_version_id": workflow_version_id})
    graph = WorkflowGraph(
        nodes=(
            WorkflowNode(id="start", type="start"),
            WorkflowNode(id="answer", type="llm", config={"prompt": "Answer ${input}"}),
            WorkflowNode(id="end", type="end"),
        ),
        edges=(
            WorkflowEdge(id="s-a", source="start", target="answer"),
            WorkflowEdge(id="a-e", source="answer", target="end"),
        ),
    )
    store = Store()
    conversation = InMemoryConversationRepository()
    transport = FakeMediaTransport()
    llm = FakeLLMProvider(chunks=["Spoken workflow answer."])
    tts = FakeTTSProvider(chunks=["spoken-audio"])
    components = build_voice_worker(
        session=session,
        agent_version=make_agent_version(id=session.agent_version_id),
        session_repository=sessions,
        conversation_repository=conversation,
        transport=transport,
        llm_provider=llm,
        stt_provider=FakeSTTProvider(
            chunks=[STTTranscriptChunk(text="introduce yourself", is_final=True)]
        ),
        tts_provider=tts,
        workflow_graph=graph,
        workflow_run_store=store,
    )
    task = asyncio.create_task(components.bridge.run(bridge_transport_config()))
    await asyncio.sleep(0)
    await transport.simulate_speech_utterance("browser-user", b"\x01\x02", duration_ms=20)
    await asyncio.sleep(0.05)
    await components.bridge.shutdown()
    await task

    assert llm.requests[0].messages[-1].content == "Answer introduce yourself"
    assert next(iter(store.runs.values())).status == WorkflowRunStatus.COMPLETED
    messages = conversation.list_messages(session.id, organization_id=session.organization_id)
    assert len(messages) == 2
    assert transport.published_output_frames
    detached = sessions.get_session(session.id, project_id=session.project_id)
    assert detached is not None
    assert detached.status.value == "paused"
