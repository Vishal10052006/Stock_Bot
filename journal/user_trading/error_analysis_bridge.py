"""Error Analysis and Root-Cause Investigation Bridge for User Trades.

Bridges user-executed stop-loss hits or trade losses to the existing
TradeLossDiagnoser in analysis/outcome_diagnostics.py, formulating controlled
improvement hypotheses without modifying production baselines without approval.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import logging
from typing import Any, Mapping

from analysis.outcome_diagnostics import (
    DiagnosticClassification,
    TradeDiagnosisResult,
    TradeLossDiagnoser,
)
from journal.models import TradeDecisionRecord, TradeJournalRecord
from journal.user_trading.models import UserTradeRecord
from trading.recommendation.models import RecommendationRecord

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ErrorInvestigationReport:
    """Comprehensive, evidence-based root cause investigation for a trade failure."""

    trade_id: str
    symbol: str
    direction: str
    recommendation_id: str | None
    investigation_timestamp: str
    classification: str
    is_defect: bool
    confidence: float
    finding_summary: str
    decision_market_context: Mapping[str, Any]
    observed_failure: Mapping[str, Any]
    supporting_evidence: tuple[str, ...]
    proposed_improvement: str
    required_validation: tuple[str, ...]
    candidate_hypothesis_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class UserTradeErrorInvestigator:
    """Investigates user trade stop-loss hits and adverse outcomes."""

    def __init__(self) -> None:
        self.diagnoser = TradeLossDiagnoser()

    def investigate_trade_loss(
        self,
        trade: UserTradeRecord,
        recommendation: RecommendationRecord | None = None,
        market_context_at_decision: Mapping[str, Any] | None = None,
        market_context_post_entry: Mapping[str, Any] | None = None,
    ) -> ErrorInvestigationReport:
        """Perform comprehensive root-cause analysis on a trade that hit SL or took a loss."""
        now = datetime.now(timezone.utc)
        now_iso = now.isoformat()

        # Parse timestamps safely
        try:
            entry_dt = datetime.fromisoformat(trade.entry_timestamp)
        except Exception:
            entry_dt = now

        try:
            exit_dt = datetime.fromisoformat(trade.exit_timestamp or trade.entry_timestamp)
        except Exception:
            exit_dt = now

        holding_mins = max(1.0, (exit_dt - entry_dt).total_seconds() / 60.0)

        # Estimate MAE / MFE
        exit_p = trade.actual_exit_price or trade.actual_entry_price
        diff = exit_p - trade.actual_entry_price
        if trade.direction.upper() == "BUY":
            mae = min(0.0, diff)
            mfe = max(0.0, diff)
        else:
            mae = min(0.0, -diff)
            mfe = max(0.0, -diff)

        # Build TradeDecisionRecord
        regime = recommendation.market_regime if recommendation else "UNKNOWN"
        prob = recommendation.directional_probability if recommendation else 0.50
        strat_ver = recommendation.strategy_version if recommendation else "v1.0"
        model_ver = recommendation.model_version if recommendation else "v1.0"

        # Direction normalization for TradeDecisionRecord
        dir_norm = "LONG" if trade.direction.upper() in ("BUY", "LONG") else "SHORT"

        decision_rec = TradeDecisionRecord(
            trade_id=trade.trade_id,
            timestamp=entry_dt,
            symbol=trade.symbol,
            direction=dir_norm,
            market_regime=regime,
            features={"mae": mae, "mfe": mfe, "holding_mins": holding_mins, **(market_context_at_decision or {})},
            model_version=model_ver,
            probability=prob,
            entry=trade.actual_entry_price,
            stop=trade.actual_stop_loss or (recommendation.stop_loss_price if recommendation else trade.actual_entry_price * 0.99),
            target=trade.actual_target or (recommendation.target_1 if recommendation else trade.actual_entry_price * 1.02),
            position_size=trade.quantity,
            failure_reason="STOP_LOSS_HIT" if trade.net_pnl < 0 else None,
            strategy_version=strat_ver,
        )

        # Build TradeJournalRecord
        journal_rec = TradeJournalRecord(
            journal_id=f"JRN-{trade.trade_id}",
            symbol=trade.symbol,
            direction=trade.direction,
            entry_time=entry_dt,
            exit_time=exit_dt,
            entry_price=trade.actual_entry_price,
            exit_price=exit_p,
            quantity=trade.quantity,
            gross_pnl=trade.gross_pnl,
            fees=trade.charges,
            slippage_cost=0.0,
            net_pnl=trade.net_pnl,
            holding_minutes=holding_mins,
            mae=mae,
            mfe=mfe,
            trade_id=trade.trade_id,
        )

        # Diagnose using verified engine
        diag: TradeDiagnosisResult = self.diagnoser.diagnose(decision_rec, journal_rec)

        candidate_hyp_id = None
        if diag.is_defect:
            candidate_hyp_id = f"HYP-INVESTIGATE-{trade.symbol}-{trade.trade_id}"

        return ErrorInvestigationReport(
            trade_id=trade.trade_id,
            symbol=trade.symbol,
            direction=trade.direction,
            recommendation_id=trade.recommendation_id or (recommendation.recommendation_id if recommendation else None),
            investigation_timestamp=now_iso,
            classification=diag.classification.value,
            is_defect=diag.is_defect,
            confidence=diag.confidence_score,
            finding_summary=diag.root_cause_hypothesis,
            decision_market_context={
                "regime": regime,
                "model_prob": prob,
                "strategy": strat_ver,
                **(market_context_at_decision or {}),
            },
            observed_failure={
                "actual_entry": trade.actual_entry_price,
                "actual_exit": exit_p,
                "net_pnl": trade.net_pnl,
                "mae": round(mae, 2),
                "mfe": round(mfe, 2),
                "holding_minutes": round(holding_mins, 1),
                **(market_context_post_entry or {}),
            },
            supporting_evidence=tuple(diag.supporting_evidence),
            proposed_improvement=diag.suggested_improvement,
            required_validation=tuple(diag.validation_requirements),
            candidate_hypothesis_id=candidate_hyp_id,
        )
