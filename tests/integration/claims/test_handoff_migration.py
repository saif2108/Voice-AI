"""M9 -> M10 upgrade of a fresh, uniquely named retained database."""

from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, text


def test_m9_upgrade_preserves_prior_data_and_handoff_scope(test_engine):
    source = test_engine.url
    assert source.host in {"localhost", "127.0.0.1"} and source.port == 5433
    name = "xymphony_test_handoff_" + uuid4().hex[:16]
    admin = create_engine(
        source.set(database="postgres"), isolation_level="AUTOCOMMIT", hide_parameters=True
    )
    with admin.connect() as sql:
        assert name.isidentifier() and name.startswith("xymphony_test_handoff_")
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
    command.upgrade(config, "0036_claim_call_media")
    engine = create_engine(source.set(database=name), hide_parameters=True)
    identifier = uuid4()
    with engine.begin() as sql:
        sql.execute(
            text(
                "INSERT INTO organizations (id,name,slug) VALUES (:id,'M9 retained baseline',:slug)"
            ),
            {"id": identifier, "slug": uuid4().hex},
        )
    command.upgrade(config, "head")
    with engine.connect() as sql:
        assert (
            sql.scalar(text("SELECT name FROM organizations WHERE id=:id"), {"id": identifier})
            == "M9 retained baseline"
        )
        assert sql.scalar(text("SELECT version_num FROM alembic_version")) == expected_head
    metadata = inspect(engine)
    assert metadata.has_table("claim_handoffs") and metadata.has_table("claim_handoff_audit")
    assert any(
        fk["constrained_columns"] == ["attempt_id", "project_id", "claim_id"]
        for fk in metadata.get_foreign_keys("claim_handoffs")
    )
    assert any(
        u["column_names"] == ["attempt_id"]
        for u in metadata.get_unique_constraints("claim_handoffs")
    )
    engine.dispose()
