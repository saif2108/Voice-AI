"""Auditable receipts for local-only customer link issuance; never stores credentials."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from xymphony_api.models import Base


class LocalAccessIssuanceRow(Base):
    __tablename__ = "claim_local_access_issuances"
    __table_args__ = (
        ForeignKeyConstraint(
            ["claim_id", "project_id"],
            ["claim_requests.id", "claim_requests.project_id"],
            ondelete="CASCADE",
            name="fk_local_access_issuance_claim_scope",
        ),
        ForeignKeyConstraint(
            ["grant_id", "claim_id", "project_id", "generation"],
            [
                "claim_access_grants.id",
                "claim_access_grants.claim_id",
                "claim_access_grants.project_id",
                "claim_access_grants.generation",
            ],
            ondelete="CASCADE",
            name="fk_local_access_issuance_grant_scope",
        ),
        ForeignKeyConstraint(
            ["actor_id"], ["users.id"], ondelete="RESTRICT", name="fk_local_access_issuance_actor"
        ),
        UniqueConstraint("project_id", "request_key", name="uq_local_access_issuance_key"),
        UniqueConstraint("grant_id", name="uq_local_access_issuance_grant"),
        CheckConstraint("generation > 0", name="ck_local_access_issuance_generation"),
        CheckConstraint("request_key ~ '^[!-~]{1,128}$'", name="ck_local_access_issuance_key"),
        CheckConstraint("input_hash ~ '^[0-9a-f]{64}$'", name="ck_local_access_issuance_hash"),
        Index("ix_local_access_issuance_claim_created", "project_id", "claim_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    project_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    claim_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    actor_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    grant_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    generation: Mapped[int] = mapped_column(Integer, nullable=False)
    request_key: Mapped[str] = mapped_column(String(128), nullable=False)
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
