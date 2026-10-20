"""M8/M9 on the existing leased ledger; no DB connection across provider/file I/O."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session, sessionmaker

from xymphony_api.claims.call_history import METHOD, enqueue_media, ensure_media
from xymphony_api.claims.call_recording import (
    MediaSettings,
    PrivateRecordings,
    RecordingProvider,
    configured_provider,
)
from xymphony_api.claims.events import append_change
from xymphony_api.claims.media_models import CallAnalysisRow, CallMediaRow, TranscriptSegmentRow
from xymphony_api.claims.models import ClaimRequestRow
from xymphony_api.claims.service import digest
from xymphony_api.claims.transcription import AudioTranscript, TranscriptionProvider
from xymphony_api.job_models import JobRow
from xymphony_api.jobs import JobLedger
from xymphony_api.models import (
    ContextSnapshotRow,
    ConversationMessageRow,
    ConversationSummaryRow,
    OrganizationRow,
    ProjectRow,
    TurnReceiptRow,
)
from xymphony_api.telephony.contracts import TERMINAL
from xymphony_api.telephony.models import CallAttemptRow


def lock_scope(sql: Session, project_id: UUID, claim_id: UUID) -> None:
    sql.scalar(
        select(OrganizationRow.id)
        .join(ProjectRow)
        .where(ProjectRow.id == project_id)
        .with_for_update(of=OrganizationRow)
    )
    sql.scalar(
        select(ClaimRequestRow)
        .where(ClaimRequestRow.id == claim_id, ClaimRequestRow.project_id == project_id)
        .with_for_update()
    )


def recover_media(factory: sessionmaker[Session]) -> None:
    """Bounded fair polling also recovers missing intents after an orchestration crash.

    Runtime messages remain the source of truth. Polling reads their persisted
    sequence; it does not imply STT/audio transcription. No egress starts here.
    """
    with factory() as sql:
        ids = sql.execute(
            select(CallAttemptRow.id, CallAttemptRow.project_id, CallAttemptRow.claim_id)
            .outerjoin(CallMediaRow, CallMediaRow.attempt_id == CallAttemptRow.id)
            .where(
                (CallMediaRow.attempt_id.is_(None))
                | (~CallMediaRow.recording_state.in_(("deleted", "expired")))
                | CallMediaRow.object_key.is_not(None)
                | select(ConversationMessageRow.id)
                .where(
                    ConversationMessageRow.session_id == CallAttemptRow.runtime_session_id,
                    CallMediaRow.recording_state.in_(("deleted", "expired")),
                )
                .exists()
            )
            .order_by(CallMediaRow.updated_at.asc().nulls_first(), CallAttemptRow.id)
            .limit(100)
        ).all()
    for identifier, project, claim in ids:
        with factory.begin() as sql:
            lock_scope(sql, project, claim)
            attempt = sql.get(CallAttemptRow, identifier)
            assert attempt
            row = ensure_media(sql, attempt, MediaSettings())
            enqueue_media(sql, row)
            row.updated_at = datetime.now(UTC)


def indicators(segments: list[dict[str, Any]], state: str, source: str) -> dict[str, Any]:
    """Transparent English lexical cues. Never fraud, credibility or acoustic emotion."""
    users = [s for s in segments if s["speaker"] == "user"]
    words = sum(len(s["text"].split()) for s in users)
    adequate = state == "complete" and len(users) >= 2 and words >= 12
    frustration = [
        s["id"]
        for s in users
        if any(
            cue in s["text"].casefold() for cue in ("frustrated", "this is annoying", "i am upset")
        )
    ]
    clarification = [
        s["id"]
        for s in users
        if any(
            cue in s["text"].casefold()
            for cue in ("please repeat", "say that again", "what do you mean")
        )
    ]
    return {
        "status": "analyzed" if adequate else "insufficient_evidence",
        "source": source,
        "acoustic": "unavailable",
        "language_scope": "English lexical cues only; language not inferred",
        "coverage": {"user_segments": len(users), "user_words": words, "transcript_state": state},
        "indicators": (
            [{"kind": "possible_expressed_frustration", "evidence_segment_ids": frustration}]
            if adequate and frustration
            else []
        )
        + (
            [{"kind": "repeated_clarification", "evidence_segment_ids": clarification}]
            if adequate and len(clarification) >= 2
            else []
        ),
        "limitations": (
            "Conversational cues only, not acoustic tone, diagnosis, fraud, credibility "
            "or an adjudication signal. Absence of a cue is not absence of frustration."
        ),
    }


def execute_media(
    factory: sessionmaker[Session],
    job: JobRow,
    *,
    settings: MediaSettings | None = None,
    provider: RecordingProvider | None = None,
    transcriber: TranscriptionProvider | None = None,
) -> None:
    settings = settings or MediaSettings()
    provider = provider or configured_provider(settings)
    if transcriber is None:
        from xymphony_api.claims.assemblyai_transcription import configured_transcriber

        transcriber = configured_transcriber(factory, job)
    store = PrivateRecordings(settings)
    with factory.begin() as sql:
        JobLedger.assert_owner(sql, job)
        a = sql.get(CallAttemptRow, UUID(job.payload["attempt_id"]))
        if a is None or a.project_id != job.project_id:
            raise ValueError("Invalid call media scope")
        lock_scope(sql, a.project_id, a.claim_id)
        m = ensure_media(sql, a, settings)
        expired = m.expires_at <= datetime.now(UTC)
        retired = expired or m.recording_state in {"deleted", "expired"}
        if expired:
            m.recording_state, m.transcript_state = "expired", "expired"
        if not retired:
            messages = sql.scalars(
                select(ConversationMessageRow)
                .where(
                    ConversationMessageRow.session_id == a.runtime_session_id,
                    ConversationMessageRow.organization_id == job.organization_id,
                    ConversationMessageRow.sequence > m.message_sequence,
                )
                .order_by(ConversationMessageRow.sequence)
                .limit(500)
            ).all()
            # Bounded batches, message ID deduplicates recovery and partial progress.
            for message in messages:
                text = "\n".join(
                    str(p.get("payload", {}).get("text", ""))
                    for p in message.parts
                    if p.get("type") == "text"
                )
                if message.role in {"user", "assistant"} and (
                    message.status != "committed" or len(text) > 16000
                ):
                    m.source_incomplete = True
                if (
                    message.role in {"user", "assistant"}
                    and message.status == "committed"
                    and text.strip()
                ):
                    exists = sql.scalar(
                        select(TranscriptSegmentRow.id).where(
                            TranscriptSegmentRow.attempt_id == a.id,
                            TranscriptSegmentRow.source_id == str(message.id),
                            TranscriptSegmentRow.source == "runtime_conversation",
                        )
                    )
                    if not exists:
                        sql.add(
                            TranscriptSegmentRow(
                                attempt_id=a.id,
                                source_id=str(message.id),
                                sequence=message.sequence,
                                speaker=message.role,
                                text=text[:16000],
                            )
                        )
                m.message_sequence = message.sequence
            sql.flush()
            segments = sql.scalars(
                select(TranscriptSegmentRow)
                .where(
                    TranscriptSegmentRow.attempt_id == a.id,
                    TranscriptSegmentRow.source == "runtime_conversation",
                )
                .order_by(TranscriptSegmentRow.sequence)
                .limit(2001)
            ).all()
            more = len(messages) == 500 or len(segments) > 2000 or m.source_incomplete
            state = "complete" if a.state == "completed" and not more else "partial"
            if not segments:
                state = "unavailable" if a.state in TERMINAL else "pending"
            source = [
                {"id": str(s.id), "speaker": s.speaker, "text": s.text} for s in segments[:2000]
            ]
            fingerprint = digest({"segments": source, "state": state})
            if fingerprint != m.transcript_hash:
                m.transcript_hash, m.transcript_state = fingerprint, state
                m.transcript_revision += 1
                analysis = CallAnalysisRow(
                    attempt_id=a.id,
                    source_revision=m.transcript_revision,
                    source_hash=fingerprint,
                    method=METHOD,
                    result=indicators(source, state, m.transcript_source),
                )
                sql.add(analysis)
                m.revision += 1
                append_change(sql, a.claim_id, a.project_id, category="call_transcript")
        revision = m.revision
        key = m.object_key or a.id.hex + ".ogg"
        provider_id, room = m.provider_id, a.room
        stopped = retired or m.consent != "granted" or a.state in TERMINAL or not settings.enabled
        start = (
            not stopped
            and a.state == "connected"
            and a.connected_at is not None
            and m.consent == "granted"
            and m.recording_state == "queued"
            and not m.start_intent_at
        )
        if start and settings.enabled and provider:
            m.start_intent_at = datetime.now(UTC)
            m.object_key, m.provider = key, provider.name
            m.recording_state = "processing"
        intent = m.start_intent_at is not None
        current_state = m.recording_state
        consent = m.consent
        claim_id, attempt_id = a.claim_id, a.id
        runtime_id = a.runtime_session_id
        audio_revision = m.audio_revision
        audio_hash = m.audio_recording_hash
        expected_content_hash = m.content_hash
        transcribe = bool(
            transcriber
            and (not getattr(transcriber, "post_call_only", False) or a.state in TERMINAL)
            and current_state == "available"
            and not retired
            and m.consent == "granted"
            and m.audio_attempts < 3
            and (m.audio_provider is None or m.audio_state in {"pending", "partial", "processing"})
        )
        if transcribe:
            m.audio_attempts += 1
        elif transcriber is None and m.audio_state == "pending":
            m.audio_state, m.error_code = "unavailable", "audio_transcription_not_configured"
    # External operations happen with no transaction/connection held.
    observed = None
    content = None
    audio_result: AudioTranscript | None = None
    if (
        provider
        and intent
        and not (current_state == "available" and consent == "granted" and not retired)
    ):
        if start and settings.enabled:
            store.path(key)  # Validate the private mount before any recording side effect.
            observed = provider.start(room, key)
        else:
            observed = provider.observe(room, key, provider_id)
        if observed.state == "unavailable":
            # Unknown remote state is never permission to issue another start.
            # The existing ledger bounds observation retries, then needs review.
            raise RuntimeError("Recording reconciliation unavailable")
        provider_id = observed.provider_id or provider_id
        if stopped and provider_id and observed.state in {"recording", "processing"}:
            provider.stop(provider_id)
            observed = provider.observe(room, key, provider_id)
        if not retired and consent == "granted" and observed.state == "available":
            content = store.read(key)
    if transcribe and (
        current_state == "available" or (observed and observed.state == "available")
    ):
        content = content or store.read(key)
        if expected_content_hash and content[2] != expected_content_hash:
            raise ValueError("Recording content changed")
        assert transcriber
        audio_result = AudioTranscript.model_validate(
            transcriber.transcribe(content[0], content[1], content[2])
        )
    if retired or consent in {"withdrawn", "denied"}:
        if settings.root:
            store.delete(key)
    with factory.begin() as sql:
        JobLedger.assert_owner(sql, job)
        lock_scope(sql, job.project_id, claim_id)
        published = sql.get(CallMediaRow, attempt_id, populate_existing=True)
        assert published
        m = published
        # Consent/deletion racing with provider completion must fence publication.
        if m.revision != revision:
            return
        before = (m.recording_state, m.provider_id, m.object_key, m.content_hash, m.size)
        cleanup_complete = not intent or (
            observed is not None and observed.state in {"available", "failed"}
        )
        if retired:
            sql.execute(
                delete(TranscriptSegmentRow).where(TranscriptSegmentRow.attempt_id == attempt_id)
            )
            sql.execute(delete(CallAnalysisRow).where(CallAnalysisRow.attempt_id == attempt_id))
            # Dedicated call sessions are not shared across attempts. Purge raw
            # and summary copies too, retaining only content-free turn receipts.
            sql.execute(
                delete(ConversationMessageRow).where(
                    ConversationMessageRow.session_id == runtime_id
                )
            )
            sql.execute(
                delete(ConversationSummaryRow).where(
                    ConversationSummaryRow.session_id == runtime_id
                )
            )
            sql.execute(
                delete(ContextSnapshotRow).where(ContextSnapshotRow.session_id == runtime_id)
            )
            sql.execute(
                update(TurnReceiptRow)
                .where(TurnReceiptRow.session_id == runtime_id)
                .values(response=None)
            )
            m.object_key = None if cleanup_complete else key
            m.content_hash, m.size, m.media_type = None, None, None
            m.transcript_hash = None
            m.audio_state = m.transcript_state
            m.audio_recording_hash, m.audio_result_hash = None, None
        elif consent in {"withdrawn", "denied"}:
            m.object_key = None if cleanup_complete else key
            m.content_hash, m.size, m.media_type = None, None, None
            sql.execute(
                delete(TranscriptSegmentRow).where(
                    TranscriptSegmentRow.attempt_id == attempt_id,
                    TranscriptSegmentRow.source == "audio_transcription",
                )
            )
            m.audio_state = "unavailable"
            m.audio_recording_hash, m.audio_result_hash = None, None
        elif observed:
            m.provider_id = provider_id
            m.recording_state = observed.state
            if content:
                data, media, sha = content
                m.object_key, m.content_hash, m.size, m.media_type = key, sha, len(data), media
            elif observed.state == "available":
                m.recording_state = "failed"
                m.error_code = "recording_artifact_invalid"
        elif start or (current_state in {"queued", "processing"} and stopped):
            m.recording_state, m.error_code = "unavailable", "recording_not_configured"
        if audio_result is not None and not retired and m.consent == "granted":
            assert content
            if audio_hash and audio_hash != content[2]:
                raise ValueError("Audio transcript source changed")
            fingerprint = digest(audio_result.model_dump(mode="json"))
            if audio_result.revision == audio_revision and m.audio_result_hash != fingerprint:
                raise ValueError("Conflicting audio transcript revision")
            if audio_result.revision > audio_revision:
                existing = {
                    s.source_id: s
                    for s in sql.scalars(
                        select(TranscriptSegmentRow).where(
                            TranscriptSegmentRow.attempt_id == attempt_id,
                            TranscriptSegmentRow.source == "audio_transcription",
                        )
                    )
                }
                for segment in audio_result.segments:
                    row = existing.pop(segment.source_id, None)
                    if row is None:
                        row = TranscriptSegmentRow(
                            attempt_id=attempt_id,
                            source="audio_transcription",
                            source_id=segment.source_id,
                        )
                        sql.add(row)
                    elif row.sequence != segment.sequence:
                        raise ValueError("Audio segment sequence changed")
                    for field in (
                        "sequence",
                        "speaker",
                        "text",
                        "start_ms",
                        "end_ms",
                        "language",
                        "confidence",
                    ):
                        setattr(row, field, getattr(segment, field))
                for obsolete in existing.values():
                    sql.delete(obsolete)
                m.audio_state, m.audio_provider = audio_result.state, audio_result.provider
                m.audio_revision = audio_result.revision
                m.audio_recording_hash, m.audio_result_hash = content[2], fingerprint
                m.revision += 1
                append_change(sql, claim_id, job.project_id, category="call_audio_transcript")
            if m.audio_attempts >= 3 and m.audio_state == "partial":
                m.error_code = "audio_transcript_partial_exhausted"
        m.updated_at = datetime.now(UTC)
        after = (m.recording_state, m.provider_id, m.object_key, m.content_hash, m.size)
        m.error_code = None if retired and cleanup_complete else m.error_code
        if before != after or start:
            m.revision += 1
            append_change(sql, claim_id, job.project_id, category="call_media")


def terminal_media_effect(sql: Session, job: JobRow) -> None:
    row = sql.get(CallMediaRow, UUID(job.payload["attempt_id"]))
    if row and row.project_id == job.project_id:
        lock_scope(sql, row.project_id, row.claim_id)
        row.error_code = "call_media_processing_failed"
        if row.audio_attempts and row.audio_state not in {"complete", "deleted", "expired"}:
            row.audio_state = "failed"
        if row.recording_state not in {
            "deleted",
            "expired",
            "available",
            "not_requested",
            "awaiting_consent",
        }:
            row.recording_state = "failed"
        row.revision += 1
        append_change(sql, row.claim_id, row.project_id, category="call_media_failed")
