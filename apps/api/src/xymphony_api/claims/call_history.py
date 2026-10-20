"""Scoped history, consent, supervisor metrics and durable operator commands."""

from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import Field
from sqlalchemy import String, case, func, select
from sqlalchemy.orm import Session

from xymphony_api.claims.call_recording import MediaSettings
from xymphony_api.claims.contracts import Contract
from xymphony_api.claims.events import append_change
from xymphony_api.claims.media_models import (
    CallAnalysisRow,
    CallMediaOperationRow,
    CallMediaRow,
    TranscriptSegmentRow,
)
from xymphony_api.claims.models import ClaimRequestRow
from xymphony_api.claims.repository import ClaimRepository
from xymphony_api.claims.service import digest
from xymphony_api.errors import AppError, ConflictError, NotFoundError
from xymphony_api.job_models import JobRow
from xymphony_api.models import ProjectRow
from xymphony_api.telephony.models import CallAttemptRow, CallRequestRow

METHOD = "transcript-lexical-en-v1"


def authorize_runtime_call_content(sql: Session, project: UUID, session: UUID, actor: UUID) -> None:
    """The generic session inspector must not bypass call-media access/retention."""
    attempt = sql.scalar(
        select(CallAttemptRow).where(
            CallAttemptRow.runtime_session_id == session,
            CallAttemptRow.project_id == project,
        )
    )
    if attempt is None:
        return
    CallHistory(sql, project, actor).authorize(supervisor=True)
    media = sql.get(CallMediaRow, attempt.id)
    deadline = (
        media.expires_at
        if media
        else attempt.created_at + timedelta(days=MediaSettings().retention_days)
    )
    if deadline <= datetime.now(UTC) or (
        media and media.transcript_state in {"deleted", "expired"}
    ):
        raise NotFoundError("Call content unavailable")


class MediaCommand(Contract):
    expected_revision: int = Field(strict=True, ge=0)
    action: Literal[
        "requested",
        "granted",
        "denied",
        "withdrawn",
        "delete",
        "retry",
        "analyze",
        "acknowledge",
        "dismiss",
    ]
    reason: Literal[
        "recording_notice_v1",
        "customer_request",
        "retention_policy",
        "retry_processing",
        "supervisor_review",
        "false_positive",
        "insufficient_context",
    ]
    analysis_id: UUID | None = None


def ensure_media(sql: Session, attempt: CallAttemptRow, settings: MediaSettings) -> CallMediaRow:
    row = sql.get(CallMediaRow, attempt.id)
    if row is None:
        row = CallMediaRow(
            attempt_id=attempt.id,
            project_id=attempt.project_id,
            claim_id=attempt.claim_id,
            expires_at=attempt.created_at + timedelta(days=settings.retention_days),
        )
        sql.add(row)
        sql.flush()
    return row


def enqueue_media(sql: Session, row: CallMediaRow, *, force: bool = False) -> None:
    # Callers serialize on the organization/claim before admission.
    if sql.scalar(
        select(JobRow.id).where(
            JobRow.kind == "claim_call_media",
            JobRow.project_id == row.project_id,
            JobRow.payload["attempt_id"].astext == str(row.attempt_id),
            JobRow.status.in_(("queued", "running")),
        )
    ):
        return
    latest = sql.scalar(
        select(JobRow)
        .where(
            JobRow.kind == "claim_call_media",
            JobRow.project_id == row.project_id,
            JobRow.payload["attempt_id"].astext == str(row.attempt_id),
        )
        .order_by(JobRow.created_at.desc())
        .limit(1)
    )
    if latest is not None and latest.status in {"failed", "cancelled"} and not force:
        return
    project = sql.get(ProjectRow, row.project_id)
    assert project
    # created_at can tie. An old job without metadata must not erase a paid
    # submission checkpoint when a successor job is admitted.
    checkpoint = sql.scalar(
        select(JobRow.payload["audio_stt"])
        .where(
            JobRow.kind == "claim_call_media",
            JobRow.project_id == row.project_id,
            JobRow.payload["attempt_id"].astext == str(row.attempt_id),
            JobRow.payload["audio_stt"].astext.is_not(None),
        )
        .order_by(
            case((JobRow.payload["audio_stt"]["phase"].astext == "submitted", 0), else_=1),
            JobRow.created_at.desc(),
            JobRow.id.desc(),
        )
        .limit(1)
    )
    sql.add(
        JobRow(
            id=uuid4(),
            organization_id=project.organization_id,
            project_id=row.project_id,
            kind="claim_call_media",
            # Recovery/retry must poll the original external transcript, never
            # silently create another billable submission in a successor job.
            payload={
                "attempt_id": str(row.attempt_id),
                **({"audio_stt": dict(checkpoint)} if checkpoint else {}),
            },
            max_attempts=3,
        )
    )


