"""Controlled Observation & Unified Reliability Monitoring Package."""

from trading.observation.alerting import (
    AlertSeverity,
    MonitoringAlert,
    MonitoringAlertManager,
)
from trading.observation.contracts import (
    IncidentStatus,
    OperationalIncident,
    SessionEvidenceRecord,
    SessionQualificationStatus,
    SustainedObservationSummary,
    SustainedReliabilityMetric,
)
from trading.observation.data_quality import (
    DuplicateEventRecord,
    FeedLatencyDistribution,
    FreshnessStatus,
    MarketDataQualityEngine,
    MarketDataQualityReport,
    MissingCandleRecord,
    SymbolFreshnessRecord,
)
from trading.observation.metric_governance import (
    MetricCategory,
    MetricDefinition,
    MetricEvaluationResult,
    MetricGovernanceRegistry,
    MetricStatus,
    StatisticalType,
    wilson_score_interval,
)
from trading.observation.operational_metrics import (
    CRITICAL_SERVICES,
    OperationalReliabilityEngine,
    OperationalReliabilityReport,
    RecoveryEvent,
    ServiceAvailabilityRecord,
)
from trading.observation.prediction_metrics import (
    CANONICAL_CLASSES,
    CANONICAL_REGIMES,
    CalibrationBin,
    PredictionDriftSummary,
    PredictionReliabilityEngine,
    PredictionReliabilitySummary,
    PredictionTelemetryEvent,
    StratifiedPerformance,
)
from trading.observation.candle_integrity import (
    CandleAnomalyRecord,
    CandleAnomalyType,
    CandleIntegrityReport,
    CandleIntegrityValidator,
)
from trading.observation.feed_continuity import (
    ConnectionState,
    FeedContinuitySessionReport,
    FeedContinuityTracker,
    FeedInterruptionRecord,
    OutageCategory,
)
from trading.observation.session_scheduler import (
    MarketWindowStatus,
    ObservationSessionScheduler,
    PrematureSessionSealingError,
    ScheduledSessionRecord,
    SessionLifecycleState,
)
from trading.observation.daily_scheduler import (
    Clock,
    DailyObservationScheduler,
    PreflightAuditResult,
    SchedulerProcessLockedError,
    SimulatedClock,
    SystemClock,
)
from trading.observation.qualification_protocol import SessionQualificationProtocol
from trading.observation.session_ledger import SessionEvidenceLedger
from trading.observation.unified_monitoring import (
    UnifiedMonitoringSystem,
    UnifiedMonitoringWorkspacePayload,
)

__all__ = [
    # Contracts & Qualification
    "IncidentStatus",
    "OperationalIncident",
    "SessionEvidenceLedger",
    "SessionEvidenceRecord",
    "SessionQualificationProtocol",
    "SessionQualificationStatus",
    "SustainedObservationSummary",
    "SustainedReliabilityMetric",
    "wilson_score_interval",
    # Candle Integrity
    "CandleAnomalyRecord",
    "CandleAnomalyType",
    "CandleIntegrityReport",
    "CandleIntegrityValidator",
    # Feed Continuity
    "ConnectionState",
    "FeedContinuitySessionReport",
    "FeedContinuityTracker",
    "FeedInterruptionRecord",
    "OutageCategory",
    # Session Scheduler & Lifecycle
    "MarketWindowStatus",
    "ObservationSessionScheduler",
    "PrematureSessionSealingError",
    "ScheduledSessionRecord",
    "SessionLifecycleState",
    "DailyObservationScheduler",
    "Clock",
    "SystemClock",
    "SimulatedClock",
    "PreflightAuditResult",
    "SchedulerProcessLockedError",
    # Metric Governance
    "MetricCategory",
    "MetricDefinition",
    "MetricEvaluationResult",
    "MetricGovernanceRegistry",
    "MetricStatus",
    "StatisticalType",
    # Prediction Metrics
    "CANONICAL_CLASSES",
    "CANONICAL_REGIMES",
    "CalibrationBin",
    "PredictionDriftSummary",
    "PredictionReliabilityEngine",
    "PredictionReliabilitySummary",
    "PredictionTelemetryEvent",
    "StratifiedPerformance",
    # Data Quality
    "DuplicateEventRecord",
    "FeedLatencyDistribution",
    "FreshnessStatus",
    "MarketDataQualityEngine",
    "MarketDataQualityReport",
    "MissingCandleRecord",
    "SymbolFreshnessRecord",
    # Operational Metrics
    "CRITICAL_SERVICES",
    "OperationalReliabilityEngine",
    "OperationalReliabilityReport",
    "RecoveryEvent",
    "ServiceAvailabilityRecord",
    # Alerting
    "AlertSeverity",
    "MonitoringAlert",
    "MonitoringAlertManager",
    # Unified System
    "UnifiedMonitoringSystem",
    "UnifiedMonitoringWorkspacePayload",
]
