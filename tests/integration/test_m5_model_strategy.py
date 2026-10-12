from sqlalchemy import select

from tests.integration.conftest import BINDING
from xymphony_api.models import AgentVersionRow
from xymphony_api.text_turn import _runtime_llm_config
from xymphony_providers.fake_llm import FakeLLMProvider


def test_pinned_primary_reaches_runtime_and_request_evidence(
    client, project_id, db_session, monkeypatch
):
    for variable in ("GROQ_MODEL", "OPENAI_MODEL", "LLM_MODEL"):
        monkeypatch.setenv(variable, "environment-must-not-override-published-model")
    agent = client.post(f"/v1/projects/{project_id}/agents", json={"name": "Models"}).json()
    base = f"/v1/projects/{project_id}/agents/{agent['id']}/versions"
    primary = {"provider_key": "groq", "model": "openai/gpt-oss-20b", "params": {"max_tokens": 256}}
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
    assert checked == ["openai/gpt-oss-20b"]
    row = db_session.scalar(select(AgentVersionRow).where(AgentVersionRow.id == version["id"]))
    assert _runtime_llm_config(row).model == "openai/gpt-oss-20b"
    from xymphony_api.mapping import version_to_contract
    from xymphony_runtime_worker.bootstrap import runtime_configs_from_version

    voice_config, _, _ = runtime_configs_from_version(version_to_contract(row))
    assert voice_config.model == "openai/gpt-oss-20b" and voice_config.max_output_tokens == 256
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
    assert resolved == [("groq", "openai/gpt-oss-20b")]
    assert provider.requests[0].model == "openai/gpt-oss-20b"
    from xymphony_api.models import ContextSnapshotRow

    record = db_session.scalar(
        select(ContextSnapshotRow).where(ContextSnapshotRow.session_id == session["id"])
    )
    assert record.manifest["provider_key"] == "groq"
    assert record.manifest["model"] == "openai/gpt-oss-20b"


def test_unavailable_primary_and_unwired_strategy_refuse_publication(
    client, project_id, monkeypatch
):
    agent = client.post(f"/v1/projects/{project_id}/agents", json={"name": "Model gates"}).json()
    base = f"/v1/projects/{project_id}/agents/{agent['id']}/versions"
    binding = {"provider_key": "groq", "model": "openai/gpt-oss-20b"}
    monkeypatch.setattr("xymphony_api.services.groq_model_available", lambda **kw: False)
    for strategy, code in [
        ({"primary": binding}, "groq_model_unavailable"),
        ({"summary": binding}, "groq_model_unavailable"),
        ({"fallbacks": [binding]}, "groq_model_unavailable"),
        ({"required_capabilities": ["structured_output"]}, "capability_unsupported"),
    ]:
        version = client.post(
            base,
            json={"instructions": "Gate models", **BINDING, "intelligence": {"models": strategy}},
        ).json()
        response = client.post(f"{base}/{version['id']}/publish")
        assert response.status_code == 409 and response.json()["code"] == code, response.text


def _fallback_session(client, project_id, monkeypatch, *, model_calls=3, tools=False):
    monkeypatch.setattr("xymphony_api.services.groq_model_available", lambda **kw: True)
    agent = client.post(f"/v1/projects/{project_id}/agents", json={"name": "Fallback"}).json()
    base = f"/v1/projects/{project_id}/agents/{agent['id']}/versions"
    primary = {"provider_key": "groq", "model": "openai/gpt-oss-20b", "params": {"max_tokens": 256}}
    fallback = {**primary, "model": "openai/gpt-oss-120b"}
    version = client.post(
        base,
        json={
            "instructions": "Use configured models",
            **BINDING,
            "llm": primary,
            "tools": [{"tool_name": "calculate"}] if tools else [],
            "intelligence": {
                "models": {"fallbacks": [fallback]},
                "execution": {"budget": {"model_calls": model_calls}},
            },
        },
    ).json()
    published = client.post(f"{base}/{version['id']}/publish")
    assert published.status_code == 200, published.text
    session = client.post(
        f"/v1/projects/{project_id}/sessions", json={"agent_id": agent["id"]}
    ).json()
    return session, f"/v1/projects/{project_id}/sessions/{session['id']}"


