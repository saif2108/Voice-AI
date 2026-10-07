from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.integration.test_text_turn import _agent_version, _create_session, _publish
from xymphony_api.models import TurnReceiptRow
from xymphony_api.persistence.postgres import PostgresConversationRepository
from xymphony_providers.fake_llm import FakeLLMProvider


def chat(client: TestClient, project_id: str) -> str:
    agent, version = _agent_version(client, project_id)
    _publish(client, project_id, agent, version)
    session_id = _create_session(client, project_id, agent, version)
    return f"/v1/projects/{project_id}/sessions/{session_id}/messages"


def test_completed_request_replay_and_input_mismatch(client, project_id, monkeypatch):
    provider = FakeLLMProvider(chunks=["Durable answer"])
    monkeypatch.setattr("xymphony_api.text_turn.create_llm_provider", lambda *a, **k: provider)
    path = chat(client, project_id)
    request = dict(json={"content": "hello"}, headers={"Idempotency-Key": "request-one"})
    first = client.post(path, **request)
    repeated = client.post(path, **request)
    assert first.status_code == repeated.status_code == 200
    assert first.json() == repeated.json()
    assert len(provider.requests) == 1
    assert len(client.get(path).json()["items"]) == 2
    mismatch = client.post(
        path, json={"content": "different"}, headers={"Idempotency-Key": "request-one"}
    )
    assert mismatch.status_code == 409
    assert mismatch.json()["code"] == "idempotency_conflict"


def test_concurrent_same_session_admission(client, project_id, monkeypatch):
    provider = FakeLLMProvider(chunks=["one answer"], delay_seconds=0.5)
    monkeypatch.setattr("xymphony_api.text_turn.create_llm_provider", lambda *a, **k: provider)
    path = chat(client, project_id)
    barrier = Barrier(2)

    def send(key):
        barrier.wait(timeout=5)
        return client.post(path, json={"content": "hello"}, headers={"Idempotency-Key": key})

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(send, ["one", "two"]))
    assert sorted(response.status_code for response in results) == [200, 409]
    assert len(provider.requests) == 1
    assert len(client.get(path).json()["items"]) == 2


def test_exchange_failure_rolls_back_both_messages_and_is_uncertain(
    client: TestClient,
    project_id: str,
    monkeypatch: pytest.MonkeyPatch,
    db_session: Session,
) -> None:
    provider = FakeLLMProvider(chunks=["answer already generated"])
    monkeypatch.setattr("xymphony_api.text_turn.create_llm_provider", lambda *a, **k: provider)
    path = chat(client, project_id)
    append = PostgresConversationRepository.append_message
    calls = 0

    def fail_second(self, message):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("injected persistence failure")
        return append(self, message)

    monkeypatch.setattr(PostgresConversationRepository, "append_message", fail_second)
    result = client.post(path, json={"content": "hello"}, headers={"Idempotency-Key": "crash"})
    assert result.status_code == 502
    assert client.get(path).json()["items"] == []
    row = db_session.scalar(select(TurnReceiptRow).where(TurnReceiptRow.request_key == "crash"))
    assert row.status == "uncertain"
    retried = client.post(path, json={"content": "hello"}, headers={"Idempotency-Key": "crash"})
    assert retried.status_code == 409
    assert len(provider.requests) == 1
    assert row.session_id == UUID(path.split("/")[-2])
