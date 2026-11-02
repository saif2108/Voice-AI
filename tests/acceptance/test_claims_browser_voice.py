"""Browser claim binding on the existing rollback-only acceptance database.

No microphone, LiveKit connection, STT, TTS, carrier or real LLM is invoked.
The existing simulated runtime assertion uses real tools and PostgreSQL writes.
"""

from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from tests.acceptance.test_claims_review_checkpoint import (  # noqa: F401
    bound,
    client,
    db_session,
    identity,
    test_engine,
    test_settings,
)
from tests.integration.claims.test_runtime import (
    test_simulated_conversation_runs_real_runtime_tool_and_persists as exercise_runtime,
)

from xymphony_api.claims.runtime_adapter import RuntimeClaimAdapter, bound_adapter
from xymphony_api.errors import ConflictError
from xymphony_api.models import SessionRow
from xymphony_api.services import SessionService
from xymphony_api.telephony.models import CallRequestRow
from xymphony_api.worker_coordination import WorkerCoordinator


def test_existing_api_binds_browser_session_without_call_or_voice_dispatch(
    client,  # noqa: F811
    bound,  # noqa: F811
    test_settings,  # noqa: F811
    monkeypatch,  # noqa: F811
):
    factory, _, project, claim, original, _ = bound
    monkeypatch.setattr(test_settings, "voice_enabled", False)
    base = f"/v1/projects/{project}"
    created = client.post(
        base + "/sessions",
        json={
            "agent_id": str(original.agent_id),
            "agent_version_id": str(original.agent_version_id),
            "channel": "playground",
        },
    )
    assert created.status_code == 201, created.text
    runtime_id = created.json()["id"]
    claim_base = base + f"/claims/{claim}"
    current = client.get(claim_base).json()
    body = {
        "runtime_session_id": runtime_id,
        "expected_claim_revision": current["claim"]["revision"],
    }
    headers = {"Idempotency-Key": uuid4().hex}
    linked = client.post(claim_base + "/sessions", json=body, headers=headers)
    assert linked.status_code == 201, linked.text
    assert linked.json()["claim_session"]["runtime_session_id"] == runtime_id
    assert client.post(claim_base + "/sessions", json=body, headers=headers).json() == (
        linked.json()
    )
    stale = client.post(
        claim_base + "/sessions", json=body, headers={"Idempotency-Key": uuid4().hex}
    )
    assert stale.status_code == 409
    denied = client.post(base + f"/sessions/{runtime_id}/voice-token")
    assert denied.status_code == 503
    assert denied.json()["code"] == "livekit_not_configured"
    with factory() as sql:
        runtime = sql.get(SessionRow, UUID(runtime_id))
        assert runtime is not None and runtime.channel == "playground"
        assert runtime.livekit_room is None
        assert (
            sql.scalar(
                select(func.count())
                .select_from(CallRequestRow)
                .where(CallRequestRow.project_id == project)
            )
            == 0
        )


@pytest.mark.asyncio
async def test_browser_room_uses_claim_tool_and_actual_worker_fence_without_sip(bound):  # noqa: F811
    factory, actor, project, claim, runtime, _ = bound
    with factory.begin() as sql:
        room = SessionService(sql).prepare_voice_session(project, runtime.id)
        assert room.startswith("xymphony-voice-")
    with pytest.raises(ConflictError) as unguarded:
        await RuntimeClaimAdapter(factory, project, runtime.id).context(uuid4())
    assert unguarded.value.code == "claim_worker_required"
    coordinator = WorkerCoordinator(factory)
    worker = coordinator.register(
        organization_id=runtime.organization_id, project_id=project, identity="offline-browser-test"
    )
    assert coordinator.claim(worker, runtime.id)
    generation = coordinator.generation(worker, runtime.id)

    def guard(sql):
        WorkerCoordinator.assert_owner(sql, worker, runtime.id, generation)

    with factory() as sql:
        adapter = bound_adapter(sql, factory, project, runtime.id, guard)
    assert adapter is not None
    # Existing assertions run the real runtime, claim tool, admitted turns and
    # persisted messages with a FakeLLMProvider. No STT/TTS/media claims are made.
    await exercise_runtime((factory, actor, project, claim, runtime, adapter))
