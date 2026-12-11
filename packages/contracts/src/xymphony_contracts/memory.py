"""Bounded explicit and inferred memory lifecycle contracts."""

from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class MemoryCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_id: UUID
    scope: Literal["session", "subject"] = "session"
    category: Literal["fact", "preference"] = "preference"
    key: str = Field(pattern=r"^[a-z][a-z0-9_.-]{0,127}$")
    content: str = Field(min_length=1, max_length=2000)
    expires_at: AwareDatetime | None = None
    source_message_ids: tuple[UUID, ...] = Field(default=(), max_length=16)


class MemoryCorrect(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=1)
    content: str = Field(min_length=1, max_length=2000)
    expires_at: AwareDatetime | None = None


class MemoryTransition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=1)
    action: Literal["activate", "reject", "supersede", "forget"]


class MemoryView(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    project_id: UUID
    agent_id: UUID
    subject_id: UUID | None
    session_id: UUID | None
    scope: Literal["session", "subject"]
    category: Literal["fact", "preference"]
    key: str
    content: str | None
    origin: Literal["explicit", "inferred"]
    status: Literal[
        "candidate", "active", "superseded", "conflicted", "expired", "forgotten", "rejected"
    ]
    revision: int
    expires_at: AwareDatetime
    created_at: AwareDatetime
    updated_at: AwareDatetime


class MemoryRevisionView(BaseModel):
    id: UUID
    revision: int
    content: str | None
    origin: str
    created_at: AwareDatetime


class MemorySourceView(BaseModel):
    revision_id: UUID
    kind: str
    message_id: UUID | None


class MemoryDetail(BaseModel):
    item: MemoryView
    revisions: list[MemoryRevisionView]
    sources: list[MemorySourceView]
    next_revision_offset: int | None = None


class MemoryList(BaseModel):
    items: list[MemoryView]
    next_offset: int | None = None
