"""Durable, scoped human ownership; call/session identity remains on CallAttemptRow."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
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


class HandoffRow(Base):
    __tablename__ = "claim_handoffs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["attempt_id", "project_id", "claim_id"],
            [
                "claim_call_attempts.id",
                "claim_call_attempts.project_id",
                "claim_call_attempts.claim_id",
            ],
        ),
        UniqueConstraint("attempt_id"),
        UniqueConstraint("id", "project_id"),
        CheckConstraint("revision > 0"),
        CheckConstraint(
            "state IN ('pending','accepted','preparing','inviting','waiting','active',"
            "'releasing','released','rejected','cancelled','expired','failed','unavailable',"
            "'uncertain','ended')"
        ),
        CheckConstraint(
            "source IN ('customer_request','agent_request','runtime_failure',"
            "'policy_threshold','operator_request')"
        ),
        Index("ix_handoff_queue", "project_id", "state", "updated_at"),
    )
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    attempt_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    project_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    claim_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    state: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)
    revision: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    owner_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    operator_identity: Mapped[str | None] = mapped_column(String(128), unique=True)
    provider_id: Mapped[str | None] = mapped_column(String(256), unique=True)
    error_code: Mapped[str | None] = mapped_column(String(64))
    release_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    intent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    provider_accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    human_joined_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ai_yielded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class HandoffAuditRow(Base):
    __tablename__ = "claim_handoff_audit"
    __table_args__ = (
        ForeignKeyConstraint(
            ["handoff_id", "project_id"], ["claim_handoffs.id", "claim_handoffs.project_id"]
        ),
        UniqueConstraint("project_id", "request_key"),
        Index("ix_handoff_audit", "handoff_id", "created_at"),
    )
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    handoff_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    project_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    actor_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    actor_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    request_key: Mapped[str] = mapped_column(String(128), nullable=False)
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str] = mapped_column(String(32), nullable=False)
    result: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
