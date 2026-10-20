"""M8/M9: real isolated PostgreSQL/HTTP/private audio; no external provider calls."""

import asyncio
import wave
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from tests.integration.claims.test_runtime import bound  # noqa: F401
from tests.integration.claims.test_telephony import (  # noqa: F401
    SIP,
    calls,
    claim_job,
    prepare_ready,
)

from xymphony_api.auth import issue_token
from xymphony_api.claims.call_history import (
    CallHistory,
    MediaCommand,
    duration,
    enqueue_media,
    ensure_media,
)
from xymphony_api.claims.call_recording import (
    MediaSettings,
    PrivateRecordings,
    RecordingObservation,
)
from xymphony_api.claims.media_jobs import execute_media, indicators, recover_media
from xymphony_api.claims.media_models import (
    CallAnalysisRow,
    CallMediaOperationRow,
    CallMediaRow,
    TranscriptSegmentRow,
)
from xymphony_api.errors import ConflictError
from xymphony_api.job_models import JobRow
from xymphony_api.jobs import JobLedger
from xymphony_api.models import ConversationMessageRow, MembershipRow, SessionRow
from xymphony_api.telephony.models import CallAttemptRow, CallRequestRow
from xymphony_realtime.telephony import DialFailure


@pytest.fixture
def media(calls, tmp_path, monkeypatch):  # noqa: F811
    result, job = prepare_ready(calls)
    factory, service, _, claim, runner = calls
    asyncio.run(runner.execute(job, SIP()))
    with factory.begin() as sql:
        a = sql.scalar(
            select(CallAttemptRow).where(CallAttemptRow.request_id == result.call_request_id)
        )
        project = a.project_id
        actor = service(sql).actor_id
        runtime = sql.get(SessionRow, a.runtime_session_id)
        org = runtime.organization_id
        row = ensure_media(sql, a, MediaSettings())
        identifier, runtime_id = a.id, a.runtime_session_id
        enqueue_media(sql, row)
    monkeypatch.setenv("CLAIM_MEDIA_ROOT", str(tmp_path))
    settings = MediaSettings(enabled=True, root=tmp_path)
    return dict(
        factory=factory,
        claim=claim,
        attempt=identifier,
        project=project,
        actor=actor,
        org=org,
        runtime=runtime_id,
        settings=settings,
        root=tmp_path,
        calls=calls,
    )


def run(d, provider=None, transcriber=None):
    ledger = JobLedger(d["factory"])
    job = ledger.claim(uuid4(), kinds=("claim_call_media",), project_id=d["project"])
    assert job
    execute_media(
        d["factory"], job, settings=d["settings"], provider=provider, transcriber=transcriber
    )
    ledger.finish(job)
    return job


def command(d, action, analysis_id=None, key=None):
    with d["factory"].begin() as sql:
        row = sql.get(CallMediaRow, d["attempt"])
        return CallHistory(sql, d["project"], d["actor"]).command(
            d["claim"],
            d["attempt"],
            MediaCommand(
                expected_revision=row.revision,
                action=action,
                reason="recording_notice_v1"
                if action in {"requested", "granted"}
                else "supervisor_review",
                analysis_id=analysis_id,
            ),
            key or uuid4().hex,
        )


class Recorder:
    """Test-only real PCM writer, never importable through production configuration."""

    name = "test_pcm"

    def __init__(self, d):
        self.d, self.starts, self.stops, self.state = d, 0, 0, "recording"

    def start(self, room, key):
        self.starts += 1
        assert self.d["factory"].kw["bind"].pool.checkedout() == 0
        with wave.open(str(self.d["root"] / key), "wb") as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(16000)
            output.writeframes(b"\x00\x00" * 1600)
        return RecordingObservation("recording", "test_" + self.d["attempt"].hex)

    def observe(self, room, key, provider_id):
        return RecordingObservation(self.state, "test_" + self.d["attempt"].hex)

    def stop(self, provider_id):
        self.stops += 1
        self.state = "available"


