"""Initial language is saved atomically and sessions preserve the published snapshot."""

import pytest

from tests.integration.conftest import BINDING


@pytest.mark.parametrize("language", ["en", "hi"])
def test_create_language_publish_and_pin(client, project_id, language):
    prefix = f"/v1/projects/{project_id}"
    response = client.post(
        prefix + "/agents",
        json={
            "name": "Language agent",
            "initial_version": {"instructions": "Be helpful", "locale": language, **BINDING},
        },
    )
    assert response.status_code == 201, response.text
    agent = response.json()
    versions_path = prefix + f"/agents/{agent['id']}/versions"
    version = client.get(versions_path).json()["items"][0]
    assert version["locale"] == language
    assert client.post(versions_path + f"/{version['id']}/publish").status_code == 200
    session = client.post(prefix + "/sessions", json={"agent_id": agent["id"]}).json()
    assert session["agent_version_id"] == version["id"]
    newer = client.post(
        versions_path,
        json={
            "instructions": "New language",
            "locale": "hi" if language == "en" else "en",
            **BINDING,
        },
    ).json()
    assert newer["locale"] != language
    assert (
        client.patch(
            versions_path + f"/{version['id']}", json={"locale": newer["locale"]}
        ).status_code
        == 409
    )
    pinned = client.get(versions_path + f"/{session['agent_version_id']}").json()
    assert pinned["locale"] == language
