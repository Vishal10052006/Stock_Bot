"""Comprehensive deterministic tests for Phase 20: Promotion Governance & Champion/Challenger Controller.

Covers:
- Section 2: Explicit Promotion Eligibility (Lifecycle status, champion parent match, lineage, fingerprints)
- Section 3: Deterministic Promotion Gate (BLOCKED, REJECTED, PENDING_APPROVAL)
- Section 4: Human Authorization Enforcement (Dual-role, distinct reviewers, fingerprint binding, stale rejection)
- Section 5: Champion/Challenger Lifecycle (Immutable version lineage, append-only history)
- Section 6: Controlled Release & Rollback (Paper controlled stage, regression detection, rollback, broker lock)
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import pytest

from candidate_improvement.champion_controller import (
    ChampionController,
    GovernanceApprovalError,
    LiveTradingLockedError,
    PromotionStateError,
    assert_live_broker_locked,
)
from candidate_improvement.models import (
    CandidateComparisonMetrics,
    CandidateComparisonReport,
    CandidateImprovementProposal,
    CandidateStatus,
    ChampionRecord,
    HumanApproval,
    HumanApprovalRole,
    PromotionDecisionRecord,
    PromotionDecisionState,
    PromotionPolicy,
)
from candidate_improvement.promotion_gate import PromotionGate
from candidate_improvement.store import CandidateImprovementStore


@pytest.fixture
def baseline_fingerprint() -> str:
    return "a" * 64


@pytest.fixture
def candidate_proposal(baseline_fingerprint: str) -> CandidateImprovementProposal:
    return CandidateImprovementProposal(
        candidate_id="CAND-TEST-001",
        status=CandidateStatus.ELIGIBLE_FOR_REVIEW,
        hypothesis="Tighter RVOL filter reduces false breakouts",
        rationale="Error analysis indicates regime transition whipsaws",
        source_learning_fingerprint="b" * 64,
        source_trade_ids=("TRADE-001", "TRADE-002"),
        baseline_strategy_fingerprint=baseline_fingerprint,
        parameter_changes=(("baseline.minimum_rvol", "1.25"),),
        experiment_definition_fingerprint="c" * 64,
        evidence_confidence=0.88,
        evidence_count=2,
        parent_version="STRAT-v1.0",
        candidate_strategy_fingerprint="d" * 64,
        source_evidence_ids=("EVID-001",),
        dataset_version="DATA-v1.0",
        feature_version="FEAT-v1.0",
        model_version="MOD-v1.0",
        strategy_version="STRAT-v1.1",
        experiment_id="EXP-001",
        created_at="2026-10-23T10:00:00+00:00",
        causal_cutoff="2026-10-23T09:15:00+00:00",
    )


@pytest.fixture
def valid_evaluation_report(
    candidate_proposal: CandidateImprovementProposal,
    baseline_fingerprint: str,
) -> CandidateComparisonReport:
    b_metrics = CandidateComparisonMetrics(
        net_pnl=100.0,
        expectancy=10.0,
        max_drawdown=0.10,
        trade_count=20,
        win_rate=0.55,
        profit_factor=1.6,
    )
    c_metrics = CandidateComparisonMetrics(
        net_pnl=150.0,
        expectancy=15.0,
        max_drawdown=0.08,
        trade_count=20,
        win_rate=0.60,
        profit_factor=1.9,
    )
    return CandidateComparisonReport(
        candidate_id=candidate_proposal.candidate_id,
        baseline_fingerprint=baseline_fingerprint,
        candidate_fingerprint=candidate_proposal.fingerprint,
        baseline_metrics=b_metrics,
        candidate_metrics=c_metrics,
        leakage_passed=True,
        oos_passed=True,
        walk_forward_passed=True,
        sample_size_passed=True,
        decision=CandidateStatus.ELIGIBLE_FOR_REVIEW,
        rejection_reasons=(),
        limitations=(),
        created_at="2026-10-23T10:30:00+00:00",
    )


@pytest.fixture
def initial_champion() -> ChampionRecord:
    return ChampionRecord(
        champion_id="CHAMP-INIT-001",
        champion_version="STRAT-v1.0",
        parent_lineage=None,
        candidate_id=None,
        candidate_fingerprint=None,
        promotion_decision_id=None,
        promotion_decision_fingerprint=None,
        release_status="ACTIVE",
        strategy_config_fingerprint="init_fp",
        parameter_changes=(),
        regression_evidence=(),
        rollback_target=None,
        rollback_reason=None,
        created_at="2026-10-01T00:00:00+00:00",
    )


# ============================================================================
# 1. Section 2 & 3: Promotion Gate & Eligibility Tests
# ============================================================================


class TestPromotionEligibilityAndGate:
    def test_eligible_candidate_evaluates_to_pending_approval(
        self,
        candidate_proposal: CandidateImprovementProposal,
        valid_evaluation_report: CandidateComparisonReport,
        baseline_fingerprint: str,
    ) -> None:
        gate = PromotionGate()
        decision = gate.evaluate_for_promotion(
            candidate=candidate_proposal,
            evaluation_report=valid_evaluation_report,
            current_champion_version="STRAT-v1.0",
            expected_baseline_fingerprint=baseline_fingerprint,
        )

        assert decision.decision_state is PromotionDecisionState.PENDING_APPROVAL
        assert decision.candidate_id == candidate_proposal.candidate_id
        assert decision.baseline_version == "STRAT-v1.0"
        assert decision.proposed_champion_version == "STRAT-v1.1"
        assert decision.validation_outcomes["leakage_audit_passed"] is True
        assert decision.validation_outcomes["out_of_sample_passed"] is True
        assert decision.validation_outcomes["walk_forward_passed"] is True
        assert decision.validation_outcomes["net_pnl_improved"] is True
        assert len(decision.blocking_reasons) == 0
        assert "LEAD_RESEARCHER" in decision.required_approval_roles
        assert "RISK_OFFICER" in decision.required_approval_roles

    def test_candidate_not_eligible_for_review_is_blocked(
        self,
        candidate_proposal: CandidateImprovementProposal,
        valid_evaluation_report: CandidateComparisonReport,
        baseline_fingerprint: str,
    ) -> None:
        proposed_cand = candidate_proposal.with_status(CandidateStatus.PROPOSED)
        gate = PromotionGate()
        decision = gate.evaluate_for_promotion(
            candidate=proposed_cand,
            evaluation_report=valid_evaluation_report,
            current_champion_version="STRAT-v1.0",
            expected_baseline_fingerprint=baseline_fingerprint,
        )

        assert decision.decision_state is PromotionDecisionState.BLOCKED
        assert any("LIFECYCLE_STATUS_INVALID" in r for r in decision.blocking_reasons)

    def test_parent_champion_mismatch_is_blocked(
        self,
        candidate_proposal: CandidateImprovementProposal,
        valid_evaluation_report: CandidateComparisonReport,
        baseline_fingerprint: str,
    ) -> None:
        gate = PromotionGate()
        decision = gate.evaluate_for_promotion(
            candidate=candidate_proposal,
            evaluation_report=valid_evaluation_report,
            current_champion_version="STRAT-v2.0",  # candidate parent is STRAT-v1.0
            expected_baseline_fingerprint=baseline_fingerprint,
        )

        assert decision.decision_state is PromotionDecisionState.BLOCKED
        assert any("PARENT_CHAMPION_MISMATCH" in r for r in decision.blocking_reasons)

    def test_altered_candidate_fingerprint_is_blocked(
        self,
        candidate_proposal: CandidateImprovementProposal,
        baseline_fingerprint: str,
    ) -> None:
        b_metrics = CandidateComparisonMetrics(100.0, 10.0, 0.10, 20, 0.55, 1.6)
        c_metrics = CandidateComparisonMetrics(150.0, 15.0, 0.08, 20, 0.60, 1.9)
        tampered_report = CandidateComparisonReport(
            candidate_id=candidate_proposal.candidate_id,
            baseline_fingerprint=baseline_fingerprint,
            candidate_fingerprint="f" * 64,  # Does not match candidate proposal fingerprint
            baseline_metrics=b_metrics,
            candidate_metrics=c_metrics,
            leakage_passed=True,
            oos_passed=True,
            walk_forward_passed=True,
            sample_size_passed=True,
            decision=CandidateStatus.ELIGIBLE_FOR_REVIEW,
        )

        gate = PromotionGate()
        decision = gate.evaluate_for_promotion(
            candidate=candidate_proposal,
            evaluation_report=tampered_report,
            current_champion_version="STRAT-v1.0",
            expected_baseline_fingerprint=baseline_fingerprint,
        )

        assert decision.decision_state is PromotionDecisionState.BLOCKED
        assert any("FINGERPRINT_MISMATCH" in r for r in decision.blocking_reasons)

    def test_leakage_audit_failure_is_blocked(
        self,
        candidate_proposal: CandidateImprovementProposal,
        baseline_fingerprint: str,
    ) -> None:
        b_metrics = CandidateComparisonMetrics(100.0, 10.0, 0.10, 20, 0.55, 1.6)
        c_metrics = CandidateComparisonMetrics(150.0, 15.0, 0.08, 20, 0.60, 1.9)
        leaked_report = CandidateComparisonReport(
            candidate_id=candidate_proposal.candidate_id,
            baseline_fingerprint=baseline_fingerprint,
            candidate_fingerprint=candidate_proposal.fingerprint,
            baseline_metrics=b_metrics,
            candidate_metrics=c_metrics,
            leakage_passed=False,  # Leakage detected
            oos_passed=True,
            walk_forward_passed=True,
            sample_size_passed=True,
            decision=CandidateStatus.BLOCKED,
            rejection_reasons=("DATASET_LOOKAHEAD",),
        )

        gate = PromotionGate()
        decision = gate.evaluate_for_promotion(
            candidate=candidate_proposal,
            evaluation_report=leaked_report,
            current_champion_version="STRAT-v1.0",
            expected_baseline_fingerprint=baseline_fingerprint,
        )

        assert decision.decision_state is PromotionDecisionState.BLOCKED
        assert any("LEAKAGE_AUDIT_FAILED" in r for r in decision.blocking_reasons)

    def test_walk_forward_failure_is_rejected(
        self,
        candidate_proposal: CandidateImprovementProposal,
        baseline_fingerprint: str,
    ) -> None:
        b_metrics = CandidateComparisonMetrics(100.0, 10.0, 0.10, 20, 0.55, 1.6)
        c_metrics = CandidateComparisonMetrics(150.0, 15.0, 0.08, 20, 0.60, 1.9)
        wf_failed_report = CandidateComparisonReport(
            candidate_id=candidate_proposal.candidate_id,
            baseline_fingerprint=baseline_fingerprint,
            candidate_fingerprint=candidate_proposal.fingerprint,
            baseline_metrics=b_metrics,
            candidate_metrics=c_metrics,
            leakage_passed=True,
            oos_passed=True,
            walk_forward_passed=False,  # WF failed
            sample_size_passed=True,
            decision=CandidateStatus.REJECTED,
            rejection_reasons=("WF_FOLD_INCONSISTENCY",),
        )

        gate = PromotionGate()
        decision = gate.evaluate_for_promotion(
            candidate=candidate_proposal,
            evaluation_report=wf_failed_report,
            current_champion_version="STRAT-v1.0",
            expected_baseline_fingerprint=baseline_fingerprint,
        )

        assert decision.decision_state is PromotionDecisionState.REJECTED
        assert any("WALK_FORWARD_FAILED" in r for r in decision.blocking_reasons)

    def test_inferior_net_performance_is_rejected(
        self,
        candidate_proposal: CandidateImprovementProposal,
        baseline_fingerprint: str,
    ) -> None:
        b_metrics = CandidateComparisonMetrics(100.0, 10.0, 0.10, 20, 0.55, 1.6)
        c_metrics = CandidateComparisonMetrics(80.0, 8.0, 0.12, 20, 0.50, 1.4)  # Worse net PnL
        inferior_report = CandidateComparisonReport(
            candidate_id=candidate_proposal.candidate_id,
            baseline_fingerprint=baseline_fingerprint,
            candidate_fingerprint=candidate_proposal.fingerprint,
            baseline_metrics=b_metrics,
            candidate_metrics=c_metrics,
            leakage_passed=True,
            oos_passed=True,
            walk_forward_passed=True,
            sample_size_passed=True,
            decision=CandidateStatus.REJECTED,
        )

        gate = PromotionGate()
        decision = gate.evaluate_for_promotion(
            candidate=candidate_proposal,
            evaluation_report=inferior_report,
            current_champion_version="STRAT-v1.0",
            expected_baseline_fingerprint=baseline_fingerprint,
        )

        assert decision.decision_state is PromotionDecisionState.REJECTED
        assert any("NET_PERFORMANCE_DEGRADED" in r for r in decision.blocking_reasons)


# ============================================================================
# 2. Section 4: Human Authorization & Governance Rules
# ============================================================================


class TestHumanAuthorizationGovernance:
    def test_valid_dual_human_approvals_transition_to_approved_for_release(
        self,
        candidate_proposal: CandidateImprovementProposal,
        valid_evaluation_report: CandidateComparisonReport,
        baseline_fingerprint: str,
    ) -> None:
        store = CandidateImprovementStore(":memory:")
        store.save_proposal(candidate_proposal)
        store.save_evaluation(valid_evaluation_report)

        gate = PromotionGate()
        decision = gate.evaluate_for_promotion(
            candidate=candidate_proposal,
            evaluation_report=valid_evaluation_report,
            current_champion_version="STRAT-v1.0",
            expected_baseline_fingerprint=baseline_fingerprint,
        )
        store.save_promotion_decision(decision)

        controller = ChampionController(store=store)

        now_iso = datetime.now(timezone.utc).isoformat()
        approval_lead = HumanApproval(
            approval_id="APP-001",
            reviewer_id="REV-LEAD-ALICE",
            reviewer_role=HumanApprovalRole.LEAD_RESEARCHER.value,
            candidate_id=candidate_proposal.candidate_id,
            candidate_fingerprint=candidate_proposal.fingerprint,
            evaluation_fingerprint=valid_evaluation_report.fingerprint,
            release_intent="CONTROLLED_PAPER_RELEASE",
            approved_at=now_iso,
            notes="Sign-off: OOS robust across 5 folds",
        )
        approval_risk = HumanApproval(
            approval_id="APP-002",
            reviewer_id="REV-RISK-BOB",
            reviewer_role=HumanApprovalRole.RISK_OFFICER.value,
            candidate_id=candidate_proposal.candidate_id,
            candidate_fingerprint=candidate_proposal.fingerprint,
            evaluation_fingerprint=valid_evaluation_report.fingerprint,
            release_intent="CONTROLLED_PAPER_RELEASE",
            approved_at=now_iso,
            notes="Risk Sign-off: Drawdown degradation is negative (improved)",
        )

        approved_decision = controller.apply_human_approvals(
            decision=decision,
            approvals=(approval_lead, approval_risk),
        )

        assert approved_decision.decision_state is PromotionDecisionState.APPROVED_FOR_CONTROLLED_RELEASE
        assert len(approved_decision.approvals) == 2
        assert "REV-LEAD-ALICE" in approved_decision.decided_by
        assert "REV-RISK-BOB" in approved_decision.decided_by

    def test_self_approval_dual_authorization_violation_fails_closed(
        self,
        candidate_proposal: CandidateImprovementProposal,
        valid_evaluation_report: CandidateComparisonReport,
        baseline_fingerprint: str,
    ) -> None:
        store = CandidateImprovementStore(":memory:")
        gate = PromotionGate()
        decision = gate.evaluate_for_promotion(
            candidate=candidate_proposal,
            evaluation_report=valid_evaluation_report,
            current_champion_version="STRAT-v1.0",
            expected_baseline_fingerprint=baseline_fingerprint,
        )
        store.save_promotion_decision(decision)

        controller = ChampionController(store=store)
        now_iso = datetime.now(timezone.utc).isoformat()

        # Alice attempts to sign as both LEAD_RESEARCHER and RISK_OFFICER
        app1 = HumanApproval(
            approval_id="APP-001",
            reviewer_id="REV-ALICE",
            reviewer_role=HumanApprovalRole.LEAD_RESEARCHER.value,
            candidate_id=candidate_proposal.candidate_id,
            candidate_fingerprint=candidate_proposal.fingerprint,
            evaluation_fingerprint=valid_evaluation_report.fingerprint,
            release_intent="CONTROLLED_PAPER_RELEASE",
            approved_at=now_iso,
        )
        app2 = HumanApproval(
            approval_id="APP-002",
            reviewer_id="REV-ALICE",  # Same reviewer!
            reviewer_role=HumanApprovalRole.RISK_OFFICER.value,
            candidate_id=candidate_proposal.candidate_id,
            candidate_fingerprint=candidate_proposal.fingerprint,
            evaluation_fingerprint=valid_evaluation_report.fingerprint,
            release_intent="CONTROLLED_PAPER_RELEASE",
            approved_at=now_iso,
        )

        with pytest.raises(GovernanceApprovalError, match="Dual authorization violation"):
            controller.apply_human_approvals(decision, (app1, app2))

    def test_mismatched_candidate_fingerprint_invalidates_approval(
        self,
        candidate_proposal: CandidateImprovementProposal,
        valid_evaluation_report: CandidateComparisonReport,
        baseline_fingerprint: str,
    ) -> None:
        store = CandidateImprovementStore(":memory:")
        gate = PromotionGate()
        decision = gate.evaluate_for_promotion(
            candidate=candidate_proposal,
            evaluation_report=valid_evaluation_report,
            current_champion_version="STRAT-v1.0",
            expected_baseline_fingerprint=baseline_fingerprint,
        )
        controller = ChampionController(store=store)

        now_iso = datetime.now(timezone.utc).isoformat()
        approval = HumanApproval(
            approval_id="APP-001",
            reviewer_id="REV-LEAD-ALICE",
            reviewer_role=HumanApprovalRole.LEAD_RESEARCHER.value,
            candidate_id=candidate_proposal.candidate_id,
            candidate_fingerprint="e" * 64,  # Wrong fingerprint
            evaluation_fingerprint=valid_evaluation_report.fingerprint,
            release_intent="CONTROLLED_PAPER_RELEASE",
            approved_at=now_iso,
        )

        with pytest.raises(GovernanceApprovalError, match="candidate fingerprint mismatch"):
            controller.apply_human_approvals(decision, (approval,))

    def test_stale_approval_fails_closed(
        self,
        candidate_proposal: CandidateImprovementProposal,
        valid_evaluation_report: CandidateComparisonReport,
        baseline_fingerprint: str,
    ) -> None:
        store = CandidateImprovementStore(":memory:")
        gate = PromotionGate()
        decision = gate.evaluate_for_promotion(
            candidate=candidate_proposal,
            evaluation_report=valid_evaluation_report,
            current_champion_version="STRAT-v1.0",
            expected_baseline_fingerprint=baseline_fingerprint,
        )
        controller = ChampionController(store=store, policy=PromotionPolicy(max_approval_age_hours=24.0))

        # 48 hours old approval
        stale_time = (datetime.now(timezone.utc) - timedelta(hours=48)).isoformat()
        app_lead = HumanApproval(
            approval_id="APP-001",
            reviewer_id="REV-LEAD-ALICE",
            reviewer_role=HumanApprovalRole.LEAD_RESEARCHER.value,
            candidate_id=candidate_proposal.candidate_id,
            candidate_fingerprint=candidate_proposal.fingerprint,
            evaluation_fingerprint=valid_evaluation_report.fingerprint,
            release_intent="CONTROLLED_PAPER_RELEASE",
            approved_at=stale_time,
        )
        app_risk = HumanApproval(
            approval_id="APP-002",
            reviewer_id="REV-RISK-BOB",
            reviewer_role=HumanApprovalRole.RISK_OFFICER.value,
            candidate_id=candidate_proposal.candidate_id,
            candidate_fingerprint=candidate_proposal.fingerprint,
            evaluation_fingerprint=valid_evaluation_report.fingerprint,
            release_intent="CONTROLLED_PAPER_RELEASE",
            approved_at=stale_time,
        )

        with pytest.raises(GovernanceApprovalError, match="stale"):
            controller.apply_human_approvals(decision, (app_lead, app_risk))


# ============================================================================
# 3. Section 5 & 6: Champion/Challenger Lifecycle, Release & Rollback
# ============================================================================


class TestChampionLifecycleAndControlledRelease:
    def test_champion_remains_immutable_before_approval(
        self,
        initial_champion: ChampionRecord,
        candidate_proposal: CandidateImprovementProposal,
        valid_evaluation_report: CandidateComparisonReport,
        baseline_fingerprint: str,
    ) -> None:
        store = CandidateImprovementStore(":memory:")
        store.save_champion_record(initial_champion)
        store.save_proposal(candidate_proposal)

        gate = PromotionGate()
        decision = gate.evaluate_for_promotion(
            candidate=candidate_proposal,
            evaluation_report=valid_evaluation_report,
            current_champion_version=initial_champion.champion_version,
            expected_baseline_fingerprint=baseline_fingerprint,
        )
        store.save_promotion_decision(decision)

        # Champion must still be initial champion
        current = store.get_current_champion()
        assert current is not None
        assert current.champion_version == "STRAT-v1.0"
        assert current.release_status == "ACTIVE"

    def test_unapproved_decision_cannot_be_released_to_paper(
        self,
        candidate_proposal: CandidateImprovementProposal,
        valid_evaluation_report: CandidateComparisonReport,
        baseline_fingerprint: str,
    ) -> None:
        store = CandidateImprovementStore(":memory:")
        gate = PromotionGate()
        decision = gate.evaluate_for_promotion(
            candidate=candidate_proposal,
            evaluation_report=valid_evaluation_report,
            current_champion_version="STRAT-v1.0",
            expected_baseline_fingerprint=baseline_fingerprint,
        )
        # Decision is PENDING_APPROVAL, not APPROVED_FOR_CONTROLLED_RELEASE
        controller = ChampionController(store=store)

        with pytest.raises(PromotionStateError, match="Cannot release decision in state PENDING_APPROVAL"):
            controller.controlled_release_to_paper(decision, candidate_proposal)

    def test_successful_authorized_controlled_release(
        self,
        initial_champion: ChampionRecord,
        candidate_proposal: CandidateImprovementProposal,
        valid_evaluation_report: CandidateComparisonReport,
        baseline_fingerprint: str,
    ) -> None:
        store = CandidateImprovementStore(":memory:")
        store.save_champion_record(initial_champion)
        store.save_proposal(candidate_proposal)

        gate = PromotionGate()
        decision = gate.evaluate_for_promotion(
            candidate=candidate_proposal,
            evaluation_report=valid_evaluation_report,
            current_champion_version="STRAT-v1.0",
            expected_baseline_fingerprint=baseline_fingerprint,
        )

        controller = ChampionController(store=store)
        now_iso = datetime.now(timezone.utc).isoformat()
        app_lead = HumanApproval(
            approval_id="APP-001",
            reviewer_id="REV-ALICE",
            reviewer_role=HumanApprovalRole.LEAD_RESEARCHER.value,
            candidate_id=candidate_proposal.candidate_id,
            candidate_fingerprint=candidate_proposal.fingerprint,
            evaluation_fingerprint=valid_evaluation_report.fingerprint,
            release_intent="CONTROLLED_PAPER_RELEASE",
            approved_at=now_iso,
        )
        app_risk = HumanApproval(
            approval_id="APP-002",
            reviewer_id="REV-BOB",
            reviewer_role=HumanApprovalRole.RISK_OFFICER.value,
            candidate_id=candidate_proposal.candidate_id,
            candidate_fingerprint=candidate_proposal.fingerprint,
            evaluation_fingerprint=valid_evaluation_report.fingerprint,
            release_intent="CONTROLLED_PAPER_RELEASE",
            approved_at=now_iso,
        )
        approved_decision = controller.apply_human_approvals(decision, (app_lead, app_risk))

        released_champion = controller.controlled_release_to_paper(
            decision=approved_decision,
            candidate_proposal=candidate_proposal,
        )

        assert released_champion.champion_version == "STRAT-v1.1"
        assert released_champion.release_status == "PAPER_CONTROLLED"
        assert released_champion.parent_lineage == "STRAT-v1.0"
        assert released_champion.rollback_target == "STRAT-v1.0"

        # Previous champion record is preserved in append-only lineage
        history = store.list_champion_records()
        assert len(history) == 2
        assert history[0].champion_version == "STRAT-v1.0"
        assert history[1].champion_version == "STRAT-v1.1"

        # Proposal status advanced to RELEASED
        updated_proposal = store.get_proposal(candidate_proposal.candidate_id)
        assert updated_proposal is not None
        assert updated_proposal.status is CandidateStatus.RELEASED

    def test_release_health_detects_regression_and_triggers_rollback(
        self,
        initial_champion: ChampionRecord,
        candidate_proposal: CandidateImprovementProposal,
        valid_evaluation_report: CandidateComparisonReport,
        baseline_fingerprint: str,
    ) -> None:
        store = CandidateImprovementStore(":memory:")
        store.save_champion_record(initial_champion)
        store.save_proposal(candidate_proposal)

        gate = PromotionGate()
        decision = gate.evaluate_for_promotion(
            candidate=candidate_proposal,
            evaluation_report=valid_evaluation_report,
            current_champion_version="STRAT-v1.0",
            expected_baseline_fingerprint=baseline_fingerprint,
        )
        controller = ChampionController(store=store)
        now_iso = datetime.now(timezone.utc).isoformat()
        app_lead = HumanApproval(
            approval_id="APP-001",
            reviewer_id="REV-ALICE",
            reviewer_role="LEAD_RESEARCHER",
            candidate_id=candidate_proposal.candidate_id,
            candidate_fingerprint=candidate_proposal.fingerprint,
            evaluation_fingerprint=valid_evaluation_report.fingerprint,
            release_intent="CONTROLLED_PAPER_RELEASE",
            approved_at=now_iso,
        )
        app_risk = HumanApproval(
            approval_id="APP-002",
            reviewer_id="REV-BOB",
            reviewer_role="RISK_OFFICER",
            candidate_id=candidate_proposal.candidate_id,
            candidate_fingerprint=candidate_proposal.fingerprint,
            evaluation_fingerprint=valid_evaluation_report.fingerprint,
            release_intent="CONTROLLED_PAPER_RELEASE",
            approved_at=now_iso,
        )
        approved_decision = controller.apply_human_approvals(decision, (app_lead, app_risk))
        controller.controlled_release_to_paper(approved_decision, candidate_proposal)

        # Simulate paper session where candidate experiences unacceptable drawdown
        health = controller.evaluate_release_health(
            candidate_id=candidate_proposal.candidate_id,
            champion_version="STRAT-v1.1",
            paper_trade_count=12,
            paper_net_pnl=-50.0,
            paper_max_drawdown=0.28,  # > 0.25 limit
            paper_win_rate=0.30,
            baseline_max_drawdown=0.10,
        )

        assert health.regression_detected is True
        assert any("PAPER_MAX_DRAWDOWN_BREACH" in r for r in health.regression_reasons)

        # Execute rollback
        restored_champion = controller.rollback(
            candidate_id=candidate_proposal.candidate_id,
            reason="Observed paper drawdown breach (0.28 > 0.25)",
            regression_evidence=health.regression_reasons,
        )

        assert restored_champion.champion_version == "STRAT-v1.0"
        assert restored_champion.release_status == "ACTIVE"
        assert restored_champion.rollback_reason == "Observed paper drawdown breach (0.28 > 0.25)"

        # Full history is 3 records: Initial -> Candidate Release -> Restored Rollback
        history = store.list_champion_records()
        assert len(history) == 3
        assert history[0].champion_version == "STRAT-v1.0"
        assert history[1].champion_version == "STRAT-v1.1"
        assert history[2].champion_version == "STRAT-v1.0"

        # Proposal status marked ROLLED_BACK
        updated_proposal = store.get_proposal(candidate_proposal.candidate_id)
        assert updated_proposal is not None
        assert updated_proposal.status is CandidateStatus.ROLLED_BACK

    def test_live_broker_lock_is_strictly_enforced(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # Verify assert_live_broker_locked passes by default
        assert_live_broker_locked()

        # If someone sets STOCK_BOT_LIVE_BROKER_ENABLED=true, must immediately raise LiveTradingLockedError
        monkeypatch.setenv("STOCK_BOT_LIVE_BROKER_ENABLED", "true")
        with pytest.raises(LiveTradingLockedError, match="CRITICAL GOVERNANCE VIOLATION"):
            assert_live_broker_locked()

    def test_disk_persistence_of_promotion_and_champion_records(
        self,
        tmp_path: Path,
        initial_champion: ChampionRecord,
        candidate_proposal: CandidateImprovementProposal,
        valid_evaluation_report: CandidateComparisonReport,
        baseline_fingerprint: str,
    ) -> None:
        db_file = tmp_path / "promotion_audit.jsonl"
        store1 = CandidateImprovementStore(db_file)
        store1.save_champion_record(initial_champion)
        store1.save_proposal(candidate_proposal)
        store1.save_evaluation(valid_evaluation_report)

        gate = PromotionGate()
        decision = gate.evaluate_for_promotion(
            candidate=candidate_proposal,
            evaluation_report=valid_evaluation_report,
            current_champion_version="STRAT-v1.0",
            expected_baseline_fingerprint=baseline_fingerprint,
        )
        controller1 = ChampionController(store=store1)
        now_iso = datetime.now(timezone.utc).isoformat()
        app_lead = HumanApproval(
            approval_id="APP-001",
            reviewer_id="REV-ALICE",
            reviewer_role="LEAD_RESEARCHER",
            candidate_id=candidate_proposal.candidate_id,
            candidate_fingerprint=candidate_proposal.fingerprint,
            evaluation_fingerprint=valid_evaluation_report.fingerprint,
            release_intent="CONTROLLED_PAPER_RELEASE",
            approved_at=now_iso,
        )
        app_risk = HumanApproval(
            approval_id="APP-002",
            reviewer_id="REV-BOB",
            reviewer_role="RISK_OFFICER",
            candidate_id=candidate_proposal.candidate_id,
            candidate_fingerprint=candidate_proposal.fingerprint,
            evaluation_fingerprint=valid_evaluation_report.fingerprint,
            release_intent="CONTROLLED_PAPER_RELEASE",
            approved_at=now_iso,
        )
        approved_decision = controller1.apply_human_approvals(decision, (app_lead, app_risk))
        controller1.controlled_release_to_paper(approved_decision, candidate_proposal)

        # Instantiate brand-new store from disk
        store2 = CandidateImprovementStore(db_file)

        # Verify candidate proposal restored with RELEASED status
        loaded_proposal = store2.get_proposal(candidate_proposal.candidate_id)
        assert loaded_proposal is not None
        assert loaded_proposal.status is CandidateStatus.RELEASED

        # Verify promotion decision restored
        loaded_decision = store2.get_promotion_decision(candidate_proposal.candidate_id)
        assert loaded_decision is not None
        assert loaded_decision.decision_state is PromotionDecisionState.APPROVED_FOR_CONTROLLED_RELEASE
        assert len(loaded_decision.approvals) == 2

        # Verify champion history restored
        champions = store2.list_champion_records()
        assert len(champions) == 2
        assert champions[0].champion_version == "STRAT-v1.0"
        assert champions[1].champion_version == "STRAT-v1.1"
        assert champions[1].release_status == "PAPER_CONTROLLED"

