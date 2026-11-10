"""Claim tests never truncate or migrate an existing development/test database.

Create one uniquely named database on the verified local Docker test port. Keep
it after execution for inspection: cleanup/destructive commands are not run.
"""

import json
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from xymphony_api.auth import issue_token
from xymphony_api.config import Settings, get_settings
from xymphony_api.db import reset_engine, session_scope
from xymphony_api.deps import get_db_session
from xymphony_api.main import create_app

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="session")
def test_engine():
    configured = make_url(get_settings().database_url)
    if configured.host not in {"localhost", "127.0.0.1"} or configured.port != 5433:
        pytest.fail("Claim integration tests require verified local Docker PostgreSQL port 5433")
    name = "xymphony_test_claims_" + uuid4().hex[:16]
    admin = create_engine(
        configured.set(database="postgres"), isolation_level="AUTOCOMMIT", hide_parameters=True
    )
    with admin.connect() as sql:
        assert sql.scalar(text("SELECT 1 FROM pg_available_extensions WHERE name='vector'")) == 1
        assert name.isidentifier() and name.startswith("xymphony_test_claims_")
        sql.execute(text(f'CREATE DATABASE "{name}"'))
    admin.dispose()
    url = configured.set(database=name)
    config = Config(str(ROOT / "apps/api/alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "apps/api/alembic"))
    config.set_main_option(
        "sqlalchemy.url", url.render_as_string(hide_password=False).replace("%", "%%")
    )
    command.upgrade(config, "0030_response_feedback")
    engine = create_engine(url, hide_parameters=True, pool_pre_ping=True)
    # A real baseline row must survive the additive upgrade.
    with engine.begin() as sql:
        sql.execute(
            text(
                "INSERT INTO organizations (id,name,slug) VALUES (:id,'Baseline',"
                "'claims-upgrade-baseline')"
            ),
            {"id": uuid4()},
        )
    command.upgrade(config, "head")
    print("Isolated claims database retained:", name)
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def test_settings(test_engine):
    return Settings(
        # Offline fixtures must not inherit a developer's local safety/provider profile.
        _env_file=None,
        voice_enabled=True,
        cors_origins=[
            "http://localhost:3000",
            "http://127.0.0.1:3000",
            "http://localhost:3001",
            "http://127.0.0.1:3001",
        ],
        database_url=test_engine.url.render_as_string(hide_password=False),
        auth_jwt_secret="isolated-claims-test-signing-key-not-for-production",
    )


@pytest.fixture()
def db_session(test_engine):
    # Parent identity fixture supplies unique tenants; no TRUNCATE or DELETE needed.
    with sessionmaker(bind=test_engine, expire_on_commit=False)() as sql:
        yield sql


@pytest.fixture()
def client(test_settings, identity, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", test_settings.database_url)
    monkeypatch.setenv("AUTH_JWT_SECRET", test_settings.auth_jwt_secret)
    monkeypatch.setenv("CORS_ORIGINS", json.dumps(test_settings.cors_origins))
    get_settings.cache_clear()
    reset_engine()
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: test_settings

    def database():
        yield from session_scope(test_settings)

    app.dependency_overrides[get_db_session] = database
    with TestClient(app) as http:
        http.headers["Authorization"] = "Bearer " + issue_token(identity[0], test_settings)
        yield http
    app.dependency_overrides.clear()
    reset_engine()
    get_settings.cache_clear()
