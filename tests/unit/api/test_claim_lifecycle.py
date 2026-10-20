"""Business invariants independent of the implementation's transition table."""

import pytest

from xymphony_api.claims.contracts import AttemptStatus, ClaimStatus
from xymphony_api.claims.lifecycle import (
    attempt_transition_allowed,
    transition_allowed,
)
from xymphony_api.errors import ConflictError


@pytest.mark.parametrize("current", [ClaimStatus.COMPLETED, ClaimStatus.CANCELLED])
@pytest.mark.parametrize("target", list(ClaimStatus))
def test_terminal_claims_cannot_be_reactivated(current, target):
    with pytest.raises(ConflictError):
        transition_allowed(current, target)


@pytest.mark.parametrize(
    "current",
    [
        AttemptStatus.COMPLETED,
        AttemptStatus.CANCELLED,
        AttemptStatus.FAILED,
        AttemptStatus.DISCONNECTED,
    ],
)
def test_failed_finished_attempts_need_a_new_attempt(current):
    with pytest.raises(ConflictError):
        attempt_transition_allowed(current, AttemptStatus.IN_PROGRESS)


def test_intake_and_review_have_explicit_intermediate_states():
    transition_allowed(ClaimStatus.REGISTERED, ClaimStatus.IN_PROGRESS)
    transition_allowed(ClaimStatus.IN_PROGRESS, ClaimStatus.AWAITING_DOCUMENTS)
    transition_allowed(ClaimStatus.AWAITING_DOCUMENTS, ClaimStatus.READY_FOR_REVIEW)
    transition_allowed(ClaimStatus.READY_FOR_REVIEW, ClaimStatus.COMPLETED)
    transition_allowed(ClaimStatus.READY_FOR_REVIEW, ClaimStatus.IN_PROGRESS)
    with pytest.raises(ConflictError):
        transition_allowed(ClaimStatus.REGISTERED, ClaimStatus.COMPLETED)
    with pytest.raises(ConflictError):
        attempt_transition_allowed(AttemptStatus.PENDING, AttemptStatus.COMPLETED)
