"""Trade Intelligence: AI Failure Diagnosis & Continuous Learning Package."""

from trade_intelligence.contracts import (
    AuthoritativeOutcomeEventType,
    ExternalNewsItem,
    FailureHypothesis,
    HypothesisEvaluation,
    LearningEligibilityStatus,
    LearningExperienceRecord,
    RecurringErrorPattern,
    ResponsibleComponent,
    TradeFailureReport,
)
from trade_intelligence.experience_memory import ExperienceLearningMemory
from trade_intelligence.failure_diagnosis import AITradeFailureDiagnosisEngine
from trade_intelligence.learning_bridge import ControlledModelImprovementBridge
from trade_intelligence.pattern_detection import RepeatedMistakeDetector
from trade_intelligence.read_models import (
    ModelIntelligenceWorkspaceView,
    build_model_intelligence_workspace,
)

__all__ = [
    "AITradeFailureDiagnosisEngine",
    "AuthoritativeOutcomeEventType",
    "ControlledModelImprovementBridge",
    "ExperienceLearningMemory",
    "ExternalNewsItem",
    "FailureHypothesis",
    "HypothesisEvaluation",
    "LearningEligibilityStatus",
    "LearningExperienceRecord",
    "ModelIntelligenceWorkspaceView",
    "RecurringErrorPattern",
    "RepeatedMistakeDetector",
    "ResponsibleComponent",
    "TradeFailureReport",
    "build_model_intelligence_workspace",
]
