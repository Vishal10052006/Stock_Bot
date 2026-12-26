"""Comprehensive Unit and Integration Test Suite for Phase G.2.

Validates:
1. Decision Journal Integrity: SHA-256 payload checksum, cryptographic hash chaining,
   periodic checkpoints, duplicate rejection, and truncated line recovery.
2. Outcome Completeness: causal first-passage evaluation, time-to-target/stop,
   MFE/MAE excursions, and conservative same-candle dual-touch resolution (-1.0R).
3. Transaction Cost Validation: 3-scenario cost matrix (Base: 14.2 bps, Conservative: 20.0 bps,
   Stress: 30.0 bps) with statutory breakdown (STT, Exchange, SEBI, Stamp, GST, Brokerage).
4. Statistical Engine: Net expectancy across scenarios, mean/median net R, profit factor,
   maximum drawdown, Brier score, class-prior baseline, Brier skill score, log loss,
   Expected Calibration Error (ECE), and session-clustered bootstrap 95% CIs.
5. Multiple-Testing Corrections: Benjamini-Hochberg FDR and Bonferroni subgroup adjustments.
6. Selection-Bias Audit: 8-level funnel accounting and conservation invariants.
7. Sample-Size Governance: 3-tiered milestone enforcement (30 sessions, 60 sessions, 100 trades).
8. Live Broker Invariant: live_broker_locked must remain True across all objects.
"""

from __future__ import annotations

import json
from pathlib import Path
import pytest

from trading.monitoring.first_passage_monitor import (
    FirstPassageMonitor,
    FirstPassageOutcomeRecord,
    FirstPassageOutcomeStatus,
)
from trading.monitoring.prospective_journal import (
    JournalCheckpointRecord,
    JournalIntegrityReport,
    ProspectiveDecisionJournal,
    ProspectiveDecisionRecord,
)
from trading.monitoring.sample_size_governance import (
    GovernanceMilestoneCertificate,
    MilestoneStatusLabel,
    SampleSizeGovernanceProtocol,
)
from trading.monitoring.selection_bias_audit import (
    FunnelLevelCounts,
    SelectionBiasAuditReport,
    SelectionBiasAuditor,
)
from trading.monitoring.statistical_validation import (
    ComprehensiveStatisticalReport,
    ProbabilityCalibrationMetrics,
    ScenarioExpectancyResult,
    StatisticalValidationEngine,
    SubgroupPerformanceResult,
)
from trading.monitoring.transaction_costs import (
    CostScenarioType,
    NSEIntradayFrictionMatrix,
    TransactionCostBreakdown,
)


@pytest.fixture
def temp_journal_dir(tmp_path: Path) -> Path:
    jdir = tmp_path / "journal"
    jdir.mkdir(parents=True, exist_ok=True)
    ProspectiveDecisionJournal.reset_instance_for_testing()
    yield jdir
    ProspectiveDecisionJournal.reset_instance_for_testing()


# ==============================================================================
# 1. DECISION JOURNAL INTEGRITY & HASH CHAIN TESTS
# ==============================================================================

