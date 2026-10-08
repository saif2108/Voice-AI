from sqlalchemy import select

from tests.integration.conftest import BINDING
from xymphony_api.models import AgentVersionRow
from xymphony_api.text_turn import _runtime_llm_config
from xymphony_providers.fake_llm import FakeLLMProvider


def test_pinned_primary_reaches_runtime_and_request_evidence(
    client, project_id, db_session, monkeypatch
):
    agent = client.post(f"/v1/projects/{project_id}/agents", json={"name": "Models"}).json()
    base = f"/v1/projects/{project_id}/agents/{agent['id']}/versions"
    primary = {"provider_key": "groq", "model": "test-primary", "params": {"max_tokens": 256}}
    checked = []
    monkeypatch.setattr(
        "xymphony_api.services.groq_model_available",
        lambda **kw: checked.append(kw["model"]) or True,
    )
    version = client.post(
        base,
        json={
            "instructions": "Use pinned model",
            **BINDING,
            "intelligence": {"models": {"primary": primary}},
        },
    ).json()
    assert client.post(f"{base}/{version['id']}/publish").status_code == 200
    assert checked == ["test-primary"]
    row = db_session.scalar(select(AgentVersionRow).where(AgentVersionRow.id == version["id"]))
    assert _runtime_llm_config(row).model == "test-primary"
    from xymphony_api.mapping import version_to_contract
    from xymphony_runtime_worker.bootstrap import runtime_configs_from_version
    voice_config, _, _ = runtime_configs_from_version(version_to_contract(row))
    assert voice_config.model == "test-primary" and voice_config.max_output_tokens == 256
    provider = FakeLLMProvider(chunks=["Real runtime request reached the test provider."])
    resolved = []
    monkeypatch.setattr(
        "xymphony_api.text_turn.create_llm_provider",
        lambda key, **kw: resolved.append((key, kw["model"])) or provider,
    )
    session = client.post(
        f"/v1/projects/{project_id}/sessions", json={"agent_id": agent["id"]}
    ).json()
    path = f"/v1/projects/{project_id}/sessions/{session['id']}"
    response = client.post(f"{path}/messages", json={"content": "Hello"})
    assert response.status_code == 200, response.text
    assert resolved == [("groq", "test-primary")]
    assert provider.requests[0].model == "test-primary"
    from xymphony_api.models import ContextSnapshotRow

    record = db_session.scalar(
        select(ContextSnapshotRow).where(ContextSnapshotRow.session_id == session["id"])
    )
    assert record.manifest["provider_key"] == "groq"
    assert record.manifest["model"] == "test-primary"


def test_unavailable_primary_and_unwired_strategy_refuse_publication(
    client, project_id, monkeypatch
):
    agent = client.post(f"/v1/projects/{project_id}/agents", json={"name": "Model gates"}).json()
    base = f"/v1/projects/{project_id}/agents/{agent['id']}/versions"
    binding = {"provider_key": "groq", "model": "unavailable"}
    monkeypatch.setattr("xymphony_api.services.groq_model_available", lambda **kw: False)
    for strategy, code in [
        ({"primary": binding}, "groq_model_unavailable"),
        ({"summary": binding}, "summary_strategy_not_available"),
        ({"fallbacks": [binding]}, "fallback_not_available"),
        ({"required_capabilities": ["structured_output"]}, "capability_validation_unavailable"),
    ]:
        version = client.post(
            base,
            json={"instructions": "Gate models", **BINDING, "intelligence": {"models": strategy}},
        ).json()
        response = client.post(f"{base}/{version['id']}/publish")
        assert response.status_code == 409 and response.json()["code"] == code, response.text
