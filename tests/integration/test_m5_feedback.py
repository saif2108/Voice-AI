from uuid import uuid4

from sqlalchemy import select

from tests.integration.conftest import BINDING
from xymphony_providers.fake_llm import FakeLLMProvider


def test_feedback_scope_persistence_and_viewer_rejection(
    client, project_id, db_session, identity, monkeypatch
):
    agent = client.post(f"/v1/projects/{project_id}/agents", json={"name": "Feedback"}).json()
    base = f"/v1/projects/{project_id}/agents/{agent['id']}/versions"
    version = client.post(base, json={"instructions": "Be helpful", **BINDING}).json()
    assert client.post(f"{base}/{version['id']}/publish").status_code == 200
    monkeypatch.setattr(
        "xymphony_api.text_turn.create_llm_provider",
        lambda *_a, **_k: FakeLLMProvider(chunks=["Hello"]),
    )
    session = client.post(
        f"/v1/projects/{project_id}/sessions", json={"agent_id": agent["id"]}
    ).json()
    path = f"/v1/projects/{project_id}/sessions/{session['id']}"
    assert client.post(f"{path}/messages", json={"content": "Hello"}).status_code == 200
    messages = client.get(f"{path}/messages").json()["items"]
    assistant = next(m for m in messages if m["role"] == "assistant")
    target = f"{path}/messages/{assistant['id']}/feedback"
    record = client.post(target, json={"rating": "helpful", "reason": "correctness"})
    assert record.status_code == 200, record.text
    actual = record.json()
    assert actual["actor_id"] == str(identity[0])
    assert actual["agent_version_id"] == version["id"] and actual["turn_id"] == assistant["turn_id"]
    assert client.get(f"{path}/feedback").json()["items"][0]["id"] == actual["id"]
    corrected = client.post(target, json={"rating": "unhelpful"})
    assert corrected.json()["id"] == actual["id"]
    assert len(client.get(f"{path}/feedback").json()["items"]) == 1
    assert (
        client.post(target, json={"rating": "helpful", "policy": {"role": "owner"}}).status_code
        == 422
    )
    assert (
        client.post(
            target.replace(str(project_id), str(uuid4())), json={"rating": "helpful"}
        ).status_code
        == 404
    )
    assert (
        client.post(
            target.replace(assistant["id"], str(uuid4())), json={"rating": "helpful"}
        ).status_code
        == 404
    )
    user = next(m for m in messages if m["role"] == "user")
    assert (
        client.post(
            target.replace(assistant["id"], user["id"]), json={"rating": "helpful"}
        ).status_code
        == 404
    )
    from xymphony_api.models import MembershipRow

    membership = db_session.scalar(
        select(MembershipRow).where(MembershipRow.user_id == identity[0])
    )
    membership.role = "viewer"
    db_session.commit()
    assert client.get(f"{path}/feedback").status_code == 200
    assert client.post(target, json={"rating": "helpful"}).status_code == 403
    assert client.get(f"{base}/{version['id']}").json()["config_hash"] == version["config_hash"]
