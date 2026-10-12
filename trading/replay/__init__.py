"""Module M5 — Historical Replay & Validation subsystem for STOCK_BOT.

Exports canonical replay contracts, deterministic replay clock, point-in-time causality
validators, data loaders, trade simulation engine, metrics calculators, walk-forward
and ablation validators, persistent storage, and report generators.
"""
from __future__ import annotations

from trading.replay.causality import (
    PointInTimeResearchReconstructor,
    PointInTimeValidator,
)
from trading.replay.clock import ReplayClock
from trading.replay.contracts import (
    CausalityViolation,
    DataQualityIssue,
    LookaheadProtectionMode,
    MissingDataPolicy,
    ReplayConfig,
    ReplayDecisionStep,
    ReplayMetrics,
    ReplayResult,
    ReplayStatus,
    SimulatedFill,
    SimulatedTrade,
)
from trading.replay.data import (
    DataQualityValidator,
    HistoricalReplayDataLoader,
)
from trading.replay.engine import HistoricalReplayEngine
from trading.replay.metrics import MetricsCalculator
from trading.replay.reporting import ReplayReporter
from trading.replay.simulation import ExecutionSimulator
from trading.replay.store import ReplayStore
from trading.replay.validation import (
    AblationComparison,
    AblationEngine,
    WalkForwardResult,
    WalkForwardSplit,
    WalkForwardValidator,
)

__all__ = [
    # Contracts
    "CausalityViolation",
    "DataQualityIssue",
    "LookaheadProtectionMode",
    "MissingDataPolicy",
    "ReplayConfig",
    "ReplayDecisionStep",
    "ReplayMetrics",
    "ReplayResult",
    "ReplayStatus",
    "SimulatedFill",
    "SimulatedTrade",
    # Clock
    "ReplayClock",
    # Causality
    "PointInTimeResearchReconstructor",
    "PointInTimeValidator",
    # Data
    "DataQualityValidator",
    "HistoricalReplayDataLoader",
    # Engine & Simulation
    "ExecutionSimulator",
    "HistoricalReplayEngine",
    # Metrics & Reporting
    "MetricsCalculator",
    "ReplayReporter",
    # Storage & Persistence
    "ReplayStore",
    # Validation & Ablation
    "AblationComparison",
    "AblationEngine",
    "WalkForwardResult",
    "WalkForwardSplit",
    "WalkForwardValidator",
]