def messages(d, *, complete=True):
    with d["factory"].begin() as sql:
        for n, (role, text) in enumerate(
            [
                ("user", "I am frustrated and need some help please repeat the last question"),
                ("assistant", "Please describe your fictional incident"),
                ("user", "What do you mean please repeat the question with more detail"),
            ],
            start=1,
        ):
            sql.add(
                ConversationMessageRow(
                    id=uuid4(),
                    session_id=d["runtime"],
                    organization_id=d["org"],
                    turn_id=uuid4(),
                    role=role,
                    status="committed",
                    sequence=n,
                    parts=[{"type": "text", "payload": {"text": text}}],
                )
            )
        if complete:
            a = sql.get(CallAttemptRow, d["attempt"])
            a.state, a.ended_at = "completed", datetime.now(UTC)


def headers(d):
    from xymphony_api.config import get_settings

    return {"Authorization": "Bearer " + issue_token(d["actor"], get_settings())}


def base(d):
    return f"/v1/projects/{d['project']}/claims/{d['claim']}/call-history"


def test_runtime_text_is_not_audio_transcription_and_analysis_is_persisted(media, client):
    d = media
    messages(d)
    run(d)
    h = headers(d)
    result = client.get(base(d), headers=h)
    assert result.status_code == 200
    a = result.json()["items"][0]["attempts"][0]
    assert a["attempt_id"] == str(d["attempt"]) and a["duration_seconds"] is not None
    transcript = client.get(base(d) + f"/{d['attempt']}/transcript", headers=h).json()
    assert transcript["source"] == "runtime_conversation" and transcript["status"] == "complete"
    assert len(transcript["segments"]) == 3
    assert all(s["start_ms"] is None and s["language"] is None for s in transcript["segments"])
    analysis = client.get(base(d) + f"/{d['attempt']}/analyses", headers=h).json()[0]
    assert analysis["result"]["status"] == "analyzed" and not analysis["stale"]
    assert len(analysis["result"]["indicators"]) == 2
    assert analysis["result"]["acoustic"] == "unavailable"
    ids = {s["id"] for s in transcript["segments"]}
    assert all(set(i["evidence_segment_ids"]) <= ids for i in analysis["result"]["indicators"])
    with d["factory"].begin() as sql:
        enqueue_media(sql, sql.get(CallMediaRow, d["attempt"]))
    run(d)
    with d["factory"]() as sql:
        assert (
            sql.scalar(
                select(func.count())
                .select_from(TranscriptSegmentRow)
                .where(TranscriptSegmentRow.attempt_id == d["attempt"])
            )
            == 3
        )
        assert (
            sql.scalar(
                select(func.count())
                .select_from(CallAnalysisRow)
                .where(CallAnalysisRow.attempt_id == d["attempt"])
            )
            == 1
        )


def test_recording_explicit_consent_private_access_withdrawal_and_deletion(media, client):
    d = media
    recorder = Recorder(d)
    run(d, recorder)
    assert recorder.starts == 0
    with pytest.raises(ConflictError):
        command(d, "granted")
    command(d, "requested")
    run(d, recorder)
    assert recorder.starts == 0
    command(d, "granted")
    run(d, recorder)
    assert recorder.starts == 1
    recorder.state = "available"
    recover_media(d["factory"])
    run(d, recorder)
    url = base(d) + f"/{d['attempt']}/recording"
    result = client.get(url, headers=headers(d))
    assert result.status_code == 200 and result.content.startswith(b"RIFF")
    assert (
        client.get(url.replace(str(d["claim"]), str(uuid4())), headers=headers(d)).status_code
        == 404
    )
    assert (
        client.get(url.replace(str(d["project"]), str(uuid4())), headers=headers(d)).status_code
        == 404
    )
    assert client.get(url, headers={"Authorization": "Bearer invalid"}).status_code == 401
    assert result.headers["cache-control"] == "no-store, private"
    command(d, "withdrawn")
    assert client.get(url, headers=headers(d)).status_code == 404
    run(d, recorder)
    assert not (d["root"] / (d["attempt"].hex + ".ogg")).exists()
    messages(d)
    recover_media(d["factory"])
    run(d, recorder)
    command(d, "delete")
    run(d, recorder)
    with pytest.raises(ConflictError):
        command(d, "analyze")
    assert (
        client.get(
            f"/v1/projects/{d['project']}/sessions/{d['runtime']}/messages", headers=headers(d)
        ).status_code
        == 404
    )
    assert (
        client.get(base(d) + f"/{d['attempt']}/transcript", headers=headers(d)).status_code == 404
    )
    with d["factory"]() as sql:
        assert (
            sql.scalar(
                select(func.count())
                .select_from(ConversationMessageRow)
                .where(ConversationMessageRow.session_id == d["runtime"])
            )
            == 0
        )
        assert (
            sql.scalar(
                select(func.count())
                .select_from(TranscriptSegmentRow)
                .where(TranscriptSegmentRow.attempt_id == d["attempt"])
            )
            == 0
        )
        assert (
            sql.scalar(
                select(func.count())
                .select_from(CallAnalysisRow)
                .where(CallAnalysisRow.attempt_id == d["attempt"])
            )
            == 0
        )
        assert (
            sql.scalar(
                select(func.count())
                .select_from(CallMediaOperationRow)
                .where(CallMediaOperationRow.attempt_id == d["attempt"])
            )
            >= 4
        )


