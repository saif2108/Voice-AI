from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from xymphony_api.models import Base

STATES = (
    "'queued','scheduled','preparing','ready','initiating','dialing','connected','ending',"
    "'completed','busy','no_answer','failed','cancelled','uncertain'"
)


class CallRequestRow(Base):
    __tablename__ = "claim_call_requests"
    __table_args__ = (
        ForeignKeyConstraint(
            ["claim_id", "project_id"], ["claim_requests.id", "claim_requests.project_id"]
        ),
        ForeignKeyConstraint(
            ["agent_version_id", "project_id"], ["agent_versions.id", "agent_versions.project_id"]
        ),
        UniqueConstraint("project_id", "request_key", name="uq_call_request_key"),
        UniqueConstraint("id", "project_id", "claim_id", "agent_version_id", name="uq_call_scope"),
        CheckConstraint("revision >= 1 AND generation >= 1 AND attempt_count BETWEEN 0 AND 2"),
        CheckConstraint(f"state IN ({STATES})"),
        Index("ix_call_due", "state", "scheduled_at"),
        Index("ix_call_request_scope_time", "project_id", "created_at", "id"),
        Index(
            "uq_call_active_claim",
            "claim_id",
            unique=True,
            postgresql_where=text(
                "state NOT IN ('completed','busy','no_answer','failed','cancelled')"
            ),
        ),
    )
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    project_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    claim_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    agent_version_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    actor_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    destination: Mapped[str] = mapped_column(String(16), nullable=False)
    request_key: Mapped[str] = mapped_column(String(128), nullable=False)
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    consent_reference: Mapped[str] = mapped_column(String(128), nullable=False)
    reason: Mapped[str] = mapped_column(String(200), nullable=False)
    state: Mapped[str] = mapped_column(String(16), default="queued", nullable=False)
    revision: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    generation: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    retry_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    cancelled_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    cancellation_reason: Mapped[str | None] = mapped_column(String(200))
    failure_code: Mapped[str | None] = mapped_column(String(64))
    scheduled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CallAttemptRow(Base):
    __tablename__ = "claim_call_attempts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["request_id", "project_id", "claim_id", "agent_version_id"],
            [
                "claim_call_requests.id",
                "claim_call_requests.project_id",
                "claim_call_requests.claim_id",
                "claim_call_requests.agent_version_id",
            ],
        ),
        ForeignKeyConstraint(
            ["runtime_session_id", "project_id", "agent_version_id"],
            ["sessions.id", "sessions.project_id", "sessions.agent_version_id"],
        ),
        ForeignKeyConstraint(
            ["claim_session_id", "project_id", "claim_id", "runtime_session_id"],
            [
                "claim_sessions.id",
                "claim_sessions.project_id",
                "claim_sessions.claim_id",
                "claim_sessions.runtime_session_id",
            ],
        ),
        UniqueConstraint("request_id", "number", name="uq_call_attempt_number"),
        UniqueConstraint("id", "project_id", "claim_id", name="uq_call_attempt_media_scope"),
        UniqueConstraint("id", "project_id", name="uq_call_attempt_operation_scope"),
        Index("ix_call_attempt_scope_time", "project_id", "created_at", "id"),
        CheckConstraint("number BETWEEN 1 AND 2 AND reserve_microunits > 0"),
        CheckConstraint(f"state IN ({STATES})"),
        Index("ix_call_attempt_state", "state", "created_at"),
    )
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    request_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    project_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    claim_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    agent_version_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    claim_session_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), unique=True, nullable=False
    )
    runtime_session_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), unique=True, nullable=False
    )
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    room: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    participant: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    state: Mapped[str] = mapped_column(String(16), default="preparing", nullable=False)
    worker_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    worker_generation: Mapped[int | None] = mapped_column(Integer)
    participant_sid: Mapped[str | None] = mapped_column(String(128))
    provider_call_id: Mapped[str | None] = mapped_column(String(256), unique=True)
    provider_full_id: Mapped[str | None] = mapped_column(String(256))
    carrier_call_id: Mapped[str | None] = mapped_column(String(128))
    failure_code: Mapped[str | None] = mapped_column(String(64))
    reserve_microunits: Mapped[int] = mapped_column(Integer, nullable=False)
    dispatch_intent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    connected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CallEventRow(Base):
    __tablename__ = "claim_call_events"
    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    attempt_id: Mapped[UUID] = mapped_column(ForeignKey("claim_call_attempts.id"), index=True)
    kind: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CallCommandRow(Base):
    __tablename__ = "claim_call_commands"
    __table_args__ = (UniqueConstraint("project_id", "request_key", name="uq_call_command_key"),)
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    project_id: Mapped[UUID] = mapped_column(ForeignKey("projects.id"), nullable=False)
    request_id: Mapped[UUID] = mapped_column(ForeignKey("claim_call_requests.id"), nullable=False)
    actor_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    request_key: Mapped[str] = mapped_column(String(128), nullable=False)
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
