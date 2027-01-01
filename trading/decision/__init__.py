"""Canonical Decision Module for STOCK_BOT."""

from trading.decision.canonical_pipeline import (
    CanonicalTradeDecision,
    evaluate_canonical_decision,
)
from trading.decision.contracts import (
    CanonicalDecisionRecord,
    DecisionGateName,
    DecisionStatus,
    EligibilityStatus,
    GateResult,
    compute_decision_id,
)
from trading.decision.store import JsonlDecisionStore

__all__ = [
    "CanonicalTradeDecision",
    "evaluate_canonical_decision",
    "CanonicalDecisionRecord",
    "DecisionGateName",
    "DecisionStatus",
    "EligibilityStatus",
    "GateResult",
    "compute_decision_id",
    "JsonlDecisionStore",
]

