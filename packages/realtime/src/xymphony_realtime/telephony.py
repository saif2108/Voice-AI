"""Small telephony port; SIP/SDK objects never enter the Claims domain."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class DialTarget:
    attempt_id: str
    room: str
    participant: str
    destination: str


@dataclass(frozen=True)
class CallObservation:
    state: str
    participant_sid: str | None = None
    call_id: str | None = None
    full_id: str | None = None
    carrier_id: str | None = None


class DialFailure(Exception):
    def __init__(self, code: str, outcome: str = "uncertain") -> None:
        super().__init__(code)
        self.code, self.outcome = code, outcome


class TelephonyProvider(Protocol):
    async def initiate_call(self, target: DialTarget) -> CallObservation: ...
    async def get_call_status(self, target: DialTarget) -> CallObservation: ...
    async def terminate_call(self, target: DialTarget) -> None: ...
