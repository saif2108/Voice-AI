from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from tests.integration.conftest import BINDING
from xymphony_api.memory_models import MemoryItemRow, MemoryRevisionRow
from xymphony_api.memory_store import PostgresMemoryStore
from xymphony_api.models import SessionRow
from xymphony_contracts.intelligence import MemoryPolicy
from xymphony_providers.fake_llm import FakeLLMProvider
from xymphony_runtime.memory_config import MemoryIdentityContext


def setup_memory(client: TestClient, project_id: str) -> tuple[str, dict, str]:
    agent = client.post(f"/v1/projects/{project_id}/agents", json={"name": "M5 Memory"}).json()
    base = f"/v1/projects/{project_id}/agents/{agent['id']}"
    version = client.post(
        f"{base}/versions",
        json={
            "instructions": "Use remembered preferences.",
            **BINDING,
            "intelligence": {
                "memory": {
                    "enabled": True,
                    "scope": "subject",
                    "categories": ["preference", "fact"],
                }
            },
        },
    ).json()
    assert client.post(f"{base}/versions/{version['id']}/publish").status_code == 200
    session = client.post(
        f"/v1/projects/{project_id}/sessions", json={"agent_id": agent["id"]}
    ).json()
    return agent["id"], session, f"{base}/memories"


def test_memory_cross_session_runtime_correction_and_forgetting(
    client: TestClient,
    project_id: str,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    agent, session, path = setup_memory(client, project_id)
    created = client.post(
        path,
        json={
            "session_id": session["id"],
            "scope": "subject",
            "key": "answer.style",
            "content": "Use concise bullet points.",
        },
    )
    assert created.status_code == 201
    memory = created.json()
    other_session = client.post(
        f"/v1/projects/{project_id}/sessions", json={"agent_id": agent}
    ).json()
    llm = FakeLLMProvider(chunks=["Confirmed"])
    monkeypatch.setattr("xymphony_api.text_turn.create_llm_provider", lambda *_a, **_kw: llm)
    response = client.post(
        f"/v1/projects/{project_id}/sessions/{other_session['id']}/messages",
        json={"content": "How do I prefer answers?"},
    )
    assert response.status_code == 200
    assert any(
        "Use concise bullet points." in message.content for message in llm.requests[-1].messages
    )
    corrected = client.patch(
        f"{path}/{memory['id']}", json={"expected_revision": 1, "content": "Use short paragraphs."}
    )
    assert corrected.status_code == 200 and corrected.json()["revision"] == 2
    assert (
        client.patch(
            f"{path}/{memory['id']}", json={"expected_revision": 1, "content": "Stale write"}
        ).status_code
        == 409
    )
    detail = client.get(f"{path}/{memory['id']}").json()
    assert len(detail["revisions"]) == 2 and detail["sources"][0]["kind"] == "explicit"
    forgotten = client.post(
        f"{path}/{memory['id']}/transition", json={"expected_revision": 2, "action": "forget"}
    )
    assert forgotten.status_code == 200 and forgotten.json()["content"] is None
    detail = client.get(f"{path}/{memory['id']}").json()
    assert all(row["content"] is None for row in detail["revisions"])
    assert not any(row["message_id"] for row in detail["sources"])
    assert (
        client.patch(
            f"{path}/{memory['id']}", json={"expected_revision": 3, "content": "Resurrection"}
        ).status_code
        == 409
    )
    assert (
        client.post(
            path,
            json={
                "session_id": session["id"],
                "scope": "subject",
                "key": "answer.style",
                "content": "Resurrection",
            },
        ).status_code
        == 409
    )
    response = client.post(
        f"/v1/projects/{project_id}/sessions/{other_session['id']}/messages",
        json={"content": "Hello"},
    )
    assert response.status_code == 200
    assert not any(
        "Use concise bullet points." in message.content
        or "Use short paragraphs." in message.content
        for message in llm.requests[-1].messages
    )
    db_session.expire_all()
    assert not any(
        db_session.scalars(
            select(MemoryRevisionRow.content).where(
                MemoryRevisionRow.memory_id == UUID(memory["id"])
            )
        )
    )


def test_memory_other_actor_project_agent_and_viewer_isolation(
    client: TestClient, project_id: str
) -> None:
    agent, session, path = setup_memory(client, project_id)
    item = client.post(
        path,
        json={
            "session_id": session["id"],
            "scope": "subject",
            "key": "private.preference",
            "content": "Private to owner",
        },
    ).json()
    other = client.post(f"/v1/projects/{project_id}/agents", json={"name": "Another agent"}).json()
    assert (
        client.get(
            f"/v1/projects/{project_id}/agents/{other['id']}/memories/{item['id']}"
        ).status_code
        == 404
    )
    assert client.get(path.replace(project_id, str(uuid4()))).status_code == 404
    email = f"memory-member-{uuid4().hex}@test.invalid"
    registered = client.post(
        "/v1/auth/register",
        json={
            "email": email,
            "password": "disposable-test-password",
            "organization_name": "Other",
            "project_name": "Other",
        },
    ).json()
    assert (
        client.post(
            f"/v1/projects/{project_id}/memberships", json={"email": email, "role": "viewer"}
        ).status_code
        == 201
    )
    authorization = {"Authorization": f"Bearer {registered['access_token']}"}
    assert client.get(path, headers=authorization).json()["items"] == []
    assert client.get(f"{path}/{item['id']}", headers=authorization).status_code == 404
    assert (
        client.patch(
            f"{path}/{item['id']}",
            headers=authorization,
            json={"expected_revision": 1, "content": "Forbidden"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            path,
            json={
                "session_id": session["id"],
                "scope": "subject",
                "subject_id": str(uuid4()),
                "key": "forged",
                "content": "No",
            },
        ).status_code
        == 422
    )

    member = client.patch(
        f"/v1/projects/{project_id}/memberships/{registered['user_id']}", json={"role": "developer"}
    )
    assert member.status_code == 200
    foreign = client.post(
        path,
        headers=authorization,
        json={
            "session_id": session["id"],
            "scope": "subject",
            "key": "forged.session",
            "content": "Cannot target another user's subject",
        },
    )
    assert foreign.status_code == 404
    own_session = client.post(
        f"/v1/projects/{project_id}/sessions", headers=authorization, json={"agent_id": agent}
    ).json()
    assert own_session["subject_id"] != session["subject_id"]
    assert client.get(path, headers=authorization).json()["items"] == []


def test_memory_recall_pinned_policy_expiration_and_scope(
    client: TestClient, project_id: str, db_session: Session
) -> None:
    agent, session, path = setup_memory(client, project_id)
    item = client.post(
        path,
        json={
            "session_id": session["id"],
            "scope": "subject",
            "key": "locale.preference",
            "content": "Prefer Hindi.",
        },
    ).json()
    row = db_session.get(SessionRow, UUID(session["id"]))
    assert row
    identity = MemoryIdentityContext(
        agent_id=UUID(agent),
        session_id=row.id,
        organization_id=row.organization_id,
        project_id=row.project_id,
        user_id=row.created_by,
        subject_id=row.subject_id,
    )
    policy = MemoryPolicy(enabled=True, scope="subject", categories=("preference", "fact"))
    store = PostgresMemoryStore(sessionmaker(bind=db_session.bind), policy)
    assert (
        store.recall(agent_id=UUID(agent), session_id=row.id, query="language", identity=identity)[
            0
        ].content
        == "Prefer Hindi."
    )
    assert (
        store.recall(agent_id=UUID(agent), session_id=row.id, query="language", identity=None) == []
    )
    mismatched = PostgresMemoryStore(sessionmaker(bind=db_session.bind), MemoryPolicy(enabled=True))
    assert (
        mismatched.recall(
            agent_id=UUID(agent), session_id=row.id, query="language", identity=identity
        )
        == []
    )
    memory_row = db_session.get(MemoryItemRow, UUID(item["id"]))
    assert memory_row
    memory_row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db_session.commit()
    assert (
        store.recall(agent_id=UUID(agent), session_id=row.id, query="language", identity=identity)
        == []
    )
    assert client.get(f"{path}/{item['id']}").json()["item"]["status"] == "expired"


def test_memory_sources_must_be_committed_in_authorized_session(
    client: TestClient, project_id: str
) -> None:
    _, session, path = setup_memory(client, project_id)
    response = client.post(
        path,
        json={
            "session_id": session["id"],
            "key": "source.fact",
            "content": "Fact",
            "source_message_ids": [str(uuid4())],
        },
    )
    assert response.status_code == 404


async def test_sql_memory_through_voice_worker_bootstrap(
    client: TestClient,
    project_id: str,
    db_session: Session,
) -> None:
    import asyncio

    from tests.unit.runtime.bridge_helpers import bridge_transport_config
    from xymphony_contracts.stt import STTTranscriptChunk
    from xymphony_providers.fake_stt import FakeSTTProvider
    from xymphony_providers.fake_tts import FakeTTSProvider
    from xymphony_realtime import FakeMediaTransport
    from xymphony_runtime_worker.bootstrap import build_voice_worker_from_db

    _, session, path = setup_memory(client, project_id)
    created = client.post(
        path,
        json={
            "session_id": session["id"],
            "scope": "subject",
            "key": "voice.preference",
            "content": "Use concise speech in Hindi.",
        },
    )
    assert created.status_code == 201
    llm = FakeLLMProvider(chunks=["Confirmed preference"])
    transport = FakeMediaTransport()
    worker = build_voice_worker_from_db(
        db_session,
        UUID(session["id"]),
        transport=transport,
        llm_provider=llm,
        stt_provider=FakeSTTProvider(
            chunks=[STTTranscriptChunk(text="What do I prefer?", is_final=True)]
        ),
        tts_provider=FakeTTSProvider(chunks=["out"], chunk_audio={"out": b"\x01\x00" * 80}),
    )
    task = asyncio.create_task(worker.bridge.run(bridge_transport_config()))
    try:
        for _ in range(100):
            if worker.runtime.running:
                break
            await asyncio.sleep(0.01)
        await transport.simulate_speech_utterance("caller", b"\x00\x01", duration_ms=20)
        for _ in range(100):
            if worker.bridge.published_output_frames:
                break
            await asyncio.sleep(0.01)
        assert any(
            "Use concise speech in Hindi." in message.content
            for message in llm.requests[-1].messages
        )
        assert worker.bridge.published_output_frames
        response = client.get(f"/v1/projects/{project_id}/sessions/{session['id']}/context")
        entries = response.json()["items"][0]["manifest"]["selections"]
        assert any(
            e["source"]["kind"] == "memory" and e["source"]["source_id"] == created.json()["id"]
            for e in entries
        )
    finally:
        await worker.bridge.shutdown()
        await task


def test_memory_concurrent_corrections_only_one_wins(client: TestClient, project_id: str) -> None:
    from concurrent.futures import ThreadPoolExecutor

    _, session, path = setup_memory(client, project_id)
    item = client.post(
        path,
        json={
            "session_id": session["id"],
            "scope": "subject",
            "key": "concurrent.preference",
            "content": "Original",
        },
    ).json()

    def correct(value: str) -> int:
        return client.patch(
            f"{path}/{item['id']}", json={"expected_revision": 1, "content": value}
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(correct, ["First correction", "Second correction"]))
    assert sorted(results) == [200, 409]
    assert client.get(f"{path}/{item['id']}").json()["item"]["revision"] == 2


def test_explicit_correction_resolves_inferred_conflict(
    client: TestClient,
    project_id: str,
    db_session: Session,
) -> None:
    _, session, path = setup_memory(client, project_id)
    item = client.post(
        path,
        json={
            "session_id": session["id"],
            "scope": "subject",
            "key": "conflicted.preference",
            "content": "Inferred preference",
        },
    ).json()
    row = db_session.get(MemoryItemRow, UUID(item["id"]))
    assert row is not None
    # Establish extraction lifecycle state at the SQL layer. Extraction creation
    # itself is a separate M5.3 gate, not claimed by this test.
    row.status, row.origin = "conflicted", "inferred"
    db_session.commit()
    corrected = client.patch(
        f"{path}/{item['id']}", json={"expected_revision": 1, "content": "Explicit preference"}
    )
    assert corrected.status_code == 200
    assert corrected.json()["origin"] == "explicit" and corrected.json()["status"] == "active"
    superseded = client.post(
        f"{path}/{item['id']}/transition", json={"expected_revision": 2, "action": "supersede"}
    )
    assert superseded.status_code == 200 and superseded.json()["status"] == "superseded"
    assert (
        client.post(
            f"{path}/{item['id']}/transition", json={"expected_revision": 3, "action": "activate"}
        ).status_code
        == 409
    )


def test_anonymous_subject_policy_falls_back_to_session(
    client: TestClient,
    project_id: str,
    db_session: Session,
) -> None:
    agent, _, path = setup_memory(client, project_id)
    session = client.post(
        f"/v1/projects/{project_id}/sessions", json={"agent_id": agent, "channel": "public_api"}
    ).json()
    assert session["subject_id"] is None and session["identity_authority"] == "anonymous"
    assert (
        client.post(
            path,
            json={
                "session_id": session["id"],
                "scope": "subject",
                "key": "caller.preference",
                "content": "Unsafe cross-session memory",
            },
        ).status_code
        == 409
    )
    response = client.post(
        path,
        json={
            "session_id": session["id"],
            "scope": "session",
            "key": "caller.preference",
            "content": "Session-only preference",
        },
    )
    assert response.status_code == 201
    row = db_session.get(SessionRow, UUID(session["id"]))
    assert row
    identity = MemoryIdentityContext(
        agent_id=UUID(agent),
        session_id=row.id,
        organization_id=row.organization_id,
        project_id=row.project_id,
        user_id=row.created_by,
    )
    store = PostgresMemoryStore(
        sessionmaker(bind=db_session.bind),
        MemoryPolicy(enabled=True, scope="subject", categories=("preference", "fact")),
    )
    assert (
        store.recall(
            agent_id=UUID(agent), session_id=row.id, query="preference", identity=identity
        )[0].content
        == "Session-only preference"
    )
