from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.integration.conftest import BINDING
from xymphony_api.context_manifest import PostgresContextManifestRecorder
from xymphony_contracts.intelligence import ContextManifest, IntelligencePolicy
from xymphony_runtime.context import RuntimeContext


def test_pinned_policy_and_authoritative_dashboard_subject(
    client: TestClient,
    project_id: str,
) -> None:
    agent = client.post(f"/v1/projects/{project_id}/agents", json={"name": "M5 policy"}).json()
    path = f"/v1/projects/{project_id}/agents/{agent['id']}/versions"
    created = client.post(
        path,
        json={
            "instructions": "Safe",
            **BINDING,
            "intelligence": IntelligencePolicy().model_dump(mode="json"),
        },
    )
    assert created.status_code == 201
    version = created.json()
    assert client.post(f"{path}/{version['id']}/publish").status_code == 200
    assert client.patch(f"{path}/{version['id']}", json={"intelligence": {}}).status_code == 409
    session_path = f"/v1/projects/{project_id}/sessions"
    first = client.post(session_path, json={"agent_id": agent["id"]}).json()
    second = client.post(session_path, json={"agent_id": agent["id"]}).json()
    assert first["identity_authority"] == "authenticated_dashboard"
    assert first["subject_id"] and first["subject_id"] == second["subject_id"]
    assert (
        client.post(
            session_path, json={"agent_id": agent["id"], "subject_id": str(uuid4())}
        ).status_code
        == 422
    )
    draft = client.post(
        path,
        json={
            "instructions": "Safe",
            **BINDING,
            "intelligence": {"context": {"max_input_tokens": 256}},
        },
    ).json()
    assert draft["config_hash"] != version["config_hash"]
    assert client.get(f"{path}/{version['id']}").json()["intelligence"] == version["intelligence"]
    inherited = client.post(path, json={"instructions": "Safe", **BINDING})
    assert inherited.status_code == 201
    assert inherited.json()["intelligence"] == version["intelligence"]


def test_context_manifest_scope_and_redaction(
    client: TestClient,
    project_id: str,
    db_session: Session,
) -> None:
    agent = client.post(f"/v1/projects/{project_id}/agents", json={"name": "M5 context"}).json()
    path = f"/v1/projects/{project_id}/agents/{agent['id']}/versions"
    version = client.post(path, json={"instructions": "Safe", **BINDING}).json()
    assert client.post(f"{path}/{version['id']}/publish").status_code == 200
    session = client.post(
        f"/v1/projects/{project_id}/sessions", json={"agent_id": agent["id"]}
    ).json()
    from sqlalchemy.orm import sessionmaker

    recorder = PostgresContextManifestRecorder(sessionmaker(bind=db_session.bind))
    context = RuntimeContext(
        session_id=UUID(session["id"]),
        organization_id=UUID(session["organization_id"]),
        project_id=UUID(project_id),
        agent_id=UUID(agent["id"]),
        agent_version_id=UUID(version["id"]),
        config_hash=version["config_hash"],
    )
    recorder.record(
        context,
        uuid4(),
        ContextManifest(
            estimated_input_tokens=42,
            output_reserve_tokens=128,
            input_limit_tokens=512,
            estimator="conservative_utf8",
            selections=(),
        ),
    )
    response = client.get(f"/v1/projects/{project_id}/sessions/{session['id']}/context")
    assert response.status_code == 200 and len(response.json()["items"]) == 1
    assert client.get(f"/v1/projects/{uuid4()}/sessions/{session['id']}/context").status_code == 404
    assert client.get(f"/v1/projects/{project_id}/sessions/{uuid4()}/context").status_code == 404


async def test_sql_summary_recovers_history_outside_recent_window(
    client: TestClient,
    project_id: str,
    db_session: Session,
) -> None:
    from sqlalchemy.orm import sessionmaker

    from tests.unit.runtime.test_conversation_summarization import DualModeFakeLLM
    from xymphony_api.models import ConversationMessageRow
    from xymphony_api.persistence.scoped import (
        ScopedConversationRepository,
        ScopedSummaryRepository,
    )
    from xymphony_runtime.cancellation import EventCancellationToken
    from xymphony_runtime.llm_config import LLMRuntimeConfig
    from xymphony_runtime.summarization import ConversationSummarizer

    agent = client.post(f"/v1/projects/{project_id}/agents", json={"name": "M5 summary"}).json()
    path = f"/v1/projects/{project_id}/agents/{agent['id']}/versions"
    version = client.post(path, json={"instructions": "Safe", **BINDING}).json()
    assert client.post(f"{path}/{version['id']}/publish").status_code == 200
    session = client.post(
        f"/v1/projects/{project_id}/sessions", json={"agent_id": agent["id"]}
    ).json()
    session_id, org_id = UUID(session["id"]), UUID(session["organization_id"])
    for sequence in range(1, 231):
        db_session.add(
            ConversationMessageRow(
                session_id=session_id,
                organization_id=org_id,
                turn_id=uuid4(),
                role="user",
                status="committed",
                sequence=sequence,
                parts=[{"type": "text", "payload": {"text": f"Fact {sequence}"}, "metadata": {}}],
            )
        )
    db_session.commit()
    factory = sessionmaker(bind=db_session.bind)
    history = ScopedConversationRepository(factory).list_messages(
        session_id, organization_id=org_id
    )
    assert len(history) == 200 and history[0].metadata["sequence"] == 31
    summaries = ScopedSummaryRepository(factory)
    provider = DualModeFakeLLM(summary_chunks=["Facts 1 through 30 summarized."])
    prepared = await ConversationSummarizer(
        llm_provider=provider,
        llm_config=LLMRuntimeConfig(provider_key="fake", model="test", max_input_tokens=8192),
        summary_repository=summaries,
    ).prepare(
        session_id=session_id,
        organization_id=org_id,
        agent_version_id=UUID(version["id"]),
        history=history,
        current_user_text="Recall older facts",
        cancel=EventCancellationToken(),
        is_turn_cancelled=lambda: False,
    )
    summary = summaries.get_latest(session_id, organization_id=org_id)
    assert summary is not None and summary.through_sequence == 30
    assert prepared.summary_text == "Facts 1 through 30 summarized."
    assert len(prepared.history_for_assembly) == 200
    assert (
        summaries.uncovered_before(session_id, organization_id=uuid4(), through=0, before=31) == ()
    )
