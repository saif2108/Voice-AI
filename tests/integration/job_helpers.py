"""Explicitly execute the real consumer against the isolated integration database."""

import asyncio
import os
import re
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
    target = make_url(settings.database_url)
    isolated = os.environ.get("XYMPHONY_ISOLATED_TEST_DATABASE", "")
    assert target.host in {"localhost", "127.0.0.1"} and target.port == 5433
    assert target.database == "xymphony_test" or (
        target.database == isolated and re.fullmatch(r"xymphony_test_claims_[0-9a-f]{16}", isolated)
    )
    ledger = JobLedger(get_session_factory(settings))
    for _ in range(30):
        job = ledger.claim(uuid4())
        if job is None:
            break
        asyncio.run(execute_job(ledger, job))
    with ledger.factory() as sql:
        statuses = list(
            sql.scalars(
                select(JobRow.status).where(
                    JobRow.kind.not_in(
                        ("claim_call", "claim_notification", "claim_pdf", "claim_evidence_scan")
                    )
                )
            )
        )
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
