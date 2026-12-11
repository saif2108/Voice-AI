from uuid import uuid4

from tests.integration.conftest import BINDING
from tests.integration.job_helpers import drain_jobs


def test_upload_query_generation_pin_and_project_isolation(
    client, project_id, monkeypatch, db_session, identity
):
    agent = client.post(f"/v1/projects/{project_id}/agents", json={"name": "Data Agent"}).json()
    base = f"/v1/projects/{project_id}/agents/{agent['id']}/versions"
    version = client.post(
        base,
        json={
            "instructions": "Use data",
            **BINDING,
            "tools": [{"tool_name": "query_dataset"}],
            "intelligence": {},
        },
    ).json()
    kb = client.post(f"/v1/projects/{project_id}/knowledge-bases", json={"name": "Data"}).json()
    uploaded = client.post(
        f"/v1/knowledge-bases/{kb['id']}/documents/upload",
        files={"file": ("orders.csv", b"id,amount\nA,12\nB,18\n", "text/csv")},
    )
    assert uploaded.status_code == 201, uploaded.text
    document = uploaded.json()
    drain_jobs()
    assert (
        client.post(
            f"{base}/{version['id']}/knowledge-bases", json={"knowledge_base_id": kb["id"]}
        ).status_code
        == 201
    )
    assert client.post(f"{base}/{version['id']}/publish").status_code == 200
    path = f"/v1/projects/{project_id}/agent-versions/{version['id']}/datasets"
    datasets = client.get(path).json()["items"]
    assert datasets[0]["row_count"] == 2
    generation = datasets[0]["generation_id"]
    result = client.post(
        f"{path}/{document['id']}/query", json={"operation": "sum", "aggregate_column": "amount"}
    )
    assert result.status_code == 200 and result.json()["value"] == 30, result.text
    assert result.json()["row_numbers"] == [1, 2]
    result = client.post(
        f"{path}/{document['id']}/query", json={"filters": [{"column": "id", "value": "B"}]}
    )
    assert result.status_code == 200 and result.json()["rows"] == [{"id": "B", "amount": 18}]
    assert (
        client.post(
            f"{path}/{document['id']}/query", json={"sql": "SELECT * FROM users"}
        ).status_code
        == 422
    )
    cross = f"/v1/projects/{uuid4()}/agent-versions/{version['id']}/datasets/{document['id']}/query"
    assert client.post(cross, json={}).status_code == 404
    assert (
        client.post(
            f"/v1/knowledge-bases/{kb['id']}/documents/{document['id']}/reindex"
        ).status_code
        == 202
    )
    drain_jobs()
    assert client.get(path).json()["items"][0]["generation_id"] == generation
    import json

    from xymphony_contracts.llm import LLMToolCall
    from xymphony_providers.fake_llm import FakeLLMProvider, FakeLLMResponse

    provider = FakeLLMProvider(
        responses=[
            FakeLLMResponse(
                chunks=[],
                tool_calls=[
                    LLMToolCall(
                        id="query_1",
                        name="query_dataset",
                        arguments=json.dumps(
                            {
                                "document_id": document["id"],
                                "query": {"operation": "sum", "aggregate_column": "amount"},
                            }
                        ),
                    )
                ],
            ),
            FakeLLMResponse(chunks=["The total is 30."]),
        ]
    )
    monkeypatch.setattr("xymphony_api.text_turn.create_llm_provider", lambda *_a, **_kw: provider)
    session = client.post(
        f"/v1/projects/{project_id}/sessions", json={"agent_id": agent["id"]}
    ).json()
    response = client.post(
        f"/v1/projects/{project_id}/sessions/{session['id']}/messages",
        json={"content": "Query the orders total using the dataset tool."},
    )
    assert response.status_code == 200, response.text
    assert len(provider.requests) == 2
    tool_result = next(m.content for m in provider.requests[1].messages if m.role.value == "tool")
    actual = json.loads(tool_result)
    assert actual["value"] == 30 and actual["generation_id"] == generation
    assert actual["row_numbers"] == [1, 2]
    from sqlalchemy import select

    from xymphony_api.models import MembershipRow

    membership = db_session.scalar(
        select(MembershipRow).where(MembershipRow.user_id == identity[0])
    )
    membership.role = "viewer"
    db_session.commit()
    assert client.get(path).status_code == 200
    read = client.get(
        f"{path}/{document['id']}/query", params={"query_json": '{"operation":"count"}'}
    )
    assert read.status_code == 200 and read.json()["value"] == 2
    assert client.post(f"{path}/{document['id']}/query", json={}).status_code == 403


def test_json_dataset_ingestion_and_invalid_text_rejected(client, project_id):
    kb = client.post(f"/v1/projects/{project_id}/knowledge-bases", json={"name": "JSON"}).json()
    path = f"/v1/knowledge-bases/{kb['id']}/documents"
    bad = client.post(path, json={"name": "bad.json", "content": '[{"a": {"nested": 1}}]'})
    assert bad.status_code == 422
    assert client.get(path).json()["items"] == []
    document = client.post(
        path, json={"name": "orders.json", "content": '[{"id":"A","amount":23}]'}
    )
    assert document.status_code == 201, document.text
    drain_jobs()
    from sqlalchemy import select

    from xymphony_api.config import get_settings
    from xymphony_api.db import get_session_factory
    from xymphony_api.job_models import IndexGenerationRow
    from xymphony_api.knowledge_models import DatasetRecordRow

    with get_session_factory(get_settings())() as sql:
        generation = sql.scalar(
            select(IndexGenerationRow.id).where(
                IndexGenerationRow.document_id == document.json()["id"]
            )
        )
        record = sql.get(DatasetRecordRow, (generation, 1))
        assert record.values == {"id": "A", "amount": 23}
