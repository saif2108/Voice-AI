"""Opt-in real provider audio loop. Synthetic speech replaces a physical microphone.

No transport/STT/LLM/TTS mocks are used. Requires configured provider credentials.
"""

import asyncio
import os
import sys
from datetime import UTC, datetime
from uuid import UUID

import pytest
from sqlalchemy import select

from tests.integration.job_helpers import indexed_document
from tests.integration.test_document_upload import FACTS
from xymphony_api.models import ContextSnapshotRow, ExecutionOperationRow, WorkerAssignmentRow
from xymphony_contracts.media_transport import MediaTransportConfig, TransportAudioOutputFrame
from xymphony_contracts.tts import TTSRequest
from xymphony_providers.registry import create_tts_provider
from xymphony_realtime import LiveKitMediaTransport
from xymphony_runtime import AgentRuntime
from xymphony_runtime.cancellation import EventCancellationToken
from xymphony_runtime_worker.main import run_worker


@pytest.mark.skipif(
    os.getenv("LIVE_RAG_VOICE_INTEGRATION") != "1",
    reason="Set LIVE_RAG_VOICE_INTEGRATION=1 for real Groq language verification",
)
@pytest.mark.parametrize("locale", ["en", "hi"])
def test_real_groq_follows_pinned_language(client, project_id, locale):
    prefix = f"/v1/projects/{project_id}"
    agent = client.post(prefix + "/agents", json={"name": "Live language audit"}).json()
    versions = prefix + f"/agents/{agent['id']}/versions"
    version = client.post(
        versions,
        json={
            "instructions": "Introduce yourself briefly in one sentence.",
            "locale": locale,
            "llm": {"provider_key": "groq", "model": "openai/gpt-oss-20b", "params": {}},
            "stt": {"provider_key": "assemblyai", "model": "universal-streaming", "params": {}},
            "tts": {"provider_key": "elevenlabs", "voice_ref": "voice_default", "params": {}},
            "intelligence": {
                "models": {"primary": {"provider_key": "groq", "model": "openai/gpt-oss-20b"}},
                "memory": {"enabled": True, "categories": ["preference", "fact"]},
            },
        },
    ).json()
    assert client.post(versions + f"/{version['id']}/publish").status_code == 200
    session = client.post(prefix + "/sessions", json={"agent_id": agent["id"]}).json()
    response = client.post(
        prefix + f"/sessions/{session['id']}/messages",
        json={
            "content": "Hello, introduce yourself."
            if locale == "hi"
            else "नमस्ते, अपना परिचय दीजिए।",
        },
    )
    assert response.status_code == 200, response.text
    answer = response.json()["content"]
    assert bool(any("\u0900" <= char <= "\u097f" for char in answer)) == (locale == "hi")
    assert "**" not in answer and "```" not in answer


