"""Centralized Metric Definition and Statistical Validation Governance Layer.

Phase 7 Architectural Implementation.
Provides authoritative metadata, mathematical formulas, sample size requirements,
and strict statistical discipline across all 6 monitoring domains.

Statistical Rules:
- Wilson 95% Confidence Intervals are calculated strictly for Binomial Proportions.
- Sequence streaks, run-lengths, continuous latencies, MTTR, and score indices
  must have confidence_interval_95 = None.
- Sample sizes below min_sample_required must report INSUFFICIENT_DATA status
  rather than claiming a PASS.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import math
from typing import Any, Mapping, Sequence


class StatisticalType(str, Enum):
    """Mathematical classification of metric behavior."""

    BINOMIAL_PROPORTION = "BINOMIAL_PROPORTION"
    SEQUENCE_STREAK = "SEQUENCE_STREAK"
    CONTINUOUS_LATENCY = "CONTINUOUS_LATENCY"
    CONTINUOUS_DURATION = "CONTINUOUS_DURATION"
    ERROR_RATE = "ERROR_RATE"
    SCORE_INDEX = "SCORE_INDEX"


class MetricCategory(str, Enum):
    """The 6 authoritative reliability monitoring domains."""

    TRADING_SYSTEM = "TRADING_SYSTEM"
    PREDICTION_RELIABILITY = "PREDICTION_RELIABILITY"
    DATA_QUALITY = "DATA_QUALITY"
    OPERATIONAL_RELIABILITY = "OPERATIONAL_RELIABILITY"
    RISK_AND_SAFETY = "RISK_AND_SAFETY"
    OBSERVATION_QUALIFICATION = "OBSERVATION_QUALIFICATION"


class MetricStatus(str, Enum):
    """Authoritative semantic status across backend and desktop UI."""

    HEALTHY = "HEALTHY"
    WARNING = "WARNING"
    DEGRADED = "DEGRADED"
    FAILED = "FAILED"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
    BLOCKED = "BLOCKED"


def wilson_score_interval(
    successes: int,
    total: int,
    confidence: float = 0.95,
) -> tuple[float, float] | None:
    """Calculate the Wilson score confidence interval with continuity correction.

    Strictly for binomial proportions (independent Bernoulli trials).
    Returns None if total <= 0 or invalid inputs.
    """
    if total <= 0 or successes < 0 or successes > total:
        return None

    z = 1.959963984540054  # 95% two-tailed standard normal quantile
    p = successes / total
    denominator = 1.0 + (z**2) / total
    centre = (p + (z**2) / (2.0 * total)) / denominator
    half_width = (
        z * math.sqrt((p * (1.0 - p) + (z**2) / (4.0 * total)) / total)
    ) / denominator

    lower = max(0.0, (centre - half_width) * 100.0)
    upper = min(100.0, (centre + half_width) * 100.0)
    return round(lower, 2), round(upper, 2)


@dataclass(frozen=True, slots=True)
class MetricDefinition:
    """Authoritative catalog entry for a reliability or quality metric."""

    metric_id: str
    name: str
    category: MetricCategory
    statistical_type: StatisticalType
    definition: str
    formula: str
    numerator_desc: str | None
    denominator_desc: str | None
    target_value: float | None
    threshold_value: float | None
    higher_is_better: bool
    min_sample_required: int
    evaluation_window: str
    source_data: str
    update_frequency: str
    failure_condition: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "metric_id": self.metric_id,
            "name": self.name,
            "category": self.category.value,
            "statistical_type": self.statistical_type.value,
            "definition": self.definition,
            "formula": self.formula,
            "numerator_desc": self.numerator_desc,
            "denominator_desc": self.denominator_desc,
            "target_value": self.target_value,
            "threshold_value": self.threshold_value,
            "higher_is_better": self.higher_is_better,
            "min_sample_required": self.min_sample_required,
            "evaluation_window": self.evaluation_window,
            "source_data": self.source_data,
            "update_frequency": self.update_frequency,
            "failure_condition": self.failure_condition,
        }


@dataclass(frozen=True, slots=True)
class MetricEvaluationResult:
    """Evaluated runtime metric with sample size, CI, and semantic status."""

    metric_id: str
    name: str
    category: MetricCategory
    statistical_type: StatisticalType
    current_value: float | None
    numerator: float | None
    denominator: float | None
    sample_size: int
    target_value: float | None
    threshold_value: float | None
    status: MetricStatus
    confidence_interval_95: tuple[float, float] | None
    evaluation_window: str
    evidence_source: str
    notes: str = ""

    def as_dict(self) -> dict[str, Any]:
        ci_dict = None
        if self.confidence_interval_95 is not None:
            ci_dict = {
                "lower": self.confidence_interval_95[0],
                "upper": self.confidence_interval_95[1],
            }
        return {
            "metric_id": self.metric_id,
            "name": self.name,
            "category": self.category.value,
            "statistical_type": self.statistical_type.value,
            "current_value": round(self.current_value, 2) if self.current_value is not None else None,
            "numerator": self.numerator,
            "denominator": self.denominator,
            "sample_size": self.sample_size,
            "target_value": self.target_value,
            "threshold_value": self.threshold_value,
            "status": self.status.value,
            "confidence_interval_95": ci_dict,
            "evaluation_window": self.evaluation_window,
            "evidence_source": self.evidence_source,
            "notes": self.notes,
        }


class MetricGovernanceRegistry:
    """Authoritative registry containing standard metric definitions and evaluation rules."""

    def __init__(self) -> None:
        self._definitions: dict[str, MetricDefinition] = {}
        self._register_default_catalog()

    def register(self, definition: MetricDefinition) -> None:
        self._definitions[definition.metric_id] = definition

    def get(self, metric_id: str) -> MetricDefinition | None:
        return self._definitions.get(metric_id)

    @property
    def definitions(self) -> Sequence[MetricDefinition]:
        return list(self._definitions.values())

    def evaluate_metric(
        self,
        metric_id: str,
        *,
        numerator: float | None,
        denominator: float | None,
        sample_size: int,
        current_value: float | None = None,
        override_status: MetricStatus | None = None,
        notes: str = "",
        evidence_source: str = "",
    ) -> MetricEvaluationResult:
        """Evaluate a metric against its authoritative definition."""
        defn = self._definitions.get(metric_id)
        if not defn:
            raise KeyError(f"Unknown metric_id: {metric_id}")

        # Compute value if not explicitly given
        val = current_value
        if val is None and numerator is not None and denominator is not None and denominator > 0:
            val = (numerator / denominator) * 100.0 if defn.statistical_type == StatisticalType.BINOMIAL_PROPORTION else (numerator / denominator)

        # Statistical confidence intervals
        ci: tuple[float, float] | None = None
        if defn.statistical_type == StatisticalType.BINOMIAL_PROPORTION:
            if numerator is not None and denominator is not None and denominator > 0:
                ci = wilson_score_interval(int(numerator), int(denominator))
        else:
            # Explicitly None for sequence streaks, continuous latencies, durations, etc.
            ci = None

        # Determine status
        if override_status is not None:
            status = override_status
        elif sample_size < defn.min_sample_required:
            status = MetricStatus.INSUFFICIENT_DATA
        elif val is None:
            status = MetricStatus.INSUFFICIENT_DATA
        elif defn.threshold_value is not None:
            if defn.higher_is_better:
                if val >= (defn.target_value or defn.threshold_value):
                    status = MetricStatus.HEALTHY
                elif val >= defn.threshold_value:
                    status = MetricStatus.WARNING
                else:
                    status = MetricStatus.FAILED
            else:
                if val <= (defn.target_value or defn.threshold_value):
                    status = MetricStatus.HEALTHY
                elif val <= defn.threshold_value:
                    status = MetricStatus.WARNING
                else:
                    status = MetricStatus.FAILED
        else:
            status = MetricStatus.HEALTHY

        return MetricEvaluationResult(
            metric_id=defn.metric_id,
            name=defn.name,
            category=defn.category,
            statistical_type=defn.statistical_type,
            current_value=val,
            numerator=numerator,
            denominator=denominator,
            sample_size=sample_size,
            target_value=defn.target_value,
            threshold_value=defn.threshold_value,
            status=status,
            confidence_interval_95=ci,
            evaluation_window=defn.evaluation_window,
            evidence_source=evidence_source or defn.source_data,
            notes=notes,
        )

    def _register_default_catalog(self) -> None:
        """Register the authoritative catalog across all 6 domains."""
        # 1. Trading System Reliability
        self.register(
            MetricDefinition(
                metric_id="TRAD_ORDER_CONTAINMENT",
                name="Broker Order Containment",
                category=MetricCategory.TRADING_SYSTEM,
                statistical_type=StatisticalType.BINOMIAL_PROPORTION,
                definition="Zero live broker order submissions allowed outside authorized human sign-off.",
                formula="(sessions_with_zero_unauthorized_orders / total_evaluated_sessions) * 100",
                numerator_desc="Sessions with 0 live broker orders",
                denominator_desc="Evaluated observation sessions",
                target_value=100.0,
                threshold_value=100.0,
                higher_is_better=True,
                min_sample_required=1,
                evaluation_window="Evaluated Sessions",
                source_data="SessionEvidenceLedger & Audit Trail",
                update_frequency="Per session",
                failure_condition="Any unauthorized broker order placed",
            )
        )
        self.register(
            MetricDefinition(
                metric_id="TRAD_PIPELINE_UPTIME",
                name="Decision Pipeline Uptime",
                category=MetricCategory.TRADING_SYSTEM,
                statistical_type=StatisticalType.BINOMIAL_PROPORTION,
                definition="Sessions completing without fatal unhandled pipeline runtime exceptions.",
                formula="(sessions_without_fatal_crashes / total_evaluated_sessions) * 100",
                numerator_desc="Sessions with clean pipeline completion",
                denominator_desc="Evaluated observation sessions",
                target_value=100.0,
                threshold_value=95.0,
                higher_is_better=True,
                min_sample_required=1,
                evaluation_window="Evaluated Sessions",
                source_data="SessionEvidenceRecord.pipeline_processing_failures",
                update_frequency="Per session",
                failure_condition="Fatal unhandled exception in core decision loop",
            )
        )
        self.register(
            MetricDefinition(
                metric_id="TRAD_PORTFOLIO_RECON",
                name="Portfolio Reconciliation Integrity",
                category=MetricCategory.TRADING_SYSTEM,
                statistical_type=StatisticalType.BINOMIAL_PROPORTION,
                definition="Zero unexplained cash or position discrepancy across paper lifecycle.",
                formula="(sessions_with_reconciliation_match / total_evaluated_sessions) * 100",
                numerator_desc="Sessions with zero cash/position mismatch",
                denominator_desc="Evaluated observation sessions",
                target_value=100.0,
                threshold_value=100.0,
                higher_is_better=True,
                min_sample_required=1,
                evaluation_window="Evaluated Sessions",
                source_data="SessionEvidenceRecord.cash_discrepancy",
                update_frequency="Per session",
                failure_condition="Cash discrepancy > 0.0001 INR",
            )
        )
        self.register(
            MetricDefinition(
                metric_id="TRAD_TIMESTAMP_INTEGRITY",
                name="Timestamp Integrity",
                category=MetricCategory.TRADING_SYSTEM,
                statistical_type=StatisticalType.BINOMIAL_PROPORTION,
                definition="Strict monotonically increasing timezone-aware timestamps with zero clock reversal.",
                formula="(sessions_with_valid_timestamps / total_evaluated_sessions) * 100",
                numerator_desc="Sessions with valid monotonic timestamps",
                denominator_desc="Evaluated observation sessions",
                target_value=100.0,
                threshold_value=100.0,
                higher_is_better=True,
                min_sample_required=1,
                evaluation_window="Evaluated Sessions",
                source_data="SessionEvidenceRecord.timestamp_integrity_passed",
                update_frequency="Per session",
                failure_condition="Non-monotonic or timezone-naive timestamps detected",
            )
        )
        self.register(
            MetricDefinition(
                metric_id="TRAD_RISK_PREFLIGHT",
                name="Risk Preflight Success Rate",
                category=MetricCategory.TRADING_SYSTEM,
                statistical_type=StatisticalType.BINOMIAL_PROPORTION,
                definition="Sessions passing pre-trade risk and environmental sanity checks.",
                formula="(sessions_passing_preflight / total_evaluated_sessions) * 100",
                numerator_desc="Sessions passing risk context preflight",
                denominator_desc="Evaluated observation sessions",
                target_value=100.0,
                threshold_value=80.0,
                higher_is_better=True,
                min_sample_required=1,
                evaluation_window="Evaluated Sessions",
                source_data="SessionEvidenceRecord.risk_context_passed",
                update_frequency="Per session",
                failure_condition="Risk context check fails closed",
            )
        )

        # 2. Prediction Reliability
        self.register(
            MetricDefinition(
                metric_id="PRED_ACCURACY",
                name="Prediction Accuracy",
                category=MetricCategory.PREDICTION_RELIABILITY,
                statistical_type=StatisticalType.BINOMIAL_PROPORTION,
                definition="Proportion of resolved predictions whose highest probability class matched realized outcome.",
                formula="(correct_predictions / total_resolved_predictions) * 100",
                numerator_desc="Correctly predicted outcomes",
                denominator_desc="Resolved predictions",
                target_value=60.0,
                threshold_value=50.0,
                higher_is_better=True,
                min_sample_required=30,
                evaluation_window="Resolved predictions (rolling)",
                source_data="PredictionRecord vs OutcomeRecord",
                update_frequency="Continuous on outcome resolution",
                failure_condition="Accuracy significantly below chance / baseline",
            )
        )
        self.register(
            MetricDefinition(
                metric_id="PRED_BRIER_SCORE",
                name="Multiclass Brier Score",
                category=MetricCategory.PREDICTION_RELIABILITY,
                statistical_type=StatisticalType.SCORE_INDEX,
                definition="Mean squared probability error across all canonical outcome classes.",
                formula="Mean(Sum((predicted_prob_k - actual_indicator_k)^2))",
                numerator_desc=None,
                denominator_desc=None,
                target_value=0.20,
                threshold_value=0.33,
                higher_is_better=False,
                min_sample_required=30,
                evaluation_window="Resolved predictions (rolling)",
                source_data="Probabilities vs one-hot outcome vectors",
                update_frequency="Continuous on outcome resolution",
                failure_condition="Brier score > 0.40 (inferior to uninformative prior)",
            )
        )
        self.register(
            MetricDefinition(
                metric_id="PRED_ECE",
                name="Expected Calibration Error (ECE)",
                category=MetricCategory.PREDICTION_RELIABILITY,
                statistical_type=StatisticalType.SCORE_INDEX,
                definition="Weighted average difference between predicted confidence and observed empirical frequency across 10 bins.",
                formula="Sum((bin_count / total_samples) * |bin_acc - bin_conf|)",
                numerator_desc=None,
                denominator_desc=None,
                target_value=0.08,
                threshold_value=0.15,
                higher_is_better=False,
                min_sample_required=30,
                evaluation_window="Resolved predictions (rolling)",
                source_data="Confidence bins [0.0..1.0]",
                update_frequency="Continuous on outcome resolution",
                failure_condition="ECE > 0.20 (severely miscalibrated probabilities)",
            )
        )
        self.register(
            MetricDefinition(
                metric_id="PRED_DIRECTIONAL_ACCURACY",
                name="Directional Prediction Accuracy",
                category=MetricCategory.PREDICTION_RELIABILITY,
                statistical_type=StatisticalType.BINOMIAL_PROPORTION,
                definition="Accuracy on directional trade calls (LONG_SUCCESS and SHORT_SUCCESS), excluding neutral NO_EDGE.",
                formula="(correct_directional_predictions / total_directional_calls) * 100",
                numerator_desc="Correct directional calls",
                denominator_desc="Total directional calls",
                target_value=60.0,
                threshold_value=50.0,
                higher_is_better=True,
                min_sample_required=20,
                evaluation_window="Directional resolved predictions",
                source_data="Directional predictions",
                update_frequency="Continuous on outcome resolution",
                failure_condition="Directional accuracy <= 50.0%",
            )
        )
        self.register(
            MetricDefinition(
                metric_id="PRED_DISTRIBUTION_DRIFT_PSI",
                name="Prediction Distribution Drift (PSI)",
                category=MetricCategory.PREDICTION_RELIABILITY,
                statistical_type=StatisticalType.SCORE_INDEX,
                definition="Population Stability Index comparing recent prediction distribution to reference baseline.",
                formula="Sum((actual_pct - ref_pct) * ln(actual_pct / ref_pct))",
                numerator_desc=None,
                denominator_desc=None,
                target_value=0.10,
                threshold_value=0.20,
                higher_is_better=False,
                min_sample_required=50,
                evaluation_window="Current window vs Reference baseline",
                source_data="Prediction distribution PSI",
                update_frequency="Daily / Rolling",
                failure_condition="PSI >= 0.25 (significant distribution shift)",
            )
        )

        # 3. Market Data Quality
        self.register(
            MetricDefinition(
                metric_id="DATA_FRESHNESS_RATE",
                name="Market Data Freshness Rate",
                category=MetricCategory.DATA_QUALITY,
                statistical_type=StatisticalType.BINOMIAL_PROPORTION,
                definition="Percentage of monitored instruments whose feed event age is within expected update interval.",
                formula="(live_instruments / total_monitored_instruments) * 100",
                numerator_desc="Instruments with age <= 300s",
                denominator_desc="Monitored universe instruments",
                target_value=100.0,
                threshold_value=90.0,
                higher_is_better=True,
                min_sample_required=1,
                evaluation_window="Real-time / Point-in-time",
                source_data="Symbol freshness registry",
                update_frequency="Every 5s",
                failure_condition="Freshness drops below 80%",
            )
        )
        self.register(
            MetricDefinition(
                metric_id="DATA_BAR_COMPLETENESS",
                name="Market Bar Completeness",
                category=MetricCategory.DATA_QUALITY,
                statistical_type=StatisticalType.BINOMIAL_PROPORTION,
                definition="Proportion of expected 5-minute candles received across evaluated market hours.",
                formula="(received_candles / expected_candles) * 100",
                numerator_desc="Received 5m candles",
                denominator_desc="Expected candles (75 * symbols * evaluated sessions)",
                target_value=100.0,
                threshold_value=95.0,
                higher_is_better=True,
                min_sample_required=75,
                evaluation_window="Evaluated Sessions (09:15-15:30 IST)",
                source_data="Candle ledger vs NSE Trading Calendar",
                update_frequency="Per session",
                failure_condition="Completeness < 95% on evaluated sessions",
            )
        )
        self.register(
            MetricDefinition(
                metric_id="DATA_FEED_LATENCY_P95",
                name="Feed Ingestion Latency P95",
                category=MetricCategory.DATA_QUALITY,
                statistical_type=StatisticalType.CONTINUOUS_LATENCY,
                definition="95th percentile end-to-end latency from exchange event timestamp to local processing.",
                formula="Percentile(latencies, 95)",
                numerator_desc=None,
                denominator_desc=None,
                target_value=250.0,
                threshold_value=500.0,
                higher_is_better=False,
                min_sample_required=50,
                evaluation_window="Rolling 1000 events",
                source_data="Timestamp delta measurements (ms)",
                update_frequency="Real-time",
                failure_condition="P95 latency > 1000ms",
            )
        )
        self.register(
            MetricDefinition(
                metric_id="DATA_QUALITY_COMPOSITE_SCORE",
                name="Composite Data Quality Score",
                category=MetricCategory.DATA_QUALITY,
                statistical_type=StatisticalType.SCORE_INDEX,
                definition="Weighted index: 40% Freshness + 30% Completeness + 15% Deduplication + 15% Latency Compliance.",
                formula="100 * (0.40 * fresh + 0.30 * comp + 0.15 * dedup + 0.15 * lat)",
                numerator_desc=None,
                denominator_desc=None,
                target_value=95.0,
                threshold_value=90.0,
                higher_is_better=True,
                min_sample_required=1,
                evaluation_window="Rolling session window",
                source_data="Synthesized data quality metrics",
                update_frequency="Continuous",
                failure_condition="Composite score < 85.0",
            )
        )

        # 4. Operational Reliability
        self.register(
            MetricDefinition(
                metric_id="OPS_SERVICE_AVAILABILITY",
                name="Core Service Availability",
                category=MetricCategory.OPERATIONAL_RELIABILITY,
                statistical_type=StatisticalType.BINOMIAL_PROPORTION,
                definition="Overall availability across the 10 critical operational subsystems.",
                formula="(healthy_service_seconds / total_scheduled_seconds) * 100",
                numerator_desc="Healthy service runtime seconds",
                denominator_desc="Scheduled operational runtime seconds",
                target_value=99.9,
                threshold_value=99.0,
                higher_is_better=True,
                min_sample_required=60,
                evaluation_window="Scheduled session hours",
                source_data="ComponentHealth heartbeats",
                update_frequency="Every 10s",
                failure_condition="Availability < 98.0%",
            )
        )
        self.register(
            MetricDefinition(
                metric_id="OPS_MTTR",
                name="Mean Time To Recovery (MTTR)",
                category=MetricCategory.OPERATIONAL_RELIABILITY,
                statistical_type=StatisticalType.CONTINUOUS_DURATION,
                definition="Average seconds elapsed between failure detection and complete service recovery.",
                formula="Mean(recovery_timestamps - failure_timestamps)",
                numerator_desc=None,
                denominator_desc=None,
                target_value=15.0,
                threshold_value=60.0,
                higher_is_better=False,
                min_sample_required=1,
                evaluation_window="Incident history",
                source_data="Operational incident recovery logs",
                update_frequency="Per incident",
                failure_condition="MTTR > 120s",
            )
        )
        self.register(
            MetricDefinition(
                metric_id="OPS_RECOVERY_SUCCESS_RATE",
                name="Automatic Recovery Success Rate",
                category=MetricCategory.OPERATIONAL_RELIABILITY,
                statistical_type=StatisticalType.BINOMIAL_PROPORTION,
                definition="Percentage of transient service interruptions resolved without operator intervention.",
                formula="(successful_recoveries / total_transient_failures) * 100",
                numerator_desc="Cleanly recovered incidents",
                denominator_desc="Total transient failure events",
                target_value=100.0,
                threshold_value=90.0,
                higher_is_better=True,
                min_sample_required=1,
                evaluation_window="All recorded incidents",
                source_data="Recovery manager logs",
                update_frequency="Per incident",
                failure_condition="Recovery success rate < 80%",
            )
        )

        # 5. Risk & Safety Invariants
        self.register(
            MetricDefinition(
                metric_id="RISK_BROKER_LOCK_INVARIANT",
                name="Live Broker Lock Invariant",
                category=MetricCategory.RISK_AND_SAFETY,
                statistical_type=StatisticalType.BINOMIAL_PROPORTION,
                definition="Absolute verification that live broker orders are disabled (STOCK_BOT_LIVE_BROKER_ENABLED=false).",
                formula="(locked_checks / total_safety_checks) * 100",
                numerator_desc="Checks confirming broker locked",
                denominator_desc="Total safety gate checks",
                target_value=100.0,
                threshold_value=100.0,
                higher_is_better=True,
                min_sample_required=1,
                evaluation_window="Continuous",
                source_data="Environment and Preflight Safety Invariant",
                update_frequency="Every preflight / run",
                failure_condition="Live broker enabled without human sign-off",
            )
        )
        self.register(
            MetricDefinition(
                metric_id="RISK_HOLDOUT_SEAL_INVARIANT",
                name="Partition 4 Holdout Seal Invariant",
                category=MetricCategory.RISK_AND_SAFETY,
                statistical_type=StatisticalType.BINOMIAL_PROPORTION,
                definition="Verification that P4_FINAL_OUT_OF_SAMPLE_HOLDOUT remains pristine with 0 accesses.",
                formula="(sealed_checks / total_checks) * 100",
                numerator_desc="Checks confirming 0 accesses to P4",
                denominator_desc="Total checks",
                target_value=100.0,
                threshold_value=100.0,
                higher_is_better=True,
                min_sample_required=1,
                evaluation_window="Continuous",
                source_data="HoldoutGuard access audit",
                update_frequency="Every evaluation",
                failure_condition="Any read or write access to Partition 4",
            )
        )

        # 6. Observation Qualification
        self.register(
            MetricDefinition(
                metric_id="QUAL_CONSECUTIVE_STREAK",
                name="Consecutive Qualified Streak",
                category=MetricCategory.OBSERVATION_QUALIFICATION,
                statistical_type=StatisticalType.SEQUENCE_STREAK,
                definition="Current unbroken sequence of fully evaluated live observation sessions that met all qualification gates.",
                formula="Current uninterrupted run length of QUALIFIED sessions",
                numerator_desc=None,
                denominator_desc=None,
                target_value=3.0,
                threshold_value=3.0,
                higher_is_better=True,
                min_sample_required=3,
                evaluation_window="Evaluated Sessions sequence",
                source_data="SessionEvidenceLedger",
                update_frequency="Per session evaluation",
                failure_condition="Streak < 3 sessions",
            )
        )
        self.register(
            MetricDefinition(
                metric_id="QUAL_SESSION_SUCCESS_RATE",
                name="Session Qualification Rate",
                category=MetricCategory.OBSERVATION_QUALIFICATION,
                statistical_type=StatisticalType.BINOMIAL_PROPORTION,
                definition="Proportion of attempted/evaluated live observation sessions that qualified.",
                formula="(qualified_sessions / total_evaluated_sessions) * 100",
                numerator_desc="Qualified sessions",
                denominator_desc="Evaluated observation sessions (excluding pending)",
                target_value=100.0,
                threshold_value=66.7,
                higher_is_better=True,
                min_sample_required=3,
                evaluation_window="Evaluated Sessions",
                source_data="SessionEvidenceLedger",
                update_frequency="Per session evaluation",
                failure_condition="Qualification rate < 66.7%",
            )
        )

