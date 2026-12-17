"""STOCK_BOT Signal Quality Validation Engine.

Provides statistical verification of predictive edge, probability calibration,
trading signal quality, regime robustness, and realistic Indian transaction frictions.
"""

from __future__ import annotations

from validation.contracts import (
    CalibrationStatus,
    ClassPerformance,
    DatasetProvenance,
    ExcursionMetrics,
    FrictionSensitivityScenario,
    IndianTransactionCostBreakdown,
    MarketRegimeReport,
    PaperPerformanceReport,
    PredictionPerformanceMetrics,
    ProbabilityCalibrationReport,
    RegimePerformanceSummary,
    RegimeRecommendation,
    ReliabilityBin,
    RobustnessLeakageAudit,
    ScorecardFactor,
    ScorecardGrade,
    SignalQualityEvaluationResult,
    SignalQualityScorecard,
    TradingSignalQualityReport,
)
from validation.cost_model import IndianCostConfig, IndianIntradayCostModel
from validation.signal_quality_engine import SignalQualityValidationEngine


__all__ = [
    "CalibrationStatus",
    "ClassPerformance",
    "DatasetProvenance",
    "ExcursionMetrics",
    "FrictionSensitivityScenario",
    "IndianCostConfig",
    "IndianIntradayCostModel",
    "IndianTransactionCostBreakdown",
    "MarketRegimeReport",
    "PaperPerformanceReport",
    "PredictionPerformanceMetrics",
    "ProbabilityCalibrationReport",
    "RegimePerformanceSummary",
    "RegimeRecommendation",
    "ReliabilityBin",
    "RobustnessLeakageAudit",
    "ScorecardFactor",
    "ScorecardGrade",
    "SignalQualityEvaluationResult",
    "SignalQualityScorecard",
    "SignalQualityValidationEngine",
    "TradingSignalQualityReport",
]
