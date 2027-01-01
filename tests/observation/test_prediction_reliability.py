"""Tests for Prediction Reliability Monitoring Subsystem."""

from __future__ import annotations

import pytest

from trading.observation.metric_governance import MetricStatus
from trading.observation.prediction_metrics import (
    CalibrationBin,
    PredictionDriftSummary,
    PredictionReliabilityEngine,
    PredictionReliabilitySummary,
    PredictionTelemetryEvent,
)


class TestPredictionReliability:
    def _create_event(
        self,
        prediction_id: str,
        predicted: str,
        probs: dict[str, float],
        actual: str | None = None,
        symbol: str = "ITC",
        timeframe: str = "5m",
        regime: str = "BULL",
    ) -> PredictionTelemetryEvent:
        return PredictionTelemetryEvent(
            prediction_id=prediction_id,
            timestamp="2026-10-28T10:00:00Z",
            symbol=symbol,
            timeframe=timeframe,
            horizon="1_bar",
            strategy="BaselineV1",
            regime=regime,
            probabilities=probs,
            predicted_class=predicted,
            confidence=probs[predicted],
            resolved_outcome=actual,
            resolution_timestamp="2026-10-28T10:05:00Z" if actual else None,
        )

    def test_probability_validation(self) -> None:
        """Probabilities must sum to 1.0 and lie in [0, 1]."""
        with pytest.raises(ValueError, match="must sum to 1.0"):
            self._create_event(
                "P1",
                "LONG_SUCCESS",
                {"LONG_SUCCESS": 0.5, "SHORT_SUCCESS": 0.2, "NO_EDGE": 0.2},
            )

        with pytest.raises(ValueError, match="must lie in"):
            self._create_event(
                "P2",
                "LONG_SUCCESS",
                {"LONG_SUCCESS": 1.2, "SHORT_SUCCESS": -0.1, "NO_EDGE": -0.1},
            )

    def test_accuracy_and_separation_of_unresolved(self) -> None:
        """Unresolved predictions must not count in the evaluated accuracy denominator."""
        events = [
            self._create_event("P1", "LONG_SUCCESS", {"LONG_SUCCESS": 0.6, "SHORT_SUCCESS": 0.2, "NO_EDGE": 0.2}, actual="LONG_SUCCESS"),
            self._create_event("P2", "SHORT_SUCCESS", {"LONG_SUCCESS": 0.2, "SHORT_SUCCESS": 0.6, "NO_EDGE": 0.2}, actual="SHORT_SUCCESS"),
            self._create_event("P3", "NO_EDGE", {"LONG_SUCCESS": 0.2, "SHORT_SUCCESS": 0.2, "NO_EDGE": 0.6}, actual="LONG_SUCCESS"),  # Incorrect
            self._create_event("P4", "LONG_SUCCESS", {"LONG_SUCCESS": 0.6, "SHORT_SUCCESS": 0.2, "NO_EDGE": 0.2}, actual=None),  # Unresolved
            self._create_event("P5", "SHORT_SUCCESS", {"LONG_SUCCESS": 0.2, "SHORT_SUCCESS": 0.6, "NO_EDGE": 0.2}, actual=None),  # Unresolved
        ]
        engine = PredictionReliabilityEngine(events)
        summary = engine.evaluate(min_sample_required=1)

        assert summary.total_predictions_emitted == 5
        assert summary.total_resolved_predictions == 3
        assert summary.total_unresolved_predictions == 2
        # 2 correct out of 3 resolved = 66.67%
        assert summary.overall_accuracy_pct == pytest.approx(66.67, abs=0.1)

    def test_multiclass_brier_score_math(self) -> None:
        """Brier score must equal mean squared error against one-hot labels."""
        # Perfect prediction: prob=1.0 for actual
        events_perfect = [
            self._create_event("P1", "LONG_SUCCESS", {"LONG_SUCCESS": 1.0, "SHORT_SUCCESS": 0.0, "NO_EDGE": 0.0}, actual="LONG_SUCCESS"),
            self._create_event("P2", "SHORT_SUCCESS", {"LONG_SUCCESS": 0.0, "SHORT_SUCCESS": 1.0, "NO_EDGE": 0.0}, actual="SHORT_SUCCESS"),
        ]
        engine_perf = PredictionReliabilityEngine(events_perfect)
        sum_perf = engine_perf.evaluate(min_sample_required=1)
        assert sum_perf.multiclass_brier_score == pytest.approx(0.0, abs=1e-5)

        # Baseline uniform: prob=1/3 for all classes
        events_uniform = [
            self._create_event("P1", "LONG_SUCCESS", {"LONG_SUCCESS": 1/3, "SHORT_SUCCESS": 1/3, "NO_EDGE": 1/3}, actual="LONG_SUCCESS"),
        ]
        engine_unif = PredictionReliabilityEngine(events_uniform)
        sum_unif = engine_unif.evaluate(min_sample_required=1)
        # (1/3 - 1)^2 + (1/3 - 0)^2 + (1/3 - 0)^2 = 4/9 + 1/9 + 1/9 = 6/9 = 0.6667
        assert sum_unif.multiclass_brier_score == pytest.approx(2/3, abs=1e-4)

    def test_calibration_and_ece(self) -> None:
        """Expected Calibration Error (ECE) and 10 bins calculation."""
        events = []
        for i in range(40):
            conf = 0.65
            actual = "LONG_SUCCESS" if i % 4 != 0 else "SHORT_SUCCESS"  # 75% accuracy
            events.append(
                self._create_event(
                    f"P{i}",
                    "LONG_SUCCESS",
                    {"LONG_SUCCESS": conf, "SHORT_SUCCESS": (1 - conf) / 2, "NO_EDGE": (1 - conf) / 2},
                    actual=actual,
                )
            )
        engine = PredictionReliabilityEngine(events)
        summary = engine.evaluate(min_sample_required=10)
        assert len(summary.calibration_bins) == 10
        assert summary.expected_calibration_error is not None
        assert 0.0 <= summary.expected_calibration_error <= 1.0

    def test_directional_accuracy_neutral_preservation(self) -> None:
        """NO_EDGE predictions must be excluded from directional accuracy."""
        events = [
            self._create_event("P1", "LONG_SUCCESS", {"LONG_SUCCESS": 0.6, "SHORT_SUCCESS": 0.2, "NO_EDGE": 0.2}, actual="LONG_SUCCESS"),
            self._create_event("P2", "SHORT_SUCCESS", {"LONG_SUCCESS": 0.2, "SHORT_SUCCESS": 0.6, "NO_EDGE": 0.2}, actual="LONG_SUCCESS"),  # Wrong
            self._create_event("P3", "NO_EDGE", {"LONG_SUCCESS": 0.2, "SHORT_SUCCESS": 0.2, "NO_EDGE": 0.6}, actual="NO_EDGE"),  # Neutral
        ]
        engine = PredictionReliabilityEngine(events)
        summary = engine.evaluate(min_sample_required=1)

        # Total directional calls = 2 (P1, P2), 1 correct = 50.0%
        assert summary.directional_calls_count == 2
        assert summary.directional_correct_count == 1
        assert summary.directional_accuracy_pct == pytest.approx(50.0, abs=0.1)

    def test_psi_drift_detection(self) -> None:
        """PSI drift calculation triggers alert when distribution shifts significantly."""
        ref_events = [
            self._create_event(f"R{i}", "LONG_SUCCESS", {"LONG_SUCCESS": 0.8, "SHORT_SUCCESS": 0.1, "NO_EDGE": 0.1}, actual="LONG_SUCCESS")
            for i in range(20)
        ]
        # Shift current events to heavily SHORT_SUCCESS
        cur_events = [
            self._create_event(f"C{i}", "SHORT_SUCCESS", {"LONG_SUCCESS": 0.1, "SHORT_SUCCESS": 0.8, "NO_EDGE": 0.1}, actual="SHORT_SUCCESS")
            for i in range(20)
        ]
        engine = PredictionReliabilityEngine(cur_events, reference_events=ref_events)
        summary = engine.evaluate(min_sample_required=10)

        assert summary.drift_summary.drift_detected is True
        assert summary.drift_summary.overall_psi >= 0.20

