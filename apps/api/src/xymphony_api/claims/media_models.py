"""Attempt-scoped private artifacts; never store recording bytes in PostgreSQL."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from xymphony_api.models import Base


class CallMediaRow(Base):
    __tablename__ = "claim_call_media"
    __table_args__ = (
        ForeignKeyConstraint(
            ["attempt_id", "project_id", "claim_id"],
            [
                "claim_call_attempts.id",
                "claim_call_attempts.project_id",
                "claim_call_attempts.claim_id",
            ],
        ),
        CheckConstraint("consent IN ('unknown','requested','granted','denied','withdrawn')"),
        CheckConstraint(
            "recording_state IN ('not_requested','awaiting_consent','queued','recording',"
            "'processing','available','failed','unavailable','deleted','expired')"
        ),
        CheckConstraint(
            "transcript_state IN ('pending','partial','complete','unavailable','deleted','expired')"
        ),
        CheckConstraint("revision > 0 AND transcript_revision >= 0 AND message_sequence >= 0"),
        CheckConstraint("audio_revision >= 0 AND audio_attempts BETWEEN 0 AND 3"),
        CheckConstraint(
            "audio_state IN ('pending','processing','partial','complete','failed',"
            "'unavailable','deleted','expired')"
        ),
        Index("ix_call_media_retention", "expires_at", "recording_state"),
        Index("ix_call_media_scope", "project_id", "claim_id", "updated_at"),
        Index("ix_call_media_poll", "updated_at", "attempt_id"),
    )
    attempt_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    project_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    claim_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    consent: Mapped[str] = mapped_column(String(16), default="unknown", nullable=False)
    recording_state: Mapped[str] = mapped_column(
        String(24), default="not_requested", nullable=False
    )
    provider: Mapped[str | None] = mapped_column(String(32))
    provider_id: Mapped[str | None] = mapped_column(String(128), unique=True)
    start_intent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    object_key: Mapped[str | None] = mapped_column(String(64))
    content_hash: Mapped[str | None] = mapped_column(String(64))
    size: Mapped[int | None] = mapped_column(Integer)
    media_type: Mapped[str | None] = mapped_column(String(32))
    error_code: Mapped[str | None] = mapped_column(String(64))
    transcript_source: Mapped[str] = mapped_column(
        String(32), default="runtime_conversation", nullable=False
    )
    transcript_state: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)
    transcript_revision: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    transcript_hash: Mapped[str | None] = mapped_column(String(64))
    message_sequence: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    source_incomplete: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    audio_state: Mapped[str] = mapped_column(String(16), default="unavailable", nullable=False)
    audio_provider: Mapped[str | None] = mapped_column(String(32))
    audio_revision: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    audio_attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    audio_recording_hash: Mapped[str | None] = mapped_column(String(64))
    audio_result_hash: Mapped[str | None] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TranscriptSegmentRow(Base):
    __tablename__ = "claim_transcript_segments"
    __table_args__ = (
        UniqueConstraint("attempt_id", "source", "source_id"),
        UniqueConstraint("attempt_id", "source", "sequence"),
        CheckConstraint("source IN ('runtime_conversation','audio_transcription')"),
        CheckConstraint("confidence IS NULL OR (confidence >= 0 AND confidence <= 1)"),
        CheckConstraint("speaker IN ('user','assistant','unknown') AND sequence > 0"),
        Index("ix_claim_transcript_order", "attempt_id", "sequence"),
    )
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    attempt_id: Mapped[UUID] = mapped_column(
        ForeignKey("claim_call_media.attempt_id"), nullable=False
    )
    source_id: Mapped[str] = mapped_column(String(128), nullable=False)
    source: Mapped[str] = mapped_column(String(32), default="runtime_conversation", nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    speaker: Mapped[str] = mapped_column(String(16), nullable=False)
    text: Mapped[str] = mapped_column(String(16000), nullable=False)
    # Null for runtime text: message persistence time is not an acoustic timestamp.
    start_ms: Mapped[int | None] = mapped_column(Integer)
    end_ms: Mapped[int | None] = mapped_column(Integer)
    language: Mapped[str | None] = mapped_column(String(16))
    confidence: Mapped[float | None] = mapped_column(Float)


class CallAnalysisRow(Base):
    __tablename__ = "claim_call_analyses"
    __table_args__ = (
        UniqueConstraint("attempt_id", "source_revision", "method"),
        Index("ix_call_analysis_recent", "attempt_id", "created_at"),
    )
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    attempt_id: Mapped[UUID] = mapped_column(
        ForeignKey("claim_call_media.attempt_id"), nullable=False
    )
    source_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    source_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    method: Mapped[str] = mapped_column(String(64), nullable=False)
    result: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CallMediaOperationRow(Base):
    __tablename__ = "claim_call_media_operations"
    __table_args__ = (
        UniqueConstraint("project_id", "request_key"),
        ForeignKeyConstraint(
            ["attempt_id", "project_id"],
            ["claim_call_attempts.id", "claim_call_attempts.project_id"],
        ),
        Index("ix_call_media_operations_recent", "attempt_id", "created_at"),
    )
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    project_id: Mapped[UUID] = mapped_column(ForeignKey("projects.id"), nullable=False)
    attempt_id: Mapped[UUID] = mapped_column(ForeignKey("claim_call_attempts.id"), nullable=False)
    actor_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    request_key: Mapped[str] = mapped_column(String(128), nullable=False)
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str] = mapped_column(String(32), nullable=False)
    result: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
