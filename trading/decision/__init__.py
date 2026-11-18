"""Canonical Decision Module for STOCK_BOT."""

from trading.decision.canonical_pipeline import (
    CanonicalTradeDecision,
    evaluate_canonical_decision,
)

__all__ = [
    "CanonicalTradeDecision",
    "evaluate_canonical_decision",
]
