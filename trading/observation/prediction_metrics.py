"""Prediction Reliability Monitoring Subsystem.

Phase 3 Architectural Implementation.
Measures:
1. Overall, symbol, timeframe, horizon, strategy, and regime-level accuracy.
2. Multiclass Brier score with benchmark comparisons.
3. Prediction calibration (reliability bins, ECE) with sample-size honesty.
4. Directional accuracy (LONG / SHORT) while preserving neutral NO_EDGE.
5. Market regime performance segmentation without future lookahead.
6. Population Stability Index (PSI) drift monitoring and alerting.

Strict Invariants:
- Probabilities must lie in [0, 1] and sum to 1.
- Unresolved predictions are kept strictly separate from evaluated outcomes.
- No trading authority, model parameter mutation, or automated promotion.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import json
import math
from pathlib import Path
from typing import Any, Mapping, Sequence

from .metric_governance import MetricStatus, wilson_score_interval


CANONICAL_CLASSES = ("LONG_SUCCESS", "SHORT_SUCCESS", "NO_EDGE")
CANONICAL_REGIMES = ("BULL", "BEAR", "SIDEWAYS", "HIGH_VOLATILITY", "LOW_VOLATILITY", "TRENDING")


@dataclass(frozen=True, slots=True)
class PredictionTelemetryEvent:
    """One individual prediction record emitted at decision time."""

    prediction_id: str
    timestamp: str  # ISO 8601 UTC
    symbol: str
    timeframe: str
    horizon: str  # e.g., "1_bar", "3_bar", "5_bar", "intraday"
    strategy: str
    regime: str
    probabilities: dict[str, float]  # class -> prob
    predicted_class: str
    confidence: float
    resolved_outcome: str | None = None  # None if unresolved, or canonical class name
    resolution_timestamp: str | None = None

    def __post_init__(self) -> None:
        if not self.prediction_id.strip():
            raise ValueError("prediction_id must not be empty")
        probs = self.probabilities
        for c in CANONICAL_CLASSES:
            if c not in probs:
                raise ValueError(f"Missing probability for canonical class {c}")
            p = float(probs[c])
            if not (0.0 <= p <= 1.0):
                raise ValueError(f"Probability for {c} must lie in [0, 1], got {p}")
        s = sum(float(probs[c]) for c in CANONICAL_CLASSES)
        if abs(s - 1.0) > 1e-5:
            raise ValueError(f"Probabilities must sum to 1.0, got {s}")

    def as_dict(self) -> dict[str, Any]:
        return {
            "prediction_id": self.prediction_id,
            "timestamp": self.timestamp,
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "horizon": self.horizon,
            "strategy": self.strategy,
            "regime": self.regime,
            "probabilities": dict(self.probabilities),
            "predicted_class": self.predicted_class,
            "confidence": round(self.confidence, 4),
            "resolved_outcome": self.resolved_outcome,
            "resolution_timestamp": self.resolution_timestamp,
        }


@dataclass(frozen=True, slots=True)
class CalibrationBin:
    """One bin of a reliability diagram."""

    bin_index: int
    lower_edge: float
    upper_edge: float
    sample_count: int
    mean_predicted_probability: float | None
    observed_accuracy: float | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "bin_index": self.bin_index,
            "lower_edge": round(self.lower_edge, 2),
            "upper_edge": round(self.upper_edge, 2),
            "sample_count": self.sample_count,
            "mean_predicted_probability": round(self.mean_predicted_probability, 4) if self.mean_predicted_probability is not None else None,
            "observed_accuracy": round(self.observed_accuracy, 4) if self.observed_accuracy is not None else None,
        }


@dataclass(frozen=True, slots=True)
class StratifiedPerformance:
    """Performance breakdown for a specific slice (symbol, timeframe, regime)."""

    slice_name: str
    slice_type: str  # "symbol", "timeframe", "regime", "horizon"
    total_predictions: int
    resolved_predictions: int
    correct_predictions: int
    accuracy_pct: float | None
    brier_score: float | None
    directional_accuracy_pct: float | None
    status: MetricStatus

    def as_dict(self) -> dict[str, Any]:
        return {
            "slice_name": self.slice_name,
            "slice_type": self.slice_type,
            "total_predictions": self.total_predictions,
            "resolved_predictions": self.resolved_predictions,
            "correct_predictions": self.correct_predictions,
            "accuracy_pct": round(self.accuracy_pct, 2) if self.accuracy_pct is not None else None,
            "brier_score": round(self.brier_score, 4) if self.brier_score is not None else None,
            "directional_accuracy_pct": round(self.directional_accuracy_pct, 2) if self.directional_accuracy_pct is not None else None,
            "status": self.status.value,
        }


@dataclass(frozen=True, slots=True)
class PredictionDriftSummary:
    """Population Stability Index (PSI) drift assessment."""

    sample_count_reference: int
    sample_count_current: int
    class_psi: dict[str, float]
    overall_psi: float
    drift_detected: bool
    status: MetricStatus
    notes: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "sample_count_reference": self.sample_count_reference,
            "sample_count_current": self.sample_count_current,
            "class_psi": {k: round(v, 4) for k, v in self.class_psi.items()},
            "overall_psi": round(self.overall_psi, 4),
            "drift_detected": self.drift_detected,
            "status": self.status.value,
            "notes": self.notes,
        }


@dataclass(frozen=True, slots=True)
class PredictionReliabilitySummary:
    """Complete executive assessment of prediction reliability."""

    total_predictions_emitted: int
    total_resolved_predictions: int
    total_unresolved_predictions: int
    overall_accuracy_pct: float | None
    accuracy_ci_95: tuple[float, float] | None
    multiclass_brier_score: float | None
    brier_baseline_score: float  # Uninformative prior baseline (0.667)
    expected_calibration_error: float | None
    directional_accuracy_pct: float | None
    directional_calls_count: int
    directional_correct_count: int
    calibration_bins: tuple[CalibrationBin, ...]
    symbol_performance: dict[str, StratifiedPerformance]
    timeframe_performance: dict[str, StratifiedPerformance]
    regime_performance: dict[str, StratifiedPerformance]
    drift_summary: PredictionDriftSummary
    overall_status: MetricStatus
    evaluation_window: str
    evaluated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def as_dict(self) -> dict[str, Any]:
        ci_dict = None
        if self.accuracy_ci_95 is not None:
            ci_dict = {
                "lower": self.accuracy_ci_95[0],
                "upper": self.accuracy_ci_95[1],
            }
        return {
            "total_predictions_emitted": self.total_predictions_emitted,
            "total_resolved_predictions": self.total_resolved_predictions,
            "total_unresolved_predictions": self.total_unresolved_predictions,
            "overall_accuracy_pct": round(self.overall_accuracy_pct, 2) if self.overall_accuracy_pct is not None else None,
            "accuracy_confidence_interval_95": ci_dict,
            "multiclass_brier_score": round(self.multiclass_brier_score, 4) if self.multiclass_brier_score is not None else None,
            "brier_baseline_score": round(self.brier_baseline_score, 4),
            "expected_calibration_error": round(self.expected_calibration_error, 4) if self.expected_calibration_error is not None else None,
            "directional_accuracy_pct": round(self.directional_accuracy_pct, 2) if self.directional_accuracy_pct is not None else None,
            "directional_calls_count": self.directional_calls_count,
            "directional_correct_count": self.directional_correct_count,
            "calibration_bins": [b.as_dict() for b in self.calibration_bins],
            "symbol_performance": {k: v.as_dict() for k, v in self.symbol_performance.items()},
            "timeframe_performance": {k: v.as_dict() for k, v in self.timeframe_performance.items()},
            "regime_performance": {k: v.as_dict() for k, v in self.regime_performance.items()},
            "drift_summary": self.drift_summary.as_dict(),
            "overall_status": self.overall_status.value,
            "evaluation_window": self.evaluation_window,
            "evaluated_at": self.evaluated_at,
        }


class PredictionReliabilityEngine:
    """Core analytical engine evaluating probabilistic predictions and drift."""

    def __init__(
        self,
        events: Sequence[PredictionTelemetryEvent] | None = None,
        *,
        reference_events: Sequence[PredictionTelemetryEvent] | None = None,
    ) -> None:
        self._events: list[PredictionTelemetryEvent] = list(events or [])
        self._reference_events: list[PredictionTelemetryEvent] = list(reference_events or [])

    def record_event(self, event: PredictionTelemetryEvent) -> None:
        self._events.append(event)

    def evaluate(self, min_sample_required: int = 30) -> PredictionReliabilitySummary:
        """Evaluate complete prediction metrics across all resolved events."""
        total_emitted = len(self._events)
        resolved = [e for e in self._events if e.resolved_outcome is not None]
        total_resolved = len(resolved)
        total_unresolved = total_emitted - total_resolved

        if total_resolved == 0:
            return self._empty_summary(total_emitted, total_unresolved)

        # 1. Overall Accuracy
        correct_count = sum(1 for e in resolved if e.predicted_class == e.resolved_outcome)
        acc_pct = (correct_count / total_resolved) * 100.0
        acc_ci = wilson_score_interval(correct_count, total_resolved)

        # 2. Multiclass Brier Score
        # For each event, sum (p_k - y_k)^2 across the 3 canonical classes
        brier_sum = 0.0
        for e in resolved:
            for c in CANONICAL_CLASSES:
                p_k = float(e.probabilities.get(c, 0.0))
                y_k = 1.0 if e.resolved_outcome == c else 0.0
                brier_sum += (p_k - y_k) ** 2
        brier_score = brier_sum / total_resolved
        brier_baseline = 2.0 / 3.0  # (1/3 - 1)^2 + (1/3 - 0)^2 + (1/3 - 0)^2 = 4/9 + 1/9 + 1/9 = 6/9 = 0.6667

        # 3. Calibration & ECE (10 bins from 0.0 to 1.0)
        cal_bins: list[CalibrationBin] = []
        num_bins = 10
        ece = 0.0
        for b_idx in range(num_bins):
            low = b_idx / num_bins
            high = (b_idx + 1) / num_bins
            # Match events whose highest probability falls into [low, high)
            if b_idx == num_bins - 1:
                bin_events = [e for e in resolved if low <= e.confidence <= high]
            else:
                bin_events = [e for e in resolved if low <= e.confidence < high]

            count = len(bin_events)
            if count > 0:
                mean_conf = sum(e.confidence for e in bin_events) / count
                bin_correct = sum(1 for e in bin_events if e.predicted_class == e.resolved_outcome)
                bin_acc = bin_correct / count
                ece += (count / total_resolved) * abs(bin_acc - mean_conf)
                cal_bins.append(
                    CalibrationBin(
                        bin_index=b_idx,
                        lower_edge=low,
                        upper_edge=high,
                        sample_count=count,
                        mean_predicted_probability=mean_conf,
                        observed_accuracy=bin_acc,
                    )
                )
            else:
                cal_bins.append(
                    CalibrationBin(
                        bin_index=b_idx,
                        lower_edge=low,
                        upper_edge=high,
                        sample_count=0,
                        mean_predicted_probability=None,
                        observed_accuracy=None,
                    )
                )

        # 4. Directional Accuracy (Excluding NO_EDGE predictions)
        directional_events = [
            e for e in resolved
            if e.predicted_class in ("LONG_SUCCESS", "SHORT_SUCCESS")
        ]
        dir_count = len(directional_events)
        if dir_count > 0:
            dir_correct = sum(1 for e in directional_events if e.predicted_class == e.resolved_outcome)
            dir_acc_pct = (dir_correct / dir_count) * 100.0
        else:
            dir_correct = 0
            dir_acc_pct = None

        # 5. Stratified Performance: Symbol, Timeframe, Regime
        sym_perf = self._compute_stratified(resolved, "symbol")
        tf_perf = self._compute_stratified(resolved, "timeframe")
        reg_perf = self._compute_stratified(resolved, "regime")

        # 6. Drift Analysis (PSI)
        drift_summary = self._compute_drift()

        # Overall Status Determination
        if total_resolved < min_sample_required:
            overall_status = MetricStatus.INSUFFICIENT_DATA
        elif acc_pct >= 55.0 and brier_score <= 0.30 and ece <= 0.12 and not drift_summary.drift_detected:
            overall_status = MetricStatus.HEALTHY
        elif acc_pct >= 50.0 and brier_score <= 0.35 and ece <= 0.18:
            overall_status = MetricStatus.WARNING
        else:
            overall_status = MetricStatus.DEGRADED

        return PredictionReliabilitySummary(
            total_predictions_emitted=total_emitted,
            total_resolved_predictions=total_resolved,
            total_unresolved_predictions=total_unresolved,
            overall_accuracy_pct=acc_pct,
            accuracy_ci_95=acc_ci,
            multiclass_brier_score=brier_score,
            brier_baseline_score=brier_baseline,
            expected_calibration_error=ece,
            directional_accuracy_pct=dir_acc_pct,
            directional_calls_count=dir_count,
            directional_correct_count=dir_correct,
            calibration_bins=tuple(cal_bins),
            symbol_performance=sym_perf,
            timeframe_performance=tf_perf,
            regime_performance=reg_perf,
            drift_summary=drift_summary,
            overall_status=overall_status,
            evaluation_window=f"Resolved events (N={total_resolved})",
        )

    def _compute_stratified(
        self,
        events: Sequence[PredictionTelemetryEvent],
        attribute: str,
    ) -> dict[str, StratifiedPerformance]:
        """Compute performance sliced by an attribute."""
        groups: dict[str, list[PredictionTelemetryEvent]] = {}
        for e in events:
            val = getattr(e, attribute, "UNKNOWN") or "UNKNOWN"
            groups.setdefault(str(val), []).append(e)

        results: dict[str, StratifiedPerformance] = {}
        for name, grp in sorted(groups.items()):
            n = len(grp)
            correct = sum(1 for e in grp if e.predicted_class == e.resolved_outcome)
            acc = (correct / n) * 100.0 if n > 0 else None

            # Brier for group
            b_sum = 0.0
            for e in grp:
                for c in CANONICAL_CLASSES:
                    p = float(e.probabilities.get(c, 0.0))
                    y = 1.0 if e.resolved_outcome == c else 0.0
                    b_sum += (p - y) ** 2
            b_score = b_sum / n if n > 0 else None

            # Directional
            dir_grp = [e for e in grp if e.predicted_class in ("LONG_SUCCESS", "SHORT_SUCCESS")]
            dir_n = len(dir_grp)
            dir_acc = (sum(1 for e in dir_grp if e.predicted_class == e.resolved_outcome) / dir_n * 100.0) if dir_n > 0 else None

            if n < 10:
                st = MetricStatus.INSUFFICIENT_DATA
            elif acc is not None and acc >= 55.0:
                st = MetricStatus.HEALTHY
            elif acc is not None and acc >= 50.0:
                st = MetricStatus.WARNING
            else:
                st = MetricStatus.FAILED

            results[name] = StratifiedPerformance(
                slice_name=name,
                slice_type=attribute,
                total_predictions=n,
                resolved_predictions=n,
                correct_predictions=correct,
                accuracy_pct=acc,
                brier_score=b_score,
                directional_accuracy_pct=dir_acc,
                status=st,
            )
        return results

    def _compute_drift(self, bins: int = 5) -> PredictionDriftSummary:
        """Calculate Population Stability Index (PSI) against reference baseline."""
        cur_events = self._events
        ref_events = self._reference_events or self._events[:max(len(self._events) // 2, 1)]

        n_cur = len(cur_events)
        n_ref = len(ref_events)

        if n_cur < 10 or n_ref < 10:
            return PredictionDriftSummary(
                sample_count_reference=n_ref,
                sample_count_current=n_cur,
                class_psi={c: 0.0 for c in CANONICAL_CLASSES},
                overall_psi=0.0,
                drift_detected=False,
                status=MetricStatus.INSUFFICIENT_DATA,
                notes="Insufficient sample size for drift PSI estimation (< 10 samples)",
            )

        class_psi: dict[str, float] = {}
        for c in CANONICAL_CLASSES:
            ref_probs = [float(e.probabilities.get(c, 0.0)) for e in ref_events]
            cur_probs = [float(e.probabilities.get(c, 0.0)) for e in cur_events]

            psi_val = self._calculate_psi(ref_probs, cur_probs, bins=bins)
            class_psi[c] = psi_val

        avg_psi = sum(class_psi.values()) / len(class_psi)
        drift = any(v >= 0.20 for v in class_psi.values()) or avg_psi >= 0.20

        if drift:
            st = MetricStatus.WARNING
            msg = f"Significant prediction distribution drift detected (max PSI: {max(class_psi.values()):.4f})"
        else:
            st = MetricStatus.HEALTHY
            msg = "Prediction probability distributions stable against baseline"

        return PredictionDriftSummary(
            sample_count_reference=n_ref,
            sample_count_current=n_cur,
            class_psi=class_psi,
            overall_psi=avg_psi,
            drift_detected=drift,
            status=st,
            notes=msg,
        )

    def _calculate_psi(self, ref: list[float], cur: list[float], bins: int = 5) -> float:
        """Compute PSI between two empirical 1D float distributions in [0, 1]."""
        edges = [i / bins for i in range(bins + 1)]
        psi = 0.0
        n_ref = len(ref)
        n_cur = len(cur)

        for i in range(bins):
            low, high = edges[i], edges[i + 1]
            if i == bins - 1:
                r_c = sum(1 for v in ref if low <= v <= high)
                c_c = sum(1 for v in cur if low <= v <= high)
            else:
                r_c = sum(1 for v in ref if low <= v < high)
                c_c = sum(1 for v in cur if low <= v < high)

            # Epsilon smoothing to prevent division by zero or log(0)
            r_pct = max(r_c / n_ref, 1e-4)
            c_pct = max(c_c / n_cur, 1e-4)

            psi += (c_pct - r_pct) * math.log(c_pct / r_pct)
        return float(psi)

    def _empty_summary(self, total_emitted: int, total_unresolved: int) -> PredictionReliabilitySummary:
        return PredictionReliabilitySummary(
            total_predictions_emitted=total_emitted,
            total_resolved_predictions=0,
            total_unresolved_predictions=total_unresolved,
            overall_accuracy_pct=None,
            accuracy_ci_95=None,
            multiclass_brier_score=None,
            brier_baseline_score=2.0 / 3.0,
            expected_calibration_error=None,
            directional_accuracy_pct=None,
            directional_calls_count=0,
            directional_correct_count=0,
            calibration_bins=(),
            symbol_performance={},
            timeframe_performance={},
            regime_performance={},
            drift_summary=PredictionDriftSummary(
                sample_count_reference=0,
                sample_count_current=0,
                class_psi={},
                overall_psi=0.0,
                drift_detected=False,
                status=MetricStatus.INSUFFICIENT_DATA,
                notes="No resolved prediction records",
            ),
            overall_status=MetricStatus.INSUFFICIENT_DATA,
            evaluation_window="None (0 resolved predictions)",
        )


def log_calibration_before_after(
    *,
    brier_before: float | None,
    brier_after: float | None,
    ece_before: float | None,
    ece_after: float | None,
    method: str,
    sample_count: int,
    log_path: str = ".stock_bot_runtime/calibration_audit.jsonl",
) -> dict[str, Any]:
    """Persist before/after Brier Score and ECE calibration telemetry to JSONL."""
    import json
    from pathlib import Path
    from datetime import datetime, timezone

    record: dict[str, Any] = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "method": method,
        "sample_count": int(sample_count),
        "brier_before": brier_before,
        "brier_after": brier_after,
        "ece_before": ece_before,
        "ece_after": ece_after,
    }
    p = Path(log_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, sort_keys=True) + "\n")
    return record

