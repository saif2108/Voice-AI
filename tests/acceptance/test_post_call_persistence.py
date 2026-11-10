"""Real PostgreSQL persistence under a rolled-back outer transaction.

Never creates/migrates/drops a database. Positively verifies the existing isolated
acceptance DB before any writes. All provider/SIP/audio data is synthetic.
"""

import hashlib
import wave
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from dotenv import dotenv_values
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker
from tests.integration.claims.test_call_media import command, media, run  # noqa: F401
from tests.integration.claims.test_runtime import bound  # noqa: F401
from tests.integration.claims.test_telephony import calls  # noqa: F401
from tests.integration.conftest import identity  # noqa: F401

from xymphony_api.claims.assemblyai_transcription import (
    AssemblyAIPostCall,
    AudioSTTSettings,
    JobCheckpoint,
)
from xymphony_api.claims.call_history import enqueue_media
from xymphony_api.claims.call_recording import RecordingObservation
from xymphony_api.claims.media_models import CallMediaRow, TranscriptSegmentRow
from xymphony_api.config import Settings
from xymphony_api.job_models import JobRow
from xymphony_api.jobs import JobLedger
from xymphony_api.telephony.models import CallAttemptRow
from xymphony_contracts.provider import ProviderError


@pytest.fixture
def test_engine():
    root = Path(__file__).resolve().parents[2]
    configured = make_url(dotenv_values(root / ".env")["DATABASE_URL"])
    assert configured.host in {"localhost", "127.0.0.1"} and configured.port == 5433
    target = configured.set(database="xymphony_test_acceptance_20261019")
    engine = create_engine(target, hide_parameters=True)
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT current_database()")) == target.database
        assert connection.scalar(text("SELECT inet_server_port()")) == 5432
        assert (
            connection.scalar(text("SELECT version_num FROM alembic_version"))
            == "0037_claim_handoffs"
        )
        connection.rollback()
        outer = connection.begin()
        connection.begin_nested()
        try:
            yield connection
        finally:
            outer.rollback()
    engine.dispose()


@pytest.fixture
def db_session(test_engine):
    with sessionmaker(
        test_engine, expire_on_commit=False, join_transaction_mode="create_savepoint"
    )() as sql:
        yield sql


@pytest.fixture
def test_settings(test_engine):
    return Settings(
        _env_file=None,
        voice_enabled=True,  # Calls below use only the synthetic SIP adapter.
        auth_jwt_secret="isolated-claims-test-signing-key-not-for-production",
        database_url=test_engine.engine.url.render_as_string(hide_password=False),
    )


class SyntheticRecorder:
    name = "test_pcm"

    def __init__(self, d):
        self.d = d
        self.state = "recording"

    def start(self, room, key):
        with wave.open(str(self.d["root"] / key), "wb") as f:
            f.setnchannels(1)
            f.setsampwidth(2)
            f.setframerate(16000)
            f.writeframes(b"\0\0" * 160)
        return RecordingObservation("recording", "synthetic-egress")

    def observe(self, *args):
        return RecordingObservation(self.state, "synthetic-egress")

    def stop(self, *args):
        self.state = "available"


def ready(d):
    command(d, "requested")
    command(d, "granted")
    recorder = SyntheticRecorder(d)
    run(d, recorder)
    recorder.state = "available"
    with d["factory"].begin() as sql:
        attempt = sql.get(CallAttemptRow, d["attempt"])
        attempt.state, attempt.ended_at = "completed", datetime.now(UTC)
        enqueue_media(sql, sql.get(CallMediaRow, d["attempt"]))
    run(d, recorder)


def production_adapter(d, monkeypatch, handler):
    def configured(factory, job):
        return AssemblyAIPostCall(
            JobCheckpoint(factory, job),
            api_key="offline-test-key",
            settings=AudioSTTSettings(enabled=True, upload_authorized=True),
            client=httpx.Client(transport=httpx.MockTransport(handler)),
        )

    monkeypatch.setattr(
        "xymphony_api.claims.assemblyai_transcription.configured_transcriber",
        configured,
    )
    with d["factory"].begin() as sql:
        enqueue_media(sql, sql.get(CallMediaRow, d["attempt"]))


