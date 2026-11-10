"""The acceptance gate exercises the real customer authorization and API route."""

from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from tests.integration.claims.test_browser_intake import intake, login, start  # noqa: F401
from tests.integration.claims.test_customer_delivery import delivery  # noqa: F401
from tests.integration.claims.test_runtime import bound  # noqa: F401
from tests.manual.approved_voice_fixture import ApprovalWindow, install_approval_gate

from xymphony_api.models import SessionRow
from xymphony_api.worker_coordination import WorkerCoordinator
from xymphony_runtime.errors import VoiceExecutionRevoked
from xymphony_runtime_worker.main import assert_voice_execution


def test_gate_authorization_and_failed_start_do_not_consume_approval(intake, tmp_path):  # noqa: F811
    d = intake
    headers = login(d)
    first = start(d, headers)
    assert (
        d["client"]
        .post(
            "/v1/customer/claim/voice-stop", headers=headers, json={"room_name": first["room_name"]}
        )
        .status_code
        == 200
    )
    state = {"status": "armed", "started_at": None, "runtime_id": first["session_id"]}
    window = ApprovalWindow(tmp_path / "window.json", state)
    app = FastAPI()
    app.mount("/", d["client"].app)
    install_approval_gate(app, window, d["factory"], d["project"], d["claim"], window.close)
    with TestClient(app) as client:
        client.cookies.update(d["client"].cookies)
        url = "/v1/customer/claim/voice-token"
        body = {"connection_id": str(uuid4())}
        state["authorized_grant_id"] = str(uuid4())
        assert client.post(url, json=body, headers=headers).status_code == 403
        assert state["started_at"] is None
        state["authorized_grant_id"] = str(d["grant"])
        assert (
            client.post(url, json=body, headers={**headers, "X-CSRF-Token": "invalid"}).status_code
            == 403
        )
        assert (
            client.post(
                url, json=body, headers={**headers, "Origin": "https://invalid.example"}
            ).status_code
            == 403
        )
        assert (
            client.post(
                url, json=body, headers={**headers, "X-Claim-Context": str(uuid4())}
            ).status_code
            == 409
        )
        assert state["started_at"] is None
        response = client.post(url, json=body, headers=headers)
        assert response.status_code == 200, response.text
        assert state["status"] == "running" and state["started_at"] is not None
        assert window.close("test_complete")
        assert client.post(url, json=body, headers=headers).status_code == 409


def test_paused_session_revokes_worker_execution_with_lease(intake, test_settings):  # noqa: F811
    d = intake
    headers = login(d)
    voice = start(d, headers)
    session_id = UUID(voice["session_id"])
    with d["factory"]() as sql:
        row = sql.get(SessionRow, session_id)
        organization = row.organization_id
    coordinator = WorkerCoordinator(d["factory"])
    worker = coordinator.register(
        organization_id=organization, project_id=d["project"], identity="offline-fence"
    )
    assert coordinator.claim(worker, session_id)
    generation = coordinator.generation(worker, session_id)
    with d["factory"].begin() as sql:
        assert_voice_execution(
            sql, test_settings, worker, session_id, generation, voice["room_name"]
        )
    assert (
        d["client"]
        .post(
            "/v1/customer/claim/voice-stop", headers=headers, json={"room_name": voice["room_name"]}
        )
        .status_code
        == 200
    )
    with d["factory"].begin() as sql:
        with pytest.raises(VoiceExecutionRevoked, match="paused"):
            assert_voice_execution(
                sql, test_settings, worker, session_id, generation, voice["room_name"]
            )
        assert sql.get(SessionRow, session_id).status == "paused"
