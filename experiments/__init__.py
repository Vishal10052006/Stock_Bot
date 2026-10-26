"""Reproducible research experiment contracts."""

from .definition import ExperimentDefinition
from .evaluation import EvaluationReport, evaluate_experiment_record
from .executor import (
    ExperimentExecutionInputs,
    ExperimentLineageExecution,
    execute_validation_experiment,
    execute_validation_experiment_with_lineage,
)
from .failure_analysis import FailureAnalysisReport, FailureFinding, analyze_experiment_failure
from .lineage import LineageRecord, build_lineage
from .monitoring import MonitoringPolicy, MonitoringReport, MonitoringSnapshot, evaluate_monitoring
from .paper_quality import PaperEvidenceQualityReport, assess_paper_evidence
from .paper_journal import PaperEvidenceJournal, PaperEvidenceRecord, persist_paper_decision_run
from .paper_evidence import (
    PaperEvidenceCollector,
    PaperEvidenceReport,
    collect_paper_decision_run,
    PaperEvidenceSnapshot,
    validate_paper_evidence,
)
from .self_learning import LearningGateResult, LearningProposal, validate_learning_proposal
from .record import ExperimentRecord
from .registry import (
    DEFAULT_EXPERIMENT_REGISTRY_PATH,
    ExperimentArtifact,
    ExperimentRegistry,
    ExperimentStatus,
    LineageVerificationReport,
    RegisteredExperiment,
)
from .runner import ExperimentExecution, ExperimentRunner

__all__ = [
    "DEFAULT_EXPERIMENT_REGISTRY_PATH",
    "EvaluationReport",
    "ExperimentArtifact",
    "ExperimentDefinition",
    "ExperimentExecution",
    "ExperimentExecutionInputs",
    "ExperimentLineageExecution",
    "ExperimentRecord",
    "ExperimentRegistry",
    "ExperimentRunner",
    "ExperimentStatus",
    "FailureAnalysisReport",
    "FailureFinding",
    "LearningGateResult",
    "LearningProposal",
    "LineageRecord",
    "LineageVerificationReport",
    "MonitoringPolicy",
    "MonitoringReport",
    "MonitoringSnapshot",
    "PaperEvidenceCollector",
    "PaperEvidenceJournal",
    "PaperEvidenceQualityReport",
    "PaperEvidenceRecord",
    "PaperEvidenceReport",
    "PaperEvidenceSnapshot",
    "RegisteredExperiment",
    "analyze_experiment_failure",
    "assess_paper_evidence",
    "build_lineage",
    "collect_paper_decision_run",
    "evaluate_experiment_record",
    "evaluate_monitoring",
    "execute_validation_experiment",
    "execute_validation_experiment_with_lineage",
    "persist_paper_decision_run",
    "validate_learning_proposal",
    "validate_paper_evidence",
]
