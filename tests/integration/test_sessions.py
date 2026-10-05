from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from tests.integration.conftest import BINDING
from xymphony_api.config import Settings
from xymphony_realtime.livekit_token import LiveKitParticipantToken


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
    session = client.post(
        f"/v1/projects/{project_id}/sessions", json={"agent_id": agent_id}
    ).json()
    monkeypatch.setattr(test_settings, "livekit_url", "wss://test.livekit.invalid")
    monkeypatch.setattr(test_settings, "livekit_api_key", "test-key")
    monkeypatch.setattr(test_settings, "livekit_api_secret", "test-secret")
    room = f"xymphony-session-{session['id'].replace('-', '')}"
    fake = LiveKitParticipantToken(
        url="wss://test.livekit.invalid", room_name=room,
        identity="browser-test", token="test-jwt",
    )
    path = f"/v1/projects/{project_id}/sessions/{session['id']}/voice-token"
    with patch("xymphony_api.routes.sessions.mint_participant_token", return_value=fake) as mint:
        response = client.post(path)
    assert response.status_code == 200
    assert response.json()["room_name"] == room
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
