"""Strategy Hypothesis Builder Subsystem (Roadmap Module C02)."""

from .backtest_bridge import HypothesisBacktestBridge
from .builder import DEFAULT_FALSIFICATION_CRITERIA, StrategyHypothesisBuilder
from .models import (
    EvidenceReference,
    FalsificationCriterion,
    HypothesisEvaluationResult,
    HypothesisRevision,
    HypothesisStatus,
    RuleCondition,
    StrategyHypothesis,
)
from .store import DEFAULT_HYPOTHESIS_STORE_PATH, HypothesisStore
from .validator import HypothesisValidator, validate_hypothesis

__all__ = [
    "DEFAULT_FALSIFICATION_CRITERIA",
    "DEFAULT_HYPOTHESIS_STORE_PATH",
    "EvidenceReference",
    "FalsificationCriterion",
    "HypothesisBacktestBridge",
    "HypothesisEvaluationResult",
    "HypothesisRevision",
    "HypothesisStatus",
    "HypothesisStore",
    "HypothesisValidator",
    "RuleCondition",
    "StrategyHypothesis",
    "StrategyHypothesisBuilder",
    "validate_hypothesis",
]
