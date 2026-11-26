"""Real PostgreSQL custom dump and restore into a disposable isolated database."""

import os
import re
import subprocess
from uuid import UUID, uuid4

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from tests.integration.job_helpers import drain_jobs
from tests.integration.test_m3_journey import (
    test_m3_pinned_session_trace_evaluation_and_rollback as seed_m3,
)
from tests.integration.test_workflows import (
    test_workflow_rag_and_tool_nodes_use_existing_runtime_components as seed_workflow,
)
from xymphony_api.config import get_settings
from xymphony_api.repositories import DocumentChunkRepository
from xymphony_api.retrieval import DatabaseRetriever
from xymphony_api.telemetry import flush
from xymphony_api.text_turn import _embedding_provider


def test_complete_database_backup_restore(
    client, project_id, db_session, test_engine, monkeypatch, tmp_path
):
    # Seed using the actual API/runtime/job paths, with explicit deterministic
    # LLM test adapters. Real embeddings and retrieval are retained.
    seed_m3(client, project_id, db_session, test_engine, monkeypatch)
    seed_workflow(client, project_id, monkeypatch)
    drain_jobs()
    assert flush()
    target = "xymphony_test_restore_" + uuid4().hex[:12]
    container_path = "/tmp/" + target + ".dump"
    backup = tmp_path / "database.dump"
    settings = get_settings()
    from sqlalchemy.engine import make_url

    source_url = make_url(settings.database_url)
    isolated = os.environ.get("XYMPHONY_ISOLATED_TEST_DATABASE", "")
    assert source_url.host in {"localhost", "127.0.0.1"} and source_url.port == 5433
    assert source_url.database == "xymphony_test" or (
        source_url.database == isolated
        and re.fullmatch(r"xymphony_test_claims_[0-9a-f]{16}", isolated)
    )
    admin = create_engine(
        source_url.set(database="postgres"), isolation_level="AUTOCOMMIT", hide_parameters=True
    )
    restored_engine = None
    try:
        with admin.connect() as sql:
            sql.execute(text(f'CREATE DATABASE "{target}"'))
        for args in (
            [
                "docker",
                "exec",
                "xymphony-postgres",
                "pg_dump",
                "-U",
                source_url.username,
                "-d",
                source_url.database,
                "-Fc",
                "--no-owner",
                "--no-acl",
                "-f",
                container_path,
            ],
            ["docker", "cp", "xymphony-postgres:" + container_path, str(backup)],
            [
                "docker",
                "exec",
                "xymphony-postgres",
                "pg_restore",
                "-U",
                source_url.username,
                "-d",
                target,
                "--exit-on-error",
                "--no-owner",
                "--no-acl",
                container_path,
            ],
        ):
            subprocess.run(args, check=True, capture_output=True, timeout=60)
        restored_engine = create_engine(source_url.set(database=target), hide_parameters=True)
        tables = [
            "agents",
            "agent_versions",
            "deployments",
            "sessions",
            "conversation_messages",
            "knowledge_bases",
            "documents",
            "document_chunks",
            "workflow_runs",
            "evaluation_runs",
            "evaluation_results",
        ]
        with test_engine.connect() as before, restored_engine.connect() as after:
            assert after.scalar(text("SELECT version_num FROM alembic_version")) == before.scalar(
                text("SELECT version_num FROM alembic_version")
            )
            for table in tables:
                original = before.scalar(text(f"SELECT count(*) FROM {table}"))
                assert original > 0, table
                assert after.scalar(text(f"SELECT count(*) FROM {table}")) == original
            for table in [
                "claim_requests",
                "claim_event_streams",
                "claim_events",
                "claim_access_grants",
                "claim_notification_requests",
                "claim_customer_sessions",
                "claim_customer_attestations",
                "claim_notification_attempts",
                "claim_notification_events",
            ]:
                assert after.scalar(text(f"SELECT count(*) FROM {table}")) == before.scalar(
                    text(f"SELECT count(*) FROM {table}")
                )
            version = after.scalar(
                text("SELECT agent_version_id FROM agent_version_knowledge_bases LIMIT 1")
            )
        with sessionmaker(bind=restored_engine)() as sql:
            results = DatabaseRetriever(
                repository=DocumentChunkRepository(sql),
                embedding_provider=_embedding_provider(),
                agent_version_id=UUID(str(version)),
            ).retrieve(query="What is the internal project identifier?")
            assert any("ORCHID-FJORD-482" in result.content for result in results)
    finally:
        if restored_engine is not None:
            restored_engine.dispose()
        # Target is a generated, checked test identifier, never the dev DB.
        assert target.startswith("xymphony_test_restore_") and target.isidentifier()
        with admin.connect() as sql:
            sql.execute(text(f'DROP DATABASE IF EXISTS "{target}" WITH (FORCE)'))
        admin.dispose()
        subprocess.run(
            ["docker", "exec", "xymphony-postgres", "rm", "--", container_path],
            check=False,
            capture_output=True,
            timeout=10,
        )
