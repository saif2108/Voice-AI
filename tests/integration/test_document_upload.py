"""Real extraction, embeddings, pgvector and runtime context; LLM is a test adapter."""

import re
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from tests.integration.conftest import BINDING
from tests.integration.job_helpers import indexed_document
from xymphony_api.models import (
    AgentVersionKnowledgeBaseRow,
    DocumentChunkRow,
    KnowledgeBaseRow,
    OrganizationRow,
    ProjectRow,
)
from xymphony_api.repositories import DocumentChunkRepository
from xymphony_api.text_turn import _embedding_provider
from xymphony_providers.fake_llm import FakeLLMProvider

FACTS = (
    "The Xymphony Voice platform uses the fictional project code ZX-4821. "
    "The primary deployment region is Hyderabad. "
    "The maximum concurrent test voice sessions is 17. "
    "The verification phrase is blue-orbit-17."
)


class ContextAnswerProvider(FakeLLMProvider):
    async def stream(self, request, *, cancel):
        # The test response is derived exclusively from the retrieved request,
        # so a broken context path cannot pass with a pre-scripted answer.
        match = re.search(r"project code ([A-Z]+-\d+)", request.system)
        self.chunks = [match.group(1) if match else "No answer in the supplied knowledge."]
        async for chunk in super().stream(request, cancel=cancel):
            yield chunk


@pytest.mark.parametrize("upload", [True, False], ids=["file", "text"])
def test_document_to_pgvector_to_runtime(client, project_id, db_session, monkeypatch, upload):
    kb = client.post(f"/v1/projects/{project_id}/knowledge-bases", json={"name": "Facts"}).json()
    endpoint = f"/v1/knowledge-bases/{kb['id']}/documents"
    response = (
        client.post(
            endpoint + "/upload", files={"file": ("facts.txt", FACTS.encode(), "text/plain")}
        )
        if upload
        else client.post(endpoint, json={"name": "Facts", "content": FACTS})
    )
    assert response.status_code == 201, response.text
    indexed = indexed_document(client, kb["id"], response.json())
    assert indexed["chunk_count"] > 0
    listed = client.get(endpoint).json()["items"]
    assert listed[0]["indexed"] and listed[0]["chunk_count"] > 0
    chunks = list(
        db_session.scalars(
            select(DocumentChunkRow).where(
                DocumentChunkRow.document_id == UUID(response.json()["id"])
            )
        )
    )
    assert chunks and all(len(chunk.embedding) == 384 for chunk in chunks)
    assert all(chunk.search_vector is not None for chunk in chunks)
    assert not _embedding_provider().is_fallback

    agent = client.post(f"/v1/projects/{project_id}/agents", json={"name": "RAG agent"}).json()
    versions = f"/v1/projects/{project_id}/agents/{agent['id']}/versions"
    version = client.post(
        versions, json={"instructions": "Use retrieved knowledge.", **BINDING}
    ).json()
    version_id = UUID(version["id"])
    assert (
        client.post(
            versions + f"/{version_id}/knowledge-bases", json={"knowledge_base_id": kb["id"]}
        ).status_code
        == 201
    )
    assert client.post(versions + f"/{version_id}/publish").status_code == 200
    session = client.post(
        f"/v1/projects/{project_id}/sessions",
        json={
            "agent_id": agent["id"],
            "agent_version_id": str(version_id),
        },
    ).json()
    repository = DocumentChunkRepository(db_session)
    rows = repository.search_hybrid(
        agent_version_id=version_id,
        query="What is the project code?",
        query_embedding=_embedding_provider().embed("What is the project code?"),
    )
    assert rows and "ZX-4821" in rows[0].content
    unrelated = "How do I bake sourdough bread?"
    assert (
        repository.search_hybrid(
            agent_version_id=version_id,
            query=unrelated,
            query_embedding=_embedding_provider().embed(unrelated),
        )
        == []
    )
    other_agent = client.post(f"/v1/projects/{project_id}/agents", json={"name": "Unbound"}).json()
    unbound = client.post(
        f"/v1/projects/{project_id}/agents/{other_agent['id']}/versions",
        json={"instructions": "No knowledge.", **BINDING},
    ).json()
    assert (
        repository.search_hybrid(
            agent_version_id=UUID(unbound["id"]),
            query="project code",
            query_embedding=_embedding_provider().embed("project code"),
        )
        == []
    )

    llm = ContextAnswerProvider()
    monkeypatch.setattr("xymphony_api.text_turn.create_llm_provider", lambda *a, **kw: llm)
    message_url = f"/v1/projects/{project_id}/sessions/{session['id']}/messages"
    answer = client.post(message_url, json={"content": "What is the project code?"})
    assert answer.status_code == 200, answer.text
    assert answer.json()["content"] == "ZX-4821"
    assert "[Retrieved context]" in llm.requests[0].system
    assert FACTS in llm.requests[0].system
    assert len(client.get(message_url).json()["items"]) == 2


