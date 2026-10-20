"""Explicit business transitions, distinct from runtime and form states."""

from xymphony_api.claims.contracts import AttemptStatus, ClaimStatus
from xymphony_api.errors import ConflictError

CLAIM_TRANSITIONS: dict[ClaimStatus, set[ClaimStatus]] = {
    ClaimStatus.REGISTERED: {ClaimStatus.SCHEDULED, ClaimStatus.IN_PROGRESS, ClaimStatus.CANCELLED},
    ClaimStatus.SCHEDULED: {ClaimStatus.REGISTERED, ClaimStatus.IN_PROGRESS, ClaimStatus.CANCELLED},
    ClaimStatus.IN_PROGRESS: {
        ClaimStatus.AWAITING_CONFIRMATION,
        ClaimStatus.AWAITING_DOCUMENTS,
        ClaimStatus.READY_FOR_REVIEW,
        ClaimStatus.CANCELLED,
    },
    ClaimStatus.AWAITING_CONFIRMATION: {
        ClaimStatus.IN_PROGRESS,
        ClaimStatus.AWAITING_DOCUMENTS,
        ClaimStatus.READY_FOR_REVIEW,
        ClaimStatus.CANCELLED,
    },
    ClaimStatus.AWAITING_DOCUMENTS: {
        ClaimStatus.IN_PROGRESS,
        ClaimStatus.AWAITING_CONFIRMATION,
        ClaimStatus.READY_FOR_REVIEW,
        ClaimStatus.CANCELLED,
    },
    ClaimStatus.READY_FOR_REVIEW: {
        ClaimStatus.IN_PROGRESS,
        ClaimStatus.COMPLETED,
        ClaimStatus.CANCELLED,
    },
    ClaimStatus.COMPLETED: set(),
    ClaimStatus.CANCELLED: set(),
}
ATTEMPT_TRANSITIONS: dict[AttemptStatus, set[AttemptStatus]] = {
    AttemptStatus.PENDING: {AttemptStatus.IN_PROGRESS, AttemptStatus.CANCELLED},
    AttemptStatus.IN_PROGRESS: {
        AttemptStatus.COMPLETED,
        AttemptStatus.FAILED,
        AttemptStatus.DISCONNECTED,
        AttemptStatus.CANCELLED,
    },
    AttemptStatus.COMPLETED: set(),
    AttemptStatus.FAILED: set(),
    AttemptStatus.DISCONNECTED: set(),
    AttemptStatus.CANCELLED: set(),
}


def transition_allowed(current: ClaimStatus, target: ClaimStatus) -> None:
    if target not in CLAIM_TRANSITIONS[current]:
        raise ConflictError("claim_invalid_transition", "Claim transition is not allowed")


def attempt_transition_allowed(current: AttemptStatus, target: AttemptStatus) -> None:
    if target not in ATTEMPT_TRANSITIONS[current]:
        raise ConflictError("claim_attempt_invalid_transition", "Attempt transition is not allowed")
