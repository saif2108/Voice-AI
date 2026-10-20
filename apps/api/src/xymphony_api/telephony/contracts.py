from datetime import datetime
from enum import StrEnum
from typing import Self
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AwareDatetime, Field, model_validator

from xymphony_api.claims.contracts import Contract
from xymphony_api.errors import ConflictError


class CallState(StrEnum):
    QUEUED = "queued"
    SCHEDULED = "scheduled"
    PREPARING = "preparing"
    READY = "ready"
    INITIATING = "initiating"
    DIALING = "dialing"
    CONNECTED = "connected"
    ENDING = "ending"
    COMPLETED = "completed"
    BUSY = "busy"
    NO_ANSWER = "no_answer"
    FAILED = "failed"
    CANCELLED = "cancelled"
    UNCERTAIN = "uncertain"


TERMINAL = {"completed", "busy", "no_answer", "failed", "cancelled"}
ACTIVE = {"preparing", "ready", "initiating", "dialing", "connected", "ending", "uncertain"}
TRANSITIONS = {
    "queued": {"preparing", "cancelled", "failed"},
    "scheduled": {"preparing", "cancelled", "failed"},
    "preparing": {"ready", "ending", "failed", "cancelled"},
    "ready": {"initiating", "ending", "failed", "cancelled"},
    "initiating": {
        "dialing",
        "connected",
        "ending",
        "uncertain",
        "busy",
        "no_answer",
        "failed",
        "cancelled",
    },
    "dialing": {"connected", "ending", "uncertain", "busy", "no_answer", "failed"},
    "connected": {"ending", "completed", "uncertain"},
    "ending": {"cancelled", "completed", "failed", "uncertain"},
    "uncertain": {
        "dialing",
        "connected",
        "ending",
        "completed",
        "busy",
        "no_answer",
        "failed",
        "cancelled",
    },
}


def transition(current: str, target: str) -> None:
    if current != target and target not in TRANSITIONS.get(current, set()):
        raise ConflictError("call_invalid_transition", "Call transition is not allowed")


class CallCreate(Contract):
    agent_version_id: UUID
    expected_claim_revision: int = Field(strict=True, ge=1)
    scheduled_at: AwareDatetime | None = None
    timezone: str | None = Field(default=None, max_length=64)
    consent_reference: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.:-]+$")
    reason: str = Field(min_length=1, max_length=200)
    retry_enabled: bool = False

    @model_validator(mode="after")
    def schedule(self) -> Self:
        if (self.scheduled_at is None) != (self.timezone is None):
            raise ValueError("Scheduled calls require an aware instant and IANA timezone")
        if self.timezone:
            try:
                ZoneInfo(self.timezone)
            except (ValueError, ZoneInfoNotFoundError):
                raise ValueError("Unknown IANA timezone") from None
        return self


class CallAction(Contract):
    expected_revision: int = Field(strict=True, ge=1)
    reason: str = Field(min_length=1, max_length=200)


class CallReschedule(CallAction):
    scheduled_at: AwareDatetime
    timezone: str = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def zone(self) -> Self:
        try:
            ZoneInfo(self.timezone)
        except (ValueError, ZoneInfoNotFoundError):
            raise ValueError("Unknown IANA timezone") from None
        return self


class CallView(Contract):
    call_request_id: UUID
    claim_id: UUID
    claim_reference: str
    agent_version_id: UUID
    state: CallState
    revision: int
    scheduled_at: datetime
    timezone: str
    attempt_count: int
    cancellation_requested: bool
    failure_code: str | None
    attempts: tuple[dict[str, object], ...]
