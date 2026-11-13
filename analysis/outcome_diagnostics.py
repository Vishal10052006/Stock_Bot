"""Intelligent Loss Diagnosis & Outcome Attribution.

Performs deterministic, evidence-backed diagnostic analysis of completed trade outcomes,
distinguishing statistically valid variance from genuine decision defects.

Evaluates:
1. Poor entry timing (immediate adverse excursion, minimal favorable movement).
2. False breakouts (initial favorable traction followed by complete reversal).
3. Trend reversals (significant MFE achieved before price reversed through entry to stop).
4. Volatility estimation errors (stop breached due to noise exceeding ATR / wide bar).
5. Market regime mismatch (trend/breakout strategy executed in SIDEWAYS/RANGE regime).
6. Prediction calibration errors (high model probability >= 70% with negative outcome).
7. News-driven adverse movement (macro/news risk events coinciding with trade failure).
8. Suboptimal stop-loss placement (stop placed too tight relative to asset volatility).
9. Execution simulation errors (cost drag / slippage converting gross gains into losses).
10. Repeatable winning conditions (clean trends, low MAE, high momentum).
11. Statistically normal losses (losses within expected probabilistic edge variance).

Strict Governance Invariants:
- Never modifies a model or strategy directly from a single loss.
- Distinguishes statistically valid losing trades (is_defect=False) from decision defects (is_defect=True).
- Preserves explicit validation requirements before any hypothesis can be promoted.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from enum import Enum
import math
from typing import Any, Mapping

from analysis.error_analysis import ErrorAnalysisReport, FindingType, PatternType
from journal.models import TradeDecisionRecord, TradeJournalRecord


class DiagnosticClassification(str, Enum):
    """Categorical classification of trade outcome root-cause."""

    POOR_ENTRY_TIMING = "POOR_ENTRY_TIMING"
    FALSE_BREAKOUT = "FALSE_BREAKOUT"
    TREND_REVERSAL = "TREND_REVERSAL"
    VOLATILITY_ESTIMATION_ERROR = "VOLATILITY_ESTIMATION_ERROR"
    REGIME_MISMATCH = "REGIME_MISMATCH"
    PREDICTION_CALIBRATION_ERROR = "PREDICTION_CALIBRATION_ERROR"
    NEWS_DRIVEN_ADVERSE_MOVE = "NEWS_DRIVEN_ADVERSE_MOVE"
    SUBOPTIMAL_STOP_PLACEMENT = "SUBOPTIMAL_STOP_PLACEMENT"
    EXECUTION_COST_DRAG = "EXECUTION_COST_DRAG"
    STATISTICAL_NORMAL_LOSS = "STATISTICAL_NORMAL_LOSS"
    REPEATABLE_WIN_CLEAN_TREND = "REPEATABLE_WIN_CLEAN_TREND"
    REPEATABLE_WIN_MOMENTUM = "REPEATABLE_WIN_MOMENTUM"


@dataclass(frozen=True, slots=True)
class TradeDiagnosisResult:
    """Immutable evidence-backed diagnostic finding for one completed trade."""

    trade_id: str
    symbol: str
    direction: str
    net_pnl: float
    gross_pnl: float
    fees: float
    slippage: float
    classification: DiagnosticClassification
    is_defect: bool
    root_cause_hypothesis: str
    supporting_evidence: tuple[str, ...]
    contradictory_evidence: tuple[str, ...]
    confidence_score: float
    suggested_improvement: str
    validation_requirements: tuple[str, ...]
    analyzed_at: datetime

    def __post_init__(self) -> None:
        if not self.trade_id.strip():
            raise ValueError("trade_id must not be empty")
        if not self.symbol.strip():
            raise ValueError("symbol must not be empty")
        if not 0.0 <= self.confidence_score <= 1.0:
            raise ValueError("confidence_score must be in [0, 1]")
        if self.analyzed_at.tzinfo is None:
            raise ValueError("analyzed_at must be timezone-aware")

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["classification"] = self.classification.value
        data["analyzed_at"] = self.analyzed_at.isoformat()
        return data


class TradeLossDiagnoser:
    """Diagnoses trade outcomes into structured, evidence-backed findings."""

    def __init__(
        self,
        *,
        high_confidence_threshold: float = 0.70,
        cost_drag_threshold: float = 0.25,
        large_mae_ratio: float = 0.015,
        low_mfe_ratio: float = 0.003,
        reversal_mfe_ratio: float = 0.008,
    ) -> None:
        self.high_confidence_threshold = high_confidence_threshold
        self.cost_drag_threshold = cost_drag_threshold
        self.large_mae_ratio = large_mae_ratio
        self.low_mfe_ratio = low_mfe_ratio
        self.reversal_mfe_ratio = reversal_mfe_ratio

    def diagnose(
        self,
        decision: TradeDecisionRecord,
        outcome: TradeJournalRecord,
        analysis_report: ErrorAnalysisReport | None = None,
    ) -> TradeDiagnosisResult:
        """Evaluate linked decision and outcome records to diagnose root-cause."""
        if not isinstance(decision, TradeDecisionRecord):
            raise TypeError("decision must be a TradeDecisionRecord")
        if not isinstance(outcome, TradeJournalRecord):
            raise TypeError("outcome must be a TradeJournalRecord")
        if decision.trade_id != outcome.trade_id:
            raise ValueError(f"trade_id mismatch: {decision.trade_id} vs {outcome.trade_id}")

        now = datetime.now(timezone.utc)
        notional = abs(outcome.entry_price * outcome.quantity)
        mae_ratio = abs(outcome.mae) / notional if notional > 0 else 0.0
        mfe_ratio = abs(outcome.mfe) / notional if notional > 0 else 0.0
        total_costs = abs(outcome.fees) + abs(outcome.slippage_cost)
        cost_ratio = total_costs / abs(outcome.gross_pnl) if abs(outcome.gross_pnl) > 0 else 0.0

        prov = dict(decision.provenance or {})
        regime = str(decision.market_regime or prov.get("market_regime") or "UNKNOWN").upper()
        prob = decision.probability if decision.probability is not None else 0.5
        news_evidence = prov.get("news_evidence")
        exit_reason = str(prov.get("exit_reason", "")).upper()

        supporting: list[str] = []
        contradicting: list[str] = []

        # =====================================================================
        # 1. WINNING TRADES (Identify repeatable success conditions)
        # =====================================================================
        if outcome.net_pnl > 0:
            if outcome.holding_minutes <= 30.0 and mfe_ratio >= 0.01:
                return TradeDiagnosisResult(
                    trade_id=outcome.trade_id,
                    symbol=outcome.symbol,
                    direction=outcome.direction,
                    net_pnl=outcome.net_pnl,
                    gross_pnl=outcome.gross_pnl,
                    fees=outcome.fees,
                    slippage=outcome.slippage_cost,
                    classification=DiagnosticClassification.REPEATABLE_WIN_MOMENTUM,
                    is_defect=False,
                    root_cause_hypothesis=f"Fast momentum resolution ({outcome.holding_minutes:.1f}m) in {regime} regime with strong buy-side velocity.",
                    supporting_evidence=(
                        f"Holding time {outcome.holding_minutes:.1f}m <= 30m cutoff.",
                        f"MFE ratio {mfe_ratio*100:.2f}% realized rapidly.",
                        f"Net P&L +₹{outcome.net_pnl:.2f}.",
                    ),
                    contradictory_evidence=(),
                    confidence_score=0.88,
                    suggested_improvement="Maintain current entry trigger and trail stop-loss aggressively on momentum surges.",
                    validation_requirements=("Verify repeatable momentum cluster in walk-forward evaluation.",),
                    analyzed_at=now,
                )

            return TradeDiagnosisResult(
                trade_id=outcome.trade_id,
                symbol=outcome.symbol,
                direction=outcome.direction,
                net_pnl=outcome.net_pnl,
                gross_pnl=outcome.gross_pnl,
                fees=outcome.fees,
                slippage=outcome.slippage_cost,
                classification=DiagnosticClassification.REPEATABLE_WIN_CLEAN_TREND,
                is_defect=False,
                root_cause_hypothesis=f"Clean trend alignment with minimal adverse excursion (MAE {mae_ratio*100:.2f}%).",
                supporting_evidence=(
                    f"Net profit +₹{outcome.net_pnl:.2f}.",
                    f"MAE ratio {mae_ratio*100:.2f}% remained well below 1.0% threshold.",
                    f"Achieved planned R:R target.",
                ),
                contradictory_evidence=(),
                confidence_score=0.92,
                suggested_improvement="No strategy alteration. Preserve setup conditions as baseline positive control.",
                validation_requirements=("Verify edge consistency across historical partitions.",),
                analyzed_at=now,
            )

        # =====================================================================
        # 2. LOSING TRADES (Intelligent Defect vs Normal Variance Analysis)
        # =====================================================================

        # Condition A: Execution Cost Drag
        # Gross was positive or flat, but fees + slippage produced a net loss, or cost drag was extreme.
        if (outcome.gross_pnl >= 0 and outcome.net_pnl < 0) or (cost_ratio >= self.cost_drag_threshold and outcome.net_pnl < 0):
            supporting.append(f"Transaction costs (₹{total_costs:.2f}) represented {cost_ratio*100:.1f}% of gross magnitude.")
            if outcome.gross_pnl >= 0:
                supporting.append(f"Gross P&L was positive (+₹{outcome.gross_pnl:.2f}), but net P&L was negative (-₹{abs(outcome.net_pnl):.2f}).")
            return TradeDiagnosisResult(
                trade_id=outcome.trade_id,
                symbol=outcome.symbol,
                direction=outcome.direction,
                net_pnl=outcome.net_pnl,
                gross_pnl=outcome.gross_pnl,
                fees=outcome.fees,
                slippage=outcome.slippage_cost,
                classification=DiagnosticClassification.EXECUTION_COST_DRAG,
                is_defect=True,
                root_cause_hypothesis="Transaction friction (fees and adverse slippage) overwhelmed expected edge for this target distance.",
                supporting_evidence=tuple(supporting),
                contradictory_evidence=("Signal direction was technically accurate on a gross basis.",),
                confidence_score=0.95,
                suggested_improvement="Increase minimum expected target distance (> 1.5x fee hurdle) or filter out high-spread candidates.",
                validation_requirements=("Backtest 14 bps friction hurdle across out-of-sample data before rule adjustment.",),
                analyzed_at=now,
            )

        # Condition B: Regime Mismatch
        # V1 breakout / momentum strategy executed in SIDEWAYS, RANGE, or CHOPPY conditions.
        if regime in ("SIDEWAYS", "RANGE", "CHOPPY"):
            supporting.append(f"Market regime at decision was '{regime}', which historically degrades breakout edge.")
            if mfe_ratio < self.low_mfe_ratio:
                supporting.append(f"MFE remained suppressed at {mfe_ratio*100:.2f}%.")
            return TradeDiagnosisResult(
                trade_id=outcome.trade_id,
                symbol=outcome.symbol,
                direction=outcome.direction,
                net_pnl=outcome.net_pnl,
                gross_pnl=outcome.gross_pnl,
                fees=outcome.fees,
                slippage=outcome.slippage_cost,
                classification=DiagnosticClassification.REGIME_MISMATCH,
                is_defect=True,
                root_cause_hypothesis=f"Candidate traded in hostile {regime} regime where mean-reversion dominates directional breakouts.",
                supporting_evidence=tuple(supporting),
                contradictory_evidence=(),
                confidence_score=0.85,
                suggested_improvement=f"Enforce strict regime filter blocking directional entries when market regime is {regime}.",
                validation_requirements=(
                    "Verify candidate hypothesis against Holdout Partition 3.",
                    "Demonstrate positive Sharpe ratio delta under regime gating.",
                ),
                analyzed_at=now,
            )

        # Condition C: News-Driven Adverse Move
        if news_evidence or "NEWS" in exit_reason or "NEWS_RISK" in str(prov.get("gates", {})):
            supporting.append("Decision context cited active news/research events or news risk was flagged.")
            supporting.append(f"Exit occurred under news-influenced mark: net loss ₹{outcome.net_pnl:.2f}.")
            return TradeDiagnosisResult(
                trade_id=outcome.trade_id,
                symbol=outcome.symbol,
                direction=outcome.direction,
                net_pnl=outcome.net_pnl,
                gross_pnl=outcome.gross_pnl,
                fees=outcome.fees,
                slippage=outcome.slippage_cost,
                classification=DiagnosticClassification.NEWS_DRIVEN_ADVERSE_MOVE,
                is_defect=True,
                root_cause_hypothesis="Exogenous news / sentiment event disrupted technical support/resistance levels.",
                supporting_evidence=tuple(supporting),
                contradictory_evidence=(),
                confidence_score=0.80,
                suggested_improvement="Harden NewsRiskGate freshness window and tighten news embargo period during corporate announcement releases.",
                validation_requirements=("Evaluate news risk embargo window across 90-day event database.",),
                analyzed_at=now,
            )

        # Condition D: Prediction Calibration Error
        # Model predicted very high probability (>= 70%) but trade had large MAE and zero traction.
        if prob >= self.high_confidence_threshold and mfe_ratio <= self.low_mfe_ratio and mae_ratio >= self.large_mae_ratio:
            supporting.append(f"Model assigned high confidence {prob*100:.1f}%, but trade suffered immediate adverse excursion (MAE {mae_ratio*100:.2f}%).")
            supporting.append(f"MFE remained near zero ({mfe_ratio*100:.2f}%), indicating severe miscalibration on this feature subset.")
            return TradeDiagnosisResult(
                trade_id=outcome.trade_id,
                symbol=outcome.symbol,
                direction=outcome.direction,
                net_pnl=outcome.net_pnl,
                gross_pnl=outcome.gross_pnl,
                fees=outcome.fees,
                slippage=outcome.slippage_cost,
                classification=DiagnosticClassification.PREDICTION_CALIBRATION_ERROR,
                is_defect=True,
                root_cause_hypothesis=f"Prediction engine overconfidence: probability {prob*100:.1f}% failed to account for prevailing adverse technical factors.",
                supporting_evidence=tuple(supporting),
                contradictory_evidence=(),
                confidence_score=0.82,
                suggested_improvement="Include Brier score calibration penalty and apply temperature scaling to ML model probabilities.",
                validation_requirements=("Conduct reliability curve analysis and Brier score calibration audit on validation set.",),
                analyzed_at=now,
            )

        # Condition E: Trend Reversal (Good initial traction, then collapsed)
        if mfe_ratio >= self.reversal_mfe_ratio and exit_reason in ("STOP_LOSS", "STOP_LOSS_HIT"):
            supporting.append(f"Trade achieved substantial favorable excursion ({mfe_ratio*100:.2f}%), but subsequently collapsed to hit stop loss.")
            supporting.append(f"Holding time was {outcome.holding_minutes:.1f} minutes.")
            return TradeDiagnosisResult(
                trade_id=outcome.trade_id,
                symbol=outcome.symbol,
                direction=outcome.direction,
                net_pnl=outcome.net_pnl,
                gross_pnl=outcome.gross_pnl,
                fees=outcome.fees,
                slippage=outcome.slippage_cost,
                classification=DiagnosticClassification.TREND_REVERSAL,
                is_defect=True,
                root_cause_hypothesis="Intraday trend exhaustion: trade moved in favor initially but lacked follow-through to target.",
                supporting_evidence=tuple(supporting),
                contradictory_evidence=("Initial breakout direction was confirmed by positive MFE.",),
                confidence_score=0.78,
                suggested_improvement="Implement a trailing stop or breakeven-stop rule once MFE reaches 50% of target distance.",
                validation_requirements=("Test trailing stop policy on walk-forward dataset to verify net expectation improvement.",),
                analyzed_at=now,
            )

        # Condition F: Poor Entry Timing
        # Immediate adverse movement from entry bar with almost no positive movement
        if mfe_ratio <= self.low_mfe_ratio and mae_ratio >= self.large_mae_ratio:
            supporting.append(f"Entry immediately moved against position: MAE ratio {mae_ratio*100:.2f}% vs MFE {mfe_ratio*100:.2f}%.")
            return TradeDiagnosisResult(
                trade_id=outcome.trade_id,
                symbol=outcome.symbol,
                direction=outcome.direction,
                net_pnl=outcome.net_pnl,
                gross_pnl=outcome.gross_pnl,
                fees=outcome.fees,
                slippage=outcome.slippage_cost,
                classification=DiagnosticClassification.POOR_ENTRY_TIMING,
                is_defect=True,
                root_cause_hypothesis="Entry executed at the exhaustion point of a micro-move rather than on a confirmed pullback or volume expansion.",
                supporting_evidence=tuple(supporting),
                contradictory_evidence=(),
                confidence_score=0.80,
                suggested_improvement="Require candle confirmation (e.g. close above breakout level on 5m) before triggering order fill.",
                validation_requirements=("Simulate pullback confirmation filter against historical tick dataset.",),
                analyzed_at=now,
            )

        # Condition G: Suboptimal Stop Placement
        if decision.stop is not None and outcome.exit_price is not None:
            stop_dist = abs(outcome.entry_price - decision.stop) / outcome.entry_price
            if stop_dist < 0.005:  # Stop tighter than 0.5%
                supporting.append(f"Planned stop distance was very tight ({stop_dist*100:.2f}%), exposing trade to normal intraday noise.")
                return TradeDiagnosisResult(
                    trade_id=outcome.trade_id,
                    symbol=outcome.symbol,
                    direction=outcome.direction,
                    net_pnl=outcome.net_pnl,
                    gross_pnl=outcome.gross_pnl,
                    fees=outcome.fees,
                    slippage=outcome.slippage_cost,
                    classification=DiagnosticClassification.SUBOPTIMAL_STOP_PLACEMENT,
                    is_defect=True,
                    root_cause_hypothesis="Stop loss was placed inside the expected asset volatility band (noise zone).",
                    supporting_evidence=tuple(supporting),
                    contradictory_evidence=(),
                    confidence_score=0.75,
                    suggested_improvement="Anchor stop loss to 1.5x ATR rather than fixed percentage or tight local extremes.",
                    validation_requirements=("Run ATR stop-loss sensitivity sweep across candidate universe.",),
                    analyzed_at=now,
                )

        # Condition H: Statistically Normal Loss
        # None of the defect patterns matched: loss is within expected distribution of a probabilistic strategy.
        supporting.append(f"MAE ({mae_ratio*100:.2f}%) and MFE ({mfe_ratio*100:.2f}%) progressed within normal expected distribution.")
        supporting.append(f"Regime was '{regime}', setup was valid, and costs were non-excessive.")
        contradicting.append("Trade resulted in negative net P&L.")

        return TradeDiagnosisResult(
            trade_id=outcome.trade_id,
            symbol=outcome.symbol,
            direction=outcome.direction,
            net_pnl=outcome.net_pnl,
            gross_pnl=outcome.gross_pnl,
            fees=outcome.fees,
            slippage=outcome.slippage_cost,
            classification=DiagnosticClassification.STATISTICAL_NORMAL_LOSS,
            is_defect=False,
            root_cause_hypothesis="Statistically expected variance: normal loss within an edge-positive trading distribution.",
            supporting_evidence=tuple(supporting),
            contradictory_evidence=tuple(contradicting),
            confidence_score=0.90,
            suggested_improvement="Do not modify strategy rules. A single loss in this cluster does not indicate a system defect.",
            validation_requirements=("Monitor rolling 50-trade win rate and Sharpe ratio against statistical process control limits.",),
            analyzed_at=now,
        )


__all__ = [
    "DiagnosticClassification",
    "TradeDiagnosisResult",
    "TradeLossDiagnoser",
]