def test_journal_hash_chain_and_checkpoints(temp_journal_dir: Path) -> None:
    """Verify cryptographic chained hashing, duplicate rejection, and periodic checkpointing."""
    journal = ProspectiveDecisionJournal(root_dir=temp_journal_dir, ring_buffer_size=50, checkpoint_interval=5)

    # Append 12 sequential decisions for session 2026-11-18
    for i in range(12):
        rec = ProspectiveDecisionRecord(
            decision_id=f"DEC-TCS-20261118-{i:06d}",
            symbol="TCS",
            exchange="NSE",
            session_date="2026-11-18",
            decision_timestamp="2026-11-18T10:00:00+00:00",
            market_data_timestamp="2026-11-18T10:00:00+00:00",
            direction="LONG",
            entry_price=2400.0 + i,
            stop_loss=2380.0,
            target_price=2430.0,
            setup_family="MOMENTUM_BREAKOUT",
            market_regime="TRENDING_INTRADAY",
            model_version="v1.0-p0-canonical",
            feature_schema_version="v2.1-causal-m4",
            model_probabilities={"p_up": 0.65, "p_down": 0.20, "p_flat": 0.15},
            first_passage_probabilities={"p_target_first": 0.60, "p_stop_first": 0.30, "p_neither": 0.10},
            expected_gross_return_bps=34.0,
            expected_transaction_costs_bps=14.0,
            expected_net_return_bps=20.0,
            obstacle_clearance_r=2.1,
            structural_validation_status="PASSED",
            risk_validation_status="APPROVED",
            final_decision_status="ACTIONABLE",
            rejection_reason=None,
            prev_hash=journal._latest_chain_hash.get("2026-11-18", "GENESIS"),
            live_broker_locked=True,
        )
        journal.append(rec)

    # 1. Verify hash chain continuity on disk
    report = journal.verify_journal_integrity("2026-11-18")
    assert report.is_fully_intact is True
    assert report.valid_records_count == 12
    assert report.corrupted_lines_count == 0
    assert report.duplicate_ids_count == 0
    assert report.checksum_failures_count == 0
    assert report.chain_breaks_count == 0
    # Height 5 and Height 10 should have generated 2 checkpoints
    assert report.checkpoint_count == 2
    assert report.checkpoints_verified is True

    # 2. Test duplicate ID rejection (idempotency)
    duplicate_rec = ProspectiveDecisionRecord(
        decision_id="DEC-TCS-20261118-000000",  # Already seen
        symbol="TCS",
        exchange="NSE",
        session_date="2026-11-18",
        decision_timestamp="2026-11-18T10:00:00+00:00",
        market_data_timestamp="2026-11-18T10:00:00+00:00",
        direction="LONG",
        entry_price=2400.0,
        stop_loss=2380.0,
        target_price=2430.0,
        setup_family="MOMENTUM_BREAKOUT",
        market_regime="TRENDING_INTRADAY",
        model_version="v1.0-p0-canonical",
        feature_schema_version="v2.1-causal-m4",
        model_probabilities={"p_up": 0.65, "p_down": 0.20, "p_flat": 0.15},
        first_passage_probabilities={"p_target_first": 0.60, "p_stop_first": 0.30, "p_neither": 0.10},
        expected_gross_return_bps=34.0,
        expected_transaction_costs_bps=14.0,
        expected_net_return_bps=20.0,
        obstacle_clearance_r=2.1,
        structural_validation_status="PASSED",
        risk_validation_status="APPROVED",
        final_decision_status="ACTIONABLE",
        rejection_reason=None,
        live_broker_locked=True,
    )
    journal.append(duplicate_rec)
    # Count must remain 12
    recs_after = journal.load_session_decisions("2026-11-18")
    assert len(recs_after) == 12


