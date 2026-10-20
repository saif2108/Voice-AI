"""Audio transcript port. Optional AssemblyAI batch adapter requires explicit opt-in."""

from typing import Literal, Protocol, Self

from pydantic import Field, model_validator

from xymphony_api.claims.contracts import Contract


class AudioSegment(Contract):
    source_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.:-]+$")
    sequence: int = Field(strict=True, ge=1)
    speaker: Literal["user", "assistant", "unknown"] = "unknown"
    text: str = Field(min_length=1, max_length=16000)
    start_ms: int | None = Field(default=None, strict=True, ge=0)
    end_ms: int | None = Field(default=None, strict=True, ge=0)
    language: str | None = Field(default=None, max_length=16)
    confidence: float | None = Field(default=None, ge=0, le=1)

    @model_validator(mode="after")
    def times(self) -> Self:
        if self.start_ms is not None and self.end_ms is not None and self.end_ms < self.start_ms:
            raise ValueError("Invalid audio segment interval")
        return self


class AudioTranscript(Contract):
    provider: str = Field(pattern=r"^[a-z][a-z0-9_]{0,31}$")
    revision: int = Field(strict=True, ge=1)
    state: Literal["partial", "complete", "failed", "unavailable"]
    segments: tuple[AudioSegment, ...] = Field(max_length=500)

    @model_validator(mode="after")
    def unique(self) -> Self:
        if len({s.source_id for s in self.segments}) != len(self.segments):
            raise ValueError("Duplicate audio source segment")
        if len({s.sequence for s in self.segments}) != len(self.segments):
            raise ValueError("Duplicate audio source sequence")
        return self


class TranscriptionProvider(Protocol):
    """Bounded timeout belongs to the provider; no URLs/credentials in results.

    Source IDs and sequence numbers must be stable across revisions. A result is
    a complete snapshot of the known segments for this content hash. Never claim
    actual acoustic transcription from a deterministic test adapter.
    """

    def transcribe(self, audio: bytes, media_type: str, content_hash: str) -> AudioTranscript: ...