def test_withdraw_stops_active_provider_and_retention_denies_immediately(media, client):
    d = media
    recorder = Recorder(d)
    command(d, "requested")
    command(d, "granted")
    run(d, recorder)
    command(d, "withdrawn")
    run(d, recorder)
    assert recorder.stops == 1 and recorder.starts == 1
    messages(d)
    with d["factory"].begin() as sql:
        row = sql.get(CallMediaRow, d["attempt"])
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        enqueue_media(sql, row)
    assert (
        client.get(base(d) + f"/{d['attempt']}/transcript", headers=headers(d)).status_code == 404
    )
    run(d, recorder)
    with d["factory"]() as sql:
        assert sql.get(CallMediaRow, d["attempt"]).recording_state == "expired"


def test_rbac_tenant_claim_and_customer_auth_boundaries(media, client):
    d = media
    messages(d)
    run(d)
    path = base(d) + f"/{d['attempt']}/transcript"
    from xymphony_api.config import get_settings

    outsider = {"Authorization": "Bearer " + issue_token(uuid4(), get_settings())}
    assert client.get(path, headers=outsider).status_code == 404
    assert client.get(path, headers={"Authorization": "Bearer invalid"}).status_code == 401
    assert (
        client.get(path.replace(str(d["claim"]), str(uuid4())), headers=headers(d)).status_code
        == 404
    )
    with d["factory"].begin() as sql:
        member = sql.scalar(
            select(MembershipRow).where(
                MembershipRow.user_id == d["actor"], MembershipRow.organization_id == d["org"]
            )
        )
        member.role = "developer"
    assert client.get(base(d), headers=headers(d)).status_code == 200
    assert client.get(path, headers=headers(d)).status_code == 403
    assert (
        client.get(
            f"/v1/projects/{d['project']}/sessions/{d['runtime']}/messages", headers=headers(d)
        ).status_code
        == 403
    )
    assert (
        client.get(
            f"/v1/projects/{d['project']}/supervision/metrics", headers=headers(d)
        ).status_code
        == 403
    )
    with d["factory"].begin() as sql:
        member = sql.scalar(
            select(MembershipRow).where(
                MembershipRow.user_id == d["actor"], MembershipRow.organization_id == d["org"]
            )
        )
        member.role = "owner"
    assert client.get(path, headers=headers(d)).status_code == 200
    client.headers.clear()
    assert client.get(path).status_code == 401


