"""Explicitly isolated PostgreSQL tests. No creation, migration, truncation or cleanup."""

import os
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker
from tests.helpers import make_agent_version

from xymphony_api.models import AgentRow, AgentVersionRow, OrganizationRow, ProjectRow
from xymphony_api.schemas import SessionCreateRequest
from xymphony_api.services import SessionService


@pytest.fixture(scope="session")
def factory():
    raw = os.environ.get("VOICE_RELIABILITY_TEST_DATABASE_URL")
    if not raw:
        pytest.skip("Explicit isolated VOICE_RELIABILITY_TEST_DATABASE_URL is required")
    url = make_url(raw)
    assert url.host in {"localhost", "127.0.0.1"} and url.port == 5433
    assert url.database and url.database.startswith("xymphony_test_voice_reliability_")
    engine = create_engine(url, hide_parameters=True, connect_args={"connect_timeout": 5})
    with engine.connect() as sql:
        assert sql.scalar(text("SELECT current_database()")) == url.database
        assert sql.scalar(text("SELECT version_num FROM alembic_version")) == "0037_claim_handoffs"
    yield sessionmaker(engine, expire_on_commit=False)
    engine.dispose()


@pytest.fixture
def seeded(factory):
    org, project, agent, version = (uuid4() for _ in range(4))
    snapshot = make_agent_version(
        id=version,
        organization_id=org,
        project_id=project,
        agent_id=agent,
        status="published",
        published_at=datetime.now(UTC),
    )
    with factory.begin() as sql:
        sql.add(OrganizationRow(id=org, name="Synthetic voice regression", slug=org.hex))
        sql.flush()
        sql.add(
            ProjectRow(
                id=project, organization_id=org, name="Isolated regression", slug=project.hex
            )
        )
        sql.flush()
        sql.add(AgentRow(id=agent, organization_id=org, project_id=project, name="Offline agent"))
        sql.flush()
        sql.add(
            AgentVersionRow(
                id=version,
                organization_id=org,
                project_id=project,
                agent_id=agent,
                version_n=1,
                status="published",
                instructions=snapshot.instructions,
                llm=snapshot.llm.model_dump(mode="json"),
                stt=snapshot.stt.model_dump(mode="json"),
                tts=snapshot.tts.model_dump(mode="json"),
                config_hash=snapshot.config_hash,
                published_at=snapshot.published_at,
            )
        )
        sql.flush()
        session = SessionService(sql).create_session(
            project, SessionCreateRequest(agent_id=agent, agent_version_id=version)
        )
    return session
