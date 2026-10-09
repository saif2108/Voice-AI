"""API -> retrieval -> runtime -> pinned SQL source -> durable answer regressions."""

import json
from dataclasses import replace
from hashlib import sha256
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from tests.integration.conftest import BINDING
from tests.integration.job_helpers import drain_jobs
from xymphony_api.execution_models import ExecutionBudgetRow
from xymphony_api.grounding import PostgresGroundingRepository
from xymphony_api.models import ContextSnapshotRow, DocumentChunkRow
from xymphony_contracts.grounding import GroundingSource
from xymphony_providers.fake_llm import FakeLLMProvider, FakeLLMResponse
from xymphony_runtime.context import RuntimeContext
from xymphony_runtime.errors import KnowledgeUnavailableError

FACT = (
    "Identifier ORCHID-FJORD-482; amount 128.75; release v5.9; "
    'date 2026-10-09T08:15:00Z; name "Aurora"; path C:\\facts.'
)


@pytest.fixture
def grounded(client, project_id, db_session):
    agent = client.post(f"/v1/projects/{project_id}/agents", json={"name": "Exact facts"}).json()
    base = f"/v1/projects/{project_id}/agents/{agent['id']}/versions"
    kb = client.post(
        f"/v1/projects/{project_id}/knowledge-bases", json={"name": "Exact facts"}
    ).json()
    document = client.post(
        f"/v1/knowledge-bases/{kb['id']}/documents",
        json={"name": "facts.txt", "content": FACT},
    ).json()
    drain_jobs()
    chunk = db_session.scalar(
        select(DocumentChunkRow).where(DocumentChunkRow.document_id == document["id"])
    )
    assert chunk is not None

    def session(*, budget=4, attach=True):
        version = client.post(
            base,
            json={
                "instructions": "Answer from exact document facts",
                **BINDING,
                "intelligence": {
                    "grounding": {"citations_required": True},
                    "execution": {"budget": {"model_calls": budget}},
                },
            },
        ).json()
        if attach:
            assert (
                client.post(
                    f"{base}/{version['id']}/knowledge-bases", json={"knowledge_base_id": kb["id"]}
                ).status_code
                == 201
            )
        assert client.post(f"{base}/{version['id']}/publish").status_code == 200
        created = client.post(
            f"/v1/projects/{project_id}/sessions", json={"agent_id": agent["id"]}
        ).json()
        return created, f"/v1/projects/{project_id}/sessions/{created['id']}"

    return chunk, session


def quote(chunk, text=FACT):
    return json.dumps({"quotes": [{"source_id": str(chunk.id), "text": text}]})


def provider(monkeypatch, *answers):
    llm = FakeLLMProvider(responses=[FakeLLMResponse(chunks=[a]) for a in answers])
    monkeypatch.setattr("xymphony_api.text_turn.create_llm_provider", lambda *_a, **_kw: llm)
    return llm


@pytest.mark.parametrize("first", ["exact", "hyphen", "missing", "invalid"])
def test_exact_answers_repair_and_survive_reload(
    client, project_id, db_session, monkeypatch, grounded, first
):
    chunk, create = grounded
    session, path = create()
    initial = {
        "exact": quote(chunk),
        "hyphen": f"ORCHID‑FJORD‑482 [source:{chunk.id}]",
        "missing": "ORCHID-FJORD-482",
        "invalid": "ORCHID-FJORD-482 [source:made-up]",
    }[first]
    llm = provider(monkeypatch, initial, quote(chunk))
    response = client.post(
        f"{path}/messages",
        json={"content": "What are the exact identifier, amount, release and date?"},
    )
    assert response.status_code == 200, response.text
    expected = f"{FACT} [source:{chunk.id}]"
    messages = client.get(f"{path}/messages").json()["items"]
    assert [m["parts"][0]["payload"]["text"] for m in messages if m["role"] == "assistant"] == [
        expected
    ]
    assert len(llm.requests) == (1 if first == "exact" else 2)
    records = client.get(f"{path}/grounding").json()["items"]
    supported = [r for r in records if r["manifest"]["quote_support"]]
    assert supported
    for record in supported:
        manifest = record["manifest"]
        assert manifest["answer_sha256"] == sha256(expected.encode()).hexdigest()
        support = manifest["quote_support"][0]
        source = client.get(
            f"/v1/projects/{project_id}/grounding/{record['request_id']}/sources/{chunk.id}"
        )
        assert source.status_code == 200
        assert source.json()["content"][support["source_start"] : support["source_end"]] == FACT
    snapshots = db_session.scalars(
        select(ContextSnapshotRow).where(ContextSnapshotRow.session_id == UUID(session["id"]))
    ).all()
    assert len({s.turn_id for s in snapshots}) == 1
    assert len({s.manifest["model"] for s in snapshots}) == 1
    assert client.get(path.replace(str(project_id), str(uuid4()))).status_code == 404


@pytest.mark.parametrize("bad", ["unsupported", "numeric", "wrong_source"])
def test_invalid_claim_never_persists_after_one_repair(client, monkeypatch, grounded, bad):
    chunk, create = grounded
    _, path = create()
    answer = {
        "unsupported": quote(chunk, "The project is worth a million dollars."),
        "numeric": quote(chunk, "128.7"),
        "wrong_source": json.dumps({"quotes": [{"source_id": str(uuid4()), "text": FACT}]}),
    }[bad]
    llm = provider(monkeypatch, answer)
    response = client.post(
        f"{path}/messages", json={"content": "What is the exact project identifier?"}
    )
    assert response.status_code == 503, response.text
    assert len(llm.requests) == 2
    assert not [
        m for m in client.get(f"{path}/messages").json()["items"] if m["role"] == "assistant"
    ]


def test_regeneration_shares_execution_model_budget(client, db_session, monkeypatch, grounded):
    chunk, create = grounded
    session, path = create(budget=1)
    llm = provider(monkeypatch, "missing citation", quote(chunk))
    response = client.post(f"{path}/messages", json={"content": "What is the identifier?"})
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "execution_control_rejected"
    assert "model_calls budget" in response.text
    assert len(llm.requests) == 1
    snapshot = db_session.scalar(
        select(ContextSnapshotRow).where(ContextSnapshotRow.session_id == UUID(session["id"]))
    )
    budget = db_session.get(ExecutionBudgetRow, snapshot.turn_id)
    assert budget.consumed["model_calls"] == 1
    assert not [
        m for m in client.get(f"{path}/messages").json()["items"] if m["role"] == "assistant"
    ]


@pytest.mark.parametrize("field", ["project_id", "organization_id", "agent_id", "agent_version_id"])
def test_grounding_restore_rejects_context_scope_mutation(db_session, grounded, field):
    chunk, create = grounded
    session, _ = create()
    context = RuntimeContext(
        session_id=UUID(session["id"]),
        organization_id=UUID(session["organization_id"]),
        project_id=UUID(session["project_id"]),
        agent_id=UUID(session["agent_id"]),
        agent_version_id=UUID(session["agent_version_id"]),
        config_hash=session["config_hash"],
    )
    source = GroundingSource(
        document_id=chunk.document_id,
        chunk_id=chunk.id,
        generation_id=chunk.generation_id,
        content_sha256=sha256(chunk.content.encode()).hexdigest(),
        end=len(chunk.content),
    )
    repo = PostgresGroundingRepository(sessionmaker(bind=db_session.get_bind()))
    assert repo.restore(context, (source,))[0].content == chunk.content
    with pytest.raises(KnowledgeUnavailableError, match="scope mismatch"):
        repo.restore(replace(context, **{field: uuid4()}), (source,))
