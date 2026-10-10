"""MAAHI — Autonomous Trading Research & Execution Operating System (JARVIS Mode).

Phase 20 Implementation:
- M20.1: Runtime Orchestrator
- M20.2: Real-time Live Market Feed & Candlestick Stream
- Voice & Desk Copilot Interface
"""

from __future__ import annotations

from .hardening import (
    BrokerExecutionLockedError,
    BrokerLockGuard,
    CircuitBreaker,
    CircuitOpenError,
    CircuitState,
    CorrelationContext,
    HealthMonitor,
    IdempotencyStore,
    PathTraversalError,
    PayloadValidationError,
    PermissionDeniedError,
    PermissionManager,
    PermissionType,
    RedactingLogFilter,
    SecretRedactor,
    StructuredLogger,
    SubsystemHealth,
    SystemHealthState,
    atomic_write_file,
    get_correlation_id,
    retry_with_backoff,
    safe_subprocess_run,
    set_correlation_id,
    validate_market_payload,
    validate_safe_path,
)
from .lifecycle import LifecycleStage, MaahiLifecycleOrchestrator
from .market_feed import MaahiMarketFeed
from .night_research import (
    ApprovedDatasetRecord,
    CandidateArtifactRecord,
    ChronologicalSplit,
    DailyNightSummary,
    DatasetIntegrityError,
    DatasetNotApprovedError,
    DatasetRegistry,
    DatasetStatus,
    GovernanceError,
    HypothesisSpec,
    HypothesisStatus,
    HypothesisStore,
    NightResearchEngine,
    NightResearchPipeline,
    NightSummaryStore,
    ProductionMutationError,
    StrategyComparisonResult,
    TemporalLeakageError,
    create_default_dataset_registry,
)
from .orchestrator import MaahiOrchestrator
from .voice import MaahiVoice

__all__ = [
    "ApprovedDatasetRecord",
    "BrokerExecutionLockedError",
    "BrokerLockGuard",
    "CandidateArtifactRecord",
    "ChronologicalSplit",
    "CircuitBreaker",
    "CircuitOpenError",
    "CircuitState",
    "CorrelationContext",
    "DailyNightSummary",
    "DatasetIntegrityError",
    "DatasetNotApprovedError",
    "DatasetRegistry",
    "DatasetStatus",
    "GovernanceError",
    "HealthMonitor",
    "HypothesisSpec",
    "HypothesisStatus",
    "HypothesisStore",
    "IdempotencyStore",
    "LifecycleStage",
    "MaahiLifecycleOrchestrator",
    "MaahiMarketFeed",
    "MaahiOrchestrator",
    "MaahiVoice",
    "NightResearchEngine",
    "NightResearchPipeline",
    "NightSummaryStore",
    "PathTraversalError",
    "PayloadValidationError",
    "PermissionDeniedError",
    "PermissionManager",
    "PermissionType",
    "ProductionMutationError",
    "RedactingLogFilter",
    "SecretRedactor",
    "StrategyComparisonResult",
    "StructuredLogger",
    "SubsystemHealth",
    "SystemHealthState",
    "TemporalLeakageError",
    "atomic_write_file",
    "get_correlation_id",
    "retry_with_backoff",
    "safe_subprocess_run",
    "set_correlation_id",
    "validate_market_payload",
    "validate_safe_path",
]

