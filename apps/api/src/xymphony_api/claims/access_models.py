"""Claim-scoped access and durable metadata streams; secrets are digests only."""

from datetime import datetime
from typing import Any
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
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from xymphony_api.models import Base


class ClaimStreamRow(Base):
    __tablename__ = "claim_event_streams"
    __table_args__ = (
        ForeignKeyConstraint(
            ["claim_id", "project_id"],
            ["claim_requests.id", "claim_requests.project_id"],
            ondelete="CASCADE",
        ),
        CheckConstraint("sequence >= 0"),
    )
    claim_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    project_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class ClaimEventRow(Base):
    __tablename__ = "claim_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["claim_id", "project_id"],
            ["claim_requests.id", "claim_requests.project_id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("claim_id", "sequence"),
        CheckConstraint("sequence > 0"),
    )
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    claim_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    project_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class AccessGrantRow(Base):
    __tablename__ = "claim_access_grants"
    __table_args__ = (
        ForeignKeyConstraint(
            ["claim_id", "project_id"],
            ["claim_requests.id", "claim_requests.project_id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("id", "claim_id", "project_id", "generation"),
        CheckConstraint("generation >= 1"),
    )
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    replaces_grant_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("claim_access_grants.id"), unique=True
    )
    project_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    claim_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    generation: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    issued_by: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CustomerSessionRow(Base):
    __tablename__ = "claim_customer_sessions"
    __table_args__ = (
        UniqueConstraint("id", "claim_id", "project_id"),
        ForeignKeyConstraint(
            ["grant_id", "claim_id", "project_id", "generation"],
            [
                "claim_access_grants.id",
                "claim_access_grants.claim_id",
                "claim_access_grants.project_id",
                "claim_access_grants.generation",
            ],
            ondelete="CASCADE",
        ),
    )
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    grant_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    project_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    claim_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    generation: Mapped[int] = mapped_column(Integer, nullable=False)
    secret_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    csrf_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CustomerAttestationRow(Base):
    __tablename__ = "claim_customer_attestations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["customer_session_id", "claim_id", "project_id"],
            [
                "claim_customer_sessions.id",
                "claim_customer_sessions.claim_id",
                "claim_customer_sessions.project_id",
            ],
        ),
        CheckConstraint("claim_revision > 0 AND form_revision > 0 AND field_revision > 0"),
        ForeignKeyConstraint(
            ["claim_id", "project_id"],
            ["claim_requests.id", "claim_requests.project_id"],
            ondelete="CASCADE",
        ),
    )
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    claim_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    project_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    customer_session_id: Mapped[UUID] = mapped_column(
        ForeignKey("claim_customer_sessions.id"), nullable=False
    )
    field_id: Mapped[str] = mapped_column(String(64), nullable=False)
    value_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    claim_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    form_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    field_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    text_version: Mapped[str] = mapped_column(
        String(32), nullable=False, default="customer-accuracy-v1"
    )
    invalidated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CustomerOperationRow(Base):
    __tablename__ = "claim_customer_operations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["customer_session_id", "claim_id", "project_id"],
            [
                "claim_customer_sessions.id",
                "claim_customer_sessions.claim_id",
                "claim_customer_sessions.project_id",
            ],
        ),
        UniqueConstraint("customer_session_id", "request_key"),
        ForeignKeyConstraint(
            ["claim_id", "project_id"],
            ["claim_requests.id", "claim_requests.project_id"],
            ondelete="CASCADE",
        ),
    )
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    claim_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    project_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    customer_session_id: Mapped[UUID] = mapped_column(
        ForeignKey("claim_customer_sessions.id"), nullable=False
    )
    request_key: Mapped[str] = mapped_column(String(128), nullable=False)
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    result: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CustomerRateRow(Base):
    __tablename__ = "claim_access_rates"
    bucket: Mapped[str] = mapped_column(String(64), primary_key=True)
    window: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    count: Mapped[int] = mapped_column(Integer, nullable=False)


class ClaimConnectionRow(Base):
    __tablename__ = "claim_stream_connections"
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    principal: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
