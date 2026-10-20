"""Durable delivery intent and evidence, separate from access authorization."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from xymphony_api.models import Base


class NotificationRow(Base):
    __tablename__ = "claim_notification_requests"
    __table_args__ = (
        ForeignKeyConstraint(
            ["grant_id", "claim_id", "project_id", "generation"],
            [
                "claim_access_grants.id",
                "claim_access_grants.claim_id",
                "claim_access_grants.project_id",
                "claim_access_grants.generation",
            ],
        ),
        UniqueConstraint("project_id", "request_key"),
        UniqueConstraint("id", "project_id", "claim_id"),
        CheckConstraint("channel IN ('sms','whatsapp')"),
        CheckConstraint(
            "state IN ('queued','accepted','sent','delivered','read','failed',"
            "'uncertain','cancelled')"
        ),
        CheckConstraint("generation > 0 AND reserve_microunits > 0"),
    )
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    project_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    claim_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    grant_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    generation: Mapped[int] = mapped_column(Integer, nullable=False)
    actor_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    request_key: Mapped[str] = mapped_column(String(128), nullable=False)
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    destination: Mapped[str] = mapped_column(String(16), nullable=False)
    channel: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str] = mapped_column(String(200), nullable=False)
    consent_reference: Mapped[str] = mapped_column(String(128), nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    ciphertext: Mapped[str | None] = mapped_column(String(2048))
    key_id: Mapped[str] = mapped_column(String(64), nullable=False)
    reserve_microunits: Mapped[int] = mapped_column(Integer, nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class NotificationAttemptRow(Base):
    __tablename__ = "claim_notification_attempts"
    __table_args__ = (
        CheckConstraint(
            "state IN ('intent','retry_rejected','accepted','sent','delivered',"
            "'read','failed','uncertain')"
        ),
        UniqueConstraint("notification_id", "number"),
        UniqueConstraint("provider_account", "provider_id"),
        CheckConstraint("number BETWEEN 1 AND 3"),
        ForeignKeyConstraint(
            ["notification_id", "project_id", "claim_id"],
            [
                "claim_notification_requests.id",
                "claim_notification_requests.project_id",
                "claim_notification_requests.claim_id",
            ],
        ),
    )
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    notification_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    project_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    claim_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="intent")
    provider_account: Mapped[str] = mapped_column(String(128), nullable=False)
    provider_id: Mapped[str | None] = mapped_column(String(128))
    error_code: Mapped[str | None] = mapped_column(String(64))
    intent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class NotificationEventRow(Base):
    __tablename__ = "claim_notification_events"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    attempt_id: Mapped[UUID] = mapped_column(
        ForeignKey("claim_notification_attempts.id"), nullable=False
    )
    state: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class NotificationCommandRow(Base):
    __tablename__ = "claim_notification_commands"
    __table_args__ = (
        UniqueConstraint("project_id", "request_key"),
        ForeignKeyConstraint(
            ["claim_id", "project_id"], ["claim_requests.id", "claim_requests.project_id"]
        ),
    )
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    project_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    claim_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    grant_id: Mapped[UUID] = mapped_column(ForeignKey("claim_access_grants.id"), nullable=False)
    actor_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    request_key: Mapped[str] = mapped_column(String(128), nullable=False)
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