def test_upload_rejects_other_tenant_and_retrieval_filters_bad_binding(
    client, project_id, db_session
):
    org = OrganizationRow(name="Other", slug=uuid4().hex)
    db_session.add(org)
    db_session.flush()
    project = ProjectRow(organization_id=org.id, name="Other", slug=uuid4().hex)
    db_session.add(project)
    db_session.flush()
    kb = KnowledgeBaseRow(organization_id=org.id, project_id=project.id, name="Private")
    db_session.add(kb)
    db_session.commit()
    from xymphony_api.schemas import DocumentCreateRequest
    from xymphony_api.services import DocumentService

    DocumentService(db_session).create_document(
        kb.id, DocumentCreateRequest(name="Private", content=FACTS)
    )
    db_session.commit()
    response = client.post(
        f"/v1/knowledge-bases/{kb.id}/documents/upload",
        files={"file": ("facts.txt", FACTS.encode(), "text/plain")},
    )
    assert response.status_code == 404
    agent = client.post(f"/v1/projects/{project_id}/agents", json={"name": "Isolated"}).json()
    path = f"/v1/projects/{project_id}/agents/{agent['id']}/versions"
    version = client.post(path, json={"instructions": "Isolated", **BINDING}).json()
    assert (
        client.post(
            path + f"/{version['id']}/knowledge-bases", json={"knowledge_base_id": str(kb.id)}
        ).status_code
        == 404
    )
    # Defense in depth even if an invalid association is present in storage.
    db_session.add(
        AgentVersionKnowledgeBaseRow(agent_version_id=UUID(version["id"]), knowledge_base_id=kb.id)
    )
    db_session.commit()
    assert (
        DocumentChunkRepository(db_session).search_hybrid(
            agent_version_id=UUID(version["id"]),
            query="project code",
            query_embedding=_embedding_provider().embed("project code"),
        )
        == []
    )


def test_upload_rejection_is_atomic(client, project_id, monkeypatch):
    kb = client.post(f"/v1/projects/{project_id}/knowledge-bases", json={"name": "Reject"}).json()
    path = f"/v1/knowledge-bases/{kb['id']}/documents"
    for name, data, expected in [
        ("bad.exe", b"test", 415),
        ("empty.txt", b" ", 422),
        ("bad.pdf", b"not a pdf", 422),
    ]:
        assert client.post(path + "/upload", files={"file": (name, data)}).status_code == expected

    def failed_embeddings():
        raise RuntimeError("Model unavailable")

    monkeypatch.setattr("xymphony_api.text_turn._embedding_provider", failed_embeddings)
    uploaded = client.post(path + "/upload", files={"file": ("facts.txt", FACTS.encode())})
    assert uploaded.status_code == 201
    assert not uploaded.json()["indexed"]
    import asyncio

    from xymphony_api.config import get_settings
    from xymphony_api.db import get_session_factory
    from xymphony_api.jobs import JobLedger
    from xymphony_runtime_worker.background import execute_job

    ledger = JobLedger(get_session_factory(get_settings()))
    job = ledger.claim(uuid4())
    asyncio.run(execute_job(ledger, job))
    listed = client.get(path).json()["items"]
    assert len(listed) == 1 and not listed[0]["indexed"]
    assert listed[0]["chunk_count"] == 0
    status = client.get(f"/v1/projects/{project_id}/jobs/{uploaded.json()['job_id']}").json()
    assert status["attempt"] == 1 and status["status"] == "queued"
    assert status["error_category"] == "job_execution_failed"
