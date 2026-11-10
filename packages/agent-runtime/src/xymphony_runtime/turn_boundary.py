"""Application-owned durable execution boundary; the runtime knows no database."""

from typing import Protocol
from uuid import UUID


class TurnBoundary(Protocol):
    def begin(self, turn_id: UUID) -> None: ...
    def running(self, turn_id: UUID, text: str) -> None: ...
    def finish_failure(
        self, turn_id: UUID, *, cancelled: bool, error_code: str | None = None
    ) -> None: ...
