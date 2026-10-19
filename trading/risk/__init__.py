"""Trading risk package.

Phase 11 exposes deterministic contracts and risk controls only. Broker
execution remains outside this package.
"""

from .aggregate_audit import (
    AggregateAuditResult,
    audit_aggregate_portfolio_invariants,
)
from .contracts import (
    RiskAction,
    RiskCheck,
    RiskPositionContext,
    RiskTransitionSizing,
    RiskPositionTransition,
    RiskReasonCode,
)
from .engine import (
    RiskAssessment,
    RiskConfig,
    RiskEngine,
    RiskInput,
    make_resized_candidate_risk_config,
)
from .gate import RiskDecision, RiskDecisionStatus, evaluate_strategy_risk
from .kill_switch import KillSwitchState
from .news_risk_contracts import (
    CoverageStatus,
    DataFreshnessStatus,
    NewsRiskAssessment,
    NewsRiskGateStatus,
    NewsRiskLevel,
    NewsRiskReasonCode,
    compute_assessment_id,
)
from .news_risk_gate import NewsRiskGate
from .news_risk_policy import NewsRiskPolicyConfig, NewsRiskPolicyEngine
from .news_risk_store import JsonlNewsRiskStore
from .pipeline import evaluate_strategy_candidate_risk
from .position_sizing import PositionSizingResult, calculate_position_size
from .stop_loss import validate_stop
from .target import build_target

__all__ = [
    "AggregateAuditResult",
    "CoverageStatus",
    "DataFreshnessStatus",
    "JsonlNewsRiskStore",
    "KillSwitchState",
    "NewsRiskAssessment",
    "NewsRiskGate",
    "NewsRiskGateStatus",
    "NewsRiskLevel",
    "NewsRiskPolicyConfig",
    "NewsRiskPolicyEngine",
    "NewsRiskReasonCode",
    "PositionSizingResult",
    "RiskAction",
    "RiskAssessment",
    "RiskCheck",
    "RiskConfig",
    "RiskDecision",
    "RiskDecisionStatus",
    "RiskEngine",
    "RiskInput",
    "RiskPositionContext",
    "RiskTransitionSizing",
    "RiskPositionTransition",
    "RiskReasonCode",
    "audit_aggregate_portfolio_invariants",
    "build_target",
    "calculate_position_size",
    "compute_assessment_id",
    "evaluate_strategy_candidate_risk",
    "evaluate_strategy_risk",
    "make_resized_candidate_risk_config",
    "validate_stop",
]
