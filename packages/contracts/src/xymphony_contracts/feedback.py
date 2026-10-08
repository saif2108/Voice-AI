"""User-authored response ratings; no executable policy or evaluation authority."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class FeedbackInput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    rating: Literal["helpful", "unhelpful"]
    reason: Literal["correctness", "grounding", "tool", "latency", "language", "other"] = "other"


class FeedbackRecord(FeedbackInput):
    model_config = ConfigDict(extra="forbid", frozen=True, from_attributes=True)
    id: UUID
    project_id: UUID
    session_id: UUID
    agent_id: UUID
    agent_version_id: UUID
    message_id: UUID
    turn_id: UUID
    actor_id: UUID
    created_at: datetime
