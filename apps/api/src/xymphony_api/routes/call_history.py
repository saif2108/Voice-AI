"""Staff-only media access and project-scoped supervisor monitoring."""

from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Query, Response
from pydantic import AwareDatetime
from sqlalchemy import select
from sqlalchemy.orm import Session

from xymphony_api.auth import current_user_id
from xymphony_api.claims.call_history import CallHistory, MediaCommand
from xymphony_api.claims.call_recording import MediaSettings, PrivateRecordings
from xymphony_api.claims.media_contracts import (
    AnalysisView,
    CallList,
    CommandView,
    DetailView,
    HistoryView,
    MetricsView,
    TranscriptView,
)
from xymphony_api.claims.media_models import CallMediaOperationRow, CallMediaRow
from xymphony_api.claims.models import ClaimRequestRow
from xymphony_api.claims.service import digest
from xymphony_api.deps import get_db_session
from xymphony_api.errors import AppError, NotFoundError
from xymphony_api.routes.claims import RequestKey
from xymphony_api.telephony.models import CallAttemptRow, CallEventRow, CallRequestRow

router = APIRouter(prefix="/v1/projects/{project_id}", tags=["call-history"])


def service(
    project_id: UUID, actor: UUID = Depends(current_user_id), sql: Session = Depends(get_db_session)
) -> CallHistory:
    return CallHistory(sql, project_id, actor)


@router.get("/claims/{claim_id}/call-history", response_model=HistoryView)
def history(
    claim_id: UUID,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0, le=100000),
    store: CallHistory = Depends(service),
) -> dict[str, Any]:
    return store.history(claim_id, limit, offset)


@router.post("/claims/{claim_id}/call-history/{attempt_id}/commands", response_model=CommandView)
def command(
    claim_id: UUID,
    attempt_id: UUID,
    body: MediaCommand,
    key: RequestKey,
    store: CallHistory = Depends(service),
) -> dict[str, Any]:
    return store.command(claim_id, attempt_id, body, key)


@router.get(
    "/claims/{claim_id}/call-history/{attempt_id}/transcript", response_model=TranscriptView
)
def transcript(
    claim_id: UUID,
    attempt_id: UUID,
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0, le=100000),
    source: Literal["runtime_conversation", "audio_transcription"] = "runtime_conversation",
    store: CallHistory = Depends(service),
) -> dict[str, Any]:
    return store.transcript(claim_id, attempt_id, limit, offset, source)


@router.get(
    "/claims/{claim_id}/call-history/{attempt_id}/analyses", response_model=list[AnalysisView]
)
def analyses(
    claim_id: UUID, attempt_id: UUID, store: CallHistory = Depends(service)
) -> list[dict[str, Any]]:
    return store.analyses(claim_id, attempt_id)


def available(row: CallMediaRow | None) -> bool:
    return bool(
        row
        and row.recording_state == "available"
        and row.consent == "granted"
        and row.object_key
        and row.expires_at > datetime.now(UTC)
    )


@router.get("/claims/{claim_id}/call-history/{attempt_id}/recording")
def recording(
    claim_id: UUID, attempt_id: UUID, download: bool = False, store: CallHistory = Depends(service)
) -> Response:
    store.authorize(supervisor=True)
    store.attempt(claim_id, attempt_id)
    row = store.sql.get(CallMediaRow, attempt_id)
    if not available(row):
        raise NotFoundError("Recording unavailable")
    assert row and row.object_key
    key, expected, revision = row.object_key, row.content_hash, row.revision
    store.sql.rollback()
    try:
        data, media, sha = PrivateRecordings(MediaSettings()).read(key)
    except (OSError, ValueError):
        raise AppError(
            code="recording_storage_unavailable",
            message="Private recording storage is unavailable",
            status_code=503,
        ) from None
    store.authorize(supervisor=True, write=True)
    store.attempt(claim_id, attempt_id)
    row = store.sql.get(CallMediaRow, attempt_id, populate_existing=True)
    if not available(row) or not row or row.revision != revision or sha != expected:
        raise NotFoundError("Recording unavailable")
    store.sql.add(
        CallMediaOperationRow(
            id=uuid4(),
            project_id=store.project,
            attempt_id=attempt_id,
            actor_id=store.actor,
            request_key=uuid4().hex,
            input_hash=digest({"revision": revision}),
            action="download" if download else "playback",
            reason="supervisor_review",
            result={"revision": revision},
        )
    )
    extension = "wav" if media == "audio/wav" else "ogg"
    return Response(
        data,
        media_type=media,
        headers={
            "Cache-Control": "no-store, private",
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": (
                f'{"attachment" if download else "inline"}; filename="recording.{extension}"'
            ),
        },
    )


