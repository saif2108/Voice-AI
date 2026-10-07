from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from xymphony_api.config import get_settings
from xymphony_api.db import get_session_factory
from xymphony_api.provider_admission import ProviderAdmission
from xymphony_contracts.provider import ProviderError


class Account:
    provider_key = "groq"


def test_account_admission_race_cooldown_and_expiry(client):
    admission = ProviderAdmission(Account())
    admission.limit = 1
    barrier = Barrier(2)

    def acquire(_):
        token = str(uuid4())
        barrier.wait(timeout=5)
        try:
            admission.acquire(token)
            return token
        except ProviderError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        tokens = list(pool.map(acquire, range(2)))
    assert sum(token is not None for token in tokens) == 1
    winner = next(token for token in tokens if token is not None)
    admission.release(winner, rate_limited=True)
    with pytest.raises(ProviderError):
        admission.acquire(str(uuid4()))
    with get_session_factory(get_settings()).begin() as sql:
        sql.execute(
            text(
                "UPDATE provider_cooldowns SET expires_at = clock_timestamp() - interval '1 second'"
            )
        )
    admission.acquire("expired-process")
    with get_session_factory(get_settings()).begin() as sql:
        sql.execute(
            text("UPDATE provider_slots SET expires_at = clock_timestamp() - interval '1 second'")
        )
    admission.acquire("replacement")
    admission.release("replacement", rate_limited=False)


def test_auth_throttle_and_early_body_rejection(client, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "auth_requests_per_minute", 1)
    assert (
        client.post(
            "/v1/auth/login", json={"email": "absent@test.invalid", "password": "bad"}
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/v1/auth/login", json={"email": "absent@test.invalid", "password": "bad"}
        ).status_code
        == 429
    )
    assert client.post("/v1/auth/login", headers={"Content-Length": "99999999"}).status_code == 413


def test_metrics_are_protected_and_low_cardinality(client, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "metrics_token", None)
    assert client.get("/v1/metrics").status_code == 404
    monkeypatch.setattr(settings, "metrics_token", "test-operator-token")
    assert client.get("/v1/metrics").status_code == 401
    response = client.get("/v1/metrics", headers={"Authorization": "Bearer test-operator-token"})
    assert response.status_code == 200
    assert "xymphony_worker_capacity" in response.text
    assert "xymphony_job_oldest_queued_seconds" in response.text
    assert "session_id=" not in response.text
    assert "test-operator-token" not in response.text


def test_chunked_body_limit_is_enforced_without_content_length(client):
    def chunks():
        for _ in range(13):
            yield b" " * (1024 * 1024)

    response = client.post(
        "/v1/auth/login",
        content=chunks(),
        headers={"Content-Type": "application/json", "Transfer-Encoding": "chunked"},
    )
    assert response.status_code == 413


@pytest.mark.asyncio
async def test_admission_preserves_synthesized_audio_for_the_media_bridge(client):
    from xymphony_contracts.tts import TTSRequest
    from xymphony_providers.elevenlabs_tts import ElevenLabsTTSProvider
    from xymphony_runtime.cancellation import EventCancellationToken

    pcm = bytes(640)
    provider = ElevenLabsTTSProvider(
        api_key="isolated-test-key",
        default_voice_ref="test-voice",
        stream_factory=lambda *_args: [pcm],
    )
    wrapped = ProviderAdmission(provider)
    request = TTSRequest(provider_key="elevenlabs", voice_ref="test-voice", text="Hello")
    async for chunk in wrapped.stream(request, cancel=EventCancellationToken()):
        if not chunk.is_final:
            audio = wrapped.resolve_output_audio(chunk.audio_ref)
            assert audio is not None and audio.data == pcm
    await wrapped.aclose()


def test_explicit_job_retry_cannot_bypass_project_capacity(client, project_id, monkeypatch):
    from xymphony_api.job_models import JobRow

    kb = client.post(
        f"/v1/projects/{project_id}/knowledge-bases", json={"name": "Retry capacity"}
    ).json()
    documents = [
        client.post(
            f"/v1/knowledge-bases/{kb['id']}/documents",
            json={
                "name": f"Document {index}",
                "content": "A deterministic capacity fact",
            },
        ).json()
        for index in range(2)
    ]
    with get_session_factory(get_settings()).begin() as sql:
        sql.get(JobRow, UUID(documents[0]["job_id"])).status = "failed"
    monkeypatch.setattr(get_settings(), "project_job_limit", 1)
    root = f"/v1/projects/{project_id}/jobs"
    retry_path = root + f"/{documents[0]['job_id']}/retry"
    assert client.post(retry_path).status_code == 409
    assert client.get(root + f"/{documents[0]['job_id']}").json()["status"] == "failed"
    assert client.post(root + f"/{documents[1]['job_id']}/cancel").status_code == 200
    assert client.post(retry_path).json()["status"] == "queued"
