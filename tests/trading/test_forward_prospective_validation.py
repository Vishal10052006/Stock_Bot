"""Regression and Unit Test Suite for Forward Prospective Validation.

Validates:
1. ProspectiveDecisionJournal schema, immutability, ring buffer, and SHA-256 checksum.
2. FirstPassageMonitor causal bar tracking, target first, stop first, and same-candle dual-touch ambiguity.
3. Conservative risk accounting for same-candle dual-touch (-1.0R, net of 14.0 bps friction).
4. ForwardValidationMetrics calculation, Brier score, log loss, and Milestone A/B/C governance.
5. Invariant: live_broker_locked must remain True at all times.
"""

from __future__ import annotations

import json
from pathlib import Path
import pytest

from trading.decision.canonical_pipeline import (
    CanonicalTradeDecision,
    evaluate_canonical_decision,
)
from trading.monitoring.first_passage_monitor import (
    FirstPassageMonitor,
    FirstPassageOutcomeRecord,
    FirstPassageOutcomeStatus,
)
from trading.monitoring.forward_metrics import (
    ForwardValidationMetrics,
    compute_forward_validation_metrics,
)
from trading.monitoring.prospective_journal import (
    ProspectiveDecisionJournal,
    ProspectiveDecisionRecord,
)


@pytest.fixture
def temp_journal_dir(tmp_path: Path) -> Path:
    journal_dir = tmp_path / "journal"
    journal_dir.mkdir(parents=True, exist_ok=True)
    ProspectiveDecisionJournal.reset_instance_for_testing()
    yield journal_dir
    ProspectiveDecisionJournal.reset_instance_for_testing()


def test_prospective_decision_record_schema_and_checksum(temp_journal_dir: Path) -> None:
    """Verify that ProspectiveDecisionRecord enforces complete 24-field schema and SHA-256 checksum."""
    journal = ProspectiveDecisionJournal(root_dir=temp_journal_dir, ring_buffer_size=10)

    # Build a sample canonical decision
    decision = CanonicalTradeDecision(
        decision_id="DEC-TCS-20261118-A1B2C3D4",
        symbol="TCS",
        timestamp="2026-11-18T10:00:00+00:00",
        session_date="2026-11-18",
        current_price=2400.0,
        direction="LONG",
        decision_status="QUALIFIED_ACTIONABLE",
        decision_state="QUALIFIED_SETUP",
        is_actionable=True,
        entry_trigger_status="TRIGGERED",
        display_signal="BUY",
        entry_reference=2400.0,
        stop_loss=2380.0,
        target_price=2430.0,
        risk_reward=1.5,
        obstacle_clearance_r=2.1,
        market_structure_status="ENTRY_VALIDATED",
        market_structure_explanation="Clear path to target",
        risk_status="APPROVED",
        risk_reason="Risk parameters within acceptable limits",
        p_long=0.68,
        p_short=0.15,
        p_no_edge=0.17,
        p_target_first=0.65,
        p_stop_first=0.25,
        p_time_expiry=0.10,
        expected_net_bps=25.0,
        ci_95_lower_bps=8.0,
        blocking_reasons=(),
        audit_trace={},
        live_broker_locked=True,
    )

    rec = journal.record_canonical_decision(decision)

    assert isinstance(rec, ProspectiveDecisionRecord)
    assert rec.decision_id == "DEC-TCS-20261118-A1B2C3D4"
    assert rec.symbol == "TCS"
    assert rec.session_date == "2026-11-18"
    assert rec.final_decision_status == "ACTIONABLE"
    assert rec.expected_transaction_costs_bps == 14.0
    assert rec.expected_gross_return_bps == 39.0
    assert rec.expected_net_return_bps == 25.0
    assert rec.obstacle_clearance_r == 2.1
    assert len(rec.sha256_checksum) == 64
    assert rec.live_broker_locked is True

    # Verify disk persistence
    journal_path = temp_journal_dir / "prospective_decisions_20261118.jsonl"
    assert journal_path.exists()
    lines = journal_path.read_text(encoding="utf-8").strip().split("\n")
    assert len(lines) == 1
    disk_data = json.loads(lines[0])
    assert disk_data["decision_id"] == "DEC-TCS-20261118-A1B2C3D4"
    assert disk_data["sha256_checksum"] == rec.sha256_checksum


