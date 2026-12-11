"""Execution summaries stay linked to turns and scoped to a project."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.integration.test_text_turn import _agent_version, _create_session, _publish
from xymphony_api.models import OrganizationRow, ProjectRow
from xymphony_providers.fake_llm import FakeLLMProvider


def test_text_turn_trace_query_and_project_isolation(
    client: TestClient,
    project_id: str,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "xymphony_api.text_turn.create_llm_provider",
        lambda *_args, **_kwargs: FakeLLMProvider(chunks=["Traced answer."]),
    )
    agent_id, version_id = _agent_version(client, project_id)
    _publish(client, project_id, agent_id, version_id)
    session_id = _create_session(client, project_id, agent_id, version_id)
    sent = client.post(
        f"/v1/projects/{project_id}/sessions/{session_id}/messages",
        json={"content": "Trace this"},
    )
    assert sent.status_code == 200
    response = client.get(
        f"/v1/projects/{project_id}/execution/operations", params={"session_id": session_id}
    )
    assert response.status_code == 200
    items = response.json()["items"]
    assert {item["kind"] for item in items} >= {"agent.turn", "llm.call", "llm.provider"}
    assert len({item["trace_id"] for item in items}) == 1
    assert all(item["duration_ms"] >= 0 for item in items)
    assert all("content" not in item["attributes"] for item in items)
    assert len({item["turn_id"] for item in items}) == 1

    foreign_org = OrganizationRow(name="Foreign", slug=f"foreign-{uuid4().hex[:8]}")
    db_session.add(foreign_org)
    db_session.flush()
    foreign_project = ProjectRow(
        organization_id=foreign_org.id,
        name="Foreign project",
        slug=f"foreign-{uuid4().hex[:8]}",
    )
    db_session.add(foreign_project)
    db_session.commit()
    denied = client.get(f"/v1/projects/{foreign_project.id}/execution/operations")
    assert denied.status_code == 404