def test_success_persists_segments_and_carries_checkpoint_without_resubmission(media, monkeypatch):  # noqa: F811
    d = media
    ready(d)
    network = []

    def handle(request):
        network.append(request.method)
        if request.url.path.endswith("/upload"):
            return httpx.Response(
                200, json={"upload_url": "https://cdn.assemblyai.com/upload/test"}
            )
        if request.method == "POST":
            return httpx.Response(200, json={"id": "persisted-1"})
        return httpx.Response(
            200,
            json={
                "id": "persisted-1",
                "status": "completed",
                "utterances": [
                    {"text": "Synthetic result", "start": 0, "end": 100, "confidence": 0.8},
                ],
            },
        )

    production_adapter(d, monkeypatch, handle)
    run(d)
    with d["factory"].begin() as sql:
        m = sql.get(CallMediaRow, d["attempt"])
        assert m.audio_state == "complete" and m.audio_provider == "assemblyai"
        assert (
            len(
                sql.scalars(
                    select(TranscriptSegmentRow).where(
                        TranscriptSegmentRow.attempt_id == m.attempt_id,
                        TranscriptSegmentRow.source == "audio_transcription",
                    )
                ).all()
            )
            == 1
        )
        enqueue_media(sql, m)
        job = sql.scalar(
            select(JobRow).where(
                JobRow.kind == "claim_call_media",
                JobRow.status == "queued",
                JobRow.project_id == d["project"],
            )
        )
        assert job.payload["audio_stt"]["id"] == "persisted-1"
    run(d)
    assert network == ["POST", "POST", "GET"]


def test_transient_poll_failure_retries_same_submission_and_persists_success(media, monkeypatch):  # noqa: F811
    d = media
    ready(d)
    network = []

    def handle(request):
        network.append(request.method)
        if request.url.path.endswith("upload"):
            return httpx.Response(
                200, json={"upload_url": "https://cdn.assemblyai.com/upload/test"}
            )
        if request.method == "POST":
            return httpx.Response(200, json={"id": "retry-1"})
        if network.count("GET") == 1:
            return httpx.Response(503)
        return httpx.Response(
            200, json={"id": "retry-1", "status": "completed", "text": "Retried result"}
        )

    production_adapter(d, monkeypatch, handle)
    ledger = JobLedger(d["factory"])
    from uuid import uuid4

    job = ledger.claim(uuid4(), kinds=("claim_call_media",), project_id=d["project"])
    from xymphony_api.claims.media_jobs import execute_media

    with pytest.raises(ProviderError) as error:
        execute_media(d["factory"], job, settings=d["settings"])
    assert error.value.retryable
    # Same leased job, fresh adapter object: original provider ID is durable.
    execute_media(d["factory"], job, settings=d["settings"])
    ledger.finish(job)
    with d["factory"]() as sql:
        assert sql.get(CallMediaRow, d["attempt"]).audio_state == "complete"
    assert network == ["POST", "POST", "GET", "GET"]


def test_checkpoint_refuses_withdrawn_consent_and_missing_submission_state(media):  # noqa: F811
    d = media
    ready(d)
    from uuid import uuid4

    with d["factory"].begin() as sql:
        m = sql.get(CallMediaRow, d["attempt"])
        sha = m.content_hash
        assert sha == hashlib.sha256((d["root"] / m.object_key).read_bytes()).hexdigest()
        enqueue_media(sql, m)
    job = JobLedger(d["factory"]).claim(
        uuid4(), kinds=("claim_call_media",), project_id=d["project"]
    )
    checkpoint = JobCheckpoint(d["factory"], job)
    checkpoint.save({"hash": sha, "phase": "uploading"})
    with d["factory"].begin() as sql:
        stored = sql.get(JobRow, job.id)
        stored.payload = {"attempt_id": str(d["attempt"])}
    with pytest.raises(ProviderError, match="checkpoint_missing"):
        checkpoint.read(sha)
    with d["factory"].begin() as sql:
        sql.get(CallMediaRow, d["attempt"]).consent = "withdrawn"
    with pytest.raises(ProviderError, match="consent"):
        checkpoint.save({"hash": sha, "phase": "submitted", "id": "forbidden"})


def test_failed_submission_persists_uncertainty_and_manual_retry_cannot_resubmit(
    media,  # noqa: F811
    monkeypatch,
):
    from uuid import uuid4

    from xymphony_api.claims.media_jobs import execute_media

    d = media
    ready(d)
    requests = []

    def handle(request):
        requests.append(request.url.path)
        if request.url.path.endswith("upload"):
            return httpx.Response(
                200, json={"upload_url": "https://cdn.assemblyai.com/upload/test"}
            )
        raise httpx.ReadTimeout("synthetic response loss", request=request)

    production_adapter(d, monkeypatch, handle)
    ledger = JobLedger(d["factory"])
    job = ledger.claim(uuid4(), kinds=("claim_call_media",), project_id=d["project"])
    with pytest.raises(ProviderError) as error:
        execute_media(d["factory"], job, settings=d["settings"])
    ledger.fail(job, category="provider", retryable=error.value.retryable)
    with d["factory"]() as sql:
        assert sql.get(CallMediaRow, d["attempt"]).audio_state == "failed"
        assert sql.get(JobRow, job.id).payload["audio_stt"]["phase"] == "submitting"
    command(d, "retry")
    next_job = ledger.claim(uuid4(), kinds=("claim_call_media",), project_id=d["project"])
    with pytest.raises(ProviderError, match="submission_uncertain"):
        execute_media(d["factory"], next_job, settings=d["settings"])
    assert requests == ["/v2/upload", "/v2/transcript"]
