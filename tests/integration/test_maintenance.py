from uuid import UUID

from sqlalchemy import select, text

from tests.integration.job_helpers import drain_jobs
from tests.integration.test_deployments import _version
from xymphony_api.config import get_settings
from xymphony_api.maintenance import run_batch
from xymphony_api.models import (
    ConversationMessageRow,
    DeploymentRevisionRow,
    EvaluationResultRow,
    EvaluationRunRow,
    SessionRow,
)
from xymphony_providers.fake_llm import FakeLLMProvider


def test_optional_retention_preserves_current_versions_pins_and_conversations(
    client, project_id, db_session, monkeypatch
):
    settings = get_settings()
    monkeypatch.setattr(settings, "deployment_revision_retention_days", None)
    monkeypatch.setattr(settings, "evaluation_retention_days", None)
    provider = FakeLLMProvider(chunks=["Retained conversation"])
    monkeypatch.setattr("xymphony_api.text_turn.create_llm_provider", lambda *_a, **_k: provider)
    prefix = f"/v1/projects/{project_id}"
    agent = client.post(prefix + "/agents", json={"name": "Retention"}).json()["id"]
    versions = [_version(client, project_id, agent) for _ in range(14)]
    deployment = client.post(
        prefix + "/deployments",
        json={
            "agent_id": agent,
            "agent_version_id": versions[0],
            "environment": "test",
        },
    ).json()["id"]
    path = prefix + f"/deployments/{deployment}"
    assert client.post(path + "/activate").status_code == 200
    pinned = client.post(prefix + "/sessions", json={"deployment_id": deployment}).json()["id"]
    for version in versions[1:]:
        assert client.post(path + "/promote", json={"agent_version_id": version}).status_code == 200
    dataset = client.post(prefix + "/evaluations/datasets", json={"name": "Retention"}).json()["id"]
    assert (
        client.post(
            prefix + f"/evaluations/datasets/{dataset}/cases",
            json={
                "input_text": "Hello",
                "grader": "exact",
                "expected": {"text": "Retained conversation"},
            },
        ).status_code
        == 201
    )
    run = client.post(
        prefix + f"/evaluations/datasets/{dataset}/runs",
        json={
            "agent_id": agent,
            "agent_version_id": versions[-1],
        },
    ).json()["id"]
    drain_jobs()
    db_session.expire_all()
    result = db_session.scalar(
        select(EvaluationResultRow).where(EvaluationResultRow.run_id == UUID(run))
    )
    evaluation_session = result.session_id
    db_session.execute(
        text("UPDATE deployment_revisions SET created_at=clock_timestamp()-interval '40 days'")
    )
    db_session.execute(
        text("UPDATE evaluation_runs SET ended_at=clock_timestamp()-interval '40 days'")
    )
    db_session.commit()
    run_batch(limit=2)
    db_session.expire_all()
    assert db_session.get(EvaluationRunRow, UUID(run)) is not None
    assert len(db_session.scalars(select(DeploymentRevisionRow)).all()) == 15
    monkeypatch.setattr(settings, "deployment_revision_retention_days", 30)
    monkeypatch.setattr(settings, "evaluation_retention_days", 30)
    first = run_batch(limit=2)
    second = run_batch(limit=2)
    assert first["deployment_revisions"] == 2 and second["deployment_revisions"] == 1
    assert first["evaluation_runs"] == 1
    db_session.expire_all()
    assert db_session.get(EvaluationRunRow, UUID(run)) is None
    assert db_session.get(SessionRow, UUID(pinned)).agent_version_id == UUID(versions[0])
    assert db_session.get(SessionRow, evaluation_session) is not None
    assert (
        len(
            db_session.scalars(
                select(ConversationMessageRow).where(
                    ConversationMessageRow.session_id == evaluation_session
                )
            ).all()
        )
        == 2
    )
    assert set(db_session.scalars(select(DeploymentRevisionRow.revision)).all()) == {
        1,
        2,
        *range(6, 16),
    }
