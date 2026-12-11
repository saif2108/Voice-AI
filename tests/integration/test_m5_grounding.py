from uuid import uuid4

from sqlalchemy import select

from tests.integration.conftest import BINDING
from tests.integration.job_helpers import drain_jobs
from xymphony_api.models import DocumentChunkRow
from xymphony_providers.fake_llm import FakeLLMProvider


def test_source_manifest_citation_resolution_and_fabrication_rejection(
    client, project_id, db_session, monkeypatch
):
    agent = client.post(f"/v1/projects/{project_id}/agents", json={"name": "Grounded"}).json()
    base = f"/v1/projects/{project_id}/agents/{agent['id']}/versions"
    version = client.post(
        base,
        json={
            "instructions": "Use the document",
            **BINDING,
            "intelligence": {"grounding": {"citations_required": True}},
        },
    ).json()
    kb = client.post(f"/v1/projects/{project_id}/knowledge-bases", json={"name": "Facts"}).json()
    document = client.post(
        f"/v1/knowledge-bases/{kb['id']}/documents",
        json={
            "name": "facts.txt",
            "content": "The internal project identifier is ORCHID-FJORD-482.",
        },
    ).json()
    drain_jobs()
    client.post(f"{base}/{version['id']}/knowledge-bases", json={"knowledge_base_id": kb["id"]})
    assert client.post(f"{base}/{version['id']}/publish").status_code == 200
    chunk = db_session.scalar(
        select(DocumentChunkRow).where(DocumentChunkRow.document_id == document["id"])
    )
    provider = FakeLLMProvider(chunks=[f"ORCHID-FJORD-482 [source:{chunk.id}]"])
    monkeypatch.setattr("xymphony_api.text_turn.create_llm_provider", lambda *_a, **_kw: provider)
    session = client.post(
        f"/v1/projects/{project_id}/sessions", json={"agent_id": agent["id"]}
    ).json()
    path = f"/v1/projects/{project_id}/sessions/{session['id']}"
    response = client.post(
        f"{path}/messages", json={"content": "What is the internal project identifier?"}
    )
    assert response.status_code == 200, response.text
    assert any(f"[source:{chunk.id}]" in m.content for m in provider.requests[0].messages)
    records = client.get(f"{path}/grounding").json()["items"]
    assert len(records) == 1 and len(records[0]["manifest"]["citations"]) == 1
    source = records[0]["manifest"]["sources"][0]
    assert source["generation_id"] == str(chunk.generation_id)
    from uuid import UUID

    from xymphony_api.repositories import DocumentChunkRepository
    from xymphony_contracts.intelligence import RetrievalFilters

    repository = DocumentChunkRepository(db_session)
    arguments = {
        "agent_version_id": UUID(version["id"]),
        "query": "ORCHID-FJORD-482",
        "query_embedding": list(chunk.embedding),
    }
    assert repository.search_hybrid_scored(
        **arguments, filters=RetrievalFilters(document_ids=(chunk.document_id,))
    )
    assert (
        repository.search_hybrid_scored(
            **arguments, filters=RetrievalFilters(document_ids=(uuid4(),))
        )
        == []
    )
    assert (
        repository.search_hybrid_scored(
            **arguments, filters=RetrievalFilters(knowledge_base_ids=(uuid4(),))
        )
        == []
    )

    request_id = records[0]["request_id"]
    source_path = f"/v1/projects/{project_id}/grounding/{request_id}/sources/{chunk.id}"
    assert "ORCHID-FJORD-482" in client.get(source_path).json()["content"]
    assert client.get(source_path.replace(str(project_id), str(uuid4()))).status_code == 404
    assert client.get(source_path.replace(str(chunk.id), str(uuid4()))).status_code == 404
    provider.chunks = [f"Made up [source:{uuid4()}]"]
    response = client.post(
        f"{path}/messages", json={"content": "What is the internal project identifier?"}
    )
    assert response.status_code == 503, response.text
