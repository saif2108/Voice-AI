"""Private, bounded evidence objects and immutable customer-confirmed snapshots."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from xymphony_api.models import Base


class EvidenceRow(Base):
    __tablename__ = "claim_evidence"
    __table_args__ = (
        ForeignKeyConstraint(
            ["claim_id", "project_id"], ["claim_requests.id", "claim_requests.project_id"]
        ),
        UniqueConstraint("id", "claim_id", "project_id"),
        ForeignKeyConstraint(
            ["replaces_id", "claim_id", "project_id"],
            ["claim_evidence.id", "claim_evidence.claim_id", "claim_evidence.project_id"],
        ),
        CheckConstraint("size > 0 AND size <= 5242880 AND revision > 0"),
        CheckConstraint("scan_status IN ('pending','clean','infected','unavailable')"),
        CheckConstraint("review_status IN ('pending','accepted','rejected','superseded')"),
        Index(
            "uq_claim_evidence_active",
            "claim_id",
            "requirement_id",
            unique=True,
            postgresql_where=text("review_status != 'superseded'"),
        ),
        Index("ix_claim_evidence_scope", "project_id", "claim_id", "created_at"),
    )
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    project_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    claim_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    requirement_id: Mapped[str] = mapped_column(String(64), nullable=False)
    replaces_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    filename: Mapped[str] = mapped_column(String(120), nullable=False)
    media_type: Mapped[str] = mapped_column(String(64), nullable=False)
    size: Mapped[int] = mapped_column(Integer, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    content: Mapped[bytes] = mapped_column(LargeBinary, nullable=False, deferred=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    scan_status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    review_status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    rejection_code: Mapped[str | None] = mapped_column(String(32))
    uploaded_by: Mapped[str] = mapped_column(String(80), nullable=False)
    reviewed_by: Mapped[str | None] = mapped_column(String(80))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class FinalSnapshotRow(Base):
    __tablename__ = "claim_final_snapshots"
    __table_args__ = (
        ForeignKeyConstraint(
            ["claim_id", "project_id"], ["claim_requests.id", "claim_requests.project_id"]
        ),
        UniqueConstraint("id", "claim_id", "project_id"),
        UniqueConstraint("claim_id", "claim_revision", "form_revision"),
        ForeignKeyConstraint(
            ["claim_id", "schema_id", "project_id"],
            ["claim_requests.id", "claim_requests.schema_id", "claim_requests.project_id"],
        ),
        ForeignKeyConstraint(
            ["customer_session_id", "claim_id", "project_id"],
            [
                "claim_customer_sessions.id",
                "claim_customer_sessions.claim_id",
                "claim_customer_sessions.project_id",
            ],
        ),
        CheckConstraint("claim_revision > 0 AND form_revision > 0 AND schema_version > 0"),
    )
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    project_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    claim_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    claim_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    form_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    schema_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False)
    customer_session_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    digest: Mapped[str] = mapped_column(String(64), nullable=False)
    confirmed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ExportRow(Base):
    __tablename__ = "claim_exports"
    __table_args__ = (
        ForeignKeyConstraint(
            ["snapshot_id", "claim_id", "project_id"],
            [
                "claim_final_snapshots.id",
                "claim_final_snapshots.claim_id",
                "claim_final_snapshots.project_id",
            ],
        ),
        UniqueConstraint("snapshot_id"),
        CheckConstraint("status IN ('queued','generating','ready','failed')"),
        Index("ix_claim_exports_scope", "project_id", "claim_id", "created_at"),
    )
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    project_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    claim_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    snapshot_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    content: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    content_hash: Mapped[str | None] = mapped_column(String(64))
    error_code: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ReviewOperationRow(Base):
    __tablename__ = "claim_review_operations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["claim_id", "project_id"], ["claim_requests.id", "claim_requests.project_id"]
        ),
        UniqueConstraint("project_id", "principal", "request_key"),
        Index("ix_claim_review_history", "project_id", "claim_id", "created_at"),
    )
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    project_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    claim_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    principal: Mapped[str] = mapped_column(String(80), nullable=False)
    request_key: Mapped[str] = mapped_column(String(128), nullable=False)
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    result: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