@pytest.mark.asyncio
@pytest.mark.skipif(
    os.getenv("LIVE_RAG_VOICE_INTEGRATION") != "1",
    reason="Set LIVE_RAG_VOICE_INTEGRATION=1 for paid real-provider verification",
)
async def test_real_audio_stt_rag_groq_tts_and_cleanup(client, project_id, db_session, monkeypatch):
    failures = []
    finished_turns = []
    original_pipeline = AgentRuntime._run_assistant_pipeline

    async def record_pipeline_finished(runtime, turn, text):
        try:
            return await original_pipeline(runtime, turn, text)
        finally:
            finished_turns.append(str(turn.id))

    monkeypatch.setattr(AgentRuntime, "_run_assistant_pipeline", record_pipeline_finished)
    original_failure = AgentRuntime._fail_provider_turn

    def record_failure(runtime, turn, *, stage, category):
        exception = sys.exc_info()[1]
        failures.append(
            (stage, category, type(exception).__name__, getattr(exception, "code", None))
        )
        return original_failure(runtime, turn, stage=stage, category=category)

    monkeypatch.setattr(AgentRuntime, "_fail_provider_turn", record_failure)
    agent = client.post(
        f"/v1/projects/{project_id}/agents", json={"name": "Live audio audit"}
    ).json()
    versions = f"/v1/projects/{project_id}/agents/{agent['id']}/versions"
    version = client.post(
        versions,
        json={
            "instructions": "Answer concisely using retrieved knowledge. Say if it has no answer.",
            "llm": {"provider_key": "groq", "model": "openai/gpt-oss-20b", "params": {}},
            "stt": {"provider_key": "assemblyai", "model": "universal-streaming", "params": {}},
            "tts": {"provider_key": "elevenlabs", "voice_ref": "voice_default", "params": {}},
            "intelligence": {
                "models": {"primary": {"provider_key": "groq", "model": "openai/gpt-oss-20b"}},
                "memory": {"enabled": True, "categories": ["preference", "fact"]},
            },
        },
    ).json()
    kb = client.post(
        f"/v1/projects/{project_id}/knowledge-bases", json={"name": "Live facts"}
    ).json()
    upload = client.post(
        f"/v1/knowledge-bases/{kb['id']}/documents/upload",
        files={"file": ("facts.txt", FACTS.encode(), "text/plain")},
    )
    assert upload.status_code == 201
    await asyncio.to_thread(indexed_document, client, kb["id"], upload.json())
    tool = client.post(
        f"/v1/projects/{project_id}/tools",
        json={
            "name": "calculate",
            "description": "Calculate an arithmetic expression using the registered handler.",
            "parameters": {
                "type": "object",
                "properties": {"expression": {"type": "string"}},
                "required": ["expression"],
            },
        },
    )
    assert tool.status_code == 201
    assert client.post(versions + f"/{version['id']}/tools/{tool.json()['id']}").status_code == 201
    assert (
        client.post(
            versions + f"/{version['id']}/knowledge-bases", json={"knowledge_base_id": kb["id"]}
        ).status_code
        == 201
    )
    assert client.post(versions + f"/{version['id']}/publish").status_code == 200
    session = client.post(
        f"/v1/projects/{project_id}/sessions",
        json={
            "agent_id": agent["id"],
            "agent_version_id": version["id"],
            "channel": "playground",
        },
    ).json()
    session_id = UUID(session["id"])
    path = f"/v1/projects/{project_id}/sessions/{session_id}"
    memory_path = f"/v1/projects/{project_id}/agents/{agent['id']}/memories"
    seeded = client.post(
        memory_path,
        json={
            "session_id": str(session_id),
            "key": "voice.labels",
            "content": "I prefer amber labels.",
        },
    )
    assert seeded.status_code == 201
    memory_id = seeded.json()["id"]
    question_provider = create_tts_provider("elevenlabs", voice_ref="voice_default")
    utterances = []
    for question, expected in [
        ("Hello, introduce yourself briefly.", ""),
        ("What label color do I prefer?", "amber"),
        ("What label color do I prefer now?", "teal"),
        ("What is the project code mentioned in your knowledge base?", "4821"),
        ("What is the primary deployment region?", "hyderabad"),
        ("Project code?", "4821"),
        ("Please tell me the verification phrase in your knowledge base.", "blue-orbit-17"),
        ("What is the maximum number of concurrent test voice sessions?", "17"),
        ("What is the project code again?", "4821"),
        ("Please use the calculate tool to multiply twenty seven by thirteen.", "351"),
    ]:
        pcm = bytearray()
        async for chunk in question_provider.stream(
            TTSRequest(provider_key="elevenlabs", voice_ref="voice_default", text=question),
            cancel=EventCancellationToken(),
        ):
            if not chunk.is_final:
                audio = question_provider.resolve_output_audio(chunk.audio_ref)
                assert audio is not None and audio.sample_rate_hz == 16000
                pcm.extend(audio.data)
        assert len(pcm) > 3200
        utterances.append((bytes(pcm) + bytes(32000), expected))
    completed_turns = 0

    for cycle in range(2):
        credentials = client.post(path + "/voice-token").json()
        browser = LiveKitMediaTransport()
        received = []
        browser.on_audio_frame(lambda frame, frames=received: frames.append(frame))
        task = asyncio.create_task(
            run_worker(
                room=credentials["room_name"],
                identity="xymphony-worker-live-audit",
                session_id=session_id,
                idle_seconds=30,
            )
        )
        try:
            await asyncio.wait_for(
                browser.connect(
                    MediaTransportConfig(
                        url=credentials["url"],
                        token=credentials["token"],
                        room_name=credentials["room_name"],
                        participant_identity=credentials["identity"],
                    )
                ),
                30,
            )
            for _ in range(150):
                if browser.room.remote_participants:
                    break
                if task.done():
                    task.result()
                    pytest.fail("Worker ended before joining the room")
                await asyncio.sleep(0.1)
            assert browser.room.remote_participants
            # Give track subscription time to finish before transmitting the utterance.
            await asyncio.sleep(1)
            for utterance, expected in utterances if cycle == 0 else [utterances[3]]:
                if expected == "teal":
                    corrected = client.patch(
                        memory_path + f"/{memory_id}",
                        json={
                            "expected_revision": 1,
                            "content": "I prefer teal labels.",
                        },
                    )
                    assert corrected.status_code == 200
                received_before = len(received)
                for index, offset in enumerate(range(0, len(utterance), 640)):
                    data = utterance[offset : offset + 640].ljust(640, b"\x00")
                    await browser.publish_audio_output(
                        TransportAudioOutputFrame(
                            data=data,
                            sample_rate_hz=16000,
                            channels=1,
                            duration_ms=20,
                            room_name=credentials["room_name"],
                            chunk_index=index,
                            is_final=False,
                        )
                    )
                for _ in range(300):
                    if task.done():
                        task.result()
                        pytest.fail("Voice worker ended before the exchange persisted")
                    history = client.get(path + "/messages").json()["items"]
                    if (
                        len(history) >= 2 * (completed_turns + 1)
                        and len(finished_turns) >= completed_turns + 1
                        and len(received) > received_before
                    ):
                        break
                    await asyncio.sleep(0.1)
                assert len(history) >= 2 * (completed_turns + 1), (
                    "No persisted real voice exchange",
                    failures,
                )
                user_text = history[-2]["parts"][0]["payload"]["text"]
                answer = history[-1]["parts"][0]["payload"]["text"]
                assert user_text.strip()
                if expected:
                    assert expected in answer.lower() or (
                        expected == "17" and "seventeen" in answer.lower()
                    )
                if expected == "351":
                    exchanges = history[-1]["parts"][0]["metadata"]["tool_exchanges"]
                    assert any(exchange["name"] == "calculate" for exchange in exchanges)
                assert "**" not in answer and "```" not in answer
                completed_turns += 1
                assert len(received) > received_before and any(
                    frame.data for frame in received[received_before:]
                ), "No remote TTS audio received"
                assert len(finished_turns) >= completed_turns
                # Persistence occurs before streamed TTS finishes. Only start the
                # next utterance after real pipeline/output completion and buffer drain.
                await asyncio.sleep(3)
            db_session.expire_all()
            rag = list(
                db_session.scalars(
                    select(ExecutionOperationRow).where(
                        ExecutionOperationRow.session_id == session_id,
                        ExecutionOperationRow.kind == "rag.retrieve",
                    )
                )
            )
            assert any(
                operation.status == "ok" and operation.attributes.get("chunk_count", 0) > 0
                for operation in rag
            ), "No successful voice retrieval returned an indexed chunk"
            contexts = list(
                db_session.scalars(
                    select(ContextSnapshotRow).where(
                        ContextSnapshotRow.session_id == session_id,
                    )
                )
            )
            assert contexts and all(
                row.manifest["model"] == "openai/gpt-oss-20b"
                and row.manifest["provider_key"] == "groq"
                and row.manifest["estimated_input_tokens"] <= row.manifest["input_limit_tokens"]
                for row in contexts
            ), "Voice requests did not preserve the pinned model and context bounds"
            assert any(
                item.get("selected") and item["source"]["source_id"] == memory_id
                for row in contexts
                for item in row.manifest.get("selections", [])
            ), "Voice did not assemble the seeded memory"
            assert client.post(path + "/stop").status_code == 200
            await asyncio.wait_for(task, 15)
            db_session.expire_all()
            assignment = db_session.get(WorkerAssignmentRow, session_id)
            assert assignment is not None
            assert assignment.lease_expires_at <= datetime.now(UTC)
            from xymphony_api.config import get_settings
            from xymphony_api.db import get_session_factory
            from xymphony_api.models import WorkerRow
            from xymphony_api.worker_coordination import WorkerCoordinator

            retired = db_session.get(WorkerRow, assignment.worker_id)
            assert retired is not None and retired.status == "stopped"
            assert not WorkerCoordinator(get_session_factory(get_settings())).owns(
                retired.id,
                session_id,
                assignment.generation,
            ), "Released worker still owns this session"
        finally:
            await browser.disconnect()
            if not task.done():
                client.post(path + "/stop")
                try:
                    await asyncio.wait_for(task, 15)
                except TimeoutError:
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