def test_definite_rejection_fallback_keeps_budgets_and_actual_model(
    client, project_id, db_session, monkeypatch
):
    from xymphony_api.execution_models import ExecutionBudgetRow, ExecutionReservationRow
    from xymphony_api.models import ContextSnapshotRow
    from xymphony_contracts.provider import ProviderError, ProviderErrorCode

    session, path = _fallback_session(client, project_id, monkeypatch)
    primary = FakeLLMProvider(
        fail_with=ProviderError(
            code=ProviderErrorCode.AUTH, message="Test rejection", provider_key="groq"
        )
    )
    fallback = FakeLLMProvider(chunks=["Fallback response"])
    monkeypatch.setattr(
        "xymphony_api.text_turn.create_llm_provider",
        lambda _key, **kw: primary if kw["model"] == "openai/gpt-oss-20b" else fallback,
    )
    response = client.post(f"{path}/messages", json={"content": "Hello"})
    assert response.status_code == 200, response.text
    assert len(primary.requests) == len(fallback.requests) == 1
    assert fallback.requests[0].model == "openai/gpt-oss-120b"
    rows = db_session.scalars(
        select(ContextSnapshotRow).where(ContextSnapshotRow.session_id == session["id"])
    ).all()
    actual = next(r for r in rows if r.manifest.get("fallback_from_request_id"))
    assert actual.manifest["model"] == "openai/gpt-oss-120b"
    assert actual.manifest["fallback_reason"] == "auth"
    budget = db_session.scalar(
        select(ExecutionBudgetRow).where(ExecutionBudgetRow.session_id == session["id"])
    )
    assert budget.consumed["model_calls"] == 2
    receipts = db_session.scalars(
        select(ExecutionReservationRow).where(ExecutionReservationRow.execution_id == budget.id)
    ).all()
    assert {r.status for r in receipts} == {"rejected", "completed"}
    assert budget.consumed["output_tokens"] >= 256  # failed reservation is never refunded


def test_uncertain_provider_error_never_falls_back(client, project_id, monkeypatch):
    from xymphony_contracts.provider import ProviderError, ProviderErrorCode

    _, path = _fallback_session(client, project_id, monkeypatch)
    primary = FakeLLMProvider(
        fail_with=ProviderError(
            code=ProviderErrorCode.TIMEOUT, message="Test uncertainty", provider_key="groq"
        )
    )
    fallback = FakeLLMProvider(chunks=["Must not run"])
    monkeypatch.setattr(
        "xymphony_api.text_turn.create_llm_provider",
        lambda _key, **kw: primary if kw["model"] == "openai/gpt-oss-20b" else fallback,
    )
    assert client.post(f"{path}/messages", json={"content": "Hello"}).status_code == 502
    assert fallback.requests == []


def test_fallback_respects_original_model_budget(client, project_id, monkeypatch):
    from xymphony_contracts.provider import ProviderError, ProviderErrorCode

    _, path = _fallback_session(client, project_id, monkeypatch, model_calls=1)
    primary = FakeLLMProvider(
        fail_with=ProviderError(
            code=ProviderErrorCode.AUTH, message="Test rejection", provider_key="groq"
        )
    )
    fallback = FakeLLMProvider(chunks=["Must not run"])
    monkeypatch.setattr(
        "xymphony_api.text_turn.create_llm_provider",
        lambda _key, **kw: primary if kw["model"] == "openai/gpt-oss-20b" else fallback,
    )
    response = client.post(f"{path}/messages", json={"content": "Hello"})
    assert response.status_code == 409, response.text
    assert fallback.requests == []


def test_completed_tool_prevents_fallback(client, project_id, monkeypatch):
    from xymphony_contracts.llm import LLMToolCall
    from xymphony_contracts.provider import ProviderError, ProviderErrorCode
    from xymphony_providers.fake_llm import FakeLLMResponse

    _, path = _fallback_session(client, project_id, monkeypatch, tools=True)
    primary = FakeLLMProvider(
        responses=[
            FakeLLMResponse(
                chunks=[],
                tool_calls=(
                    LLMToolCall(id="calc", name="calculate", arguments='{"expression":"27*13"}'),
                ),
            ),
            FakeLLMResponse(
                fail_with=ProviderError(
                    code=ProviderErrorCode.AUTH, message="Test rejection", provider_key="groq"
                )
            ),
        ]
    )
    fallback = FakeLLMProvider(chunks=["Must not run"])
    monkeypatch.setattr(
        "xymphony_api.text_turn.create_llm_provider",
        lambda _key, **kw: primary if kw["model"] == "openai/gpt-oss-20b" else fallback,
    )
    assert client.post(f"{path}/messages", json={"content": "Calculate"}).status_code == 502
    assert fallback.requests == []


def test_partial_output_prevents_fallback(client, project_id, monkeypatch):
    from xymphony_contracts.llm import LLMStreamChunk
    from xymphony_contracts.provider import ProviderError, ProviderErrorCode

    class PartialProvider(FakeLLMProvider):
        async def stream(self, request, *, cancel):
            self.requests.append(request)
            yield LLMStreamChunk(delta="Partial output")
            raise ProviderError(
                code=ProviderErrorCode.AUTH, message="Rejected after output", provider_key="groq"
            )

    _, path = _fallback_session(client, project_id, monkeypatch)
    primary, fallback = PartialProvider(), FakeLLMProvider(chunks=["Must not run"])
    monkeypatch.setattr(
        "xymphony_api.text_turn.create_llm_provider",
        lambda _key, **kw: primary if kw["model"] == "openai/gpt-oss-20b" else fallback,
    )
    assert client.post(f"{path}/messages", json={"content": "Hello"}).status_code == 502
    assert fallback.requests == []
    assert not any(
        message["role"] == "assistant" for message in client.get(f"{path}/messages").json()["items"]
    )


