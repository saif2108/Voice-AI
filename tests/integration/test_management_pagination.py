from uuid import uuid4

from tests.integration.test_deployments import _version
from tests.integration.test_evaluations import _dataset


def read_pages(client, path):
    offset = 0
    ids = []
    while True:
        response = client.get(path, params={"limit": 1, "offset": offset})
        assert response.status_code == 200
        data = response.json()
        assert len(data["items"]) <= 1
        ids.extend(item.get("id", item.get("revision")) for item in data["items"])
        if data["next_offset"] is None:
            return ids
        assert data["next_offset"] > offset
        offset = data["next_offset"]


def test_evaluation_management_pages_preserve_all_records(client, project_id, monkeypatch):
    from tests.integration.job_helpers import drain_jobs
    from xymphony_providers.fake_llm import FakeLLMProvider

    monkeypatch.setattr(
        "xymphony_api.text_turn.create_llm_provider",
        lambda *_a, **_k: FakeLLMProvider(chunks=["answer"]),
    )
    root = f"/v1/projects/{project_id}"
    datasets = [_dataset(client, project_id) for _ in range(3)]
    assert set(read_pages(client, root + "/evaluations/datasets")) == set(datasets)
    dataset_path = root + f"/evaluations/datasets/{datasets[0]}"
    cases = []
    for number in range(3):
        response = client.post(
            dataset_path + "/cases",
            json={
                "input_text": f"Question {number}",
                "grader": "exact",
                "expected": {"text": "answer"},
            },
        )
        assert response.status_code == 201
        cases.append(response.json()["id"])
    assert read_pages(client, dataset_path + "/cases") == cases
    agent = client.post(root + "/agents", json={"name": "Paged evaluation"}).json()["id"]
    version = _version(client, project_id, agent)
    runs = []
    for _ in range(3):
        response = client.post(
            dataset_path + "/runs",
            json={
                "agent_id": agent,
                "agent_version_id": version,
            },
        )
        assert response.status_code == 202
        runs.append(response.json()["id"])
        drain_jobs()
    assert set(read_pages(client, dataset_path + "/runs")) == set(runs)
    results_path = root + f"/evaluations/runs/{runs[0]}/results"
    assert len(set(read_pages(client, results_path))) == 3
    operations = read_pages(client, root + "/execution/operations")
    assert len(operations) == len(set(operations)) and len(operations) > 3
    assert client.get(f"/v1/projects/{uuid4()}/execution/operations").status_code == 404


def test_deployment_history_pages_and_worker_pages(client, project_id):
    root = f"/v1/projects/{project_id}"
    agent = client.post(root + "/agents", json={"name": "Paged deployments"}).json()["id"]
    version = _version(client, project_id, agent)
    deployment = client.post(
        root + "/deployments",
        json={
            "agent_id": agent,
            "agent_version_id": version,
            "environment": "test",
        },
    ).json()["id"]
    path = root + f"/deployments/{deployment}"
    assert client.post(path + "/activate").status_code == 200
    assert client.post(path + "/pause").status_code == 200
    revisions = read_pages(client, path + "/history")
    assert revisions == [3, 2, 1]
    assert read_pages(client, root + "/deployments") == [deployment]
    assert read_pages(client, root + "/workers") == []