def test_partial_analysis_revision_review_and_idempotency(media):
    d = media
    messages(d, complete=False)
    run(d)
    with d["factory"]() as sql:
        history = CallHistory(sql, d["project"], d["actor"])
        old = history.analyses(d["claim"], d["attempt"])[0]
        assert old["result"]["status"] == "insufficient_evidence"
    key = uuid4().hex
    with d["factory"].begin() as sql:
        row = sql.get(CallMediaRow, d["attempt"])
        body = MediaCommand(
            expected_revision=row.revision,
            action="acknowledge",
            reason="supervisor_review",
            analysis_id=old["id"],
        )
        h = CallHistory(sql, d["project"], d["actor"])
        first = h.command(d["claim"], d["attempt"], body, key)
    with d["factory"].begin() as sql:
        h = CallHistory(sql, d["project"], d["actor"])
        assert h.command(d["claim"], d["attempt"], body, key) == first
    run(d)
    with d["factory"].begin() as sql:
        sql.get(CallAttemptRow, d["attempt"]).state = "completed"
        enqueue_media(sql, sql.get(CallMediaRow, d["attempt"]))
    run(d)
    with d["factory"]() as sql:
        h = CallHistory(sql, d["project"], d["actor"])
        all_rows = h.analyses(d["claim"], d["attempt"])
        assert len(all_rows) == 2 and all_rows[1]["stale"]
    with pytest.raises(ConflictError):
        command(d, "dismiss", UUID(str(old["id"])))


def test_metrics_half_open_cohort_denominators_duration_and_pagination(media, client):
    d = media
    run(d)
    url = f"/v1/projects/{d['project']}/supervision"
    response = client.get(url + "/metrics", headers=headers(d))
    assert response.status_code == 200
    data = response.json()
    assert data["requests"] == 1 and data["attempts"] == 1
    assert data["normalized_outcomes"] == {"connected": 1}
    assert data["processing_jobs"].get("completed") == 1
    assert data["uninitialized_attempts"] == 0
    assert data["rates"]["connection_per_attempt"] == 1
    assert data["rates"]["completion_per_request"] == 0
    assert data["duration"]["mean_seconds"] is None and data["duration"]["coverage"] == 0
    assert client.get(url + "/calls?limit=1&offset=1", headers=headers(d)).json()["items"] == []
    for outcome_filter in ("interrupted", "unknown"):
        result = client.get(url + "/calls", params={"outcome": outcome_filter}, headers=headers(d))
        assert result.status_code == 200 and result.json()["items"] == []
    future = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    empty = client.get(
        url + "/metrics",
        params={"start": future, "end": (datetime.now(UTC) + timedelta(days=2)).isoformat()},
        headers=headers(d),
    ).json()
    assert empty["attempts"] == 0 and empty["rates"]["connection_per_attempt"] is None
    bad = client.get(
        url + "/metrics",
        params={"start": "2020-01-01T00:00:00Z", "end": "2026-01-01T00:00:00Z"},
        headers=headers(d),
    )
    assert bad.status_code == 422
    with d["factory"]() as sql:
        a = sql.get(CallAttemptRow, d["attempt"])
        request = sql.get(CallRequestRow, a.request_id)
        history = CallHistory(sql, d["project"], d["actor"])
        included = history.metrics(
            request.created_at, request.created_at + timedelta(seconds=1), None, None
        )
        excluded = history.metrics(
            request.created_at - timedelta(seconds=1), request.created_at, None, None
        )
        assert included["requests"] == 1 and excluded["requests"] == 0
        a.ended_at = a.connected_at - timedelta(seconds=1)
        assert duration(a) is None


def test_stale_lease_cannot_publish_and_disabled_provider_is_honest(media):
    d = media
    ledger = JobLedger(d["factory"])
    job = ledger.claim(uuid4(), kinds=("claim_call_media",), project_id=d["project"])
    with d["factory"].begin() as sql:
        sql.get(JobRow, job.id).lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    with pytest.raises(RuntimeError, match="ownership"):
        execute_media(d["factory"], job, settings=d["settings"])
    recovered = ledger.claim(uuid4(), kinds=("claim_call_media",), project_id=d["project"])
    execute_media(d["factory"], recovered, settings=d["settings"])
    ledger.finish(recovered)
    command(d, "requested")
    command(d, "granted")
    run(d)
    with d["factory"]() as sql:
        row = sql.get(CallMediaRow, d["attempt"])
        assert row.recording_state == "unavailable" and row.object_key is None


@pytest.mark.parametrize("key", ["../secret", "A" * 32 + ".ogg", "/tmp/audio", "a" * 32 + ".wav"])
def test_private_store_rejects_untrusted_keys(tmp_path, key):
    with pytest.raises(ValueError):
        PrivateRecordings(MediaSettings(root=tmp_path)).read(key)


