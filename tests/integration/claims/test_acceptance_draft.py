import pytest
from sqlalchemy import select
from sqlalchemy.exc import InvalidRequestError
from sqlalchemy.orm import sessionmaker
from tests.manual.acceptance_voice_draft import prepare_voice_draft, publish_voice_draft

from xymphony_api.models import AgentVersionRow
from xymphony_api.services import AgentService


def test_local_draft_preparation_never_publishes_or_probes(test_engine, identity, monkeypatch):
    from sqlalchemy.orm import Session

    def forbidden(**kwargs):
        raise AssertionError("Local draft preparation attempted provider I/O")

    monkeypatch.setattr("xymphony_api.services.groq_model_available", forbidden)
    with Session(test_engine) as sql:
        agent, version = prepare_voice_draft(sql, identity[1])
        assert version.status == "draft"
        assert version.llm.model == "openai/gpt-oss-20b"
        assert version.llm.params["max_completion_tokens"] == 4096
        assert version.llm.params["reasoning_effort"] == "low"
        assert version.tts.provider_key == "sarvam"
        assert any(t.tool_name == "propose_claim_fields" and t.enabled for t in version.tools)
        assert version.intelligence.context.context_window_tokens == 32768
        assert version.intelligence.context.max_input_tokens == 24576
        assert version.intelligence.context.output_reserve_tokens == 4096
        policy = next(
            item
            for item in version.intelligence.execution.tools
            if item.tool_name == "propose_claim_fields"
        )
        assert policy.risk == "write" and policy.approval_required is False
        assert "YYYY-MM-DD" in version.instructions
        assert "ordinal dates" in version.instructions
        sql.commit()
    with Session(test_engine) as sql:
        saved = sql.scalar(select(AgentVersionRow).where(AgentVersionRow.agent_id == agent.id))
        assert saved.status == "draft" and saved.published_at is None


def test_voice_publication_can_write_after_validation_commit(
    test_engine, identity, monkeypatch, tmp_path
):
    factory = sessionmaker(test_engine)
    project_id = identity[1]
    with factory.begin() as sql:
        agent, version = prepare_voice_draft(sql, project_id)

    probes = []

    def available(*, model, api_key):
        probes.append(model)
        return True

    monkeypatch.setattr("xymphony_api.services.groq_model_available", available)
    with pytest.raises(InvalidRequestError, match="closed transaction"):
        with factory.begin() as sql:
            AgentService(sql).publish_version(project_id, agent.id, version.id)

    with factory() as sql:
        assert sql.get(AgentVersionRow, version.id).status == "draft"

    receipt = tmp_path / "groq-attempt"
    published = publish_voice_draft(
        factory, project_id, agent.id, version.id, receipt=receipt, allow_probe=True
    )
    assert published.status == "published"
    assert probes == ["openai/gpt-oss-20b", "openai/gpt-oss-20b"]
    with factory() as sql:
        saved = sql.get(AgentVersionRow, version.id)
        assert saved.project_id == project_id
        assert saved.status == "published" and saved.published_at is not None


def test_publication_resumes_after_write_failure_without_another_probe(
    test_engine, identity, monkeypatch, tmp_path
):
    factory = sessionmaker(test_engine)
    project_id = identity[1]
    with factory.begin() as sql:
        agent, version = prepare_voice_draft(sql, project_id)
    receipt = tmp_path / "groq-attempt"
    probes = []

    def available(**kwargs):
        probes.append(kwargs["model"])
        return True

    monkeypatch.setattr("xymphony_api.services.groq_model_available", available)
    publish = AgentService.publish_version

    def fail_before_commit(service, *args):
        publish(service, *args)
        raise RuntimeError("simulated failure after publication flush")

    with monkeypatch.context() as patch:
        patch.setattr(AgentService, "publish_version", fail_before_commit)
        with pytest.raises(RuntimeError, match="simulated failure"):
            publish_voice_draft(
                factory, project_id, agent.id, version.id, receipt=receipt, allow_probe=True
            )
    assert len(receipt.read_text().splitlines()) == 2
    with factory() as sql:
        saved = sql.get(AgentVersionRow, version.id)
        assert saved.status == "draft" and saved.published_at is None

    with monkeypatch.context() as patch:
        patch.setenv("GROQ_API_KEY", "different-offline-test-account")
        with pytest.raises(ValueError, match="without valid verification"):
            publish_voice_draft(
                factory, project_id, agent.id, version.id, receipt=receipt, allow_probe=True
            )

    published = publish_voice_draft(factory, project_id, agent.id, version.id, receipt=receipt)
    assert published.status == "published"
    with factory() as sql:
        assert sql.get(AgentVersionRow, version.id).status == "published"
    assert probes == ["openai/gpt-oss-20b"]