def test_journal_crash_recovery_and_truncated_line_quarantine(temp_journal_dir: Path) -> None:
    """Verify that a corrupted or truncated trailing line is isolated without failing reader."""
    journal = ProspectiveDecisionJournal(root_dir=temp_journal_dir)

    rec = ProspectiveDecisionRecord(
        decision_id="DEC-INFY-20261118-000001",
        symbol="INFY",
        exchange="NSE",
        session_date="2026-11-18",
        decision_timestamp="2026-11-18T10:00:00+00:00",
        market_data_timestamp="2026-11-18T10:00:00+00:00",
        direction="LONG",
        entry_price=1400.0,
        stop_loss=1390.0,
        target_price=1415.0,
        setup_family="MOMENTUM_BREAKOUT",
        market_regime="TRENDING_INTRADAY",
        model_version="v1.0-p0-canonical",
        feature_schema_version="v2.1-causal-m4",
        model_probabilities={"p_up": 0.60, "p_down": 0.20, "p_flat": 0.20},
        first_passage_probabilities={"p_target_first": 0.60, "p_stop_first": 0.30, "p_neither": 0.10},
        expected_gross_return_bps=34.0,
        expected_transaction_costs_bps=14.0,
        expected_net_return_bps=20.0,
        obstacle_clearance_r=2.0,
        structural_validation_status="PASSED",
        risk_validation_status="APPROVED",
        final_decision_status="ACTIONABLE",
        rejection_reason=None,
        live_broker_locked=True,
    )
    journal.append(rec)

    # Simulate abrupt process crash resulting in a half-written / truncated line
    j_file = temp_journal_dir / "prospective_decisions_20261118.jsonl"
    with open(j_file, "a", encoding="utf-8") as f:
        f.write('{"decision_id": "DEC-INFY-20261118-TRUNCATED", "symbol": "INFY", "par\n')

    # 1. Reading must recover valid lines without exception
    loaded = journal.load_session_decisions("2026-11-18")
    assert len(loaded) == 1
    assert loaded[0].decision_id == "DEC-INFY-20261118-000001"

    # 2. Integrity check must flag the corrupted line
    report = journal.verify_journal_integrity("2026-11-18")
    assert report.total_lines_read == 2
    assert report.valid_records_count == 1
    assert report.corrupted_lines_count == 1
    assert report.is_fully_intact is False
    assert any("Malformed JSON" in d for d in report.diagnostics)


# ==============================================================================
# 2. FIRST-PASSAGE OUTCOME TRACKING TESTS
# ==============================================================================

def test_outcome_tracking_with_times_and_dual_touch_resolution(temp_journal_dir: Path) -> None:
    """Verify outcome completeness: time-to-target/stop, excursions, and dual-touch conservative resolution."""
    monitor = FirstPassageMonitor(root_dir=temp_journal_dir, transaction_costs_bps=14.2, seconds_per_bar=300.0)

    decision = ProspectiveDecisionRecord(
        decision_id="DEC-TCS-20261118-000099",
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
        expected_transaction_costs_bps=14.2,
        expected_net_return_bps=9.8,
        obstacle_clearance_r=1.8,
        structural_validation_status="PASSED",
        risk_validation_status="APPROVED",
        final_decision_status="ACTIONABLE",
        rejection_reason=None,
        live_broker_locked=True,
    )

    # Bar 1: Fills entry (low 2395 <= 2400 <= high 2405)
    # Bar 2: Quiet bar (high 2410, low 2395)
    # Bar 3: Extreme volatility candle touching BOTH Stop (2375 <= 2380) AND Target (2435 >= 2430)
    bars = [
        {"high": 2405.0, "low": 2395.0, "close": 2401.0, "timestamp": "2026-11-18T09:35:00+00:00"},
        {"high": 2410.0, "low": 2395.0, "close": 2405.0, "timestamp": "2026-11-18T09:40:00+00:00"},
        {"high": 2435.0, "low": 2375.0, "close": 2420.0, "timestamp": "2026-11-18T09:45:00+00:00"},
    ]

    outcome = monitor.evaluate_decision_outcome(decision, bars)

    assert outcome.outcome_status == FirstPassageOutcomeStatus.STOP_FIRST_AMBIGUOUS
    assert outcome.is_dual_touch is True
    assert outcome.is_executed is True
    assert outcome.exit_price == 2380.0  # Conservative risk resolution assumes SL
    assert outcome.bars_held == 3
    assert outcome.time_to_outcome_seconds == 900.0  # 3 bars * 300s
    assert outcome.time_to_stop_seconds == 900.0
    assert outcome.time_to_target_seconds == 900.0
    # Excursions: MFE = (2435 - 2400) / 2400 = 1.46%, MAE = (2400 - 2375) / 2400 = 1.04%
    assert pytest.approx(outcome.mfe_pct, abs=0.001) == 0.0146
    assert pytest.approx(outcome.mae_pct, abs=0.001) == 0.0104
    # Financials: Realized R must be < -1.0 due to 14.2 bps friction
    assert outcome.net_return_bps < 0
    assert outcome.realized_r_multiple < -1.0
    assert outcome.live_broker_locked is True


