"""Relational intake aggregates; JSONB field state is protected by aggregate locks."""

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


class ClaimSchemaRow(Base):
    __tablename__ = "claim_form_schemas"
    __table_args__ = (
        UniqueConstraint("project_id", "schema_key", "version", name="uq_claim_schema_version"),
        UniqueConstraint("id", "project_id", name="uq_claim_schema_scope"),
        CheckConstraint("version >= 1", name="ck_claim_schema_version"),
    )
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    project_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    schema_key: Mapped[str] = mapped_column(String(64), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    definition: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    definition_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ClaimRequestRow(Base):
    __tablename__ = "claim_requests"
    __table_args__ = (
        UniqueConstraint("id", "project_id", name="uq_claim_request_scope"),
        UniqueConstraint("id", "schema_id", "project_id", name="uq_claim_request_form_scope"),
        ForeignKeyConstraint(
            ["schema_id", "project_id"],
            ["claim_form_schemas.id", "claim_form_schemas.project_id"],
            name="fk_claim_schema_scope",
            ondelete="RESTRICT",
        ),
        CheckConstraint("revision >= 1", name="ck_claim_revision"),
        CheckConstraint(
            "status IN ('registered','scheduled','in_progress',"
            "'awaiting_customer_confirmation','awaiting_documents',"
            "'ready_for_review','completed','cancelled')",
            name="ck_claim_status",
        ),
        CheckConstraint(
            "(assistance_mode='immediate' AND scheduled_at IS NULL AND timezone IS NULL)"
            " OR (assistance_mode='scheduled' AND scheduled_at IS NOT NULL "
            "AND timezone IS NOT NULL)",
            name="ck_claim_scheduling",
        ),
        Index("ix_claim_project_status_created", "project_id", "status", "created_at", "id"),
    )
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    project_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    reference: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    schema_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    requester_name: Mapped[str] = mapped_column(String(200), nullable=False)
    contact_phone: Mapped[str] = mapped_column(String(16), nullable=False)
    claim_type: Mapped[str] = mapped_column(String(64), nullable=False)
    assistance_mode: Mapped[str] = mapped_column(String(16), nullable=False)
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    timezone: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(40), nullable=False, default="registered")
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_by: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ClaimFormRow(Base):
    __tablename__ = "claim_forms"
    __table_args__ = (
        ForeignKeyConstraint(
            ["claim_id", "schema_id", "project_id"],
            ["claim_requests.id", "claim_requests.schema_id", "claim_requests.project_id"],
            name="fk_claim_form_scope",
            ondelete="CASCADE",
        ),
        CheckConstraint("revision >= 1", name="ck_claim_form_revision"),
    )
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    project_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    claim_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), unique=True, nullable=False)
    schema_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    fields: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ClaimSessionRow(Base):
    __tablename__ = "claim_sessions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["claim_id", "project_id"],
            ["claim_requests.id", "claim_requests.project_id"],
            name="fk_claim_session_scope",
            ondelete="CASCADE",
        ),
        UniqueConstraint("claim_id", "attempt_number", name="uq_claim_attempt_number"),
        UniqueConstraint(
            "id", "project_id", "claim_id", "runtime_session_id", name="uq_claim_attempt_call_scope"
        ),
        CheckConstraint("revision >= 1 AND attempt_number >= 1", name="ck_claim_attempt_revision"),
        CheckConstraint(
            "status IN ('pending','in_progress','completed','failed','disconnected','cancelled')",
            name="ck_claim_attempt_status",
        ),
        Index("ix_claim_attempt_project", "project_id", "claim_id"),
    )
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    project_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    claim_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    runtime_session_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("sessions.id", ondelete="RESTRICT"), unique=True
    )
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ClaimOperationRow(Base):
    __tablename__ = "claim_operations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["claim_id", "project_id"],
            ["claim_requests.id", "claim_requests.project_id"],
            name="fk_claim_operation_scope",
            ondelete="CASCADE",
        ),
        UniqueConstraint("project_id", "request_key", name="uq_claim_operation_key"),
        Index("ix_claim_operation_history", "project_id", "claim_id", "created_at", "id"),
    )
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    project_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    claim_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    request_key: Mapped[str] = mapped_column(String(128), nullable=False)
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    result: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