def test_prospective_decision_ring_buffer(temp_journal_dir: Path) -> None:
    """Verify that the in-memory ring buffer retains the bounded number of entries."""
    journal = ProspectiveDecisionJournal(root_dir=temp_journal_dir, ring_buffer_size=5)

    for i in range(10):
        decision = CanonicalTradeDecision(
            decision_id=f"DEC-INFY-20261118-{i:08d}",
            symbol="INFY",
            timestamp="2026-11-18T10:00:00+00:00",
            session_date="2026-11-18",
            current_price=1400.0 + i,
            direction="LONG",
            decision_status="QUALIFIED_ACTIONABLE",
            decision_state="QUALIFIED_SETUP",
            is_actionable=True,
            entry_trigger_status="TRIGGERED",
            display_signal="BUY",
            entry_reference=1400.0 + i,
            stop_loss=1390.0,
            target_price=1415.0,
            risk_reward=1.5,
            obstacle_clearance_r=2.0,
            market_structure_status="ENTRY_VALIDATED",
            market_structure_explanation="Clear path",
            risk_status="APPROVED",
            risk_reason="OK",
            p_long=0.6,
            p_short=0.2,
            p_no_edge=0.2,
            p_target_first=0.6,
            p_stop_first=0.3,
            p_time_expiry=0.1,
            expected_net_bps=20.0,
            ci_95_lower_bps=5.0,
            blocking_reasons=(),
            audit_trace={},
            live_broker_locked=True,
        )
        journal.record_canonical_decision(decision)

    ring = journal.get_all_ring_buffer()
    assert len(ring) == 5
    assert ring[-1].decision_id == "DEC-INFY-20261118-00000009"
    assert ring[0].decision_id == "DEC-INFY-20261118-00000005"


def test_first_passage_target_first_resolution(temp_journal_dir: Path) -> None:
    """Verify clean Target First detection when Target is hit before Stop Loss."""
    monitor = FirstPassageMonitor(root_dir=temp_journal_dir, transaction_costs_bps=14.0)

    decision = ProspectiveDecisionRecord(
        decision_id="DEC-RELIANCE-20261118-00000001",
        symbol="RELIANCE",
        exchange="NSE",
        session_date="2026-11-18",
        decision_timestamp="2026-11-18T09:30:00+00:00",
        market_data_timestamp="2026-11-18T09:30:00+00:00",
        direction="LONG",
        entry_price=1200.0,
        stop_loss=1190.0,
        target_price=1215.0,
        setup_family="MOMENTUM_BREAKOUT",
        market_regime="TRENDING_UP",
        model_version="v1.0-p0-canonical",
        feature_schema_version="v2.1-causal-m4",
        model_probabilities={"p_up": 0.65, "p_down": 0.20, "p_flat": 0.15},
        first_passage_probabilities={"p_target_first": 0.60, "p_stop_first": 0.30, "p_neither": 0.10},
        expected_gross_return_bps=34.0,
        expected_transaction_costs_bps=14.0,
        expected_net_return_bps=20.0,
        obstacle_clearance_r=2.5,
        structural_validation_status="PASSED",
        risk_validation_status="APPROVED",
        final_decision_status="ACTIONABLE",
        rejection_reason=None,
    )

    # Bar 1: Fills entry (low 1198 <= 1200 <= high 1205)
    # Bar 2: Rallies to 1216 (Target hit at 1215, low 1202 well above stop 1190)
    bars = [
        {"high": 1205.0, "low": 1198.0, "close": 1202.0, "timestamp": "2026-11-18T09:35:00+00:00"},
        {"high": 1216.0, "low": 1202.0, "close": 1214.0, "timestamp": "2026-11-18T09:40:00+00:00"},
    ]

    outcome = monitor.evaluate_decision_outcome(decision, bars)
    assert outcome.outcome_status == FirstPassageOutcomeStatus.TARGET_FIRST
    assert outcome.exit_price == 1215.0
    assert outcome.bars_held == 2
    assert outcome.is_dual_touch is False
    # Gross return: (1215 - 1200) / 1200 = 1.25% = 125 bps
    assert pytest.approx(outcome.gross_return_bps, abs=0.5) == 125.0
    # Net return: 125.0 - 14.0 = 111.0 bps
    assert pytest.approx(outcome.net_return_bps, abs=0.5) == 111.0
    # Realized R: risk_distance = 10.0, profit = 15.0 -> 1.5R - 14 bps in R (~0.168R) -> ~1.332R
    assert outcome.realized_r_multiple > 1.2