@router.get("/supervision/metrics", response_model=MetricsView)
def metrics(
    start: AwareDatetime | None = None,
    end: AwareDatetime | None = None,
    claim_id: UUID | None = None,
    reference: str | None = Query(None, max_length=64),
    store: CallHistory = Depends(service),
) -> dict[str, Any]:
    end = end or datetime.now(UTC)
    return store.metrics(start or end - timedelta(days=7), end, claim_id, reference)


@router.get("/supervision/calls", response_model=CallList)
def calls(
    start: AwareDatetime | None = None,
    end: AwareDatetime | None = None,
    claim_id: UUID | None = None,
    reference: str | None = Query(None, max_length=64),
    outcome: Literal[
        "completed",
        "failed",
        "busy",
        "no_answer",
        "cancelled",
        "uncertain",
        "connected",
        "dialing",
        "preparing",
        "ending",
        "ready",
        "initiating",
        "interrupted",
        "unknown",
    ]
    | None = None,
    processing: Literal[
        "not_requested",
        "awaiting_consent",
        "queued",
        "recording",
        "processing",
        "available",
        "failed",
        "unavailable",
        "deleted",
        "expired",
    ]
    | None = None,
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0, le=100000),
    store: CallHistory = Depends(service),
) -> dict[str, Any]:
    end = end or datetime.now(UTC)
    cohort = store.cohort(start or end - timedelta(days=7), end, claim_id, reference)
    query = (
        select(CallAttemptRow, CallMediaRow, ClaimRequestRow.reference)
        .join(ClaimRequestRow, ClaimRequestRow.id == CallAttemptRow.claim_id)
        .outerjoin(CallMediaRow, CallMediaRow.attempt_id == CallAttemptRow.id)
        .where(CallAttemptRow.request_id.in_(cohort))
    )
    if outcome:
        if outcome == "interrupted":
            query = query.where(
                CallAttemptRow.state.in_(("failed", "cancelled")),
                CallAttemptRow.connected_at.is_not(None),
            )
        elif outcome == "unknown":
            query = query.where(
                (CallAttemptRow.state == "uncertain")
                | ((CallAttemptRow.state == "completed") & CallAttemptRow.connected_at.is_(None))
            )
        else:
            query = query.where(CallAttemptRow.state == outcome)
    if processing:
        query = query.where(CallMediaRow.recording_state == processing)
    rows = store.sql.execute(
        query.order_by(CallAttemptRow.created_at.desc(), CallAttemptRow.id)
        .limit(limit)
        .offset(offset)
    ).all()
    return {
        "items": [{**store.leg_view(a, m), "claim_reference": ref} for a, m, ref in rows],
        "limit": limit,
        "offset": offset,
        "provider": "livekit_sip",
        "channel": "telephony",
        "outcome_filter": "normalized outcome or persisted orchestration state",
    }


@router.get("/claims/{claim_id}/call-history/{attempt_id}/detail", response_model=DetailView)
def detail(
    claim_id: UUID, attempt_id: UUID, store: CallHistory = Depends(service)
) -> dict[str, Any]:
    store.authorize(supervisor=True)
    a = store.attempt(claim_id, attempt_id)
    claim = store.repo.claim(claim_id)
    request = store.sql.get(CallRequestRow, a.request_id)
    assert request
    events = store.sql.scalars(
        select(CallEventRow)
        .where(CallEventRow.attempt_id == attempt_id)
        .order_by(CallEventRow.created_at)
        .limit(100)
    ).all()
    operations = store.sql.scalars(
        select(CallMediaOperationRow)
        .where(CallMediaOperationRow.attempt_id == attempt_id)
        .order_by(CallMediaOperationRow.created_at.desc())
        .limit(100)
    ).all()
    return {
        **store.leg_view(a, store.sql.get(CallMediaRow, a.id)),
        "claim_reference": claim.reference,
        "request_state": request.state,
        "request_created_at": request.created_at,
        "provider": "livekit_sip",
        "channel": "telephony",
        "acoustic_analysis": "unavailable",
        "events": [{"kind": e.kind, "received_at": e.created_at} for e in events],
        "operations": [
            {
                "action": o.action,
                "reason": o.reason,
                "actor_id": o.actor_id,
                "created_at": o.created_at,
            }
            for o in operations
        ],
    }
