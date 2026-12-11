from multiprocessing import get_context
from uuid import UUID, uuid4

from sqlalchemy import text

from tests.integration.process_helpers import claim_and_wait
from tests.integration.test_background_jobs import Embeddings
from xymphony_api.config import get_settings
from xymphony_api.db import get_session_factory
from xymphony_api.index_jobs import execute_index
from xymphony_api.job_models import JobRow
from xymphony_api.jobs import JobLedger


def test_killed_process_job_is_reclaimed_with_new_generation(client, project_id, monkeypatch):
    monkeypatch.setattr("xymphony_api.text_turn._embedding_provider", lambda: Embeddings())
    kb = client.post(
        f"/v1/projects/{project_id}/knowledge-bases", json={"name": "Killed worker"}
    ).json()
    pending = client.post(
        f"/v1/knowledge-bases/{kb['id']}/documents",
        json={"name": "Fact", "content": "The recovery identifier is ORCHID"},
    ).json()
    settings = get_settings()
    context = get_context("spawn")
    reader, writer = context.Pipe(duplex=False)
    worker_id = uuid4()
    process = context.Process(
        target=claim_and_wait, args=(settings.database_url, str(worker_id), writer)
    )
    process.start()
    writer.close()
    try:
        assert reader.poll(20), "Independent claimant did not acknowledge"
        job_id, generation = reader.recv()
        assert job_id == pending["job_id"]
    finally:
        process.terminate()
        process.join(timeout=10)
        if process.is_alive():
            process.kill()
            process.join(timeout=5)
        reader.close()
    assert not process.is_alive()
    ledger = JobLedger(get_session_factory(settings))
    assert ledger.claim(uuid4()) is None, "Unexpired lease must not be stolen"
    with ledger.factory.begin() as sql:
        sql.execute(
            text(
                "UPDATE background_jobs SET lease_expires_at = clock_timestamp() - "
                "interval '1 second' WHERE id = :id"
            ),
            {"id": UUID(job_id)},
        )
    replacement = ledger.claim(uuid4())
    assert replacement.generation == generation + 1
    execute_index(ledger.factory, replacement)
    ledger.finish(replacement)
    with ledger.factory() as sql:
        assert sql.get(JobRow, replacement.id).status == "completed"
    assert client.get(f"/v1/knowledge-bases/{kb['id']}/documents").json()["items"][0]["indexed"]
