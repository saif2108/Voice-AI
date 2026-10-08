"""Deterministic citation syntax and source identity, not semantic truth scoring."""

import re
from hashlib import sha256
from typing import Protocol
from uuid import UUID

from xymphony_contracts.grounding import Citation, GroundingManifest, GroundingSource
from xymphony_runtime.context import RuntimeContext
from xymphony_runtime.errors import KnowledgeUnavailableError
from xymphony_runtime.rag_config import RetrievalResult

_CITATION = re.compile(r"\[source:([^\]\s]+)\]")


class GroundingRepository(Protocol):
    def record(
        self, context: RuntimeContext, request_id: UUID, sources: tuple[GroundingSource, ...]
    ) -> None: ...
    def restore(
        self, context: RuntimeContext, sources: tuple[GroundingSource, ...]
    ) -> list[RetrievalResult]: ...
    def complete(
        self, context: RuntimeContext, turn_id: UUID, answer: str, required: bool
    ) -> None: ...


def grounding_source(result: RetrievalResult) -> GroundingSource | None:
    if result.generation_id is None or not result.content.strip():
        return None
    return GroundingSource(
        document_id=UUID(result.document_id),
        chunk_id=UUID(result.chunk_id),
        generation_id=UUID(result.generation_id),
        content_sha256=sha256(result.content.encode()).hexdigest(),
        end=len(result.content),
    )


def validate_citations(
    answer: str, sources: tuple[GroundingSource, ...], required: bool
) -> GroundingManifest:
    available = {source.chunk_id for source in sources}
    citations = []
    for match in _CITATION.finditer(answer):
        try:
            source_id = UUID(match.group(1))
        except ValueError as exc:
            raise KnowledgeUnavailableError("Invalid citation identifier") from exc
        if source_id not in available:
            raise KnowledgeUnavailableError("Citation was not available to the model")
        citations.append(
            Citation(source_id=source_id, answer_start=match.start(), answer_end=match.end())
        )
    if answer.count("[source:") != len(citations):
        raise KnowledgeUnavailableError("Malformed source citation")
    if required and not citations:
        raise KnowledgeUnavailableError("Required source citation is missing")
    return GroundingManifest(
        sources=sources,
        citations=tuple(citations),
        answer_sha256=sha256(answer.encode()).hexdigest(),
    )
