"""M7 -> M8/M9 additive upgrade, never against an existing configured database."""

from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, text


def test_m7_upgrade_preserves_source_and_has_private_scoped_artifact_tables(test_engine):
    source = test_engine.url
    assert source.host in {"localhost", "127.0.0.1"} and source.port == 5433
    name = "xymphony_test_media_" + uuid4().hex[:16]
    assert name.isidentifier()
    admin = create_engine(
        source.set(database="postgres"), isolation_level="AUTOCOMMIT", hide_parameters=True
    )
    with admin.connect() as sql:
        sql.execute(text(f'CREATE DATABASE "{name}"'))
    admin.dispose()
    root = Path(__file__).resolve().parents[3]
    config = Config(str(root / "apps/api/alembic.ini"))
    config.set_main_option("script_location", str(root / "apps/api/alembic"))
    config.set_main_option(
        "sqlalchemy.url",
        source.set(database=name).render_as_string(hide_password=False).replace("%", "%%"),
    )
    expected_head = ScriptDirectory.from_config(config).get_current_head()
    assert expected_head is not None
    command.upgrade(config, "0035_claim_review_evidence")
    engine = create_engine(source.set(database=name), hide_parameters=True)
    identifier = uuid4()
    with engine.begin() as sql:
        sql.execute(
            text("INSERT INTO organizations (id,name,slug) VALUES (:id,'M7 baseline',:slug)"),
            dict(id=identifier, slug=uuid4().hex),
        )
    command.upgrade(config, "head")
    with engine.connect() as sql:
        assert (
            sql.scalar(text("SELECT name FROM organizations WHERE id=:id"), dict(id=identifier))
            == "M7 baseline"
        )
        assert (
            sql.scalar(text("SELECT version_num FROM alembic_version")) == expected_head
        )
    metadata = inspect(engine)
    for table in (
        "claim_call_media",
        "claim_transcript_segments",
        "claim_call_analyses",
        "claim_call_media_operations",
    ):
        assert metadata.has_table(table) and metadata.get_foreign_keys(table)
        assert all(str(c["type"]) != "BYTEA" for c in metadata.get_columns(table))
    assert {c["name"] for c in metadata.get_unique_constraints("claim_call_attempts")} >= {
        "uq_call_attempt_media_scope",
        "uq_call_attempt_operation_scope",
    }
    assert any(
        fk["constrained_columns"] == ["attempt_id", "project_id"]
        for fk in metadata.get_foreign_keys("claim_call_media_operations")
    )
    engine.dispose()
