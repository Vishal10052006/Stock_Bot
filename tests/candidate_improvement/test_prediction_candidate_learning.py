"""Unit tests for Stage 6 Controlled Self-Learning Integration."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from candidate_improvement.engine import CandidateImprovementEngine
from candidate_improvement.models import (
    ALLOWED_CHANGE_FIELDS,
    CandidateComparisonMetrics,
    CandidateComparisonReport,
    CandidateImprovementProposal,
    CandidateStatus,
    PromotionDecisionState,
)
from candidate_improvement.promotion_gate import PromotionGate
from experiments.definition import ExperimentDefinition
from learning.models import ErrorClass, LearningExperience, LearningPattern


def test_learning_experience_construction_and_validation() -> None:
    exp = LearningExperience(
        pattern=LearningPattern.COST_DRAG,
        error_class=ErrorClass.EXECUTION_COST_DRAG,
        symbol="UNIVERSE",
        evidence_count=2,
        population_count=100,
        occurrence_rate=0.02,
        confidence=0.90,
        average_reward=-0.0014,
        total_reward=-0.0028,
        source_trade_ids=("T1", "T2"),
        rationale="Friction drag exceeding gross return",
    )
    assert exp.pattern == LearningPattern.COST_DRAG
    assert exp.evidence_count == 2
    assert len(exp.source_trade_ids) == 2
    assert exp.fingerprint is not None


def test_candidate_improvement_proposal_whitelisted_fields() -> None:
    engine = CandidateImprovementEngine()
    base_fp = hashlib.sha256(b"baseline_trend_v1").hexdigest()

    param_changes = {
        "prediction_min_probability": 0.30,
        "prediction_min_margin": 0.05,
        "require_prediction_direction_alignment": True,
    }
    # Verify all param changes are in ALLOWED_CHANGE_FIELDS
    for field_name in param_changes:
        assert field_name in ALLOWED_CHANGE_FIELDS

    exp_def = ExperimentDefinition(
        experiment_id="EXP-TEST-001",
        research_question="Does prediction filtering eliminate cost drag?",
        hypothesis="Calibrated model probabilities prevent low-expectancy trades.",
        failure_criterion="Net PnL <= 0",
        dataset_version="phase9_dataset_v1",
        code_version="feat/module1",
        period_start="2026-06-29",
        period_end="2026-09-11",
        symbols=("BAJAJ-AUTO", "SHRIRAMFIN"),
        method="WALK_FORWARD",
        allowed_change=tuple(param_changes.keys()),
    )

    experience = LearningExperience(
        pattern=LearningPattern.COST_DRAG,
        error_class=ErrorClass.EXECUTION_COST_DRAG,
        symbol="UNIVERSE",
        evidence_count=1,
        population_count=10,
        occurrence_rate=0.10,
        confidence=0.85,
        average_reward=-0.0014,
        total_reward=-0.0014,
        source_trade_ids=("T1",),
        rationale="Friction drag",
    )

    proposal = engine.propose(
        experience=experience,
        baseline_strategy_fingerprint=base_fp,
        parameter_changes=param_changes,
        experiment_definition=exp_def,
        candidate_id="CANDIDATE-TEST-v1",
        parent_version="STRAT-v1.0",
        dataset_version="phase9_v1",
        feature_version="v2_enhanced_24",
        model_version="hist_gb_v2",
        strategy_version="STRAT-PRED-v2.0",
        causal_cutoff="2026-09-11T14:30:00Z",
    )

    assert isinstance(proposal, CandidateImprovementProposal)
    assert proposal.candidate_id == "CANDIDATE-TEST-v1"
    assert proposal.status == CandidateStatus.PROPOSED
    assert dict(proposal.parameter_changes)["prediction_min_probability"] == "0.3"


def test_promotion_gate_fails_closed_on_insufficient_sample() -> None:
    base_fp = hashlib.sha256(b"baseline_trend_v1").hexdigest()
    engine = CandidateImprovementEngine()
    exp_def = ExperimentDefinition(
        experiment_id="EXP-TEST-002",
        research_question="Does prediction filtering eliminate cost drag?",
        hypothesis="Calibrated model probabilities prevent low-expectancy trades.",
        failure_criterion="Net PnL <= 0",
        dataset_version="phase9_dataset_v1",
        code_version="feat/module1",
        period_start="2026-06-29",
        period_end="2026-09-11",
        symbols=("BAJAJ-AUTO",),
        method="WALK_FORWARD",
        allowed_change=("prediction_min_probability",),
    )
    experience = LearningExperience(
        pattern=LearningPattern.COST_DRAG,
        error_class=ErrorClass.EXECUTION_COST_DRAG,
        symbol="UNIVERSE",
        evidence_count=1,
        population_count=10,
        occurrence_rate=0.10,
        confidence=0.85,
        average_reward=-0.0014,
        total_reward=-0.0014,
        source_trade_ids=("T1",),
        rationale="Friction drag",
    )
    proposal = engine.propose(
        experience=experience,
        baseline_strategy_fingerprint=base_fp,
        parameter_changes={"prediction_min_probability": 0.30},
        experiment_definition=exp_def,
        candidate_id="CANDIDATE-TEST-v2",
        parent_version="STRAT-v1.0",
    )

    base_m = CandidateComparisonMetrics(
        net_pnl=-592.91, expectancy=-16.47, max_drawdown=956.66, trade_count=36, win_rate=0.58, profit_factor=0.76
    )
    cand_m = CandidateComparisonMetrics(
        net_pnl=0.0, expectancy=0.0, max_drawdown=0.0, trade_count=0, win_rate=0.0, profit_factor=0.0
    )
    report = CandidateComparisonReport(
        candidate_id="CANDIDATE-TEST-v2",
        baseline_fingerprint=base_fp,
        candidate_fingerprint=proposal.candidate_strategy_fingerprint,
        baseline_metrics=base_m,
        candidate_metrics=cand_m,
        leakage_passed=True,
        oos_passed=True,
        walk_forward_passed=True,
        sample_size_passed=False,
        decision=CandidateStatus.RESEARCH,
    )
    gate = PromotionGate()
    decision_record = gate.evaluate_for_promotion(proposal, report, "STRAT-v1.0", base_fp)

    assert decision_record.decision_state == PromotionDecisionState.BLOCKED
    assert any("SAMPLE_SIZE_INSUFFICIENT" in r for r in decision_record.blocking_reasons)


def test_stage6_report_artifact_exists_and_valid() -> None:
    report_path = Path("data/research/stage6_controlled_learning_report.json")
    assert report_path.exists(), "Stage 6 controlled learning report must exist"
    with open(report_path) as f:
        data = json.load(f)
    assert "error_diagnostics" in data
    assert "learning_experiences" in data
    assert "candidate_proposal" in data
    assert "promotion_gate_evaluation" in data
    assert data["promotion_gate_evaluation"]["is_deployable"] is False
