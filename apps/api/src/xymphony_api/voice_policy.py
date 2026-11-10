"""Voice admission and immutable browser-attempt identities (no credentials)."""

from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True)
class VoicePolicy:
    enabled: bool
    transport_configured: bool

    @property
    def allowed(self) -> bool:
        return self.enabled and self.transport_configured

    def require_execution(self) -> None:
        if not self.allowed:
            raise PermissionError("voice_execution_disabled")


def browser_identity(room: str) -> str | None:
    parts = room.split("-")
    if len(parts) != 5 or parts[:2] != ["xymphony", "voice"]:
        return None
    try:
        UUID(hex=parts[2])
        attempt = UUID(hex=parts[3])
        int(parts[4])
    except ValueError:
        return None
    return f"browser-{attempt.hex}"


def pending_expired(room: str, now: float, *, timeout: float = 45) -> bool:
    return browser_identity(room) is not None and now - int(room.rsplit("-", 1)[1]) > timeout
