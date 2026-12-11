"""Real project totals and safe knowledge deletion against PostgreSQL/pgvector."""

from uuid import UUID, uuid4

from sqlalchemy import func, select

from tests.integration.conftest import BINDING
from xymphony_api.models import (
    ConversationMessageRow,
    DocumentChunkRow,
    DocumentRow,
    KnowledgeBaseRow,
    ProjectRow,
    SessionRow,
)


def test_overview_counts_are_not_paginated_and_refresh_after_delete(client, project_id):
    prefix = f"/v1/projects/{project_id}"
    assert client.get(prefix + "/overview").json()["total_agents"] == 0
    ids = [
        client.post(prefix + "/agents", json={"name": f"Agent {i}"}).json()["id"] for i in range(23)
    ]
    assert len(client.get(prefix + "/agents").json()["items"]) == 20
    result = client.get(prefix + "/overview")
    assert result.status_code == 200
    assert result.json()["total_agents"] == 23
    assert len(result.json()["recent_agents"]) == 5
    assert result.json()["total_sessions"] == 0
    assert result.json()["message_count"] == 0
    assert client.delete(prefix + f"/agents/{ids[0]}").status_code == 204
    assert client.get(prefix + "/overview").json()["total_agents"] == 22
    assert client.get(prefix + "/overview", headers={"Authorization": ""}).status_code == 401
    assert client.get(f"/v1/projects/{uuid4()}/overview").status_code == 404


def test_delete_cascades_documents_vectors_and_draft_bindings(client, project_id, db_session):
    prefix = f"/v1/projects/{project_id}"
    kb = client.post(prefix + "/knowledge-bases", json={"name": "Disposable"}).json()
    kb_id = UUID(kb["id"])
    # Real vectors and FKs; extraction/embedding generation has its own regression suite.
    doc = DocumentRow(knowledge_base_id=kb_id, name="Facts", content="PRIVATE-7319")
    db_session.add(doc)
    db_session.flush()
    chunk = DocumentChunkRow(
        document_id=doc.id, chunk_index=0, content="PRIVATE-7319", embedding=[0.1] * 384
    )
    db_session.add(chunk)
    db_session.commit()
    doc_id = doc.id
    agent = client.post(prefix + "/agents", json={"name": "Draft"}).json()
    versions = prefix + f"/agents/{agent['id']}/versions"
    version = client.post(versions, json={"instructions": "Use knowledge", **BINDING}).json()
    association = versions + f"/{version['id']}/knowledge-bases"
    assert client.post(association, json={"knowledge_base_id": str(kb_id)}).status_code == 201
    assert client.delete(prefix + f"/knowledge-bases/{kb_id}").status_code == 204
    db_session.expire_all()
    assert db_session.get(KnowledgeBaseRow, kb_id) is None
    assert (
        db_session.scalar(
            select(func.count()).select_from(DocumentRow).where(DocumentRow.id == doc_id)
        )
        == 0
    )
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(DocumentChunkRow)
            .where(DocumentChunkRow.document_id == doc_id)
        )
        == 0
    )
    assert client.get(association).json()["items"] == []
    assert client.get(f"/v1/knowledge-bases/{kb_id}/documents").status_code == 404


def test_published_knowledge_cannot_be_deleted(client, project_id, db_session):
    prefix = f"/v1/projects/{project_id}"
    kb = client.post(prefix + "/knowledge-bases", json={"name": "Pinned"}).json()
    agent = client.post(prefix + "/agents", json={"name": "Published"}).json()
    versions = prefix + f"/agents/{agent['id']}/versions"
    version = client.post(versions, json={"instructions": "Use knowledge", **BINDING}).json()
    assert (
        client.post(
            versions + f"/{version['id']}/knowledge-bases", json={"knowledge_base_id": kb["id"]}
        ).status_code
        == 201
    )
    assert client.post(versions + f"/{version['id']}/publish").status_code == 200
    assert (
        client.post(
            prefix + "/sessions", json={"agent_id": agent["id"], "agent_version_id": version["id"]}
        ).status_code
        == 201
    )
    response = client.delete(prefix + f"/knowledge-bases/{kb['id']}")
    assert response.status_code == 409
    assert response.json()["code"] == "knowledge_base_in_use"
    assert client.get(prefix + "/knowledge-bases").json()["items"][0]["id"] == kb["id"]
    session = db_session.scalar(select(SessionRow).where(SessionRow.agent_id == UUID(agent["id"])))
    session.status = "active"
    db_session.add(
        ConversationMessageRow(
            session_id=session.id,
            turn_id=uuid4(),
            organization_id=session.organization_id,
            role="assistant",
            sequence=1,
            parts=[{"type": "text", "payload": {"text": "Hello"}}],
        )
    )
    db_session.commit()
    overview = client.get(prefix + "/overview").json()
    assert overview["total_sessions"] == 1
    assert overview["active_sessions"] == 1
    assert overview["message_count"] == 1


def test_delete_is_project_scoped_and_viewer_read_only(client, project_id, db_session):
    prefix = f"/v1/projects/{project_id}"
    kb = client.post(prefix + "/knowledge-bases", json={"name": "Private"}).json()
    project = db_session.get(ProjectRow, UUID(project_id))
    other = ProjectRow(organization_id=project.organization_id, name="Other", slug=uuid4().hex)
    db_session.add(other)
    db_session.commit()
    assert client.delete(f"/v1/projects/{other.id}/knowledge-bases/{kb['id']}").status_code == 404
    assert client.get(f"/v1/projects/{other.id}/overview").json()["total_agents"] == 0
    email = f"viewer-{uuid4().hex}@example.invalid"
    registered = client.post(
        "/v1/auth/register",
        json={
            "email": email,
            "password": "test-only-long-password",
            "organization_name": "Viewer",
            "project_name": "Viewer",
        },
    ).json()
    assert client.get(f"/v1/projects/{registered['project_id']}/overview").status_code == 404
    assert (
        client.post(prefix + "/memberships", json={"email": email, "role": "viewer"}).status_code
        == 201
    )
    headers = {"Authorization": f"Bearer {registered['access_token']}"}
    assert client.get(prefix + "/overview", headers=headers).status_code == 200
    assert (
        client.delete(prefix + f"/knowledge-bases/{kb['id']}", headers=headers).status_code == 403
    )
    assert (
        client.delete(
            prefix + f"/knowledge-bases/{kb['id']}", headers={"Authorization": ""}
        ).status_code
        == 401
    )
