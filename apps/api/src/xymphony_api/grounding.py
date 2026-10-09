"""Verify selected passages against the pinned SQL generations before recording."""

from hashlib import sha256
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from xymphony_api.job_models import VersionIndexGenerationRow
from xymphony_api.knowledge_models import GroundingManifestRow
from xymphony_api.models import (
    AgentVersionKnowledgeBaseRow,
    ContextSnapshotRow,
    DocumentChunkRow,
    DocumentRow,
    KnowledgeBaseRow,
    SessionRow,
)
from xymphony_api.persistence.scoped import Guard
from xymphony_contracts.grounding import GroundingManifest, GroundingSource
from xymphony_runtime.context import RuntimeContext
from xymphony_runtime.errors import KnowledgeUnavailableError
from xymphony_runtime.grounding import validate_citations, validate_grounded_response
from xymphony_runtime.rag_config import RetrievalResult


class PostgresGroundingRepository:
    def __init__(self, factory: sessionmaker[Session], guard: Guard | None = None) -> None:
        self.factory, self.guard = factory, guard

    def _verify(
        self, sql: Session, context: RuntimeContext, source: GroundingSource
    ) -> DocumentChunkRow:
        row = sql.scalar(
            select(DocumentChunkRow)
            .join(DocumentRow, DocumentRow.id == DocumentChunkRow.document_id)
            .join(KnowledgeBaseRow, KnowledgeBaseRow.id == DocumentRow.knowledge_base_id)
            .join(
                AgentVersionKnowledgeBaseRow,
                AgentVersionKnowledgeBaseRow.knowledge_base_id == KnowledgeBaseRow.id,
            )
            .join(
                VersionIndexGenerationRow,
                VersionIndexGenerationRow.generation_id == DocumentChunkRow.generation_id,
            )
            .where(
                DocumentChunkRow.id == source.chunk_id,
                DocumentChunkRow.document_id == source.document_id,
                DocumentChunkRow.generation_id == source.generation_id,
                KnowledgeBaseRow.project_id == context.project_id,
                KnowledgeBaseRow.organization_id == context.organization_id,
                AgentVersionKnowledgeBaseRow.agent_version_id == context.agent_version_id,
                VersionIndexGenerationRow.agent_version_id == context.agent_version_id,
            )
        )
        if row is None or sha256(row.content.encode()).hexdigest() != source.content_sha256:
            raise KnowledgeUnavailableError("Source no longer resolves to its pinned passage")
        if source.start < 0 or source.end > len(row.content) or source.start >= source.end:
            raise KnowledgeUnavailableError("Invalid cited passage span")
        return row

    def _scope(self, sql: Session, context: RuntimeContext) -> None:
        if self.guard:
            self.guard(sql)
        if (
            sql.scalar(
                select(SessionRow.id).where(
                    SessionRow.id == context.session_id,
                    SessionRow.project_id == context.project_id,
                    SessionRow.organization_id == context.organization_id,
                    SessionRow.agent_id == context.agent_id,
                    SessionRow.agent_version_id == context.agent_version_id,
                )
            )
            is None
        ):
            raise KnowledgeUnavailableError("Grounding session scope mismatch")

    def record(
        self, context: RuntimeContext, request_id: UUID, sources: tuple[GroundingSource, ...]
    ) -> None:
        if not sources:
            return
        with self.factory.begin() as sql:
            self._scope(sql, context)
            request = sql.get(ContextSnapshotRow, request_id)
            if (
                request is None
                or request.session_id != context.session_id
                or request.project_id != context.project_id
            ):
                raise KnowledgeUnavailableError("Grounding model request scope mismatch")
            for source in sources:
                self._verify(sql, context, source)
            sql.add(
                GroundingManifestRow(
                    request_id=request_id,
                    manifest=GroundingManifest(sources=sources).model_dump(mode="json"),
                )
            )

    def restore(
        self, context: RuntimeContext, sources: tuple[GroundingSource, ...]
    ) -> list[RetrievalResult]:
        with self.factory() as sql:
            self._scope(sql, context)
            return [
                RetrievalResult(
                    content=self._verify(sql, context, s).content[s.start : s.end],
                    score=0.0,
                    document_id=str(s.document_id),
                    chunk_id=str(s.chunk_id),
                    generation_id=str(s.generation_id),
                )
                for s in sources
            ]

    def complete(
        self,
        context: RuntimeContext,
        turn_id: UUID,
        answer: str,
        required: bool,
        request_id: UUID | None = None,
    ) -> str:
        with self.factory.begin() as sql:
            self._scope(sql, context)
            rows = list(
                sql.scalars(
                    select(GroundingManifestRow)
                    .join(
                        ContextSnapshotRow, ContextSnapshotRow.id == GroundingManifestRow.request_id
                    )
                    .where(
                        ContextSnapshotRow.session_id == context.session_id,
                        ContextSnapshotRow.project_id == context.project_id,
                        ContextSnapshotRow.turn_id == turn_id,
                        *([ContextSnapshotRow.id == request_id] if request_id else []),
                    )
                    .limit(101)
                )
            )
            available: dict[UUID, GroundingSource] = {}
            for row in rows:
                for source in GroundingManifest.model_validate(row.manifest).sources:
                    available[source.chunk_id] = source
            if len(rows) > 100 or len(available) > 100:
                raise KnowledgeUnavailableError("Grounding source limit exceeded")
            contents = {
                source.chunk_id: self._verify(sql, context, source).content[
                    source.start : source.end
                ]
                for source in available.values()
            }
            if required:
                answer, result = validate_grounded_response(
                    answer, tuple(available.values()), contents
                )
            else:
                result = validate_citations(answer, tuple(available.values()), False)
            for row in rows:
                existing = GroundingManifest.model_validate(row.manifest)
                row.manifest = existing.model_copy(
                    update={
                        "citations": tuple(
                            c
                            for c in result.citations
                            if c.source_id in {s.chunk_id for s in existing.sources}
                        ),
                        "answer_sha256": result.answer_sha256,
                        "quote_support": tuple(
                            q
                            for q in result.quote_support
                            if q.source_id in {s.chunk_id for s in existing.sources}
                        ),
                    }
                ).model_dump(mode="json")
            return answer