def test_rejected_fallback_is_not_retried(client, project_id, monkeypatch):
    from xymphony_contracts.provider import ProviderError, ProviderErrorCode

    _, path = _fallback_session(client, project_id, monkeypatch)
    primary, fallback = (
        FakeLLMProvider(
            fail_with=ProviderError(
                code=ProviderErrorCode.RATE_LIMIT, message="Rejected", provider_key="groq"
            )
        )
        for _ in range(2)
    )
    monkeypatch.setattr(
        "xymphony_api.text_turn.create_llm_provider",
        lambda _key, **kw: primary if kw["model"] == "openai/gpt-oss-20b" else fallback,
    )
    response = client.post(f"{path}/messages", json={"content": "Hello"})
    assert response.status_code == 429
    assert response.json()["code"] == "provider_rate_limited"
    assert len(primary.requests) == len(fallback.requests) == 1


def test_capability_and_binding_conflicts(client, project_id, monkeypatch):
    monkeypatch.setattr("xymphony_api.services.groq_model_available", lambda **kw: True)
    agent = client.post(f"/v1/projects/{project_id}/agents", json={"name": "Capabilities"}).json()
    base = f"/v1/projects/{project_id}/agents/{agent['id']}/versions"
    primary = {"provider_key": "groq", "model": "openai/gpt-oss-20b"}
    fallback = {**primary, "model": "openai/gpt-oss-120b"}
    for strategy, code in [
        ({"primary": {**primary, "model": "unknown-model"}}, "capability_unverified"),
        ({"primary": primary, "fallbacks": [primary]}, "fallback_duplicate"),
        ({"primary": primary, "fallbacks": [fallback, fallback]}, "fallback_limit"),
        (
            {"primary": primary, "fallbacks": [{**fallback, "params": {"max_input_tokens": 2048}}]},
            "fallback_context_incompatible",
        ),
    ]:
        version = client.post(
            base,
            json={
                "instructions": "Gate capabilities",
                **BINDING,
                "intelligence": {"models": strategy},
            },
        ).json()
        response = client.post(f"{base}/{version['id']}/publish")
        assert response.status_code == 409 and response.json()["code"] == code, response.text


def test_openai_explicit_strategy_requires_account_access(client, project_id, monkeypatch):
    agent = client.post(f"/v1/projects/{project_id}/agents", json={"name": "OpenAI access"}).json()
    base = f"/v1/projects/{project_id}/agents/{agent['id']}/versions"
    monkeypatch.setattr("xymphony_api.model_capabilities.openai_model_available", lambda *_a: False)
    version = client.post(
        base,
        json={
            "instructions": "Gate access",
            **BINDING,
            "intelligence": {
                "models": {"primary": {"provider_key": "openai", "model": "gpt-4o-mini"}}
            },
        },
    ).json()
    response = client.post(f"{base}/{version['id']}/publish")
    assert response.status_code == 409 and response.json()["code"] == "model_unavailable"
    monkeypatch.setattr("xymphony_api.model_capabilities.openai_model_available", lambda *_a: True)
    assert client.post(f"{base}/{version['id']}/publish").status_code == 200


def test_fallback_control_rejects_uncertain_actions_and_stale_owner(
    client, project_id, db_session, monkeypatch
):
    from uuid import uuid4

    import pytest
    from sqlalchemy.orm import sessionmaker

    from tests.integration.test_m5_execution_controls import active_turn
    from xymphony_api.execution_control import PostgresExecutionControl
    from xymphony_api.mapping import version_to_contract
    from xymphony_contracts.llm import LLMToolCall
    from xymphony_runtime.context import RuntimeContext
    from xymphony_runtime.execution_control import ExecutionControlError

    session, _ = _fallback_session(client, project_id, monkeypatch, tools=True)
    from uuid import UUID

    row = db_session.get(AgentVersionRow, UUID(session["agent_version_id"]))
    context = RuntimeContext(
        session_id=UUID(session["id"]),
        organization_id=UUID(session["organization_id"]),
        project_id=UUID(project_id),
        agent_id=UUID(session["agent_id"]),
        agent_version_id=row.id,
        config_hash=row.config_hash,
    )
    control = PostgresExecutionControl(
        sessionmaker(bind=db_session.get_bind(), expire_on_commit=False),
        context,
        version_to_contract(row).intelligence,
    )
    turn, request = active_turn(control), uuid4()
    control.reserve_model(turn, request, 100, 256)
    control.settle_model(turn, request, 0, False)
    call = LLMToolCall(id="uncertain", name="calculate", arguments='{"expression":"1+1"}')
    control.begin_tool(turn, call, "none")
    control.dispatch_tool(turn, call.id)
    control.settle_tool(turn, call, None)
    assert not control.permit_fallback(turn, request)

    def stale(sql):
        raise ExecutionControlError("Stale owner")

    control.guard = stale
    with pytest.raises(ExecutionControlError, match="Stale owner"):
        control.permit_fallback(turn, request)
