import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from uuid import UUID, uuid4

import pytest

from tests.integration.job_helpers import indexed_document
from xymphony_api.config import get_settings
from xymphony_api.db import get_session_factory
from xymphony_api.index_jobs import execute_index
from xymphony_api.job_models import JobRow
from xymphony_api.jobs import JobLedger
from xymphony_api.models import DocumentRow
from xymphony_runtime_worker.background import execute_job


class Embeddings:
    def embed_many(self, texts):
        return [[1.0] + [0.0] * 383 for _ in texts]


def test_index_job_claim_takeover_cancel_and_previous_generation(client, project_id, monkeypatch):
    monkeypatch.setattr("xymphony_api.text_turn._embedding_provider", lambda: Embeddings())
    kb = client.post(
        f"/v1/projects/{project_id}/knowledge-bases", json={"name": "Generations"}
    ).json()
    path = f"/v1/knowledge-bases/{kb['id']}/documents"
    pending = client.post(path, json={"name": "Facts", "content": "The code is AURORA-4827"}).json()
    assert not pending["indexed"]
    ledger = JobLedger(get_session_factory(get_settings()))
    barrier = Barrier(2)

    def claim(worker):
        barrier.wait(timeout=5)
        return ledger.claim(worker)

    with ThreadPoolExecutor(max_workers=2) as pool:
        claims = list(pool.map(claim, [uuid4(), uuid4()]))
    assert sum(job is not None for job in claims) == 1
    original = next(job for job in claims if job is not None)
    with ledger.factory.begin() as sql:
        sql.get(JobRow, original.id).lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    recovered = ledger.claim(uuid4())
    assert recovered.generation == original.generation + 1
    with pytest.raises(RuntimeError, match="ownership lost"):
        execute_index(ledger.factory, original)
    asyncio.run(execute_job(ledger, recovered))
    indexed = client.get(path).json()["items"][0]
    assert indexed["indexed"] and indexed["chunk_count"] > 0
    old_generation = indexed["active_generation_id"]
    reindex = client.post(path + f"/{indexed['id']}/reindex")
    assert reindex.status_code == 202
    cancelled = client.post(f"/v1/projects/{project_id}/jobs/{reindex.json()['job_id']}/cancel")
    assert cancelled.json()["status"] == "cancelled"
    with ledger.factory() as sql:
        document = sql.get(DocumentRow, UUID(indexed["id"]))
        assert str(document.active_generation_id) == old_generation
    assert client.get(path).json()["items"][0]["indexed"]
    assert client.get(f"/v1/projects/{uuid4()}/jobs/{original.id}").status_code == 404


def test_failed_reindex_preserves_last_generation(client, project_id, monkeypatch):
    monkeypatch.setattr("xymphony_api.text_turn._embedding_provider", lambda: Embeddings())
    kb = client.post(
        f"/v1/projects/{project_id}/knowledge-bases", json={"name": "Preserved"}
    ).json()
    path = f"/v1/knowledge-bases/{kb['id']}/documents"
    pending = client.post(
        path, json={"name": "Facts", "content": "The identifier is ORCHID"}
    ).json()
    indexed = indexed_document(client, kb["id"], pending)
    reindex = client.post(path + f"/{indexed['id']}/reindex").json()
    ledger = JobLedger(get_session_factory(get_settings()))
    job = ledger.claim(uuid4())
    ledger.fail(job, category="embedding_unavailable", retryable=False)
    listed = client.get(path).json()["items"][0]
    assert listed["indexed"]
    assert listed["active_generation_id"] == indexed["active_generation_id"]
    assert listed["indexing_status"] == "failed"
    assert (
        client.post(f"/v1/projects/{project_id}/jobs/{reindex['job_id']}/retry").status_code == 200
    )
    job = ledger.claim(uuid4())
    execute_index(ledger.factory, job)
    ledger.finish(job)
    assert client.get(path).json()["items"][0]["indexing_status"] == "completed"


def test_poison_job_and_retry_ceiling(client, project_id, monkeypatch):

    monkeypatch.setattr("xymphony_api.text_turn._embedding_provider", lambda: Embeddings())
    kb = client.post(f"/v1/projects/{project_id}/knowledge-bases", json={"name": "Ceiling"}).json()
    client.post(
        f"/v1/knowledge-bases/{kb['id']}/documents",
        json={"name": "Text", "content": "A durable retry test"},
    )
    ledger = JobLedger(get_session_factory(get_settings()))
    job = ledger.claim(uuid4())
    with ledger.factory.begin() as sql:
        sql.get(JobRow, job.id).max_attempts = 2
    ledger.fail(job, category="temporary", retryable=True)
    with ledger.factory.begin() as sql:
        sql.get(JobRow, job.id).available_at = datetime.now(UTC) - timedelta(seconds=1)
    second = ledger.claim(uuid4())
    assert second.attempt == 2
    ledger.fail(second, category="temporary", retryable=True)
    assert ledger.claim(uuid4()) is None
    with ledger.factory.begin() as sql:
        row = sql.get(JobRow, second.id)
        assert row.status == "failed"
        row.status, row.attempt, row.kind = "queued", 0, "poison"
        row.available_at = datetime.now(UTC) - timedelta(seconds=1)
    poison = ledger.claim(uuid4())
    asyncio.run(execute_job(ledger, poison))
    with ledger.factory() as sql:
        row = sql.get(JobRow, poison.id)
        assert row.status == "failed" and row.attempt == 1


def test_kb_deleted_while_native_indexing_rejects_publication(client, project_id, monkeypatch):
    from threading import Event

    entered, release = Event(), Event()

    class BlockingEmbeddings(Embeddings):
        def embed_many(self, texts):
            entered.set()
            assert release.wait(timeout=5)
            return super().embed_many(texts)

    monkeypatch.setattr("xymphony_api.text_turn._embedding_provider", lambda: BlockingEmbeddings())
    kb = client.post(
        f"/v1/projects/{project_id}/knowledge-bases", json={"name": "Deleted while indexing"}
    ).json()
    pending = client.post(
        f"/v1/knowledge-bases/{kb['id']}/documents",
        json={"name": "Text", "content": "A durable delete test"},
    ).json()
    ledger = JobLedger(get_session_factory(get_settings()))
    job = ledger.claim(uuid4())
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(execute_index, ledger.factory, job)
        assert entered.wait(timeout=3)
        try:
            assert (
                client.delete(f"/v1/projects/{project_id}/knowledge-bases/{kb['id']}").status_code
                == 204
            )
        finally:
            release.set()
        from xymphony_api.errors import NotFoundError

        with pytest.raises(NotFoundError, match="removed during indexing"):
            future.result(timeout=5)
    with ledger.factory() as sql:
        assert sql.get(DocumentRow, UUID(pending["id"])) is None
