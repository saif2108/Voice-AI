"""Provider-neutral tool execution contracts. No vendor SDKs."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

__all__ = [
    "ToolErrorCode",
    "ToolResult",
]


class ToolErrorCode(StrEnum):
    TOOL_NOT_FOUND = "tool_not_found"
    INVALID_ARGUMENTS = "invalid_arguments"
    VALIDATION_FAILED = "validation_failed"
    EXECUTION_FAILED = "execution_failed"
    CANCELLED = "cancelled"
    TIMEOUT = "timeout"
    POLICY_DENIED = "policy_denied"
    OUTPUT_LIMIT = "output_limit"


class ToolCapability(BaseModel):
    """Trusted catalog metadata; never supplied by a model tool call."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    source: Literal["real", "demo", "local", "external"] = "local"
    risk: Literal["read", "deterministic", "write"] = "deterministic"
    side_effect: Literal["none", "read", "write"] = "none"
    idempotent: bool = True
    retry_policy: Literal["never"] = "never"
    approval_required: bool = False
    timeout_seconds: int = Field(default=10, ge=1, le=30)
    output_limit_bytes: int = Field(default=1_500_000, ge=128, le=1_500_000)
    output_schema: dict[str, JsonValue] | None = None


class ToolResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    tool_call_id: str = Field(min_length=1, max_length=128)
    tool_name: str = Field(min_length=1, max_length=128)
    success: bool
    # Bounded HTTP tool results may include a response body up to 1 MB (base64
    # expands the largest binary payload to about 1.34 MB).
    output: str = Field(default="", max_length=1_500_000)
    result: JsonValue | None = None
    error: str | None = Field(default=None, max_length=4000)
    error_code: ToolErrorCode | None = None

    @classmethod
    def success_result(
        cls,
        *,
        tool_call_id: str,
        tool_name: str,
        output: str,
        result: JsonValue | None = None,
    ) -> ToolResult:
        return cls(
            tool_call_id=tool_call_id,
            tool_name=tool_name,
            success=True,
            output=output,
            result=result,
            error=None,
            error_code=None,
        )

    @classmethod
    def failure_result(
        cls,
        *,
        tool_call_id: str,
        tool_name: str,
        error: str,
        error_code: ToolErrorCode,
        output: str | None = None,
    ) -> ToolResult:
        return cls(
            tool_call_id=tool_call_id,
            tool_name=tool_name,
            success=False,
            output=output if output is not None else f"Error: {error}",
            result=None,
            error=error,
            error_code=error_code,
        )
