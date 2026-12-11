"""Version-pinned intelligence policies; no credentials or provider SDK types."""

from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from xymphony_contracts.providers import LLMBinding


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ContextPolicy(Policy):
    context_window_tokens: int = Field(default=16384, ge=256, le=128000)
    max_input_tokens: int = Field(default=8192, ge=128, le=64000)
    output_reserve_tokens: int = Field(default=4096, ge=1, le=8192)
    safety_margin_percent: int = Field(default=20, ge=0, le=100)
    protocol_tokens_per_message: int = Field(default=8, ge=0, le=32)
    max_sources: int = Field(default=64, ge=1, le=256)

    @model_validator(mode="after")
    def reserve_fits(self) -> "ContextPolicy":
        if self.output_reserve_tokens >= self.context_window_tokens:
            raise ValueError("output reserve must leave room for input")
        return self


class MemoryPolicy(Policy):
    enabled: bool = False
    extraction_enabled: bool = False
    scope: Literal["session", "subject"] = "session"
    categories: tuple[Literal["preference", "fact"], ...] = Field(
        default=("preference",), min_length=1, max_length=2
    )
    retention_days: int = Field(default=30, ge=1, le=3650)
    recall_limit: int = Field(default=10, ge=1, le=20)
    automatic_activation: bool = False
    extraction_session_quota: int = Field(default=100, ge=1, le=500)
    extraction_project_pending_quota: int = Field(default=100, ge=1, le=1000)
    extraction_deadline_seconds: int = Field(default=20, ge=1, le=30)
    extraction_candidate_limit: int = Field(default=3, ge=1, le=5)

    @model_validator(mode="after")
    def extraction_requires_memory(self) -> "MemoryPolicy":
        if len(set(self.categories)) != len(self.categories):
            raise ValueError("memory categories must be unique")
        if self.extraction_enabled and not self.enabled:
            raise ValueError("extraction requires memory to be enabled")
        return self


class PlanningPolicy(Policy):
    mode: Literal["direct", "explicit"] = "direct"
    max_steps: int = Field(default=8, ge=1, le=16)
    max_replans: int = Field(default=1, ge=0, le=2)
    parallel_steps: Literal[1] = 1


class ExecutionBudget(Policy):
    model_calls: int = Field(default=6, ge=1, le=16)
    tool_calls: int = Field(default=8, ge=0, le=32)
    input_tokens: int = Field(default=64000, ge=128, le=256000)
    output_tokens: int = Field(default=16384, ge=1, le=64000)
    tool_result_bytes: int = Field(default=32768, ge=1024, le=131072)
    deadline_seconds: int = Field(default=60, ge=1, le=90)
    estimated_cost_microunits: int | None = Field(default=None, ge=1)


class ToolCapabilityPolicy(Policy):
    tool_name: str = Field(min_length=1, max_length=128)
    risk: Literal["read", "deterministic", "write"] = "read"
    allowed_actions: tuple[str, ...] = Field(default=(), max_length=16)
    allowed_http_methods: tuple[
        Literal["GET", "HEAD", "OPTIONS", "POST", "PUT", "PATCH", "DELETE"], ...
    ] = ("GET", "HEAD")
    approval_required: bool = False
    idempotent: bool = False
    timeout_seconds: int = Field(default=10, ge=1, le=30)

    @model_validator(mode="after")
    def write_methods_need_write_policy(self) -> "ToolCapabilityPolicy":
        if self.risk != "write" and any(
            method in {"POST", "PUT", "PATCH", "DELETE"} for method in self.allowed_http_methods
        ):
            raise ValueError("write HTTP methods require an explicit write risk policy")
        return self


class ExecutionPolicy(Policy):
    budget: ExecutionBudget = Field(default_factory=ExecutionBudget)
    tools: tuple[ToolCapabilityPolicy, ...] = Field(default=(), max_length=64)

    @model_validator(mode="after")
    def unique_tools(self) -> "ExecutionPolicy":
        names = [tool.tool_name for tool in self.tools]
        if len(names) != len(set(names)):
            raise ValueError("tool policies must have unique names")
        return self


