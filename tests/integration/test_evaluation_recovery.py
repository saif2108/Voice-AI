import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from tests.integration.test_deployments import _version
from tests.integration.test_evaluations import _dataset
from xymphony_api.config import get_settings
from xymphony_api.db import get_session_factory
from xymphony_api.evaluation_jobs import execute_evaluation
from xymphony_api.job_models import JobRow
from xymphony_api.jobs import JobLedger
from xymphony_api.models import EvaluationResultRow
from xymphony_providers.fake_llm import FakeLLMProvider


def test_case_checkpoint_survives_crash_without_replaying_completed_case(
    client, project_id, monkeypatch
):
    import xymphony_api.evaluation_jobs as module

    provider = FakeLLMProvider(chunks=["Checkpoint answer"])
    monkeypatch.setattr("xymphony_api.text_turn.create_llm_provider", lambda *_a, **_k: provider)
    agent = client.post(f"/v1/projects/{project_id}/agents", json={"name": "Recovery"}).json()["id"]
    version = _version(client, project_id, agent)
    dataset = _dataset(client, project_id)
    for question in ("First", "Second"):
        assert (
            client.post(
                f"/v1/projects/{project_id}/evaluations/datasets/{dataset}/cases",
                json={
                    "input_text": question,
                    "grader": "exact",
                    "expected": {"text": "Checkpoint answer"},
                },
            ).status_code
            == 201
        )
    run = client.post(
        f"/v1/projects/{project_id}/evaluations/datasets/{dataset}/runs",
        json={"agent_id": agent, "agent_version_id": version},
    ).json()
    ledger = JobLedger(get_session_factory(get_settings()))
    original = module.run_text_turn
    calls = 0

    class Crash(BaseException):
        pass

    async def interrupted(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise Crash()
        return await original(*args, **kwargs)

    monkeypatch.setattr(module, "run_text_turn", interrupted)
    first = ledger.claim(uuid4())
    with pytest.raises(Crash):
        asyncio.run(execute_evaluation(ledger.factory, first))
    assert len(provider.requests) == 1
    with ledger.factory.begin() as sql:
        assert (
            len(
                sql.scalars(
                    select(EvaluationResultRow).where(EvaluationResultRow.run_id == UUID(run["id"]))
                ).all()
            )
            == 1
        )
        row = sql.get(JobRow, first.id)
        assert row.checkpoint["session_id"]
        row.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    monkeypatch.setattr(module, "run_text_turn", original)
    recovered = ledger.claim(uuid4())
    assert recovered.generation == first.generation + 1
    asyncio.run(execute_evaluation(ledger.factory, recovered))
    assert len(provider.requests) == 2
    current = client.get(f"/v1/projects/{project_id}/evaluations/runs/{run['id']}").json()
    assert current["status"] == "completed" and current["passed"] == 2
