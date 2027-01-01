"""Phase 19 candidate lifecycle state machine and transition governance.

Enforces:
    RESEARCH → CANDIDATE → VALIDATING → PAPER → PROMOTION_REVIEW → APPROVED / REJECTED

Terminal states (REJECTED, BLOCKED, ROLLED_BACK) cannot transition to active states.
Zero broker order execution authority.
"""

from __future__ import annotations

from typing import Mapping

from .models import CandidateImprovementProposal, CandidateStatus


_ALLOWED_LIFECYCLE_TRANSITIONS: dict[CandidateStatus, frozenset[CandidateStatus]] = {
    CandidateStatus.RESEARCH: frozenset({
        CandidateStatus.CANDIDATE,
        CandidateStatus.PROPOSED,
        CandidateStatus.REJECTED,
        CandidateStatus.BLOCKED,
    }),
    CandidateStatus.PROPOSED: frozenset({
        CandidateStatus.EVALUATING,
        CandidateStatus.VALIDATING,
        CandidateStatus.VALIDATED,
        CandidateStatus.ELIGIBLE_FOR_REVIEW,
        CandidateStatus.PENDING_APPROVAL,
        CandidateStatus.PROMOTION_REVIEW,
        CandidateStatus.REJECTED,
        CandidateStatus.BLOCKED,
    }),
    CandidateStatus.CANDIDATE: frozenset({
        CandidateStatus.VALIDATING,
        CandidateStatus.EVALUATING,
        CandidateStatus.PAPER,
        CandidateStatus.PROMOTION_REVIEW,
        CandidateStatus.ELIGIBLE_FOR_REVIEW,
        CandidateStatus.REJECTED,
        CandidateStatus.BLOCKED,
    }),
    CandidateStatus.EVALUATING: frozenset({
        CandidateStatus.VALIDATED,
        CandidateStatus.ELIGIBLE_FOR_REVIEW,
        CandidateStatus.PROMOTION_REVIEW,
        CandidateStatus.PENDING_APPROVAL,
        CandidateStatus.PAPER,
        CandidateStatus.REJECTED,
        CandidateStatus.BLOCKED,
    }),
    CandidateStatus.VALIDATING: frozenset({
        CandidateStatus.VALIDATED,
        CandidateStatus.PAPER,
        CandidateStatus.PROMOTION_REVIEW,
        CandidateStatus.ELIGIBLE_FOR_REVIEW,
        CandidateStatus.REJECTED,
        CandidateStatus.BLOCKED,
    }),
    CandidateStatus.VALIDATED: frozenset({
        CandidateStatus.PAPER,
        CandidateStatus.PROMOTION_REVIEW,
        CandidateStatus.ELIGIBLE_FOR_REVIEW,
        CandidateStatus.PENDING_APPROVAL,
        CandidateStatus.REJECTED,
        CandidateStatus.BLOCKED,
    }),
    CandidateStatus.PAPER: frozenset({
        CandidateStatus.PROMOTION_REVIEW,
        CandidateStatus.PENDING_APPROVAL,
        CandidateStatus.ELIGIBLE_FOR_REVIEW,
        CandidateStatus.REJECTED,
        CandidateStatus.BLOCKED,
    }),
    CandidateStatus.ELIGIBLE_FOR_REVIEW: frozenset({
        CandidateStatus.PENDING_APPROVAL,
        CandidateStatus.APPROVED_FOR_CONTROLLED_RELEASE,
        CandidateStatus.APPROVED,
        CandidateStatus.RELEASED,
        CandidateStatus.REJECTED,
        CandidateStatus.BLOCKED,
    }),
    CandidateStatus.PROMOTION_REVIEW: frozenset({
        CandidateStatus.APPROVED,
        CandidateStatus.APPROVED_FOR_CONTROLLED_RELEASE,
        CandidateStatus.RELEASED,
        CandidateStatus.REJECTED,
        CandidateStatus.BLOCKED,
    }),
    CandidateStatus.PENDING_APPROVAL: frozenset({
        CandidateStatus.APPROVED_FOR_CONTROLLED_RELEASE,
        CandidateStatus.APPROVED,
        CandidateStatus.REJECTED,
        CandidateStatus.BLOCKED,
    }),
    CandidateStatus.APPROVED_FOR_CONTROLLED_RELEASE: frozenset({
        CandidateStatus.RELEASED,
        CandidateStatus.ROLLED_BACK,
    }),
    CandidateStatus.APPROVED: frozenset({
        CandidateStatus.RELEASED,
        CandidateStatus.APPROVED_FOR_CONTROLLED_RELEASE,
        CandidateStatus.ROLLED_BACK,
    }),
    CandidateStatus.RELEASED: frozenset({
        CandidateStatus.ROLLED_BACK,
    }),
    CandidateStatus.REJECTED: frozenset(),
    CandidateStatus.BLOCKED: frozenset(),
    CandidateStatus.ROLLED_BACK: frozenset(),
}


def can_transition(current: CandidateStatus, target: CandidateStatus) -> bool:
    """Return True if transition from current to target status is valid."""
    if current == target:
        return True
    allowed = _ALLOWED_LIFECYCLE_TRANSITIONS.get(current, frozenset())
    return target in allowed


def validate_lifecycle_transition(current: CandidateStatus, target: CandidateStatus) -> None:
    """Validate lifecycle transition, raising ValueError if invalid."""
    if not can_transition(current, target):
        raise ValueError(
            f"Illegal candidate lifecycle transition from '{current.value}' to '{target.value}'."
        )


def transition_candidate(
    candidate: CandidateImprovementProposal,
    target: CandidateStatus,
    *,
    rejection_reasons: tuple[str, ...] | None = None,
    validation_fingerprints: tuple[str, ...] | None = None,
) -> CandidateImprovementProposal:
    """Validate and transition an immutable candidate proposal to a new lifecycle state."""
    validate_lifecycle_transition(candidate.status, target)
    from .champion_controller import assert_live_broker_locked
    assert_live_broker_locked()
    return candidate.with_status(
        target,
        rejection_reasons=rejection_reasons,
        validation_fingerprints=validation_fingerprints,
    )


__all__ = [
    "can_transition",
    "transition_candidate",
    "validate_lifecycle_transition",
]