def test_indicators_require_enough_complete_evidence():
    assert indicators([], "complete", "runtime_conversation")["status"] == "insufficient_evidence"
    assert (
        indicators(
            [{"id": "one", "speaker": "user", "text": "angry"}], "partial", "runtime_conversation"
        )["indicators"]
        == []
    )


def test_two_attempt_history_and_retry_denominator_use_existing_orchestrator(calls):  # noqa: F811
    result, job = prepare_ready(calls, retry_enabled=True)
    factory, service, _, claim, runner = calls
    asyncio.run(runner.execute(job, SIP(DialFailure("test_busy", "busy"))))
    with factory.begin() as sql:
        sql.get(CallRequestRow, result.call_request_id).scheduled_at = datetime.now(
            UTC
        ) - timedelta(seconds=1)
    runner.prepare(claim_job(calls))
    with factory() as sql:
        h = CallHistory(sql, service(sql).project_id, service(sql).actor_id)
        rows = h.history(claim, 20, 0)["items"]
        assert len(rows) == 1 and len(rows[0]["attempts"]) == 2
        first, second = rows[0]["attempts"]
        assert first["outcome"] == "busy" and first["duration_seconds"] is None
        assert first["runtime_session_id"] != second["runtime_session_id"]
        metrics = h.metrics(
            datetime.now(UTC) - timedelta(days=1), datetime.now(UTC) + timedelta(days=1), None, None
        )
        assert metrics["requests"] == 1 and metrics["attempts"] == 2
        assert metrics["rates"]["retried_per_request"] == 1
        assert metrics["rates"]["connection_per_attempt"] == 0


def test_consent_race_fences_publication_and_recovery_stops_orphan(media):
    d = media
    command(d, "requested")
    command(d, "granted")

    class Racing(Recorder):
        def start(self, room, key):
            result = super().start(room, key)
            command(d, "withdrawn")
            return result

    provider = Racing(d)
    run(d, provider)
    with d["factory"]() as sql:
        row = sql.get(CallMediaRow, d["attempt"])
        assert row.consent == "withdrawn" and row.recording_state != "available"
    recover_media(d["factory"])
    run(d, provider)
    assert provider.starts == 1 and provider.stops == 1
    assert not (d["root"] / (d["attempt"].hex + ".ogg")).exists()


def test_terminal_failure_is_not_automatically_requeued_and_retry_is_audited(media):
    d = media
    ledger = JobLedger(d["factory"])
    job = ledger.claim(uuid4(), kinds=("claim_call_media",), project_id=d["project"])
    ledger.fail(job, category="synthetic_failure", retryable=False)
    recover_media(d["factory"])
    assert ledger.claim(uuid4(), kinds=("claim_call_media",), project_id=d["project"]) is None
    command(d, "retry")
    run(d)
    with d["factory"]() as sql:
        assert (
            sql.scalar(
                select(func.count())
                .select_from(CallMediaOperationRow)
                .where(
                    CallMediaOperationRow.attempt_id == d["attempt"],
                    CallMediaOperationRow.action == "retry",
                )
            )
            == 1
        )


def test_foreign_key_scope_and_partial_truncation_are_enforced(media):
    from sqlalchemy.exc import IntegrityError

    d = media
    with pytest.raises(IntegrityError), d["factory"].begin() as sql:
        row = sql.get(CallMediaRow, d["attempt"])
        row.claim_id = uuid4()
        sql.flush()
    messages(d)
    with d["factory"].begin() as sql:
        sql.add(
            ConversationMessageRow(
                id=uuid4(),
                session_id=d["runtime"],
                organization_id=d["org"],
                turn_id=uuid4(),
                role="assistant",
                status="committed",
                sequence=4,
                parts=[{"type": "text", "payload": {"text": "x" * 17000}}],
            )
        )
    run(d)
    with d["factory"]() as sql:
        row = sql.get(CallMediaRow, d["attempt"])
        assert row.transcript_state == "partial" and row.source_incomplete
        analysis = sql.scalar(
            select(CallAnalysisRow).where(CallAnalysisRow.attempt_id == d["attempt"])
        )
        assert analysis.result["status"] == "insufficient_evidence"


