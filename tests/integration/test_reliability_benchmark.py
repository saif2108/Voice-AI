"""Repeatable local capacity harness; deterministic providers, real PostgreSQL."""

import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median
from threading import Lock
from time import perf_counter, process_time
from uuid import UUID

from sqlalchemy import delete, event, insert, text
from sqlalchemy.orm import sessionmaker

from tests.integration.conftest import BINDING
from tests.integration.job_helpers import drain_jobs, indexed_document
from tests.integration.test_background_jobs import Embeddings
from tests.integration.test_text_turn import _agent_version, _create_session, _publish
from xymphony_api.jobs import JobLedger
from xymphony_api.models import DocumentChunkRow
from xymphony_api.repositories import DocumentChunkRepository
from xymphony_api.worker_coordination import WorkerCoordinator
from xymphony_providers.fake_llm import FakeLLMProvider


def percentiles(values):
    ordered = sorted(values)
    return {
        "p50_ms": median(ordered),
        "p95_ms": ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))],
        "p99_ms": ordered[min(len(ordered) - 1, int(len(ordered) * 0.99))],
    }


def test_local_capacity_measurements(client, project_id, test_engine, db_session, monkeypatch):
    monkeypatch.setattr("xymphony_api.text_turn._embedding_provider", lambda: Embeddings())
    provider = FakeLLMProvider(chunks=["Deterministic capacity response"])
    monkeypatch.setattr("xymphony_api.text_turn.create_llm_provider", lambda *_a, **_k: provider)
    agent, version = _agent_version(client, project_id)
    _publish(client, project_id, agent, version)
    sessions = [_create_session(client, project_id, agent, version) for _ in range(12)]

    def rss_bytes():
        if sys.platform == "win32":
            return int(
                subprocess.check_output(
                    [
                        "powershell",
                        "-NoProfile",
                        "-Command",
                        f"(Get-Process -Id {os.getpid()}).WorkingSet64",
                    ],
                    text=True,
                ).strip()
            )
        import resource

        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024

    started, cpu = perf_counter(), process_time()
    latencies, statuses = [], []
    lock = Lock()

    def turn(session):
        before = perf_counter()
        response = client.post(
            f"/v1/projects/{project_id}/sessions/{session}/messages",
            json={"content": "Capacity check"},
        )
        with lock:
            latencies.append((perf_counter() - before) * 1000)
            statuses.append(response.status_code)

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(turn, sessions))
    assert statuses == [200] * 12
    report = {
        "scope": (
            "local Windows, deterministic LLM, real PostgreSQL/pgvector; not production capacity"
        ),
        "http_concurrency": 4,
        "turns": 12,
        "http_status_counts": {"200": 12},
        "turn_latency": percentiles(latencies),
        "wall_seconds": perf_counter() - started,
        "cpu_seconds": process_time() - cpu,
        "rss_bytes": rss_bytes(),
    }
    coordinator = WorkerCoordinator(sessionmaker(bind=test_engine, expire_on_commit=False))
    process = coordinator.register_process(identity="capacity-harness", capacity=4)
    data = client.get(f"/v1/projects/{project_id}/sessions/{sessions[0]}").json()
    worker = coordinator.register(
        organization_id=UUID(data["organization_id"]),
        project_id=UUID(project_id),
        identity="capacity-harness",
        capacity=20,
        process_id=process,
    )
    voice_candidates = [_create_session(client, project_id, agent, version) for _ in range(20)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        accepted = list(
            pool.map(lambda sid: coordinator.claim(worker, UUID(sid)), voice_candidates)
        )
    assert sum(accepted) == 4
    report["voice_assignment_admission"] = {
        "scope": "real PostgreSQL assignment admission; no audio/provider capacity claim",
        "attempted": 20,
        "capacity": 4,
        "accepted": 4,
        "rejected": 16,
    }
    for sid, owned in zip(voice_candidates, accepted, strict=True):
        if owned:
            coordinator.release(worker, UUID(sid), 1)
    coordinator.stop_process(process)
    kb = client.post(
        f"/v1/projects/{project_id}/knowledge-bases", json={"name": "Benchmark"}
    ).json()
    path = f"/v1/knowledge-bases/{kb['id']}/documents"
    pending = client.post(path, json={"name": "Corpus", "content": "Benchmark seed"}).json()
    document = indexed_document(client, kb["id"], pending)
    # Exercise bounded durable admission independently of external provider quotas.
    for index in range(20):
        assert (
            client.post(
                path, json={"name": f"Queued {index}", "content": "Queue capacity"}
            ).status_code
            == 201
        )
    assert client.post(path, json={"name": "Overflow", "content": "Rejected"}).status_code == 429
    consumer = coordinator.register_process(identity="index-capacity-harness", capacity=2)
    ledger = JobLedger(coordinator.factory)
    with ThreadPoolExecutor(max_workers=4) as pool:
        claims = list(pool.map(lambda _: ledger.claim(consumer), range(4)))
    assert sum(job is not None for job in claims) == 2
    report["index_job_admission"] = {
        "queued": 20,
        "queue_rejections": 1,
        "consumer_capacity": 2,
        "simultaneous_claims": 2,
        "claim_rejections": 2,
    }
    # Return held jobs to the durable queue, then run the real consumer locally.
    with ledger.factory.begin() as sql:
        sql.execute(
            text(
                "UPDATE background_jobs SET lease_expires_at=clock_timestamp() "
                "WHERE worker_id=:worker AND status='running'"
            ),
            {"worker": consumer},
        )
        report["oldest_queued_seconds"] = float(
            sql.scalar(
                text(
                    "SELECT EXTRACT(epoch FROM clock_timestamp()-min(created_at)) "
                    "FROM background_jobs "
                    "WHERE status='queued'"
                )
            )
            or 0
        )
    coordinator.stop_process(consumer)
    drain_jobs()
    report["index_jobs_completed"] = 20
    dataset = client.post(
        f"/v1/projects/{project_id}/evaluations/datasets", json={"name": "Capacity"}
    ).json()["id"]
    assert (
        client.post(
            f"/v1/projects/{project_id}/evaluations/datasets/{dataset}/cases",
            json={
                "input_text": "Capacity",
                "grader": "exact",
                "expected": {"text": "Deterministic capacity response"},
            },
        ).status_code
        == 201
    )
    evaluations = [
        client.post(
            f"/v1/projects/{project_id}/evaluations/datasets/{dataset}/runs",
            json={"agent_id": agent, "agent_version_id": version},
        )
        for _ in range(3)
    ]
    assert [response.status_code for response in evaluations] == [202, 202, 409]
    drain_jobs()
    for response in evaluations[:2]:
        run = client.get(
            f"/v1/projects/{project_id}/evaluations/runs/{response.json()['id']}"
        ).json()
        assert run["status"] == "completed" and run["passed"] == 1
    report["evaluation_admission"] = {"accepted": 2, "rejected": 1, "completed": 2}
    draft = client.post(
        f"/v1/projects/{project_id}/agents/{agent}/versions",
        json={
            "instructions": "Benchmark",
            **BINDING,
        },
    ).json()["id"]
    association = client.post(
        f"/v1/projects/{project_id}/agents/{agent}/versions/{draft}/knowledge-bases",
        json={"knowledge_base_id": kb["id"]},
    )
    assert association.status_code == 201
    generation = UUID(document["active_generation_id"])
    vector = [1.0] + [0.0] * 383
    db_session.execute(
        delete(DocumentChunkRow).where(DocumentChunkRow.document_id == UUID(document["id"]))
    )
    db_session.execute(
        insert(DocumentChunkRow),
        [
            {
                "document_id": UUID(document["id"]),
                "generation_id": generation,
                "chunk_index": n,
                "content": "The benchmark identifier is BENCH-ORCHID-921."
                if n == 4999
                else f"General platform document number {n}.",
                "embedding": vector,
            }
            for n in range(5000)
        ],
    )
    db_session.execute(
        text(
            "UPDATE document_chunks SET search_vector=to_tsvector('english', "
            "content) WHERE document_id=:id"
        ),
        {"id": document["id"]},
    )
    db_session.commit()
    db_session.execute(text("ANALYZE document_chunks"))
    captured = []

    def capture(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith("SELECT document_chunks."):
            captured.append((statement, parameters))

    event.listen(test_engine, "before_cursor_execute", capture)
    try:
        rows = DocumentChunkRepository(db_session).search_hybrid_scored(
            agent_version_id=UUID(draft), query="BENCH-ORCHID-921", query_embedding=vector
        )
    finally:
        event.remove(test_engine, "before_cursor_execute", capture)
    assert any("BENCH-ORCHID-921" in row.content for row, _score in rows)
    statement, parameters = captured[-1]
    plans = {}
    for name, sql, params in (("scoped_hybrid", statement, parameters),):
        samples = []
        with test_engine.connect() as connection:
            for _ in range(5):
                plan = connection.exec_driver_sql(
                    "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql, params
                ).scalar()[0]
                samples.append(plan["Execution Time"])
        plans[name] = {**percentiles(samples), "plan": plan["Plan"]}
    report["retrieval_corpus_chunks"] = 5000
    report["retrieval_query_plans"] = plans
    report["pool_checked_out_after"] = test_engine.pool.checkedout()
    report["pool_size"] = test_engine.pool.size()
    report["total_cpu_seconds"] = process_time() - cpu
    report["rss_bytes_after"] = rss_bytes()
    destination = os.environ.get("XYMPHONY_BENCHMARK_OUTPUT")
    if destination:
        Path(destination).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(
        json.dumps({key: value for key, value in report.items() if key != "retrieval_query_plans"})
    )