class ModelStrategy(Policy):
    primary: LLMBinding | None = None
    summary: LLMBinding | None = None
    extraction: LLMBinding | None = None
    fallbacks: tuple[LLMBinding, ...] = Field(default=(), max_length=2)
    required_capabilities: tuple[Literal["tools", "streaming", "structured_output"], ...] = ()


class RetrievalFilters(Policy):
    document_ids: tuple[UUID, ...] = Field(default=(), max_length=10)
    knowledge_base_ids: tuple[UUID, ...] = Field(default=(), max_length=10)


class GroundingPolicy(Policy):
    citations_required: bool = False
    max_sources: int = Field(default=5, ge=1, le=10)
    filters: RetrievalFilters = Field(default_factory=RetrievalFilters)


class IntelligencePolicy(Policy):
    schema_version: Literal[1] = 1
    context: ContextPolicy = Field(default_factory=ContextPolicy)
    memory: MemoryPolicy = Field(default_factory=MemoryPolicy)
    planning: PlanningPolicy = Field(default_factory=PlanningPolicy)
    execution: ExecutionPolicy = Field(default_factory=ExecutionPolicy)
    models: ModelStrategy = Field(default_factory=ModelStrategy)
    grounding: GroundingPolicy = Field(default_factory=GroundingPolicy)

    def configuration_snapshot(self) -> dict[str, Any]:
        """Preserve hashes of pre-extraction snapshots across additive defaults."""
        snapshot = self.model_dump(mode="json")
        if "filters" not in self.grounding.model_fields_set:
            del snapshot["grounding"]["filters"]
        for key in (
            "extraction_session_quota",
            "extraction_project_pending_quota",
            "extraction_deadline_seconds",
            "extraction_candidate_limit",
        ):
            if key not in self.memory.model_fields_set:
                del snapshot["memory"][key]
        return snapshot


class CallerIdentity(Policy):
    organization_id: UUID
    project_id: UUID
    agent_id: UUID
    session_id: UUID
    dashboard_actor_id: UUID | None = None
    subject_id: UUID | None = None
    authority: Literal["authenticated_dashboard", "verified_external", "anonymous"] = "anonymous"

    @model_validator(mode="after")
    def authority_matches_identity(self) -> "CallerIdentity":
        if self.authority == "anonymous" and self.subject_id is not None:
            raise ValueError("anonymous identity cannot carry a persistent subject")
        if self.authority == "authenticated_dashboard" and self.dashboard_actor_id is None:
            raise ValueError("dashboard identity requires a verified actor")
        if self.authority == "verified_external" and self.subject_id is None:
            raise ValueError("external identity requires a verified subject")
        return self


class ContextSource(Policy):
    kind: Literal[
        "history",
        "summary",
        "memory",
        "knowledge",
        "tools",
        "tool_exchange",
        "instructions",
        "user",
    ]
    source_id: str = Field(max_length=128)
    revision: str | None = Field(default=None, max_length=128)
    required: bool = False


class ContextItem(Policy):
    source: ContextSource
    content: str = Field(max_length=32000)


class ContextSelection(Policy):
    source: ContextSource
    selected: bool
    estimated_tokens: int = Field(ge=0)
    reason: Literal["selected", "budget", "duplicate", "covered"] = "selected"


class ContextManifest(Policy):
    fallback_from_request_id: UUID | None = None
    fallback_reason: Literal["auth", "invalid_request", "rate_limit"] | None = None
    provider_key: str | None = Field(default=None, max_length=128)
    model: str | None = Field(default=None, max_length=256)
    schema_version: Literal[1] = 1
    estimated_input_tokens: int = Field(ge=0)
    output_reserve_tokens: int = Field(ge=0)
    input_limit_tokens: int | None = None
    estimator: Literal["conservative_utf8", "legacy_approximate"]
    selections: tuple[ContextSelection, ...] = Field(default=(), max_length=256)
