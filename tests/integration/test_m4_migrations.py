from uuid import uuid4

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from tests.integration.conftest import ADMIN_URL, ALEMBIC_INI, TEST_URL


def test_migration_runner_refuses_a_concurrent_owner(test_engine, monkeypatch):
    import pytest

    from xymphony_api import migrate

    monkeypatch.setenv("XYMPHONY_ALEMBIC_CONFIG", str(ALEMBIC_INI))
    attempted = []
    monkeypatch.setattr(migrate.command, "upgrade", lambda *_args: attempted.append(True))
    with test_engine.connect() as owner:
        owner.execute(text("SELECT pg_advisory_lock(784431021)"))
        try:
            with pytest.raises(SystemExit, match="Another migration runner"):
                migrate.main()
        finally:
            owner.execute(text("SELECT pg_advisory_unlock(784431021)"))
    assert not attempted


def test_fresh_and_baseline_schema_upgrade(test_engine):
    admin = create_engine(ADMIN_URL, isolation_level="AUTOCOMMIT", hide_parameters=True)
    targets = []
    try:
        for baseline in (None, "0013_evaluations"):
            name = "xymphony_test_migrate_" + uuid4().hex[:12]
            targets.append(name)
            with admin.connect() as sql:
                sql.execute(text(f'CREATE DATABASE "{name}"'))
            url = make_url(TEST_URL).set(database=name)
            config = Config(str(ALEMBIC_INI))
            config.set_main_option("script_location", str(ALEMBIC_INI.parent / "alembic"))
            config.set_main_option(
                "sqlalchemy.url", url.render_as_string(hide_password=False).replace("%", "%%")
            )
            if baseline:
                command.upgrade(config, baseline)
                seed = create_engine(url, hide_parameters=True)
                try:
                    with seed.begin() as sql:
                        org, project, kb, doc = [uuid4() for _ in range(4)]
                        sql.execute(
                            text(
                                "INSERT INTO organizations (id,name,slug) VALUES (:id,'M4 "
                                "baseline','m4-baseline')"
                            ),
                            {"id": org},
                        )
                        sql.execute(
                            text(
                                "INSERT INTO projects (id,organization_id,name,slug) VALUES "
                                "(:id,:org,'Baseline','baseline')"
                            ),
                            {"id": project, "org": org},
                        )
                        sql.execute(
                            text(
                                "INSERT INTO knowledge_bases "
                                "(id,organization_id,project_id,name,description) VALUES "
                                "(:id,:org,:project,'Facts','')"
                            ),
                            {"id": kb, "org": org, "project": project},
                        )
                        sql.execute(
                            text(
                                "INSERT INTO documents (id,knowledge_base_id,name,content) VALUES "
                                "(:id,:kb,'Fact','Migration fact ORCHID')"
                            ),
                            {"id": doc, "kb": kb},
                        )
                        vector = "[" + ",".join(["1"] + ["0"] * 383) + "]"
                        sql.execute(
                            text(
                                "INSERT INTO document_chunks "
                                "(id,document_id,chunk_index,content,embedding) VALUES "
                                "(:id,:doc,0,'Migration fact ORCHID',CAST(:vector AS vector))"
                            ),
                            {"id": uuid4(), "doc": doc, "vector": vector},
                        )
                finally:
                    seed.dispose()
            command.upgrade(config, "head")
            expected_head = ScriptDirectory.from_config(config).get_current_head()
            assert expected_head is not None
            engine = create_engine(url, hide_parameters=True)
            try:
                with engine.connect() as sql:
                    assert (
                        sql.scalar(text("SELECT version_num FROM alembic_version"))
                        == expected_head
                    )
                    assert (
                        sql.scalar(
                            text("SELECT count(*) FROM pg_extension WHERE extname = 'vector'")
                        )
                        == 1
                    )
                    assert sql.scalar(text("SELECT count(*) FROM provider_slots")) == 0
                    if baseline:
                        assert (
                            sql.scalar(
                                text(
                                    "SELECT count(*) FROM documents "
                                    "WHERE active_generation_id IS NOT NULL"
                                )
                            )
                            == 1
                        )
                        assert (
                            sql.scalar(
                                text(
                                    "SELECT count(*) FROM document_chunks "
                                    "WHERE generation_id IS NOT NULL"
                                )
                            )
                            == 1
                        )
            finally:
                engine.dispose()
    finally:
        with admin.connect() as sql:
            for name in targets:
                assert name.startswith("xymphony_test_migrate_") and name.isidentifier()
                sql.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()
