"""Explicit public projections; internal storage keys/provider payloads never serialize."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class MediaView(BaseModel):
    revision: int
    consent: str
    recording_state: str
    transcript_state: str
    transcript_source: str
    transcript_revision: int = 0
    audio_state: str = "unavailable"
    audio_provider: str | None = None
    audio_revision: int = 0
    error_code: str | None = None
    provider: str | None = None
    size: int | None = None
    expires_at: datetime | None = None
    updated_at: datetime | None = None


class AttemptView(BaseModel):
    attempt_id: UUID
    request_id: UUID
    claim_id: UUID
    claim_session_id: UUID
    runtime_session_id: UUID
    number: int
    state: str
    outcome: str
    created_at: datetime
    connected_at: datetime | None
    ended_at: datetime | None
    duration_seconds: float | None
    duration_provenance: str
    failure_code: str | None
    media: MediaView
    claim_reference: str | None = None


class HistoryRequest(BaseModel):
    request_id: UUID
    state: str
    created_at: datetime
    scheduled_at: datetime
    timezone: str
    failure_code: str | None
    attempts: list[AttemptView]


class HistoryView(BaseModel):
    can_supervise: bool
    limit: int
    offset: int
    items: list[HistoryRequest]


class SegmentView(BaseModel):
    id: UUID
    speaker: str
    text: str
    sequence: int
    start_ms: int | None
    end_ms: int | None
    language: str | None
    confidence: float | None


class TranscriptView(BaseModel):
    source: str
    status: str
    revision: int
    acoustic_analysis: str
    segments: list[SegmentView]
    provider: str | None = None


class Indicator(BaseModel):
    kind: str
    evidence_segment_ids: list[UUID]


class Coverage(BaseModel):
    user_segments: int
    user_words: int
    transcript_state: str


class AnalysisResult(BaseModel):
    status: str
    source: str
    acoustic: str
    language_scope: str
    coverage: Coverage
    indicators: list[Indicator]
    limitations: str


class ReviewView(BaseModel):
    action: str
    reason: str
    actor_id: UUID
    created_at: datetime


class AnalysisView(BaseModel):
    id: UUID
    method: str
    created_at: datetime
    source_revision: int
    source_hash: str
    stale: bool
    result: AnalysisResult
    reviews: list[ReviewView]


class CommandView(BaseModel):
    revision: int
    action: str
    analysis_id: UUID | None


class DurationView(BaseModel):
    mean_seconds: float | None
    measured_attempts: int
    total_attempts: int
    coverage: float | None


class ArtifactCounts(BaseModel):
    recording: str
    transcript: str
    count: int


class MetricsView(BaseModel):
    from_: datetime = Field(alias="from")
    to_exclusive: datetime
    timezone: str
    cohort: str
    requests: int
    request_states: dict[str, int]
    attempts: int
    attempt_states: dict[str, int]
    normalized_outcomes: dict[str, int]
    processing_jobs: dict[str, int]
    audio_transcript_states: dict[str, int]
    rates: dict[str, float | None]
    duration: DurationView
    artifact_states: list[ArtifactCounts]
    uninitialized_attempts: int
    reconciliation_attempts: int
    provider_health: str
    acoustic_analysis: str


class CallList(BaseModel):
    items: list[AttemptView]
    limit: int
    offset: int
    provider: str
    channel: str
    outcome_filter: str


class EventView(BaseModel):
    kind: str
    received_at: datetime


class DetailView(AttemptView):
    request_state: str
    request_created_at: datetime
    provider: str
    channel: str
    acoustic_analysis: str
    events: list[EventView]
    operations: list[ReviewView]