def test_lost_lease_after_start_recovers_by_observation_without_second_start(media):
    d = media
    command(d, "requested")
    command(d, "granted")
    ledger = JobLedger(d["factory"])
    job = ledger.claim(uuid4(), kinds=("claim_call_media",), project_id=d["project"])

    class ExpiringRecorder(Recorder):
        def start(self, room, key):
            result = super().start(room, key)
            with d["factory"].begin() as sql:
                sql.get(JobRow, job.id).lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
            return result

    provider = ExpiringRecorder(d)
    with pytest.raises(RuntimeError, match="ownership"):
        execute_media(d["factory"], job, settings=d["settings"], provider=provider)
    recovered = ledger.claim(uuid4(), kinds=("claim_call_media",), project_id=d["project"])
    assert recovered.generation > job.generation
    provider.state = "available"
    execute_media(d["factory"], recovered, settings=d["settings"], provider=provider)
    ledger.finish(recovered)
    assert provider.starts == 1
    with d["factory"]() as sql:
        assert sql.get(CallMediaRow, d["attempt"]).recording_state == "available"


def test_audio_adapter_partial_final_dedup_and_separation_from_runtime(media, client):
    import hashlib

    from xymphony_api.claims.transcription import AudioSegment, AudioTranscript

    d = media
    recorder = Recorder(d)
    command(d, "requested")
    command(d, "granted")
    run(d, recorder)
    recorder.state = "available"
    recover_media(d["factory"])
    run(d, recorder)

    class FixtureTranscriber:
        """Not speech recognition: known test text for a deterministic PCM fixture."""

        count = 0

        def transcribe(self, data, media_type, content_hash):
            self.count += 1
            assert media_type == "audio/wav" and data.startswith(b"RIFF")
            assert content_hash == hashlib.sha256(data).hexdigest()
            assert d["factory"].kw["bind"].pool.checkedout() == 0
            first = AudioSegment(
                source_id="fixture-1",
                sequence=1,
                text="Synthetic audio adapter fixture, not actual speech recognition.",
                start_ms=100,
                end_ms=300,
                confidence=0.9,
                language="en",
            )
            return AudioTranscript(
                provider="test_fixture_stt",
                revision=self.count,
                state="partial" if self.count == 1 else "complete",
                segments=(first,)
                if self.count == 1
                else (
                    first,
                    AudioSegment(
                        source_id="fixture-2",
                        sequence=2,
                        speaker="assistant",
                        text="Synthetic fixture reply.",
                    ),
                ),
            )

    adapter = FixtureTranscriber()
    recover_media(d["factory"])
    run(d, recorder, adapter)
    h = headers(d)
    url = base(d) + f"/{d['attempt']}/transcript"
    partial = client.get(url, params={"source": "audio_transcription"}, headers=h).json()
    assert partial["status"] == "partial" and partial["provider"] == "test_fixture_stt"
    assert partial["segments"][0]["speaker"] == "unknown"
    assert partial["segments"][0]["confidence"] == 0.9
    assert partial["segments"][0]["start_ms"] == 100
    runtime = client.get(url, headers=h).json()
    assert runtime["source"] == "runtime_conversation" and runtime["segments"] == []
    recover_media(d["factory"])
    run(d, recorder, adapter)
    result = client.get(url, params={"source": "audio_transcription"}, headers=h).json()
    assert result["status"] == "complete" and len(result["segments"]) == 2
    assert result["segments"][0]["id"] == partial["segments"][0]["id"]
    recover_media(d["factory"])
    run(d, recorder, adapter)
    assert adapter.count == 2
    command(d, "withdrawn")
    assert client.get(url, params={"source": "audio_transcription"}, headers=h).status_code == 404
    run(d, recorder, adapter)
    with d["factory"]() as sql:
        assert (
            sql.scalar(
                select(func.count())
                .select_from(TranscriptSegmentRow)
                .where(
                    TranscriptSegmentRow.attempt_id == d["attempt"],
                    TranscriptSegmentRow.source == "audio_transcription",
                )
            )
            == 0
        )
