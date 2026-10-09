"""Verifiable source references; citation validity is not a truth guarantee."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class GroundingSource(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    document_id: UUID
    chunk_id: UUID
    generation_id: UUID
    content_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    start: int = Field(default=0, ge=0)
    end: int = Field(ge=1)

    @model_validator(mode="after")
    def span_valid(self) -> "GroundingSource":
        if self.end <= self.start:
            raise ValueError("Source span must be nonempty")
        return self


class Citation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    source_id: UUID
    answer_start: int = Field(ge=0)
    answer_end: int = Field(ge=1)


class GroundedQuote(BaseModel):
    """Untrusted model proposal: an exact excerpt, never an invented assertion."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    source_id: UUID
    text: str = Field(min_length=1, max_length=4000)


class GroundedResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    quotes: tuple[GroundedQuote, ...] = Field(min_length=1, max_length=10)


class QuoteSupport(BaseModel):
    """Content-free resolution of an answer excerpt to its immutable source span."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    source_id: UUID
    source_start: int = Field(ge=0)
    source_end: int = Field(ge=1)
    answer_start: int = Field(ge=0)
    answer_end: int = Field(ge=1)


class GroundingManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: int = 1
    sources: tuple[GroundingSource, ...] = Field(default=(), max_length=100)
    citations: tuple[Citation, ...] = Field(default=(), max_length=100)
    quote_support: tuple[QuoteSupport, ...] = Field(default=(), max_length=100)
    answer_sha256: str | None = None
