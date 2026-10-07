"""Explicitly execute the real consumer against the isolated integration database."""

import asyncio
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.engine import make_url

from xymphony_api.config import get_settings
from xymphony_api.db import get_session_factory
from xymphony_api.job_models import JobRow
from xymphony_api.jobs import JobLedger
from xymphony_runtime_worker.background import execute_job


def drain_jobs() -> None:
    settings = get_settings()
    assert make_url(settings.database_url).database == "xymphony_test"
    ledger = JobLedger(get_session_factory(settings))
    for _ in range(30):
        job = ledger.claim(uuid4())
        if job is None:
            break
        asyncio.run(execute_job(ledger, job))
    with ledger.factory() as sql:
        statuses = list(sql.scalars(select(JobRow.status)))
    assert not set(statuses) & {"failed", "queued", "running"}, statuses


def indexed_document(client, knowledge_base_id: str, document: dict) -> dict:
    assert document["indexing_status"] == "queued"
    assert not document["indexed"]
    drain_jobs()
    documents = client.get(f"/v1/knowledge-bases/{knowledge_base_id}/documents").json()["items"]
    indexed = next(item for item in documents if item["id"] == document["id"])
    assert indexed["indexing_status"] == "completed"
    assert indexed["indexed"]
    return indexed