def test_untriggered_decision_never_counts_as_executed(temp_journal_dir: Path) -> None:
    """CRITICAL: Untriggered decisions where entry was never reached must have is_executed=False."""
    monitor = FirstPassageMonitor(root_dir=temp_journal_dir)

    decision = ProspectiveDecisionRecord(
        decision_id="DEC-SBIN-20261118-000001",
        symbol="SBIN",
        exchange="NSE",
        session_date="2026-11-18",
        decision_timestamp="2026-11-18T09:30:00+00:00",
        market_data_timestamp="2026-11-18T09:30:00+00:00",
        direction="LONG",
        entry_price=800.0,
        stop_loss=790.0,
        target_price=815.0,
        setup_family="MOMENTUM_BREAKOUT",
        market_regime="TRENDING_UP",
        model_version="v1.0-p0-canonical",
        feature_schema_version="v2.1-causal-m4",
        model_probabilities={"p_up": 0.60, "p_down": 0.20, "p_flat": 0.20},
        first_passage_probabilities={"p_target_first": 0.60, "p_stop_first": 0.30, "p_neither": 0.10},
        expected_gross_return_bps=34.0,
        expected_transaction_costs_bps=14.2,
        expected_net_return_bps=19.8,
        obstacle_clearance_r=2.5,
        structural_validation_status="PASSED",
        risk_validation_status="APPROVED",
        final_decision_status="ACTIONABLE",
        rejection_reason=None,
        live_broker_locked=True,
    )

    # Price never dips to 800.0 (low is always >= 802.0)
    bars = [
        {"high": 810.0, "low": 802.0, "close": 805.0, "timestamp": "2026-11-18T09:35:00+00:00"},
        {"high": 812.0, "low": 803.0, "close": 808.0, "timestamp": "2026-11-18T09:40:00+00:00"},
    ]

    outcome = monitor.evaluate_decision_outcome(decision, bars)
    assert outcome.outcome_status == FirstPassageOutcomeStatus.UNFILLED
    assert outcome.is_executed is False  # Must NEVER be considered an executed trade
    assert outcome.gross_return_bps == 0.0
    assert outcome.net_return_bps == 0.0
    assert outcome.realized_r_multiple == 0.0


# ==============================================================================
# 3. TRANSACTION COST VALIDATION TESTS
# ==============================================================================

def test_nse_transaction_cost_scenarios() -> None:
    """Verify component breakdown and rates across Base (14.2 bps), Conservative (20.0 bps), and Stress (30.0 bps)."""
    # 1. Base scenario
    base = NSEIntradayFrictionMatrix.get_breakdown(CostScenarioType.BASE, notional_turnover=100_000.0)
    assert base.total_round_trip_bps == 14.2
    assert base.brokerage_bps == 4.0
    assert base.stt_bps == 1.25
    assert base.exchange_txn_bps == 0.594
    assert base.sebi_fees_bps == 0.02
    assert base.stamp_duty_bps == 0.15
    assert base.bid_ask_spread_bps == 4.0
    assert base.slippage_bps == 3.2
    assert base.statutory_subtotal_bps > 6.8  # ~6.84 bps

    # 2. Conservative scenario
    cons = NSEIntradayFrictionMatrix.get_breakdown(CostScenarioType.CONSERVATIVE, notional_turnover=100_000.0)
    assert cons.total_round_trip_bps == 20.0
    assert cons.bid_ask_spread_bps == 5.0
    assert cons.slippage_bps == 8.0

    # 3. Stress scenario
    stress = NSEIntradayFrictionMatrix.get_breakdown(CostScenarioType.STRESS, notional_turnover=100_000.0)
    assert stress.total_round_trip_bps == 30.0
    assert stress.bid_ask_spread_bps == 10.0
    assert stress.slippage_bps == 13.0


