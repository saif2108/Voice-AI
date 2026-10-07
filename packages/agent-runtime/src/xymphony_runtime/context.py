"""Runtime session/turn context shared during orchestration."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from uuid import UUID, uuid4

from xymphony_contracts.enums import Channel, SessionStatus


@dataclass
class RuntimeContext:
    session_id: UUID
    organization_id: UUID
    project_id: UUID
    agent_id: UUID
    agent_version_id: UUID
    config_hash: str
    deployment_id: UUID | None = None
    subject_id: UUID | None = None
    dashboard_actor_id: UUID | None = None
    trace_id: str = field(default_factory=lambda: uuid4().hex)
    request_id: str | None = None
    workflow_run_id: UUID | None = None
    workflow_node_id: str | None = None
    provider_call_id: str | None = None
    tool_call_id: str | None = None
    process_id: UUID | None = None
    worker_id: UUID | None = None
    assignment_generation: int | None = None
    channel: Channel = Channel.PLAYGROUND
    session_status: SessionStatus = SessionStatus.ACTIVE
    _shutdown: asyncio.Event = field(default_factory=asyncio.Event)
    _cancelled_turn_ids: set[UUID] = field(default_factory=set)
    _sequence: int = 0
    _turn_sequence: int = 0

    def next_event_sequence(self) -> int:
        self._sequence += 1
        return self._sequence

    def next_turn_sequence(self) -> int:
        self._turn_sequence += 1
        return self._turn_sequence

    def request_shutdown(self) -> None:
        self._shutdown.set()

    @property
    def shutdown_requested(self) -> bool:
        return self._shutdown.is_set()

    def cancel_turn(self, turn_id: UUID) -> None:
        if len(self._cancelled_turn_ids) >= 1024:
            self._cancelled_turn_ids.pop()
        self._cancelled_turn_ids.add(turn_id)

    @property
    def cancelled_turn_ids(self) -> frozenset[UUID]:
        return frozenset(self._cancelled_turn_ids)

    def is_turn_cancelled(self, turn_id: UUID) -> bool:
        return turn_id in self._cancelled_turn_ids