def duration(attempt: CallAttemptRow) -> float | None:
    if attempt.connected_at is None or attempt.ended_at is None or attempt.state == "uncertain":
        return None
    value = (attempt.ended_at - attempt.connected_at).total_seconds()
    return value if value >= 0 else None


def outcome(attempt: CallAttemptRow) -> str:
    if attempt.state == "uncertain":
        return "unknown"
    if attempt.state == "completed" and not attempt.connected_at:
        return "unknown"
    if attempt.state in {"failed", "cancelled"} and attempt.connected_at:
        return "interrupted"
    return attempt.state


class CallHistory:
    def __init__(self, sql: Session, project: UUID, actor: UUID):
        self.sql, self.project, self.actor = sql, project, actor
        self.repo = ClaimRepository(sql, project, actor)

    def authorize(self, *, supervisor: bool = False, write: bool = False) -> str:
        _, role = self.repo.authorize(write=write)
        if supervisor and role not in {"owner", "admin"}:
            raise AppError(
                code="forbidden", message="Owner or admin access required", status_code=403
            )
        return role

    def attempt(self, claim: UUID, identifier: UUID, *, write: bool = False) -> CallAttemptRow:
        self.authorize(supervisor=write, write=write)
        self.repo.claim(claim, lock=write)
        row = self.sql.scalar(
            select(CallAttemptRow).where(
                CallAttemptRow.id == identifier,
                CallAttemptRow.project_id == self.project,
                CallAttemptRow.claim_id == claim,
            )
        )
        if row is None:
            raise NotFoundError("Call attempt not found")
        return row

    def media_view(self, row: CallMediaRow | None) -> dict[str, Any]:
        if row is None:
            return {
                "revision": 0,
                "consent": "unknown",
                "recording_state": "not_requested",
                "transcript_state": "pending",
                "transcript_source": "runtime_conversation",
            }
        expired = row.expires_at <= datetime.now(UTC)
        return {
            "revision": row.revision,
            "consent": row.consent,
            "recording_state": "expired" if expired else row.recording_state,
            "transcript_state": "expired" if expired else row.transcript_state,
            "transcript_source": row.transcript_source,
            "transcript_revision": row.transcript_revision,
            "audio_state": "expired" if expired else row.audio_state,
            "audio_provider": row.audio_provider,
            "audio_revision": row.audio_revision,
            "error_code": row.error_code,
            "provider": row.provider,
            "size": row.size,
            "expires_at": row.expires_at,
            "updated_at": row.updated_at,
        }

    def history(self, claim: UUID, limit: int, offset: int) -> dict[str, Any]:
        role = self.authorize()
        self.repo.claim(claim)
        requests = self.sql.scalars(
            select(CallRequestRow)
            .where(CallRequestRow.project_id == self.project, CallRequestRow.claim_id == claim)
            .order_by(CallRequestRow.created_at.desc(), CallRequestRow.id)
            .limit(limit)
            .offset(offset)
        ).all()
        legs = (
            self.sql.execute(
                select(CallAttemptRow, CallMediaRow)
                .outerjoin(CallMediaRow, CallMediaRow.attempt_id == CallAttemptRow.id)
                .where(CallAttemptRow.request_id.in_([r.id for r in requests]))
                .order_by(CallAttemptRow.number)
            ).all()
            if requests
            else []
        )
        return {
            "can_supervise": role in {"owner", "admin"},
            "limit": limit,
            "offset": offset,
            "items": [
                {
                    "request_id": r.id,
                    "state": r.state,
                    "created_at": r.created_at,
                    "scheduled_at": r.scheduled_at,
                    "timezone": r.timezone,
                    "failure_code": r.failure_code,
                    "attempts": [self.leg_view(a, m) for a, m in legs if a.request_id == r.id],
                }
                for r in requests
            ],
        }

    def leg_view(self, a: CallAttemptRow, m: CallMediaRow | None) -> dict[str, Any]:
        return {
            "attempt_id": a.id,
            "request_id": a.request_id,
            "claim_id": a.claim_id,
            "claim_session_id": a.claim_session_id,
            "runtime_session_id": a.runtime_session_id,
            "number": a.number,
            "state": a.state,
            "outcome": outcome(a),
            "created_at": a.created_at,
            "connected_at": a.connected_at,
            "ended_at": a.ended_at,
            "duration_seconds": duration(a),
            "duration_provenance": "verified connection observation to recorded termination"
            if duration(a) is not None
            else "unavailable",
            "failure_code": a.failure_code,
            "media": self.media_view(m),
        }

    def command(
        self, claim: UUID, identifier: UUID, body: MediaCommand, key: str
    ) -> dict[str, Any]:
        a = self.attempt(claim, identifier, write=True)
        fingerprint = digest(
            {
                "actor": str(self.actor),
                "attempt": str(identifier),
                "body": body.model_dump(mode="json"),
            }
        )
        old = self.sql.scalar(
            select(CallMediaOperationRow).where(
                CallMediaOperationRow.project_id == self.project,
                CallMediaOperationRow.request_key == key,
            )
        )
        if old:
            if old.input_hash != fingerprint:
                raise ConflictError(
                    "media_idempotency_conflict", "Operation key has different input"
                )
            return old.result
        row = ensure_media(self.sql, a, MediaSettings())
        if body.expected_revision != row.revision and not (
            body.expected_revision == 0 and row.revision == 1
        ):
            raise ConflictError("media_revision_conflict", "Reload call history before changing it")
        if body.action in {"acknowledge", "dismiss"}:
            analysis = self.sql.get(CallAnalysisRow, body.analysis_id) if body.analysis_id else None
            if analysis is None or analysis.attempt_id != a.id:
                raise NotFoundError("Analysis not found")
            if analysis.source_revision != row.transcript_revision:
                raise ConflictError("analysis_stale", "Review the current transcript analysis")
        elif body.action in {"requested", "granted", "denied", "withdrawn"}:
            if body.action == "granted" and (
                row.consent != "requested" or body.reason != "recording_notice_v1"
            ):
                raise ConflictError(
                    "recording_consent_required",
                    "Request and document explicit recording notice consent first",
                )
            if row.recording_state in {"deleted", "expired"} or row.expires_at <= datetime.now(UTC):
                raise ConflictError("media_terminal", "Retired call media cannot be resumed")
            row.consent = body.action
            if body.action == "requested":
                row.recording_state = "awaiting_consent"
            elif body.action == "granted":
                row.recording_state = "queued"
            elif body.action in {"denied", "withdrawn"}:
                row.recording_state = "unavailable"
        elif body.action == "delete":
            if a.state not in {"completed", "busy", "no_answer", "failed", "cancelled"}:
                raise ConflictError(
                    "call_still_active", "End and reconcile the call before deleting its transcript"
                )
            row.recording_state, row.transcript_state = "deleted", "deleted"
        elif body.action == "analyze":
            if row.transcript_state in {
                "pending",
                "unavailable",
                "deleted",
                "expired",
            } or row.expires_at <= datetime.now(UTC):
                raise ConflictError(
                    "transcript_unavailable", "No retained transcript is available for analysis"
                )
        elif body.action == "retry":
            audio_retry = bool(
                (row.audio_provider or row.audio_attempts)
                and row.audio_state in {"failed", "partial", "unavailable"}
            )
            if audio_retry:
                row.audio_attempts, row.audio_state = 0, "pending"
            if row.recording_state in {"deleted", "expired"}:
                pass  # Retry cleanup/processing without restoring deleted content or consent.
            elif row.recording_state in {"failed", "unavailable"} and row.consent == "granted":
                row.recording_state = "processing" if row.start_intent_at else "queued"
            elif row.error_code or audio_retry:
                pass  # Runtime transcript processing failed independently of recording consent.
            elif row.recording_state not in {"failed", "unavailable"} or row.consent != "granted":
                raise ConflictError(
                    "media_retry_denied",
                    "Recording retry requires granted consent and a failed artifact",
                )
            row.error_code = None
        row.revision += 1
        row.updated_at = datetime.now(UTC)
        # Only bounded codes, never free-text customer details in the immutable audit.
        result = {
            "revision": row.revision,
            "action": body.action,
            "analysis_id": str(body.analysis_id) if body.analysis_id else None,
        }
        self.sql.add(
            CallMediaOperationRow(
                id=uuid4(),
                project_id=self.project,
                attempt_id=a.id,
                actor_id=self.actor,
                request_key=key,
                input_hash=fingerprint,
                action=body.action,
                reason=body.reason,
                result=result,
            )
        )
        enqueue_media(self.sql, row, force=True)
        append_change(self.sql, claim, self.project, category="call_media")
        return result

    def transcript(
        self,
        claim: UUID,
        identifier: UUID,
        limit: int,
        offset: int,
        source: Literal["runtime_conversation", "audio_transcription"] = "runtime_conversation",
    ) -> dict[str, Any]:
        self.authorize(supervisor=True)
        self.attempt(claim, identifier)
        row = self.sql.get(CallMediaRow, identifier)
        if (
            row is None
            or row.expires_at <= datetime.now(UTC)
            or row.transcript_state in {"deleted", "expired"}
        ):
            raise NotFoundError("Transcript unavailable")
        if source == "audio_transcription" and row.consent != "granted":
            raise NotFoundError("Audio transcript unavailable")
        segments = self.sql.scalars(
            select(TranscriptSegmentRow)
            .where(
                TranscriptSegmentRow.attempt_id == identifier, TranscriptSegmentRow.source == source
            )
            .order_by(TranscriptSegmentRow.sequence)
            .limit(limit)
            .offset(offset)
        ).all()
        return {
            "source": source,
            "status": row.audio_state if source == "audio_transcription" else row.transcript_state,
            "revision": row.audio_revision
            if source == "audio_transcription"
            else row.transcript_revision,
            "provider": row.audio_provider if source == "audio_transcription" else None,
            "acoustic_analysis": "unavailable",
            "segments": [
                {
                    "id": s.id,
                    "speaker": s.speaker,
                    "text": s.text,
                    "sequence": s.sequence,
                    "start_ms": s.start_ms,
                    "end_ms": s.end_ms,
                    "language": s.language,
                    "confidence": s.confidence,
                }
                for s in segments
            ],
        }

    def analyses(self, claim: UUID, identifier: UUID) -> list[dict[str, Any]]:
        self.authorize(supervisor=True)
        self.attempt(claim, identifier)
        media = self.sql.get(CallMediaRow, identifier)
        if (
            media is None
            or media.expires_at <= datetime.now(UTC)
            or media.transcript_state in {"deleted", "expired"}
        ):
            return []
        rows = self.sql.scalars(
            select(CallAnalysisRow)
            .where(CallAnalysisRow.attempt_id == identifier)
            .order_by(CallAnalysisRow.created_at.desc())
            .limit(20)
        ).all()
        reviews = self.sql.scalars(
            select(CallMediaOperationRow)
            .where(
                CallMediaOperationRow.attempt_id == identifier,
                CallMediaOperationRow.action.in_(("acknowledge", "dismiss")),
            )
            .order_by(CallMediaOperationRow.created_at)
            .limit(100)
        ).all()
        return [
            {
                "id": a.id,
                "method": a.method,
                "created_at": a.created_at,
                "source_revision": a.source_revision,
                "source_hash": a.source_hash,
                "stale": a.source_revision != media.transcript_revision,
                "result": a.result,
                "reviews": [
                    {
                        "action": r.action,
                        "reason": r.reason,
                        "actor_id": r.actor_id,
                        "created_at": r.created_at,
                    }
                    for r in reviews
                    if r.result.get("analysis_id") == str(a.id)
                ],
            }
            for a in rows
        ]

    def cohort(
        self,
        start: datetime,
        end: datetime,
        claim: UUID | None = None,
        reference: str | None = None,
    ) -> Any:
        self.authorize(supervisor=True)
        if end <= start or end - start > timedelta(days=90):
            raise AppError(
                code="analytics_range_invalid",
                message="Choose an increasing UTC range of at most 90 days",
                status_code=422,
            )
        query = (
            select(CallRequestRow.id)
            .join(ClaimRequestRow, ClaimRequestRow.id == CallRequestRow.claim_id)
            .where(
                CallRequestRow.project_id == self.project,
                CallRequestRow.created_at >= start,
                CallRequestRow.created_at < end,
            )
        )
        if claim:
            query = query.where(CallRequestRow.claim_id == claim)
        if reference:
            query = query.where(ClaimRequestRow.reference == reference)
        return query

    def metrics(
        self, start: datetime, end: datetime, claim: UUID | None, reference: str | None
    ) -> dict[str, Any]:
        start, end = start.astimezone(UTC), end.astimezone(UTC)
        cohort = self.cohort(start, end, claim, reference)
        states = {
            state: count
            for state, count in self.sql.execute(
                select(CallRequestRow.state, func.count())
                .where(CallRequestRow.id.in_(cohort))
                .group_by(CallRequestRow.state)
            ).all()
        }
        attempts = {
            state: count
            for state, count in self.sql.execute(
                select(CallAttemptRow.state, func.count())
                .where(CallAttemptRow.request_id.in_(cohort))
                .group_by(CallAttemptRow.state)
            ).all()
        }
        total = sum(attempts.values())
        count_requests = sum(states.values())
        connected, measured, average, retried = self.sql.execute(
            select(
                func.count().filter(CallAttemptRow.connected_at.is_not(None)),
                func.count().filter(
                    CallAttemptRow.connected_at.is_not(None),
                    CallAttemptRow.ended_at >= CallAttemptRow.connected_at,
                    CallAttemptRow.state != "uncertain",
                ),
                func.avg(
                    func.extract("epoch", CallAttemptRow.ended_at - CallAttemptRow.connected_at)
                ).filter(
                    CallAttemptRow.connected_at.is_not(None),
                    CallAttemptRow.ended_at >= CallAttemptRow.connected_at,
                    CallAttemptRow.state != "uncertain",
                ),
                func.count(func.distinct(CallAttemptRow.request_id)).filter(
                    CallAttemptRow.number > 1
                ),
            ).where(CallAttemptRow.request_id.in_(cohort))
        ).one()
        effective_recording = case(
            (CallMediaRow.expires_at <= datetime.now(UTC), "expired"),
            else_=CallMediaRow.recording_state,
        )
        effective_transcript = case(
            (CallMediaRow.expires_at <= datetime.now(UTC), "expired"),
            else_=CallMediaRow.transcript_state,
        )
        artifacts = self.sql.execute(
            select(effective_recording, effective_transcript, func.count())
            .join(CallAttemptRow, CallAttemptRow.id == CallMediaRow.attempt_id)
            .where(CallAttemptRow.request_id.in_(cohort))
            .group_by(effective_recording, effective_transcript)
        ).all()
        audio_state = case(
            (CallMediaRow.expires_at <= datetime.now(UTC), "expired"),
            else_=CallMediaRow.audio_state,
        )
        audio_counts = {
            state: count
            for state, count in self.sql.execute(
                select(audio_state, func.count())
                .join(CallAttemptRow, CallAttemptRow.id == CallMediaRow.attempt_id)
                .where(CallAttemptRow.request_id.in_(cohort))
                .group_by(audio_state)
            ).all()
        }
        normalized = case(
            (CallAttemptRow.state == "uncertain", "unknown"),
            (
                (CallAttemptRow.state == "completed") & CallAttemptRow.connected_at.is_(None),
                "unknown",
            ),
            (
                CallAttemptRow.state.in_(("failed", "cancelled"))
                & CallAttemptRow.connected_at.is_not(None),
                "interrupted",
            ),
            else_=CallAttemptRow.state,
        )
        outcomes = {
            state: count
            for state, count in self.sql.execute(
                select(normalized, func.count())
                .where(CallAttemptRow.request_id.in_(cohort))
                .group_by(normalized)
            ).all()
        }
        jobs = {
            state: count
            for state, count in self.sql.execute(
                select(JobRow.status, func.count())
                .join(
                    CallAttemptRow,
                    JobRow.payload["attempt_id"].astext == func.cast(CallAttemptRow.id, String),
                )
                .where(
                    JobRow.project_id == self.project,
                    JobRow.kind == "claim_call_media",
                    CallAttemptRow.request_id.in_(cohort),
                )
                .group_by(JobRow.status)
            ).all()
        }

        def rate(n: int, d: int) -> float | None:
            return round(n / d, 4) if d else None

        return {
            "from": start,
            "to_exclusive": end,
            "timezone": "UTC",
            "cohort": "requests created in range; all their attempts",
            "requests": count_requests,
            "request_states": states,
            "attempts": total,
            "attempt_states": attempts,
            "normalized_outcomes": outcomes,
            "processing_jobs": jobs,
            "audio_transcript_states": audio_counts,
            "rates": {
                "connection_per_attempt": rate(connected, total),
                "completion_per_request": rate(states.get("completed", 0), count_requests),
                "failure_per_request": rate(states.get("failed", 0), count_requests),
                "retried_per_request": rate(retried, count_requests),
            },
            "duration": {
                "mean_seconds": float(average) if average is not None else None,
                "measured_attempts": measured,
                "total_attempts": total,
                "coverage": rate(measured, total),
            },
            "artifact_states": [
                {"recording": r, "transcript": t, "count": n} for r, t, n in artifacts
            ],
            "uninitialized_attempts": total - sum(n for _, _, n in artifacts),
            "reconciliation_attempts": attempts.get("uncertain", 0),
            "provider_health": "unavailable",
            "acoustic_analysis": "unavailable",
        }
