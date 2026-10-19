from __future__ import annotations

"""Runtime telemetry bridge for the central Monitoring Engine.

Producer telemetry flows one way into Monitoring. This module never authorizes
or rejects trades and never mutates Risk, Strategy, Execution, or Learning.
"""

from dataclasses import dataclass
from typing import Any

from .adapters import (
    analysis_feature_snapshot,
    analysis_health,
    data_quality_snapshot,
    market_health,
)
from .dashboard import snapshot_payload
from .engine import MonitoringEngine
from .integration import MonitoringIntegration, MonitoringIntegrationReport
from .pipeline import MonitoringPipeline
from .performance import PerformanceMonitoringSnapshot
from .regime import RegimeMonitoringSnapshot
from .models import ModelMonitoringSnapshot


@dataclass(frozen=True, slots=True)
class RuntimeTelemetryResult:
    component: str
    observed: bool
    metrics_recorded: int
    alerts_emitted: int


class MonitoringRuntime:
    """Single runtime entry point for producer telemetry -> monitoring.

    Conflict-resolution note: preserve compatibility with callers that pass
    the central MonitoringEngine directly.
    """

    def __init__(
        self,
        pipeline: MonitoringPipeline | MonitoringEngine | None = None,
    ) -> None:
        # Backward-compatible constructor: older callers passed the central
        # MonitoringEngine directly; wrap it in the runtime pipeline.
        if isinstance(pipeline, MonitoringEngine):
            self.pipeline = MonitoringPipeline(engine=pipeline)
        elif pipeline is None:
            self.pipeline = MonitoringPipeline()
        elif isinstance(pipeline, MonitoringPipeline):
            self.pipeline = pipeline
        else:
            raise TypeError(
                "pipeline must be a MonitoringPipeline or MonitoringEngine"
            )

    @property
    def engine(self) -> MonitoringEngine:
        return self.pipeline.engine

    def _metric_count(self) -> int:
        metrics = getattr(self.engine, "metrics", None)
        if metrics is not None and hasattr(metrics, "unique_count"):
            return metrics.unique_count()
        return len(self.engine.snapshot().metrics)

    def _alert_count(self) -> int:
        alerts = getattr(self.engine, "alerts", None)
        if alerts is not None and hasattr(alerts, "_alerts"):
            return len(alerts._alerts)
        return len(self.engine.snapshot().alerts)

    def _result(self, component: str, before_metrics: int, before_alerts: int) -> RuntimeTelemetryResult:
        return RuntimeTelemetryResult(
            component,
            True,
            self._metric_count() - before_metrics,
            self._alert_count() - before_alerts,
        )

    def observe_market(self, metrics: Any) -> RuntimeTelemetryResult:
        before_metrics = self._metric_count()
        before_alerts = self._alert_count()
        self.pipeline.record_health(market_health(metrics))
        if getattr(metrics, "quality", None) is not None:
            self.pipeline.record_metric("market.quality", float(metrics.quality))
        self.pipeline.record_metric("market.latency_seconds", float(metrics.latency_seconds))
        return self._result("market_bot", before_metrics, before_alerts)

    def observe_analysis(self, metrics: Any) -> RuntimeTelemetryResult:
        before_metrics = self._metric_count()
        before_alerts = self._alert_count()
        self.pipeline.record_health(analysis_health(metrics))
        self.pipeline.record_metric("analysis.feature_count", float(metrics.feature_count))
        self.pipeline.record_metric("analysis.missing_or_invalid", float(metrics.missing_or_invalid))
        self.pipeline.record_metric("analysis.completeness", float(metrics.completeness))
        return self._result("analysis_bot", before_metrics, before_alerts)

    def observe_data_quality(self, snapshot: Any) -> RuntimeTelemetryResult:
        before_metrics = self._metric_count()
        before_alerts = self._alert_count()
        self.pipeline.evaluate_system(data_quality_snapshot(snapshot))
        return self._result("market_data", before_metrics, before_alerts)

    def observe_analysis_quality(self, metrics: Any) -> RuntimeTelemetryResult:
        before_metrics = self._metric_count()
        before_alerts = self._alert_count()
        self.pipeline.evaluate_features(analysis_feature_snapshot(metrics))
        return self._result("analysis_features", before_metrics, before_alerts)

    def observe_model(self, snapshot: Any) -> RuntimeTelemetryResult:
        before_metrics = self._metric_count()
        before_alerts = self._alert_count()
        self.pipeline.evaluate_model(snapshot)
        return self._result("model", before_metrics, before_alerts)

    def observe_prediction(self, telemetry: Any) -> RuntimeTelemetryResult:
        """Observe one prediction event without granting model or trade authority."""
        before_metrics = self._metric_count()
        before_alerts = self._alert_count()
        probabilities = (
            float(telemetry.long_probability),
            float(telemetry.short_probability),
            float(telemetry.no_edge_probability),
        )
        self.pipeline.evaluate_model(
            ModelMonitoringSnapshot(
                model_version=str(telemetry.model_version),
                prediction_count=1,
                current_probabilities=probabilities,
            )
        )
        self.pipeline.record_metric("model.prediction_max_probability", max(probabilities))
        return self._result("prediction", before_metrics, before_alerts)

    def observe_strategy(self, snapshot: Any) -> RuntimeTelemetryResult:
        before_metrics = self._metric_count()
        before_alerts = self._alert_count()
        self.pipeline.evaluate_strategy(snapshot)
        return self._result("strategy", before_metrics, before_alerts)

    def observe_risk(self, snapshot: Any) -> RuntimeTelemetryResult:
        before_metrics = self._metric_count()
        before_alerts = self._alert_count()
        self.pipeline.evaluate_risk(snapshot)
        return self._result("risk", before_metrics, before_alerts)

    def observe_execution(self, snapshot: Any) -> RuntimeTelemetryResult:
        before_metrics = self._metric_count()
        before_alerts = self._alert_count()
        self.pipeline.evaluate_execution(snapshot)
        return self._result("execution", before_metrics, before_alerts)

    def observe_performance(self, snapshot: PerformanceMonitoringSnapshot) -> RuntimeTelemetryResult:
        before_metrics = self._metric_count()
        before_alerts = self._alert_count()
        self.pipeline.evaluate_performance(snapshot)
        return self._result("performance", before_metrics, before_alerts)

    def observe_regime(self, snapshot: RegimeMonitoringSnapshot) -> RuntimeTelemetryResult:
        before_metrics = self._metric_count()
        before_alerts = self._alert_count()
        self.pipeline.evaluate_regime(snapshot)
        return self._result("regime", before_metrics, before_alerts)

    def report(self) -> MonitoringIntegrationReport:
        return MonitoringIntegration(self.engine).report()

    def dashboard(self) -> dict[str, Any]:
        return snapshot_payload(self.engine.snapshot())
