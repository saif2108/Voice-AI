"""Previous-head upgrade only in a newly generated, retained local test database."""

from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, text


def test_previous_head_upgrade_preserves_baseline_and_registers_private_tables(test_engine):
    source = test_engine.url
    assert source.host in {"localhost", "127.0.0.1"} and source.port == 5433
    name = "xymphony_test_migrate_" + uuid4().hex[:16]
    assert name.isidentifier() and name.startswith("xymphony_test_migrate_")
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
    command.upgrade(config, "0034_claim_notifications")
    engine = create_engine(source.set(database=name), hide_parameters=True)
    identifier = uuid4()
    with engine.begin() as sql:
        sql.execute(
            text(
                "INSERT INTO organizations (id,name,slug) "
                "VALUES (:id,'Synthetic previous head',:slug)"
            ),
            dict(id=identifier, slug=uuid4().hex),
        )
    command.upgrade(config, "head")
    with engine.connect() as sql:
        assert (
            sql.scalar(text("SELECT name FROM organizations WHERE id=:id"), dict(id=identifier))
            == "Synthetic previous head"
        )
        assert (
            sql.scalar(text("SELECT version_num FROM alembic_version"))
            == expected_head
        )
    metadata = inspect(engine)
    for table in (
        "claim_evidence",
        "claim_final_snapshots",
        "claim_exports",
        "claim_review_operations",
    ):
        assert metadata.has_table(table)
        assert metadata.get_foreign_keys(table)
    assert {index["name"] for index in metadata.get_indexes("claim_evidence")} >= {
        "uq_claim_evidence_active",
        "ix_claim_evidence_scope",
    }
    engine.dispose()
