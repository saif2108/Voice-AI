"""Structured rows share the existing immutable indexing generation lifecycle."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, Integer, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from xymphony_api.models import Base


class DatasetGenerationRow(Base):
    __tablename__ = "dataset_generations"
    generation_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("document_index_generations.id", ondelete="CASCADE"),
        primary_key=True,
    )
    schema_types: Mapped[dict[str, str]] = mapped_column(JSONB, nullable=False)
    row_count: Mapped[int] = mapped_column(Integer, nullable=False)


class DatasetRecordRow(Base):
    __tablename__ = "dataset_records"
    generation_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("dataset_generations.generation_id", ondelete="CASCADE"),
        primary_key=True,
    )
    row_number: Mapped[int] = mapped_column(Integer, primary_key=True)
    values: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)


class GroundingManifestRow(Base):
    __tablename__ = "grounding_manifests"
    request_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("context_snapshots.id", ondelete="CASCADE"),
        primary_key=True,
    )
    manifest: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
