"""Data contracts for the Signal Quality Validation Engine.

Defines immutable, typed schemas for:
- Prediction performance (Accuracy, Balanced Accuracy, Precision, Recall, F1, Log Loss, Brier)
- Probability calibration (ECE, Reliability Diagram Bins, Brier Score, Realized vs Predicted Confidence)
- Trading signal quality (Signal frequency, False Long/Short, Missed Opportunities, MAE, MFE, Stop/Target hit rates)
- Market regime performance (9 standard regimes, regime recommendations)
- Realistic paper performance (Indian statutory frictions, Slippage, Net Returns, Drawdown, Profit Factor)
- Robustness, Overfitting, and Data Leakage Audit (Timestamp alignment, Temporal Partitions, P4 Holdout Guard)
- Signal Quality Scorecard (Deterministic 8-factor scorecard with evidence-backed thresholds)

Strict Governance Invariants:
- Never presents hypothetical backtest results as live trading execution.
- Evaluates statistical predictive edge and execution frictions; NOT a live trading authorization.
- P4_FINAL_OUT_OF_SAMPLE_HOLDOUT remains SEALED_PRISTINE.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import math
from typing import Any, Mapping, Sequence


class DatasetProvenance(str, Enum):
    """Explicit provenance of evaluation dataset."""

    HISTORICAL_BACKTEST = "HISTORICAL_BACKTEST"
    OUT_OF_SAMPLE_VALIDATION = "OUT_OF_SAMPLE_VALIDATION"
    PAPER_TRADING = "PAPER_TRADING"
    LIVE_OBSERVATION = "LIVE_OBSERVATION"


class CalibrationStatus(str, Enum):
    """Statistical calibration health classification."""

    CALIBRATED = "CALIBRATED"                          # ECE < 0.08
    SLIGHTLY_MISCALIBRATED = "SLIGHTLY_MISCALIBRATED"  # 0.08 <= ECE < 0.15
    SEVERELY_MISCALIBRATED = "SEVERELY_MISCALIBRATED"  # ECE >= 0.15
    INSUFFICIENT_SAMPLE = "INSUFFICIENT_SAMPLE"        # N < 30


class ScorecardGrade(str, Enum):
    """Evidence-backed signal quality scorecard grade."""

    EXCELLENT = "EXCELLENT"                      # Score >= 85
    GOOD = "GOOD"                                # 70 <= Score < 85
    MODERATE = "MODERATE"                        # 55 <= Score < 70
    WEAK = "WEAK"                                # Score < 55
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"  # Insufficient sample


class RegimeRecommendation(str, Enum):
    """Actionable regime-level strategy guidance."""

    RECOMMENDED = "RECOMMENDED"          # Positive net expectancy & favorable win rate
    NEUTRAL = "NEUTRAL"                  # Marginal edge, standard sizing
    RESTRICTED_AVOID = "RESTRICTED_AVOID"  # Negative expectancy, high false signal rate


@dataclass(frozen=True, slots=True)
class ClassPerformance:
    """Per-class classification metrics."""

    label: str
    precision: float
    recall: float
    f1_score: float
    support: int
    false_positives: int
    false_negatives: int
    true_positives: int

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class PredictionPerformanceMetrics:
    """Phase 2: Comprehensive classification and predictive metrics."""

    sample_size: int
    accuracy: float
    balanced_accuracy: float
    macro_precision: float
    macro_recall: float
    macro_f1: float
    log_loss: float
    brier_score: float
    confusion_matrix: list[list[int]]  # 3x3: [LONG_SUCCESS, NO_EDGE, SHORT_SUCCESS]
    classes: list[str]
    per_class: dict[str, ClassPerformance]

    def as_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["per_class"] = {k: v.as_dict() if hasattr(v, "as_dict") else v for k, v in self.per_class.items()}
        return d


@dataclass(frozen=True, slots=True)
class ReliabilityBin:
    """One quantile/uniform bin in a reliability diagram."""

    bin_index: int
    bin_lower: float
    bin_upper: float
    mean_predicted_confidence: float
    observed_accuracy: float
    count: int
    calibration_gap: float  # observed_accuracy - mean_predicted_confidence

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class ProbabilityCalibrationReport:
    """Phase 3: Probability calibration audit."""

    sample_size: int
    brier_score: float
    log_loss: float
    expected_calibration_error: float  # ECE (0.0 to 1.0)
    max_calibration_error: float       # MCE
    calibration_status: CalibrationStatus
    confidence_70_accuracy: float | None  # Observed accuracy when predicted confidence in [0.65, 0.75]
    confidence_70_sample_size: int
    reliability_bins: list[ReliabilityBin]
    calibration_assessment: str

    def as_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["calibration_status"] = self.calibration_status.value
        d["reliability_bins"] = [b.as_dict() if hasattr(b, "as_dict") else b for b in self.reliability_bins]
        return d


@dataclass(frozen=True, slots=True)
class ExcursionMetrics:
    """Maximum Adverse Excursion (MAE) and Maximum Favorable Excursion (MFE)."""

    mae_mean_bps: float
    mae_median_bps: float
    mae_p95_bps: float
    mfe_mean_bps: float
    mfe_median_bps: float
    mfe_p95_bps: float
    mfe_to_mae_ratio: float  # MFE / (MAE + 1e-6)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class TradingSignalQualityReport:
    """Phase 4: Trading signal quality and execution dynamics."""

    total_bars_evaluated: int
    total_signals_generated: int
    signal_frequency_per_day: float
    signal_counts: dict[str, int]  # {"LONG": int, "SHORT": int, "NO_TRADE": int}
    false_long_signals: int
    false_long_rate: float         # False LONGs / Total LONGs
    false_short_signals: int
    false_short_rate: float        # False SHORTs / Total SHORTs
    missed_opportunities: int
    missed_opportunity_rate: float # Missed / Total NO_TRADEs
    signal_precision: float        # True Signals / Total Signals
    entry_delay_seconds: float
    excursion: ExcursionMetrics
    stop_loss_hit_count: int
    stop_loss_hit_rate: float
    target_1_hit_rate: float
    target_2_hit_rate: float
    target_3_hit_rate: float
    time_to_target_bars: float
    time_to_stop_bars: float
    signal_expiration_rate: float  # Exited on time/session boundary
    average_holding_period_minutes: float

    def as_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["excursion"] = self.excursion.as_dict()
        return d


@dataclass(frozen=True, slots=True)
class RegimePerformanceSummary:
    """Performance metrics segmented by one specific market regime."""

    regime_name: str
    sample_size: int
    signal_count: int
    prediction_accuracy: float
    win_rate: float
    gross_pnl: float
    net_pnl: float
    profit_factor: float | None
    expectancy_per_trade: float
    max_drawdown_pct: float
    recommendation: RegimeRecommendation
    rationale: str

    def as_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["recommendation"] = self.recommendation.value
        return d


@dataclass(frozen=True, slots=True)
class MarketRegimeReport:
    """Phase 5: Regime-segmented signal performance."""

    regimes: dict[str, RegimePerformanceSummary]
    best_performing_regimes: list[str]
    worst_performing_regimes: list[str]
    recommended_active_regimes: list[str]
    avoid_regimes: list[str]

    def as_dict(self) -> dict[str, Any]:
        return {
            "regimes": {k: v.as_dict() for k, v in self.regimes.items()},
            "best_performing_regimes": list(self.best_performing_regimes),
            "worst_performing_regimes": list(self.worst_performing_regimes),
            "recommended_active_regimes": list(self.recommended_active_regimes),
            "avoid_regimes": list(self.avoid_regimes),
        }


@dataclass(frozen=True, slots=True)
class IndianTransactionCostBreakdown:
    """Detailed statutory and execution cost breakdown for Indian equity cash intraday."""

    turnover: float
    brokerage: float              # 0.03% or ₹20/order max
    stt: float                    # 0.025% on sell side
    exchange_txn_charge: float    # NSE 0.00297%
    gst: float                    # 18% on (brokerage + exchange + sebi)
    sebi_charges: float           # ₹10 per crore (0.0001%)
    stamp_duty: float             # 0.003% on buy side
    slippage: float               # Execution price impact
    total_statutory_fees: float   # Brokerage + STT + Exch + GST + SEBI + Stamp
    total_friction: float         # Fees + Slippage
    effective_round_trip_bps: float

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class FrictionSensitivityScenario:
    """Performance outcome under a specific friction scenario."""

    scenario_id: str
    label: str
    fee_bps: float
    slippage_bps: float
    total_round_trip_bps: float
    net_pnl: float
    profit_factor: float | None
    expectancy: float
    is_profitable: bool

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class PaperPerformanceReport:
    """Phase 6: Realistic paper performance with explicit Indian frictions."""

    trade_count: int
    winning_trades: int
    losing_trades: int
    win_rate: float
    gross_pnl: float
    net_pnl: float
    cost_breakdown: IndianTransactionCostBreakdown
    average_win: float
    average_loss: float
    profit_factor: float
    expectancy: float
    max_drawdown_amount: float
    max_drawdown_pct: float
    sharpe_ratio: float
    sortino_ratio: float
    exposure_minutes: float
    turnover: float
    friction_sensitivity: list[FrictionSensitivityScenario]

    def as_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["cost_breakdown"] = self.cost_breakdown.as_dict()
        d["friction_sensitivity"] = [s.as_dict() for s in self.friction_sensitivity]
        return d


@dataclass(frozen=True, slots=True)
class RobustnessLeakageAudit:
    """Phase 7: Lookahead bias, label leakage, and temporal validation audit."""

    lookahead_bias_detected: bool
    data_leakage_detected: bool
    label_leakage_detected: bool
    feature_timestamp_alignment_verified: bool
    train_val_separation_verified: bool
    partition_4_sealed_verified: bool
    sealed_holdout_status: str
    survivorship_bias_mitigated: bool
    duplicate_observations_count: int
    temporal_partitions_evaluated: list[str]
    performance_degradation_detected: bool
    robustness_assessment: str
    audit_notes: list[str]

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class ScorecardFactor:
    """One individual component of the Signal Quality Scorecard."""

    name: str
    score: float       # 0.0 to 100.0
    weight: float      # Sum of weights = 1.0
    grade: ScorecardGrade
    rationale: str

    def as_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["grade"] = self.grade.value
        return d


@dataclass(frozen=True, slots=True)
class SignalQualityScorecard:
    """Phase 8: Multi-factor Signal Quality Scorecard."""

    composite_score: float  # 0.0 to 100.0
    composite_grade: ScorecardGrade
    statistical_sample_size: int
    sample_size_sufficient: bool  # N >= 30
    factors: dict[str, ScorecardFactor]
    summary_verdict: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "composite_score": self.composite_score,
            "composite_grade": self.composite_grade.value,
            "statistical_sample_size": self.statistical_sample_size,
            "sample_size_sufficient": self.sample_size_sufficient,
            "factors": {k: v.as_dict() for k, v in self.factors.items()},
            "summary_verdict": self.summary_verdict,
        }


@dataclass(frozen=True, slots=True)
class SignalQualityEvaluationResult:
    """Comprehensive composite result of the Signal Quality Validation Engine."""

    evaluation_id: str
    timestamp: str
    symbol: str
    timeframe: str
    model_version: str
    dataset_provenance: DatasetProvenance
    evaluation_window: dict[str, str]
    prediction_performance: PredictionPerformanceMetrics
    probability_calibration: ProbabilityCalibrationReport
    trading_signal_quality: TradingSignalQualityReport
    market_regimes: MarketRegimeReport
    paper_performance: PaperPerformanceReport
    robustness_audit: RobustnessLeakageAudit
    scorecard: SignalQualityScorecard
    disclaimer: str = (
        "DECISION SUPPORT & EMPIRICAL VALIDATION ONLY. High model confidence or favorable "
        "backtest metrics represent historical pattern probability, not guaranteed profitability. "
        "Broker order execution remains strictly locked (STOCK_BOT_LIVE_BROKER_ENABLED=false)."
    )

    def as_dict(self) -> dict[str, Any]:
        return {
            "evaluation_id": self.evaluation_id,
            "timestamp": self.timestamp,
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "model_version": self.model_version,
            "dataset_provenance": self.dataset_provenance.value,
            "evaluation_window": dict(self.evaluation_window),
            "prediction_performance": self.prediction_performance.as_dict(),
            "probability_calibration": self.probability_calibration.as_dict(),
            "trading_signal_quality": self.trading_signal_quality.as_dict(),
            "market_regimes": self.market_regimes.as_dict(),
            "paper_performance": self.paper_performance.as_dict(),
            "robustness_audit": self.robustness_audit.as_dict(),
            "scorecard": self.scorecard.as_dict(),
            "disclaimer": self.disclaimer,
        }
