"""Canonical decision pipeline subsystem for STOCK_BOT Module M4."""

from trading.decision.contracts import (
    CanonicalDecisionRecord,
    DecisionGateName,
    DecisionStatus,
    EligibilityStatus,
    GateResult,
    compute_decision_id,
)
from trading.decision.pipeline import DecisionPipeline
from trading.decision.reconciliation import DecisionReconciler
from trading.decision.store import JsonlDecisionStore

__all__ = [
    "CanonicalDecisionRecord",
    "DecisionGateName",
    "DecisionPipeline",
    "DecisionReconciler",
    "DecisionStatus",
    "EligibilityStatus",
    "GateResult",
    "JsonlDecisionStore",
    "compute_decision_id",
]