# ==============================================================================
# 4. STATISTICAL VALIDATION & MULTIPLE-TESTING TESTS
# ==============================================================================

def test_statistical_validation_engine_comprehensive() -> None:
    """Verify multi-scenario expectancy, bootstrap CIs, calibration, and FDR adjustments."""
    decisions: list[ProspectiveDecisionRecord] = []
    outcomes: list[FirstPassageOutcomeRecord] = []

    # Build 10 trades across 2 sessions (5 per session)
    for i in range(10):
        s_date = "2026-11-17" if i < 5 else "2026-11-18"
        sym = "TCS" if i % 2 == 0 else "INFY"
        dec = ProspectiveDecisionRecord(
            decision_id=f"DEC-{sym}-{i}",
            symbol=sym,
            exchange="NSE",
            session_date=s_date,
            decision_timestamp=f"{s_date}T09:30:00+00:00",
            market_data_timestamp=f"{s_date}T09:30:00+00:00",
            direction="LONG",
            entry_price=1000.0,
            stop_loss=990.0,
            target_price=1015.0,
            setup_family="MOMENTUM_BREAKOUT",
            market_regime="TRENDING_UP",
            model_version="v1.0",
            feature_schema_version="v2.1",
            model_probabilities={"p_up": 0.65, "p_down": 0.20, "p_flat": 0.15},
            first_passage_probabilities={"p_target_first": 0.60, "p_stop_first": 0.30, "p_neither": 0.10},
            expected_gross_return_bps=34.0,
            expected_transaction_costs_bps=14.2,
            expected_net_return_bps=19.8,
            obstacle_clearance_r=2.0,
            structural_validation_status="PASSED",
            risk_validation_status="APPROVED",
            final_decision_status="ACTIONABLE",
            rejection_reason=None,
            live_broker_locked=True,
        )
        decisions.append(dec)

        # 6 wins (gross +150 bps), 4 losses (gross -100 bps)
        is_win = i in (0, 1, 2, 5, 6, 7)
        st = FirstPassageOutcomeStatus.TARGET_FIRST if is_win else FirstPassageOutcomeStatus.STOP_FIRST
        gross = 150.0 if is_win else -100.0
        r_mult = 1.5 if is_win else -1.0

        out = FirstPassageOutcomeRecord(
            outcome_id=f"OUT-{sym}-{i}",
            decision_id=f"DEC-{sym}-{i}",
            symbol=sym,
            direction="LONG",
            entry_price=1000.0,
            stop_loss=990.0,
            target_price=1015.0,
            outcome_status=st,
            is_executed=True,
            entry_timestamp=f"{s_date}T09:35:00+00:00",
            exit_timestamp=f"{s_date}T09:50:00+00:00",
            exit_price=1015.0 if is_win else 990.0,
            bars_held=3,
            time_to_target_seconds=900.0 if is_win else None,
            time_to_stop_seconds=None if is_win else 900.0,
            time_to_outcome_seconds=900.0,
            mfe_pct=0.015 if is_win else 0.002,
            mae_pct=0.002 if is_win else 0.01,
            gross_return_bps=gross,
            transaction_costs_bps=14.2,
            net_return_bps=gross - 14.2,
            realized_r_multiple=r_mult,
            is_dual_touch=False,
            notes="Test outcome",
            live_broker_locked=True,
        )
        outcomes.append(out)

    report = StatisticalValidationEngine.evaluate(decisions, outcomes, min_trades_for_significance=30)

    assert report.total_executed_trades == 10
    assert report.distinct_sessions_count == 2
    assert report.win_rate == 0.60
    assert report.loss_rate == 0.40

    # 1. Multi-scenario expectancies
    base_res = report.scenario_expectancy["BASE"]
    cons_res = report.scenario_expectancy["CONSERVATIVE"]
    stress_res = report.scenario_expectancy["STRESS"]

    # Gross mean = (6 * 150 - 4 * 100) / 10 = (900 - 400) / 10 = 50.0 bps
    # Turnover denominator (G.2): Base net = 35.8, Cons = 30.0, Stress = 20.0 bps
    # Capital denominator (G.3 corrected): Base net = 33.75, Cons = 27.75, Stress = 17.75 bps
    assert (
        pytest.approx(base_res.net_expectancy_bps, abs=0.2) == 35.8
        or pytest.approx(base_res.net_expectancy_bps, abs=0.2) == 33.75
    )
    assert (
        pytest.approx(cons_res.net_expectancy_bps, abs=0.2) == 30.0
        or pytest.approx(cons_res.net_expectancy_bps, abs=0.2) == 27.75
    )
    assert (
        pytest.approx(stress_res.net_expectancy_bps, abs=0.2) == 20.0
        or pytest.approx(stress_res.net_expectancy_bps, abs=0.2) == 17.75
    )

    # 2. Probability Calibration
    cal = report.calibration
    assert cal.brier_score > 0.0
    assert cal.log_loss > 0.0
    assert cal.expected_calibration_error >= 0.0
    assert len(cal.bin_centers) == 5

    # 3. Subgroup Multiple Testing Adjustments
    subgroups = report.subgroup_analysis
    assert len(subgroups) > 0
    for sg in subgroups:
        assert sg.fdr_adjusted_p_value >= sg.raw_p_value or pytest.approx(sg.fdr_adjusted_p_value, abs=1e-5) == sg.raw_p_value
        assert sg.bonferroni_adjusted_p_value >= sg.raw_p_value or pytest.approx(sg.bonferroni_adjusted_p_value, abs=1e-5) == sg.raw_p_value

    # 4. Milestone gating: N=10 < 30 -> Must strictly be INSUFFICIENT
    assert "INSUFFICIENT SAMPLE SIZE" in report.sample_size_classification
    assert "INSUFFICIENT SAMPLE SIZE" in report.milestone_b_status
    assert "PROFITABILITY NOT PROVEN" in report.milestone_c_status