def test_first_passage_stop_first_resolution(temp_journal_dir: Path) -> None:
    """Verify clean Stop Loss First detection when Stop is hit before Target."""
    monitor = FirstPassageMonitor(root_dir=temp_journal_dir, transaction_costs_bps=14.0)

    decision = ProspectiveDecisionRecord(
        decision_id="DEC-INFY-20261118-00000002",
        symbol="INFY",
        exchange="NSE",
        session_date="2026-11-18",
        decision_timestamp="2026-11-18T09:30:00+00:00",
        market_data_timestamp="2026-11-18T09:30:00+00:00",
        direction="LONG",
        entry_price=1400.0,
        stop_loss=1390.0,
        target_price=1415.0,
        setup_family="MOMENTUM_BREAKOUT",
        market_regime="TRENDING_UP",
        model_version="v1.0-p0-canonical",
        feature_schema_version="v2.1-causal-m4",
        model_probabilities={"p_up": 0.65, "p_down": 0.20, "p_flat": 0.15},
        first_passage_probabilities={"p_target_first": 0.60, "p_stop_first": 0.30, "p_neither": 0.10},
        expected_gross_return_bps=34.0,
        expected_transaction_costs_bps=14.0,
        expected_net_return_bps=20.0,
        obstacle_clearance_r=2.5,
        structural_validation_status="PASSED",
        risk_validation_status="APPROVED",
        final_decision_status="ACTIONABLE",
        rejection_reason=None,
    )

    # Bar 1: Fills entry (low 1398 <= 1400 <= high 1405)
    # Bar 2: Dumps to 1385 (Stop loss hit at 1390, high only 1402)
    bars = [
        {"high": 1405.0, "low": 1398.0, "close": 1401.0, "timestamp": "2026-11-18T09:35:00+00:00"},
        {"high": 1402.0, "low": 1385.0, "close": 1388.0, "timestamp": "2026-11-18T09:40:00+00:00"},
    ]

    outcome = monitor.evaluate_decision_outcome(decision, bars)
    assert outcome.outcome_status == FirstPassageOutcomeStatus.STOP_FIRST
    assert outcome.exit_price == 1390.0
    assert outcome.is_dual_touch is False
    # Gross return: (1390 - 1400) / 1400 = -0.714% = -71.43 bps
    # Net return: -71.43 - 14.0 = -85.43 bps
    assert outcome.gross_return_bps < 0
    assert outcome.net_return_bps < outcome.gross_return_bps
    assert outcome.realized_r_multiple < -1.0


def test_first_passage_same_candle_dual_touch_conservative_accounting(temp_journal_dir: Path) -> None:
    """CRITICAL: Same-candle dual-touch ambiguity must be flagged and conservatively accounted as STOP LOSS HIT."""
    monitor = FirstPassageMonitor(root_dir=temp_journal_dir, transaction_costs_bps=14.0)

    decision = ProspectiveDecisionRecord(
        decision_id="DEC-TCS-20261118-00000003",
        symbol="TCS",
        exchange="NSE",
        session_date="2026-11-18",
        decision_timestamp="2026-11-18T09:30:00+00:00",
        market_data_timestamp="2026-11-18T09:30:00+00:00",
        direction="LONG",
        entry_price=2400.0,
        stop_loss=2380.0,
        target_price=2430.0,
        setup_family="MOMENTUM_BREAKOUT",
        market_regime="HIGH_VOLATILITY",
        model_version="v1.0-p0-canonical",
        feature_schema_version="v2.1-causal-m4",
        model_probabilities={"p_up": 0.55, "p_down": 0.25, "p_flat": 0.20},
        first_passage_probabilities={"p_target_first": 0.50, "p_stop_first": 0.40, "p_neither": 0.10},
        expected_gross_return_bps=24.0,
        expected_transaction_costs_bps=14.0,
        expected_net_return_bps=10.0,
        obstacle_clearance_r=1.8,
        structural_validation_status="PASSED",
        risk_validation_status="APPROVED",
        final_decision_status="ACTIONABLE",
        rejection_reason=None,
    )

    # Bar 1: Fills entry (low 2395 <= 2400 <= high 2405)
    # Bar 2: Massive volatility candle touching BOTH Stop (2375 <= 2380) AND Target (2435 >= 2430)
    bars = [
        {"high": 2405.0, "low": 2395.0, "close": 2401.0, "timestamp": "2026-11-18T09:35:00+00:00"},
        {"high": 2435.0, "low": 2375.0, "close": 2420.0, "timestamp": "2026-11-18T09:40:00+00:00"},
    ]

    outcome = monitor.evaluate_decision_outcome(decision, bars)
    assert outcome.outcome_status == FirstPassageOutcomeStatus.STOP_FIRST_AMBIGUOUS
    assert outcome.is_dual_touch is True
    assert outcome.exit_price == 2380.0  # Conservative: assigned to Stop Loss
    assert "Ambiguous: Target" in outcome.notes
    assert outcome.net_return_bps < 0  # Conservative loss
    assert outcome.realized_r_multiple < -1.0


