"""Runtime-specific errors."""

from __future__ import annotations


class RuntimeError(Exception):
    """Base runtime error."""


class InvalidRuntimeInputError(RuntimeError):
    """Input event is malformed or unsupported in the current state."""


class InvalidStateTransitionError(RuntimeError):
    """Turn or runtime state transition is not allowed."""


class RuntimeNotRunningError(RuntimeError):
    """Operation requires a started runtime."""


class StaleTurnEventError(RuntimeError):
    """Event targets a cancelled turn and must not mutate state."""


class ContextBudgetExceededError(RuntimeError):
    """System instructions or current user input exceed the context budget."""

    def __init__(self, message: str, *, diagnostics: dict[str, int] | None = None) -> None:
        super().__init__(message)
        # Numeric-only diagnostics are safe to log and never contain prompt text.
        self.diagnostics = dict(diagnostics or {})


class KnowledgeUnavailableError(RuntimeError):
    """Required knowledge could not be retrieved; no ungrounded answer is allowed."""


class VoiceExecutionRevoked(PermissionError):
    """Canonical voice ownership ended; never permission to continue or retry work."""

    def __init__(self, reason: str) -> None:
        if reason not in {"paused", "ended", "connection_replaced", "access_revoked", "disabled"}:
            raise ValueError("Invalid voice revocation reason")
        self.reason = reason
        super().__init__(reason)