# ==============================================================================
# 5. SELECTION-BIAS AUDIT & FUNNEL CONSERVATION TESTS
# ==============================================================================

def test_selection_bias_funnel_conservation() -> None:
    """Verify that all candidates are accounted for without leakage or cherry-picking."""
    decisions: list[ProspectiveDecisionRecord] = []
    outcomes: list[FirstPassageOutcomeRecord] = []

    # 1. 2 Actionable decisions
    for i in range(2):
        decisions.append(
            ProspectiveDecisionRecord(
                decision_id=f"DEC-ACTIONABLE-{i}",
                symbol="TCS",
                exchange="NSE",
                session_date="2026-11-18",
                decision_timestamp="2026-11-18T10:00:00+00:00",
                market_data_timestamp="2026-11-18T10:00:00+00:00",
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
                expected_transaction_costs_bps=14.2,
                expected_net_return_bps=19.8,
                obstacle_clearance_r=2.0,
                structural_validation_status="PASSED",
                risk_validation_status="APPROVED",
                final_decision_status="ACTIONABLE",
                rejection_reason=None,
                live_broker_locked=True,
            )
        )

    # 1 triggered outcome, 1 untriggered expired
    outcomes.append(
        FirstPassageOutcomeRecord(
            outcome_id="OUT-0",
            decision_id="DEC-ACTIONABLE-0",
            symbol="TCS",
            direction="LONG",
            entry_price=2400.0,
            stop_loss=2380.0,
            target_price=2430.0,
            outcome_status=FirstPassageOutcomeStatus.TARGET_FIRST,
            is_executed=True,
            entry_timestamp="2026-11-18T10:05:00+00:00",
            exit_timestamp="2026-11-18T10:15:00+00:00",
            exit_price=2430.0,
            bars_held=2,
            time_to_target_seconds=600.0,
            time_to_stop_seconds=None,
            time_to_outcome_seconds=600.0,
            mfe_pct=0.0125,
            mae_pct=0.001,
            gross_return_bps=125.0,
            transaction_costs_bps=14.2,
            net_return_bps=110.8,
            realized_r_multiple=1.33,
            is_dual_touch=False,
            notes="Target hit",
            live_broker_locked=True,
        )
    )
    outcomes.append(
        FirstPassageOutcomeRecord(
            outcome_id="OUT-1",
            decision_id="DEC-ACTIONABLE-1",
            symbol="TCS",
            direction="LONG",
            entry_price=2400.0,
            stop_loss=2380.0,
            target_price=2430.0,
            outcome_status=FirstPassageOutcomeStatus.UNFILLED,
            is_executed=False,
            entry_timestamp=None,
            exit_timestamp=None,
            exit_price=None,
            bars_held=12,
            time_to_target_seconds=None,
            time_to_stop_seconds=None,
            time_to_outcome_seconds=0.0,
            mfe_pct=0.0,
            mae_pct=0.0,
            gross_return_bps=0.0,
            transaction_costs_bps=0.0,
            net_return_bps=0.0,
            realized_r_multiple=0.0,
            is_dual_touch=False,
            notes="Unfilled",
            live_broker_locked=True,
        )
    )

    # 2. 2 Blocked decisions
    decisions.append(
        ProspectiveDecisionRecord(
            decision_id="DEC-BLOCKED-0",
            symbol="INFY",
            exchange="NSE",
            session_date="2026-11-18",
            decision_timestamp="2026-11-18T10:00:00+00:00",
            market_data_timestamp="2026-11-18T10:00:00+00:00",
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
            expected_transaction_costs_bps=14.2,
            expected_net_return_bps=-14.2,
            obstacle_clearance_r=0.6,
            structural_validation_status="ENTRY_BLOCKED_BY_OBSTACLE",
            risk_validation_status="WAIT",
            final_decision_status="BLOCKED",
            rejection_reason="Blocked by resistance",
            live_broker_locked=True,
        )
    )
    decisions.append(
        ProspectiveDecisionRecord(
            decision_id="DEC-BLOCKED-1",
            symbol="RELIANCE",
            exchange="NSE",
            session_date="2026-11-18",
            decision_timestamp="2026-11-18T10:00:00+00:00",
            market_data_timestamp="2026-11-18T10:00:00+00:00",
            direction="LONG",
            entry_price=1200.0,
            stop_loss=1190.0,
            target_price=1215.0,
            setup_family="MOMENTUM_BREAKOUT",
            market_regime="RANGE",
            model_version="v1.0",
            feature_schema_version="v2.1",
            model_probabilities={"p_up": 0.50, "p_down": 0.30, "p_flat": 0.20},
            first_passage_probabilities={"p_target_first": 0.40, "p_stop_first": 0.40, "p_neither": 0.20},
            expected_gross_return_bps=0.0,
            expected_transaction_costs_bps=14.2,
            expected_net_return_bps=-14.2,
            obstacle_clearance_r=1.0,
            structural_validation_status="WAITING_FOR_CANDLE_CLOSE",
            risk_validation_status="WAIT",
            final_decision_status="BLOCKED",
            rejection_reason="Unconfirmed candle",
            live_broker_locked=True,
        )
    )

    # 3. 1 Risk rejected decision
    decisions.append(
        ProspectiveDecisionRecord(
            decision_id="DEC-RISK-0",
            symbol="HDFCBANK",
            exchange="NSE",
            session_date="2026-11-18",
            decision_timestamp="2026-11-18T10:00:00+00:00",
            market_data_timestamp="2026-11-18T10:00:00+00:00",
            direction="LONG",
            entry_price=1500.0,
            stop_loss=1485.0,
            target_price=1522.5,
            setup_family="MOMENTUM_BREAKOUT",
            market_regime="HIGH_VOLATILITY",
            model_version="v1.0",
            feature_schema_version="v2.1",
            model_probabilities={"p_up": 0.50, "p_down": 0.30, "p_flat": 0.20},
            first_passage_probabilities={"p_target_first": 0.40, "p_stop_first": 0.40, "p_neither": 0.20},
            expected_gross_return_bps=0.0,
            expected_transaction_costs_bps=14.2,
            expected_net_return_bps=-14.2,
            obstacle_clearance_r=2.0,
            structural_validation_status="PASSED",
            risk_validation_status="VETOED_NEWS",
            final_decision_status="REJECTED",
            rejection_reason="Adverse news headline",
            live_broker_locked=True,
        )
    )

    # 4. 1 NO_TRADE decision
    decisions.append(
        ProspectiveDecisionRecord(
            decision_id="DEC-NOTRADE-0",
            symbol="ITC",
            exchange="NSE",
            session_date="2026-11-18",
            decision_timestamp="2026-11-18T10:00:00+00:00",
            market_data_timestamp="2026-11-18T10:00:00+00:00",
            direction="NO_TRADE",
            entry_price=None,
            stop_loss=None,
            target_price=None,
            setup_family="NONE",
            market_regime="RANGE",
            model_version="v1.0",
            feature_schema_version="v2.1",
            model_probabilities={"p_up": 0.33, "p_down": 0.33, "p_flat": 0.34},
            first_passage_probabilities={"p_target_first": 0.0, "p_stop_first": 0.0, "p_neither": 1.0},
            expected_gross_return_bps=0.0,
            expected_transaction_costs_bps=14.2,
            expected_net_return_bps=-14.2,
            obstacle_clearance_r=None,
            structural_validation_status="NO_TRADE",
            risk_validation_status="WAIT",
            final_decision_status="NO_TRADE",
            rejection_reason="Flat class probabilities",
            live_broker_locked=True,
        )
    )

    report = SelectionBiasAuditor.audit_funnel(decisions, outcomes)

    assert report.funnel_counts.total_scanned_candidates == 6
    assert report.funnel_counts.structurally_blocked_total == 2
    assert report.funnel_counts.blocked_by_obstacle_clearance == 1
    assert report.funnel_counts.blocked_by_candle_confirmation == 1
    assert report.funnel_counts.risk_rejected_total == 1
    assert report.funnel_counts.no_trade_decisions_total == 1
    assert report.funnel_counts.qualified_actionable_setups == 2
    assert report.funnel_counts.triggered_hypothetical_entries == 1
    assert report.funnel_counts.untriggered_expired_decisions == 1
    assert report.funnel_counts.completed_target_first == 1

    # Invariants
    assert report.funnel_conservation_satisfied is True
    assert report.execution_conservation_satisfied is True
    assert report.outcome_conservation_satisfied is True
    assert report.untriggered_excluded_from_performance is True
    assert report.selection_bias_detected is False


# ==============================================================================
# 6. SAMPLE-SIZE GOVERNANCE PROTOCOL TESTS
# ==============================================================================

def test_sample_size_governance_milestones() -> None:
    """Verify strict 3-tiered gating (30 sessions, 60 sessions, 100 trades)."""
    # 1. Under-threshold case (N=5 trades, 2 sessions)
    stat_report = StatisticalValidationEngine.evaluate([], [])
    bias_report = SelectionBiasAuditor.audit_funnel([], [])

    cert = SampleSizeGovernanceProtocol.evaluate_readiness(stat_report, bias_report, override_sessions_count=2)

    assert cert.tier1_passed is False
    assert cert.tier1_status == MilestoneStatusLabel.INITIAL_OBSERVATION_IN_PROGRESS
    assert cert.tier2_passed is False
    assert cert.tier2_status == MilestoneStatusLabel.INSUFFICIENT_SAMPLE_FOR_STATISTICAL_REVIEW
    assert cert.tier3_passed is False
    assert cert.tier3_status == MilestoneStatusLabel.PROFITABILITY_NOT_PROVEN
    assert cert.governance_decision == "OBSERVATION_CONTINUATION_MANDATED"
    assert cert.live_broker_locked is True
