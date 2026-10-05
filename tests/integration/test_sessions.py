from datetime import UTC, datetime
from importlib import import_module
from unittest.mock import patch
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

from tests.integration.conftest import BINDING
from xymphony_api.config import Settings
from xymphony_api.models import SessionRow, WorkflowRow, WorkflowRunRow, WorkflowVersionRow
from xymphony_realtime.livekit_token import LiveKitParticipantToken

worker_main = import_module("xymphony_runtime_worker.main")


def _create_agent_with_published_version(client: TestClient, project_id: str) -> tuple[str, str]:
    created = client.post(
        f"/v1/projects/{project_id}/agents",
        json={"name": "Voice Agent"},
    )
    assert created.status_code == 201
    agent_id = created.json()["id"]
    version = client.post(
        f"/v1/projects/{project_id}/agents/{agent_id}/versions",
        json={"instructions": "You are helpful.", **BINDING},
    )
    assert version.status_code == 201
    version_id = version.json()["id"]
    published = client.post(
        f"/v1/projects/{project_id}/agents/{agent_id}/versions/{version_id}/publish",
    )
    assert published.status_code == 200
    return agent_id, version_id


def test_create_and_get_session(client: TestClient, project_id: str) -> None:
    agent_id, version_id = _create_agent_with_published_version(client, project_id)
    created = client.post(
        f"/v1/projects/{project_id}/sessions",
        json={"agent_id": agent_id},
    )
    assert created.status_code == 201
    session = created.json()
    assert session["agent_id"] == agent_id
    assert session["agent_version_id"] == version_id
    assert session["project_id"] == project_id
    assert session["status"] == "initializing"

    fetched = client.get(f"/v1/projects/{project_id}/sessions/{session['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["id"] == session["id"]
    assert fetched.json()["agent_version_id"] == version_id


def test_session_rejects_unpublished_explicit_version(client: TestClient, project_id: str) -> None:
    agent_response = client.post(
        f"/v1/projects/{project_id}/agents",
        json={"name": "Draft Version Agent"},
    )
    agent_id = agent_response.json()["id"]
    draft = client.post(
        f"/v1/projects/{project_id}/agents/{agent_id}/versions",
        json={"instructions": "Draft version.", **BINDING},
    )
    draft_version_id = draft.json()["id"]
    created = client.post(
        f"/v1/projects/{project_id}/sessions",
        json={"agent_id": agent_id, "agent_version_id": draft_version_id},
    )
    assert created.status_code == 409
    assert created.json()["code"] == "version_not_published"


def test_create_session_requires_published_version(client: TestClient, project_id: str) -> None:
    created = client.post(
        f"/v1/projects/{project_id}/agents",
        json={"name": "No Version Agent"},
    )
    agent_id = created.json()["id"]
    response = client.post(
        f"/v1/projects/{project_id}/sessions",
        json={"agent_id": agent_id},
    )
    assert response.status_code == 409
    assert response.json()["code"] == "no_published_version"


def test_list_sessions_returns_project_sessions(client: TestClient, project_id: str) -> None:
    agent_id, version_id = _create_agent_with_published_version(client, project_id)
    created = client.post(
        f"/v1/projects/{project_id}/sessions",
        json={"agent_id": agent_id, "agent_version_id": version_id},
    )
    assert created.status_code == 201

    response = client.get(f"/v1/projects/{project_id}/sessions")

    assert response.status_code == 200
    assert any(item["id"] == created.json()["id"] for item in response.json()["items"])


def test_list_session_messages_empty(client: TestClient, project_id: str) -> None:
    agent_id, _version_id = _create_agent_with_published_version(client, project_id)
    created = client.post(
        f"/v1/projects/{project_id}/sessions",
        json={"agent_id": agent_id},
    )
    session_id = created.json()["id"]
    listed = client.get(f"/v1/projects/{project_id}/sessions/{session_id}/messages")
    assert listed.status_code == 200
    assert listed.json()["items"] == []


def test_session_not_found(client: TestClient, project_id: str) -> None:
    response = client.get(f"/v1/projects/{project_id}/sessions/{uuid4()}")
    assert response.status_code == 404


def test_voice_token_is_room_scoped_and_project_authorized(
    client: TestClient, project_id: str, test_settings: Settings, monkeypatch
) -> None:
    agent_id, _ = _create_agent_with_published_version(client, project_id)
    session = client.post(f"/v1/projects/{project_id}/sessions", json={"agent_id": agent_id}).json()
    monkeypatch.setattr(test_settings, "livekit_url", "wss://test.livekit.invalid")
    monkeypatch.setattr(test_settings, "livekit_api_key", "test-key")
    monkeypatch.setattr(test_settings, "livekit_api_secret", "test-secret")
    path = f"/v1/projects/{project_id}/sessions/{session['id']}/voice-token"

    def fake_token(*_args, **kwargs):
        return LiveKitParticipantToken(
            url="wss://test.livekit.invalid",
            room_name=kwargs["room_name"],
            identity="browser-test",
            token="test-jwt",
        )

    with patch(
        "xymphony_api.routes.sessions.mint_participant_token", side_effect=fake_token
    ) as mint:
        response = client.post(path)
    assert response.status_code == 200
    room = response.json()["room_name"]
    assert room.startswith(f"xymphony-session-{session['id'].replace('-', '')}-")
    assert response.json()["token"] == "test-jwt"
    assert "secret" not in response.json()
    assert mint.call_args.kwargs["can_publish_sources"] == ["microphone"]
    assert mint.call_args.kwargs["can_publish_data"] is False
    assert mint.call_args.kwargs["ttl_seconds"] == 600
    fetched = client.get(f"/v1/projects/{project_id}/sessions/{session['id']}")
    assert fetched.json()["livekit_room"] == room
    assert fetched.json()["agent_version_id"] == session["agent_version_id"]

    unauthenticated = client.post(path, headers={"Authorization": ""})
    assert unauthenticated.status_code == 401
    foreign = client.post(f"/v1/projects/{uuid4()}/sessions/{session['id']}/voice-token")
    assert foreign.status_code == 404

    stopped = client.post(f"/v1/projects/{project_id}/sessions/{session['id']}/stop")
    assert stopped.status_code == 200
    assert stopped.json()["status"] == "paused"
    assert stopped.json()["livekit_room"] is None
    assert (
        client.post(f"/v1/projects/{project_id}/sessions/{session['id']}/stop").status_code == 200
    )

    blocked = client.post(
        f"/v1/projects/{project_id}/sessions/{session['id']}/messages",
        json={"content": "Still there?"},
    )
    assert blocked.status_code == 409
    assert blocked.json()["code"] == "session_paused"

    resumed = client.post(f"/v1/projects/{project_id}/sessions/{session['id']}/resume")
    assert resumed.status_code == 200
    assert resumed.json()["id"] == session["id"]
    assert resumed.json()["agent_version_id"] == session["agent_version_id"]
    assert resumed.json()["status"] == "initializing"
    assert (
        client.post(f"/v1/projects/{project_id}/sessions/{session['id']}/resume").status_code == 200
    )
    with patch("xymphony_api.routes.sessions.mint_participant_token", side_effect=fake_token):
        reconnected = client.post(path)
    assert reconnected.status_code == 200
    assert reconnected.json()["room_name"] != room

    completed = client.post(f"/v1/projects/{project_id}/sessions/{session['id']}/complete")
    assert completed.status_code == 200
    assert completed.json()["status"] == "completed"
    assert completed.json()["ended_at"] is not None
    assert (
        client.post(f"/v1/projects/{project_id}/sessions/{session['id']}/resume").status_code == 409
    )
    assert client.post(path).status_code == 409
    for action in ("stop", "resume", "complete"):
        assert (
            client.post(f"/v1/projects/{uuid4()}/sessions/{session['id']}/{action}").status_code
            == 404
        )


def test_worker_failure_pauses_logical_session_and_fails_uncertain_run(
    client: TestClient, project_id: str, test_engine: Engine, monkeypatch
) -> None:
    agent_id, _ = _create_agent_with_published_version(client, project_id)
    session = client.post(f"/v1/projects/{project_id}/sessions", json={"agent_id": agent_id}).json()
    session_id = session["id"]
    factory = sessionmaker(bind=test_engine, expire_on_commit=False)
    workflow_id, version_id, run_id = uuid4(), uuid4(), uuid4()
    room = "assigned-voice-room"
    with factory.begin() as sql:
        row = sql.get(SessionRow, session_id)
        assert row is not None
        row.livekit_room = room
        row.status = "active"
        sql.add(WorkflowRow(
            id=workflow_id, organization_id=row.organization_id, project_id=row.project_id,
            name="Worker failure test", description="", created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        ))
        sql.flush()
        sql.add(WorkflowVersionRow(
            id=version_id, workflow_id=workflow_id, organization_id=row.organization_id,
            project_id=row.project_id, version_n=1, status="published",
            graph={"nodes": [], "edges": []}, created_at=datetime.now(UTC),
        ))
        sql.flush()
        sql.add(WorkflowRunRow(
            id=run_id, organization_id=row.organization_id, project_id=row.project_id,
            session_id=row.id, workflow_version_id=version_id, status="running",
            current_node_id="tool", completed_node_ids=["start"], outputs={}, variables={},
        ))
    monkeypatch.setattr(worker_main, "get_session_factory", lambda _settings: factory)
    worker_main.mark_worker_failed(UUID(session_id), "stale-room")
    worker_main.mark_worker_failed(UUID(session_id), room)
    fetched = client.get(f"/v1/projects/{project_id}/sessions/{session_id}").json()
    assert fetched["status"] == "paused"
    assert fetched["livekit_room"] is None
    assert fetched["ended_at"] is None
    assert fetched["error_code"] == "voice_worker_failed"
    with factory() as sql:
        run = sql.get(WorkflowRunRow, run_id)
        assert run is not None
        assert run.status == "failed"
        assert run.error_code == "voice_worker_failed"
    resumed = client.post(f"/v1/projects/{project_id}/sessions/{session_id}/resume")
    assert resumed.status_code == 200
    assert resumed.json()["status"] == "initializing"
    assert resumed.json()["error_code"] is None
    assert resumed.json()["id"] == session_id
