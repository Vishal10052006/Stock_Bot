"""Tests for Centralized Metric Definition and Statistical Validation Governance Layer."""

from __future__ import annotations

import pytest

from trading.observation.metric_governance import (
    MetricCategory,
    MetricDefinition,
    MetricEvaluationResult,
    MetricGovernanceRegistry,
    MetricStatus,
    StatisticalType,
    wilson_score_interval,
)


class TestMetricGovernance:
    def test_wilson_score_interval_properties(self) -> None:
        """Wilson 95% CI calculation should be bounded and monotonic."""
        # 0/0 or invalid
        assert wilson_score_interval(0, 0) is None
        assert wilson_score_interval(-1, 5) is None
        assert wilson_score_interval(6, 5) is None

        # 1/3 successes
        ci = wilson_score_interval(1, 3)
        assert ci is not None
        assert 0.0 <= ci[0] <= ci[1] <= 100.0
        assert ci[0] == pytest.approx(6.15, abs=0.5)
        assert ci[1] == pytest.approx(79.23, abs=0.5)

        # 385/1125 successes
        ci_bars = wilson_score_interval(385, 1125)
        assert ci_bars is not None
        assert ci_bars[0] == pytest.approx(31.50, abs=0.5)
        assert ci_bars[1] == pytest.approx(37.04, abs=0.5)

    def test_statistical_discipline_sequence_streak_no_ci(self) -> None:
        """Sequence streaks must strictly return None for Wilson CI."""
        registry = MetricGovernanceRegistry()
        result = registry.evaluate_metric(
            "QUAL_CONSECUTIVE_STREAK",
            numerator=None,
            denominator=None,
            sample_size=3,
            current_value=0.0,
        )
        assert result.statistical_type == StatisticalType.SEQUENCE_STREAK
        assert result.confidence_interval_95 is None

    def test_continuous_latency_no_ci(self) -> None:
        """Continuous latency and duration metrics must strictly return None for Wilson CI."""
        registry = MetricGovernanceRegistry()
        result = registry.evaluate_metric(
            "DATA_FEED_LATENCY_P95",
            numerator=None,
            denominator=None,
            sample_size=100,
            current_value=180.5,
        )
        assert result.statistical_type == StatisticalType.CONTINUOUS_LATENCY
        assert result.confidence_interval_95 is None

    def test_insufficient_data_status(self) -> None:
        """When sample size is below min_sample_required, status must be INSUFFICIENT_DATA."""
        registry = MetricGovernanceRegistry()
        result = registry.evaluate_metric(
            "PRED_ACCURACY",
            numerator=5.0,
            denominator=5.0,
            sample_size=5,  # Min required is 30
            current_value=100.0,
        )
        assert result.status == MetricStatus.INSUFFICIENT_DATA

    def test_threshold_evaluation_higher_is_better(self) -> None:
        """Metrics with higher_is_better evaluate HEALTHY, WARNING, and FAILED correctly."""
        registry = MetricGovernanceRegistry()
        # Target 100%, threshold 90%
        healthy = registry.evaluate_metric(
            "DATA_FRESHNESS_RATE",
            numerator=10.0,
            denominator=10.0,
            sample_size=10,
            current_value=100.0,
        )
        assert healthy.status == MetricStatus.HEALTHY

        warning = registry.evaluate_metric(
            "DATA_FRESHNESS_RATE",
            numerator=9.0,
            denominator=10.0,
            sample_size=10,
            current_value=90.0,
        )
        assert warning.status == MetricStatus.WARNING

        failed = registry.evaluate_metric(
            "DATA_FRESHNESS_RATE",
            numerator=7.0,
            denominator=10.0,
            sample_size=10,
            current_value=70.0,
        )
        assert failed.status == MetricStatus.FAILED

    def test_catalog_coverage_all_domains(self) -> None:
        """Registry catalog must cover all 6 required domains."""
        registry = MetricGovernanceRegistry()
        categories = {d.category for d in registry.definitions}
        expected = {
            MetricCategory.TRADING_SYSTEM,
            MetricCategory.PREDICTION_RELIABILITY,
            MetricCategory.DATA_QUALITY,
            MetricCategory.OPERATIONAL_RELIABILITY,
            MetricCategory.RISK_AND_SAFETY,
            MetricCategory.OBSERVATION_QUALIFICATION,
        }
        assert expected.issubset(categories)
        assert len(registry.definitions) >= 15
