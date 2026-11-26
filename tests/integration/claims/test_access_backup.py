"""Actual pg_dump/pg_restore for new claims data without embedding initialization."""

import asyncio
import subprocess
from uuid import uuid4

from sqlalchemy import create_engine, text
from tests.integration.claims.test_customer_delivery import (
    FakeMessaging,
    claim_job,
    delivery,  # noqa: F401
    login,
)

from xymphony_api.claims.notification_jobs import execute_notification


def test_claim_access_delivery_backup_restore(delivery, test_engine):  # noqa: F811
    d = delivery
    headers = login(d)
    from tests.integration.claims.test_review_evidence import ready

    from xymphony_api.claims.review_jobs import execute_pdf
    from xymphony_api.jobs import JobLedger

    headers, _, body = ready(d, headers)
    http = d["client"]
    assert http.post("/v1/customer/claim/confirm", json=body, headers=headers).status_code == 200
    response = http.post(
        "/v1/customer/claim/exports",
        json={k: v for k, v in body.items() if k.startswith("expected_")},
        headers={**headers, "Idempotency-Key": uuid4().hex},
    )
    assert response.status_code == 200
    ledger = JobLedger(d["factory"])
    job = ledger.claim(uuid4(), kinds=("claim_pdf",), project_id=d["project"])
    execute_pdf(d["factory"], job)
    ledger.finish(job)
    provider = FakeMessaging()
    asyncio.run(execute_notification(d["factory"], claim_job(d), provider, d["settings"]))
    source = test_engine.url
    assert source.host in {"localhost", "127.0.0.1"} and source.port == 5433
    assert source.database.startswith("xymphony_test_claims_")
    target = "xymphony_test_restore_" + uuid4().hex[:12]
    dump = "/tmp/" + target + ".dump"
    admin = create_engine(
        source.set(database="postgres"), isolation_level="AUTOCOMMIT", hide_parameters=True
    )
    restored = None
    try:
        with admin.connect() as sql:
            sql.execute(text(f'CREATE DATABASE "{target}"'))
        for args in [
            (
                "pg_dump",
                "-U",
                source.username,
                "-d",
                source.database,
                "-Fc",
                "--no-owner",
                "--no-acl",
                "-f",
                dump,
            ),
            (
                "pg_restore",
                "-U",
                source.username,
                "-d",
                target,
                "--no-owner",
                "--no-acl",
                "--exit-on-error",
                dump,
            ),
        ]:
            subprocess.run(
                ["docker", "exec", "xymphony-postgres", *args],
                check=True,
                capture_output=True,
                timeout=60,
            )
        restored = create_engine(source.set(database=target), hide_parameters=True)
        with test_engine.connect() as before, restored.connect() as after:
            assert after.scalar(text("SELECT version_num FROM alembic_version")) == before.scalar(
                text("SELECT version_num FROM alembic_version")
            )
            for table in [
                "claim_requests",
                "claim_forms",
                "claim_operations",
                "claim_event_streams",
                "claim_events",
                "claim_access_grants",
                "claim_customer_sessions",
                "claim_notification_requests",
                "claim_notification_attempts",
                "claim_evidence",
                "claim_final_snapshots",
                "claim_exports",
                "claim_review_operations",
            ]:
                count = before.scalar(text(f"SELECT count(*) FROM {table}"))
                assert count > 0
                assert after.scalar(text(f"SELECT count(*) FROM {table}")) == count
            from xymphony_api.claims.evidence_files import sha

            restored_pdf = after.scalar(
                text("SELECT content FROM claim_exports WHERE id=:id"),
                {"id": response.json()["id"]},
            )
            expected_hash = before.scalar(
                text("SELECT content_hash FROM claim_exports WHERE id=:id"),
                {"id": response.json()["id"]},
            )
            assert sha(restored_pdf) == expected_hash
    finally:
        if restored is not None:
            restored.dispose()
        assert target.startswith("xymphony_test_restore_") and target.isidentifier()
        with admin.connect() as sql:
            sql.execute(text(f'DROP DATABASE IF EXISTS "{target}" WITH (FORCE)'))
        admin.dispose()
        subprocess.run(
            ["docker", "exec", "xymphony-postgres", "rm", "--", dump],
            capture_output=True,
            check=False,
            timeout=10,
        )
