"""Trading risk package (Phase 6 consolidated: delegates runtime gating to PreTradeRMS).

Phase 11 exposes deterministic contracts and risk controls only. The single
authoritative runtime Risk Engine is ``engine.rms.PreTradeRMS``; this package
keeps legacy backtest/research adapters intact and bridges ``PreTradeRMS``
without breaking existing imports. Broker execution remains outside this package.
"""

from engine.rms import PortfolioRiskState, PreTradeRMS, RMSConfig

from .contracts import (
    RiskAction,
    RiskCheck,
    RiskPositionContext,
    RiskTransitionSizing,
    RiskPositionTransition,
    RiskReasonCode,
)
from .daily_limits import (
    DailyRiskState,
    daily_loss_limit_reached,
)
from .drawdown import (
    DrawdownResult,
    InvalidEquityError,
    calculate_cash_drawdown,
    calculate_compounded_drawdown,
    calculate_equity_drawdown,
)
from .engine import (
    RiskAssessment,
    RiskConfig,
    RiskEngine,
    RiskInput,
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
    "CoverageStatus",
    "DailyRiskState",
    "DataFreshnessStatus",
    "DrawdownResult",
    "InvalidEquityError",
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
    "PortfolioRiskState",
    "PreTradeRMS",
    "RMSConfig",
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
    "build_target",
    "calculate_cash_drawdown",
    "calculate_compounded_drawdown",
    "calculate_equity_drawdown",
    "calculate_position_size",
    "compute_assessment_id",
    "evaluate_strategy_candidate_risk",
    "evaluate_strategy_risk",
    "validate_stop",
]
