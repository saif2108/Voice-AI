"""Explicit synthetic browser fixture. Never imported by application/provider code."""

import os
import tempfile
import threading
import wave
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from sqlalchemy.orm import sessionmaker
from tests.helpers import llm_binding, stt_binding, tts_binding

from xymphony_api.claims.call_history import CallHistory, MediaCommand, enqueue_media, ensure_media
from xymphony_api.claims.call_recording import MediaSettings, RecordingObservation
from xymphony_api.claims.contracts import AttemptCreate
from xymphony_api.claims.media_jobs import execute_media
from xymphony_api.claims.media_models import CallMediaRow
from xymphony_api.claims.service import ClaimService
from xymphony_api.claims.transcription import AudioSegment, AudioTranscript
from xymphony_api.jobs import JobLedger
from xymphony_api.models import AgentRow, AgentVersionRow, ConversationMessageRow, SessionRow
from xymphony_api.telephony.models import CallAttemptRow, CallRequestRow


def start_fixture(engine, project, actor, claim_id, stop, *, keep_connected=False):
    factory = sessionmaker(engine, expire_on_commit=False)
    root = Path(tempfile.mkdtemp(prefix="xymphony-synthetic-recordings-"))
    os.environ["CLAIM_MEDIA_ROOT"] = str(root)
    settings = MediaSettings(enabled=True, root=root)
    with factory.begin() as sql:
        claims = ClaimService(sql, project, actor)
        claim = claims.get(claim_id).claim
        agent = AgentRow(
            id=uuid4(),
            organization_id=claim.organization_id,
            project_id=project,
            name="Synthetic media fixture",
        )
        sql.add(agent)
        sql.flush()
        version = AgentVersionRow(
            id=uuid4(),
            organization_id=claim.organization_id,
            project_id=project,
            agent_id=agent.id,
            version_n=1,
            status="published",
            published_at=datetime.now(UTC),
            instructions="Synthetic fixture",
            llm=llm_binding().model_dump(mode="json"),
            stt=stt_binding().model_dump(mode="json"),
            tts=tts_binding().model_dump(mode="json"),
            config_hash="a" * 64,
            tools=[{"tool_name": "propose_claim_fields", "enabled": True}],
        )
        sql.add(version)
        sql.flush()
        runtime = SessionRow(
            id=uuid4(),
            organization_id=claim.organization_id,
            project_id=project,
            agent_id=agent.id,
            agent_version_id=version.id,
            config_hash=version.config_hash,
            status="paused",
            channel="telephony",
        )
        sql.add(runtime)
        sql.flush()
        business = claims.create_attempt(
            claim_id,
            AttemptCreate(expected_claim_revision=claim.revision, runtime_session_id=runtime.id),
            uuid4().hex,
        )
        request = CallRequestRow(
            id=uuid4(),
            project_id=project,
            claim_id=claim_id,
            agent_version_id=version.id,
            actor_id=actor,
            destination="+14155550128",
            request_key=uuid4().hex,
            input_hash="b" * 64,
            consent_reference="synthetic-contact-only",
            reason="Synthetic fixture",
            state="connected",
            revision=1,
            generation=1,
            attempt_count=1,
            retry_enabled=False,
            cancel_requested=False,
            scheduled_at=datetime.now(UTC),
            timezone="UTC",
        )
        sql.add(request)
        sql.flush()
        attempt = CallAttemptRow(
            id=uuid4(),
            request_id=request.id,
            project_id=project,
            claim_id=claim_id,
            agent_version_id=version.id,
            claim_session_id=business.claim_session.claim_session_id,
            runtime_session_id=runtime.id,
            number=1,
            room="synthetic-room-" + uuid4().hex,
            participant="synthetic",
            state="connected",
            reserve_microunits=1,
            connected_at=datetime.now(UTC) - timedelta(seconds=20),
        )
        sql.add(attempt)
        sql.flush()
        row = ensure_media(sql, attempt, settings)
        history = CallHistory(sql, project, actor)
        history.command(
            claim_id,
            attempt.id,
            MediaCommand(
                expected_revision=row.revision, action="requested", reason="recording_notice_v1"
            ),
            uuid4().hex,
        )
        history.command(
            claim_id,
            attempt.id,
            MediaCommand(
                expected_revision=row.revision, action="granted", reason="recording_notice_v1"
            ),
            uuid4().hex,
        )
        for i, (role, text) in enumerate(
            [
                (
                    "user",
                    "I am frustrated with this fictional example please repeat the last question",
                ),
                ("assistant", "Please describe the fictional incident. No actual call took place."),
                (
                    "user",
                    "Please repeat what do you mean by incident in this synthetic demonstration",
                ),
            ],
            1,
        ):
            sql.add(
                ConversationMessageRow(
                    id=uuid4(),
                    session_id=runtime.id,
                    organization_id=claim.organization_id,
                    turn_id=uuid4(),
                    role=role,
                    status="committed",
                    sequence=i,
                    parts=[{"type": "text", "payload": {"text": text}}],
                )
            )

    class SyntheticRecorder:
        name = "synthetic_pcm_fixture"

        def start(self, room, key):
            with wave.open(str(root / key), "wb") as output:
                output.setnchannels(1)
                output.setsampwidth(2)
                output.setframerate(16000)
                output.writeframes(b"\x00\x00" * 16000)
            return RecordingObservation("available", "fixture_" + attempt.id.hex)

        def observe(self, room, key, provider_id):
            return RecordingObservation("available", "fixture_" + attempt.id.hex)

        def stop(self, provider_id):
            pass

    ledger = JobLedger(factory)
    provider = SyntheticRecorder()

    class SyntheticTranscriber:
        def transcribe(self, audio, media_type, content_hash):
            assert audio.startswith(b"RIFF") and media_type == "audio/wav"
            return AudioTranscript(
                provider="test_fixture_stt",
                revision=1,
                state="complete",
                segments=(
                    AudioSegment(
                        source_id="fixture-audio-1",
                        sequence=1,
                        text=(
                            "Synthetic transcription fixture. "
                            "This silence was not recognized as speech."
                        ),
                        start_ms=0,
                        end_ms=1000,
                    ),
                ),
            )

    transcriber = SyntheticTranscriber()
    job = ledger.claim(uuid4(), kinds=("claim_call_media",), project_id=project)
    execute_media(factory, job, settings=settings, provider=provider)
    ledger.finish(job)
    if keep_connected:
        return factory, attempt.id
    with factory.begin() as sql:
        sql.get(CallAttemptRow, attempt.id).state = "completed"
        sql.get(CallAttemptRow, attempt.id).ended_at = datetime.now(UTC)
        sql.get(CallRequestRow, request.id).state = "completed"
        enqueue_media(sql, sql.get(CallMediaRow, attempt.id))

    def worker():
        while not stop.wait(0.5):
            job = ledger.claim(uuid4(), kinds=("claim_call_media",), project_id=project)
            if job:
                try:
                    execute_media(
                        factory, job, settings=settings, provider=provider, transcriber=transcriber
                    )
                    ledger.finish(job)
                except Exception:
                    ledger.fail(job, category="synthetic_fixture_failed", retryable=False)

    threading.Thread(target=worker, daemon=True).start()
