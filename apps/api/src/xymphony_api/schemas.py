from __future__ import annotations

from datetime import datetime
from typing import cast
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator

from xymphony_contracts import (
    Agent,
    AgentStatus,
    AgentToolBinding,
    AgentVersion,
    Channel,
    LLMBinding,
    Message,
    Session,
    STTBinding,
    ToolDefinition,
    ToolType,
    TTSBinding,
)
from xymphony_contracts.intelligence import IntelligencePolicy


class AgentCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=4000)
    status: AgentStatus = AgentStatus.DRAFT
    tags: list[str] = Field(default_factory=list)
    initial_version: AgentVersionCreateRequest | None = None


class AgentUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    status: AgentStatus | None = None
    tags: list[str] | None = None


class AgentListResponse(BaseModel):
    items: list[Agent]
    next_cursor: str | None = None


class AgentVersionCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    instructions: str = Field(min_length=1, max_length=32_000)
    personality: str = Field(default="", max_length=8_000)
    require_knowledge: bool = False
    intelligence: IntelligencePolicy | None = None
    locale: str = Field(default="en", min_length=2, max_length=16)
    llm: LLMBinding
    stt: STTBinding
    tts: TTSBinding
    tools: list[AgentToolBinding] = Field(default_factory=list)

    @field_validator("tools")
    @classmethod
    def validate_tools(cls, value: list[AgentToolBinding]) -> list[AgentToolBinding]:
        seen: set[str] = set()
        for binding in value:
            name = binding.tool_name
            if name in seen:
                msg = f"duplicate tool binding: {name}"
                raise ValueError(msg)
            seen.add(name)
        return value


class AgentVersionUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    instructions: str | None = Field(default=None, min_length=1, max_length=32_000)
    personality: str | None = Field(default=None, max_length=8_000)
    require_knowledge: bool | None = None
    intelligence: IntelligencePolicy | None = None
    locale: str | None = Field(default=None, min_length=2, max_length=16)
    llm: LLMBinding | None = None
    stt: STTBinding | None = None
    tts: TTSBinding | None = None
    tools: list[AgentToolBinding] | None = None

    @field_validator("tools")
    @classmethod
    def validate_tools(cls, value: list[AgentToolBinding] | None) -> list[AgentToolBinding] | None:
        if value is None:
            return value
        seen: set[str] = set()
        for binding in value:
            name = binding.tool_name
            if name in seen:
                msg = f"duplicate tool binding: {name}"
                raise ValueError(msg)
            seen.add(name)
        return value


class AgentVersionListResponse(BaseModel):
    next_offset: int | None = None
    items: list[AgentVersion]
    next_cursor: str | None = None


class SessionCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent_id: UUID | None = None
    agent_version_id: UUID | None = None
    deployment_id: UUID | None = None
    workflow_version_id: UUID | None = None
    channel: Channel = Channel.PLAYGROUND
    # Accepted only by internal telephone orchestration, never public session creation.
    livekit_room: str | None = Field(default=None, max_length=256)
    client_request_id: UUID | None = None


class MessageListResponse(BaseModel):
    items: list[Message]
    next_offset: int | None = None


class SessionListResponse(BaseModel):
    items: list[Session]
    next_offset: int | None = None


class HealthResponse(BaseModel):
    status: str
    database: str


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=12, max_length=256)
    organization_name: str = Field(min_length=1, max_length=200)
    project_name: str = Field(min_length=1, max_length=200)


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str
    password: str


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user_id: UUID
    project_id: UUID
    role: str


class MembershipCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str
    role: str = Field(pattern="^(admin|developer|viewer)$")


class MembershipUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: str = Field(pattern="^(admin|developer|viewer)$")


class MembershipResponse(BaseModel):
    user_id: UUID
    email: str
    role: str


class LiveKitTokenResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str
    room_name: str
    identity: str
    token: str


# Imported by OpenAPI; UUID alias for path docs
ProjectId = UUID
AgentId = UUID
VersionId = UUID


# --- Tool Management schemas ---


def _default_tool_parameters() -> dict[str, object]:
    return {"type": "object", "properties": {}}


class ToolCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=128)
    description: str = Field(default="", max_length=4000)
    tool_type: ToolType = ToolType.FUNCTION
    parameters: dict[str, object] = Field(default_factory=_default_tool_parameters)
    config: dict[str, object] = Field(default_factory=dict)
    enabled: bool = True

    @field_validator("config")
    @classmethod
    def reject_credentials(cls, value: dict[str, object]) -> dict[str, object]:
        from xymphony_contracts.providers import _reject_secret_params

        _reject_secret_params(cast(dict[str, JsonValue], value))
        return value


class ToolUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=4000)
    tool_type: ToolType | None = None
    parameters: dict[str, object] | None = None
    config: dict[str, object] | None = None
    enabled: bool | None = None

    @field_validator("config")
    @classmethod
    def reject_credentials(cls, value: dict[str, object] | None) -> dict[str, object] | None:
        from xymphony_contracts.providers import _reject_secret_params

        if value is not None:
            _reject_secret_params(cast(dict[str, JsonValue], value))
        return value


class ToolListResponse(BaseModel):
    items: list[ToolDefinition]
    next_cursor: str | None = None


class VersionToolListResponse(BaseModel):
    items: list[ToolDefinition]


class KnowledgeBaseCreateRequest(BaseModel):
    name: str
    description: str = ""


class DocumentCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    content: str = Field(min_length=1, max_length=1_000_000)

    @field_validator("name", "content")
    @classmethod
    def require_document_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Document name and content must not be blank")
        return value.strip()


class KnowledgeBaseDocumentResponse(BaseModel):
    id: UUID
    name: str
    created_at: datetime
    indexed: bool = False
    chunk_count: int = 0
    indexing_status: str = "queued"
    job_id: UUID | None = None
    active_generation_id: UUID | None = None


class KnowledgeBaseDocumentListResponse(BaseModel):
    items: list[KnowledgeBaseDocumentResponse]
    next_offset: int | None = None


class KnowledgeBaseResponse(BaseModel):
    id: UUID
    project_id: UUID
    name: str
    description: str
    created_at: datetime


class KnowledgeBaseListResponse(BaseModel):
    items: list[KnowledgeBaseResponse]
    next_offset: int | None = None


class AgentVersionKnowledgeBaseAttachRequest(BaseModel):
    knowledge_base_id: UUID


class AgentVersionKnowledgeBaseListResponse(BaseModel):
    items: list[KnowledgeBaseResponse]


class TextMessageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: str = Field(min_length=1, max_length=16_000)

    @field_validator("content")
    @classmethod
    def content_must_contain_text(cls, value: str) -> str:
        content = value.strip()
        if not content:
            raise ValueError("content must contain non-whitespace text")
        return content


class TextMessageResponse(BaseModel):
    role: str = "assistant"
    content: str