def test_forward_validation_metrics_governance() -> None:
    """Verify metrics calculation, bootstrap confidence interval, Brier decomposition and Milestone rules."""
    # Build 5 mock actionable decisions
    decisions = [
        ProspectiveDecisionRecord(
            decision_id=f"DEC-{i}",
            symbol="TCS",
            exchange="NSE",
            session_date="2026-11-18",
            decision_timestamp="2026-11-18T09:30:00+00:00",
            market_data_timestamp="2026-11-18T09:30:00+00:00",
            direction="LONG",
            entry_price=2400.0,
            stop_loss=2380.0,
            target_price=2430.0,
            setup_family="MOMENTUM_BREAKOUT",
            market_regime="TRENDING",
            model_version="v1.0",
            feature_schema_version="v2.1",
            model_probabilities={"p_up": 0.65, "p_down": 0.20, "p_flat": 0.15},
            first_passage_probabilities={"p_target_first": 0.60, "p_stop_first": 0.30, "p_neither": 0.10},
            expected_gross_return_bps=34.0,
            expected_transaction_costs_bps=14.0,
            expected_net_return_bps=20.0,
            obstacle_clearance_r=2.0,
            structural_validation_status="PASSED",
            risk_validation_status="APPROVED",
            final_decision_status="ACTIONABLE",
            rejection_reason=None,
        )
        for i in range(5)
    ]

    # Add 3 blocked decisions
    for i in range(3):
        decisions.append(
            ProspectiveDecisionRecord(
                decision_id=f"DEC-BLOCKED-{i}",
                symbol="INFY",
                exchange="NSE",
                session_date="2026-11-18",
                decision_timestamp="2026-11-18T09:30:00+00:00",
                market_data_timestamp="2026-11-18T09:30:00+00:00",
                direction="LONG",
                entry_price=1400.0,
                stop_loss=1390.0,
                target_price=1415.0,
                setup_family="MOMENTUM_BREAKOUT",
                market_regime="RANGE",
                model_version="v1.0",
                feature_schema_version="v2.1",
                model_probabilities={"p_up": 0.50, "p_down": 0.30, "p_flat": 0.20},
                first_passage_probabilities={"p_target_first": 0.40, "p_stop_first": 0.40, "p_neither": 0.20},
                expected_gross_return_bps=0.0,
                expected_transaction_costs_bps=14.0,
                expected_net_return_bps=-14.0,
                obstacle_clearance_r=0.8,
                structural_validation_status="ENTRY_BLOCKED_BY_OBSTACLE",
                risk_validation_status="WAIT",
                final_decision_status="BLOCKED",
                rejection_reason="Blocked by resistance",
            )
        )

    # Outcomes for the 5 actionable decisions: 2 wins, 3 losses
    outcomes = [
        FirstPassageOutcomeRecord(
            outcome_id="OUT-1",
            decision_id="DEC-0",
            symbol="TCS",
            direction="LONG",
            entry_price=2400.0,
            stop_loss=2380.0,
            target_price=2430.0,
            outcome_status=FirstPassageOutcomeStatus.TARGET_FIRST,
            entry_timestamp="2026-11-18T09:35:00+00:00",
            exit_timestamp="2026-11-18T09:45:00+00:00",
            exit_price=2430.0,
            bars_held=2,
            mfe_pct=0.0125,
            mae_pct=0.001,
            gross_return_bps=125.0,
            transaction_costs_bps=14.0,
            net_return_bps=111.0,
            realized_r_multiple=1.33,
            is_dual_touch=False,
            notes="Target hit",
        ),
        FirstPassageOutcomeRecord(
            outcome_id="OUT-2",
            decision_id="DEC-1",
            symbol="TCS",
            direction="LONG",
            entry_price=2400.0,
            stop_loss=2380.0,
            target_price=2430.0,
            outcome_status=FirstPassageOutcomeStatus.TARGET_FIRST,
            entry_timestamp="2026-11-18T09:35:00+00:00",
            exit_timestamp="2026-11-18T09:45:00+00:00",
            exit_price=2430.0,
            bars_held=2,
            mfe_pct=0.0125,
            mae_pct=0.001,
            gross_return_bps=125.0,
            transaction_costs_bps=14.0,
            net_return_bps=111.0,
            realized_r_multiple=1.33,
            is_dual_touch=False,
            notes="Target hit",
        ),
        FirstPassageOutcomeRecord(
            outcome_id="OUT-3",
            decision_id="DEC-2",
            symbol="TCS",
            direction="LONG",
            entry_price=2400.0,
            stop_loss=2380.0,
            target_price=2430.0,
            outcome_status=FirstPassageOutcomeStatus.STOP_FIRST,
            entry_timestamp="2026-11-18T09:35:00+00:00",
            exit_timestamp="2026-11-18T09:45:00+00:00",
            exit_price=2380.0,
            bars_held=2,
            mfe_pct=0.001,
            mae_pct=0.0083,
            gross_return_bps=-83.3,
            transaction_costs_bps=14.0,
            net_return_bps=-97.3,
            realized_r_multiple=-1.17,
            is_dual_touch=False,
            notes="Stop hit",
        ),
        FirstPassageOutcomeRecord(
            outcome_id="OUT-4",
            decision_id="DEC-3",
            symbol="TCS",
            direction="LONG",
            entry_price=2400.0,
            stop_loss=2380.0,
            target_price=2430.0,
            outcome_status=FirstPassageOutcomeStatus.STOP_FIRST,
            entry_timestamp="2026-11-18T09:35:00+00:00",
            exit_timestamp="2026-11-18T09:45:00+00:00",
            exit_price=2380.0,
            bars_held=2,
            mfe_pct=0.001,
            mae_pct=0.0083,
            gross_return_bps=-83.3,
            transaction_costs_bps=14.0,
            net_return_bps=-97.3,
            realized_r_multiple=-1.17,
            is_dual_touch=False,
            notes="Stop hit",
        ),
        FirstPassageOutcomeRecord(
            outcome_id="OUT-5",
            decision_id="DEC-4",
            symbol="TCS",
            direction="LONG",
            entry_price=2400.0,
            stop_loss=2380.0,
            target_price=2430.0,
            outcome_status=FirstPassageOutcomeStatus.STOP_FIRST_AMBIGUOUS,
            entry_timestamp="2026-11-18T09:35:00+00:00",
            exit_timestamp="2026-11-18T09:45:00+00:00",
            exit_price=2380.0,
            bars_held=2,
            mfe_pct=0.0125,
            mae_pct=0.0083,
            gross_return_bps=-83.3,
            transaction_costs_bps=14.0,
            net_return_bps=-97.3,
            realized_r_multiple=-1.17,
            is_dual_touch=True,
            notes="Dual touch ambiguous",
        ),
    ]

    metrics = compute_forward_validation_metrics(decisions, outcomes, min_trades_for_significance=30)

    assert metrics.total_candidates_evaluated == 8
    assert metrics.actionable_count == 5
    assert metrics.blocked_by_obstacle_count == 3
    assert metrics.target_first_count == 2
    assert metrics.stop_first_count == 2
    assert metrics.dual_touch_ambiguous_count == 1
    assert pytest.approx(metrics.win_rate, abs=0.01) == 0.40  # 2 / (2 + 2 + 1)
    assert metrics.brier_score > 0.0
    assert metrics.log_loss > 0.0

    # With N=5 < 30, sample size must be strictly classified as INSUFFICIENT
    assert "INSUFFICIENT SAMPLE SIZE FOR STATISTICAL SIGNIFICANCE" in metrics.sample_size_classification
    assert "INSUFFICIENT SAMPLE SIZE" in metrics.milestone_b_status
    assert "PROFITABILITY NOT PROVEN" in metrics.milestone_c_status
    assert "FORWARD OBSERVED" in metrics.milestone_a_status
    assert metrics.live_broker_locked is True
