"""Real HTTP/auth/SQL ownership boundaries; JWT signing is local with synthetic keys."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from xymphony_api.auth import issue_token
from xymphony_api.config import Settings, get_settings
from xymphony_api.db import reset_engine
from xymphony_api.deps import get_db_session
from xymphony_api.main import create_app
from xymphony_api.models import MembershipRow, OrganizationRow, ProjectRow, UserRow


@pytest.fixture
def http(factory, seeded, monkeypatch):
    raw = factory.kw["bind"].url.render_as_string(hide_password=False)
    monkeypatch.setenv("DATABASE_URL", raw)
    for gate in (
        "VOICE_ENABLED",
        "TELEPHONY_ENABLED",
        "MESSAGING_ENABLED",
        "CLAIM_MEDIA_ENABLED",
        "CLAIM_AUDIO_STT_ENABLED",
        "CLAIM_AUDIO_STT_UPLOAD_AUTHORIZED",
        "HANDOFF_ENABLED",
    ):
        monkeypatch.setenv(gate, "false")
    settings = Settings(
        _env_file=None,
        database_url=raw,
        auth_jwt_secret="offline-voice-regression-signing-key",
        voice_enabled=True,
        livekit_url="wss://synthetic.invalid",
        livekit_api_key="synthetic-key",
        livekit_api_secret="synthetic-secret-for-offline-tokens",
    )
    actor = uuid4()
    with factory.begin() as sql:
        sql.add(UserRow(id=actor, email=actor.hex + "@synthetic.invalid", password_hash="!"))
        sql.flush()
        sql.add(MembershipRow(organization_id=seeded.organization_id, user_id=actor, role="owner"))

    def database():
        with factory.begin() as sql:
            yield sql

    get_settings.cache_clear()
    reset_engine()
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_db_session] = database
    try:
        with TestClient(app) as client:
            client.headers["Authorization"] = "Bearer " + issue_token(actor, settings)
            yield client, actor, settings
    finally:
        app.dependency_overrides.clear()
        reset_engine()
        get_settings.cache_clear()


def test_real_token_retries_and_connection_stop_are_fenced(http, seeded):
    client, _, _ = http
    base = f"/v1/projects/{seeded.project_id}/sessions/{seeded.id}"
    first_id = str(uuid4())
    first = client.post(base + "/voice-token", json={"connection_id": first_id})
    retry = client.post(base + "/voice-token", json={"connection_id": first_id})
    assert first.status_code == retry.status_code == 200
    assert first.json()["identity"] == retry.json()["identity"]
    room = first.json()["room_name"]
    assert (
        client.post(base + "/voice-token", json={"connection_id": str(uuid4())}).status_code == 409
    )
    assert client.post(base + "/voice-stop", json={"room_name": room}).status_code == 200
    new = client.post(base + "/voice-token", json={"connection_id": str(uuid4())})
    assert new.status_code == 200
    stale_stop = client.post(base + "/voice-stop", json={"room_name": room})
    assert stale_stop.status_code == 200
    assert stale_stop.json()["livekit_room"] == new.json()["room_name"]
    assert stale_stop.json()["status"] == "initializing"


def test_room_injection_is_rejected_without_a_worker_request(http, seeded):
    client, _, _ = http
    result = client.post(
        f"/v1/projects/{seeded.project_id}/sessions",
        json={
            "agent_id": str(seeded.agent_id),
            "livekit_room": "unowned-room",
        },
    )
    assert result.status_code == 422 and result.json()["code"] == "room_server_owned"


def test_new_ownership_routes_preserve_viewer_and_tenant_isolation(http, seeded, factory):
    client, actor, _ = http
    base = f"/v1/projects/{seeded.project_id}/sessions/{seeded.id}"
    with factory.begin() as sql:
        membership = sql.query(MembershipRow).filter_by(user_id=actor).one()
        membership.role = "viewer"
    assert (
        client.post(base + "/voice-token", json={"connection_id": str(uuid4())}).status_code == 403
    )
    assert client.post(base + "/voice-stop", json={"room_name": "other-room"}).status_code == 403
    other_org, other_project = uuid4(), uuid4()
    with factory.begin() as sql:
        sql.add(
            OrganizationRow(id=other_org, name="Unrelated synthetic tenant", slug=other_org.hex)
        )
        sql.flush()
        sql.add(
            ProjectRow(
                id=other_project, organization_id=other_org, name="Other", slug=other_project.hex
            )
        )
    other = f"/v1/projects/{other_project}/sessions/{seeded.id}"
    assert (
        client.post(other + "/voice-token", json={"connection_id": str(uuid4())}).status_code == 404
    )
    assert client.post(other + "/voice-stop", json={"room_name": "other-room"}).status_code == 404
    client.headers.pop("Authorization")
    assert (
        client.post(base + "/voice-token", json={"connection_id": str(uuid4())}).status_code == 401
    )
