"""Tests for Tasks 1-9: advisory_clamped_v1, 1000-rep null control, aliases, gap allowlist, NSETradingCalendar."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import json

import numpy as np
import pandas as pd
import pytest

from backtesting.engine import BacktestConfig, FillTimingMode
from edge_validation import (
    EdgeGate,
    EdgeState,
    EdgeValidationStore,
    GateRules,
    ValidationRun,
    check_market_data_integrity,
)
from edge_validation.calendar_check import load_intra_session_gaps_allowlist, load_special_sessions_allowlist
from edge_validation.models import canonical_strategy_id, equivalent_strategy_ids
from edge_validation.runner import run_validation
from monitoring.workflow_telemetry import build_backtest_monitor
from trading.monitoring.prospective_journal import ProspectiveDecisionJournal, ProspectiveDecisionRecord
from trading.shadow.session_registry import SessionClassification, ShadowSessionRegistryManager


def test_task1_advisory_clamped_v1_config_validation() -> None:
    cfg_a = BacktestConfig.realistic(
        sizing_policy="advisory_clamped_v1",
        advisory_position_cap_fraction=0.75,
        advisory_max_concurrent_positions=1,
    )
    assert cfg_a.sizing_policy == "advisory_clamped_v1"
    cfg_b = BacktestConfig.realistic(
        sizing_policy="advisory_clamped_v1",
        advisory_position_cap_fraction=0.25,
        advisory_max_concurrent_positions=3,
    )
    assert cfg_b.advisory_max_concurrent_positions == 3
    # Default remains None (Risk Engine unchanged)
    assert BacktestConfig().sizing_policy is None


def test_task2_null_control_1000_reps_and_insufficient_sample(tmp_path: Path) -> None:
    # Build small synthetic dataset -> entries < min_entries -> INSUFFICIENT_SAMPLE
    ts = pd.date_range("2026-11-25 09:15:00+05:30", periods=75, freq="5min")
    df = pd.DataFrame(
        {
            "timestamp": ts,
            "symbol": ["RELIANCE"] * 75,
            "open": np.linspace(100.0, 102.0, 75),
            "high": np.linspace(100.5, 102.5, 75),
            "low": np.linspace(99.5, 101.5, 75),
            "close": np.linspace(100.2, 102.2, 75),
            "volume": np.full(75, 5000.0),
            "atr_14": np.full(75, 0.5),
            "vwap_distance_pct": np.zeros(75),
            "rvol_20": np.full(75, 1.5),
            "higher_high": np.zeros(75, dtype=bool),
            "higher_low": np.zeros(75, dtype=bool),
            "lower_low": np.zeros(75, dtype=bool),
            "lower_high": np.zeros(75, dtype=bool),
            "regime": ["TRENDING_UP"] * 75,
            "regime_probability": np.full(75, 0.8),
        }
    )
    store = EdgeValidationStore(tmp_path / "edge_validation")
    run = run_validation(
        df,
        strategy_id="BaselineStrategy_v1.0",
        policy_version="structure_atr_v1.1",
        store=store,
        fill_timing_mode=FillTimingMode.DELAY_N_BARS,
        fill_delay_bars=2,
        folds=1,
    )
    assert run.null_replications >= 1000
    assert run.null_status == "INSUFFICIENT_SAMPLE"
    assert run.beats_null is False


def test_task3_strategy_alias_resolves_legacy_runs(tmp_path: Path) -> None:
    assert canonical_strategy_id("TrendBreakoutStrategy") == "BaselineStrategy_v1.0"
    assert "TrendBreakoutStrategy" in equivalent_strategy_ids("BaselineStrategy_v1.0")

    store = EdgeValidationStore(tmp_path / "edge_validation")
    now_iso = datetime.now(timezone.utc).isoformat()
    store.append(
        ValidationRun(
            run_id="EV-LEGACY-1",
            strategy_id="TrendBreakoutStrategy",
            policy_version="structure_atr_v1.1",
            fingerprint="fp-legacy",
            created_at=now_iso,
            data_as_of=now_iso,
            entries=350,
            days=70,
            net_expectancy_per_entry=120.0,
            ci_lower=20.0,
            ci_upper=220.0,
            positive_fold_fraction=0.80,
            fold_count=5,
            null_mean_expectancy=-10.0,
            beats_null=True,
            null_status="beats_null",
            gross_pnl=45000.0,
            total_fees=1500.0,
            total_slippage=1500.0,
            net_pnl=42000.0,
            fill_timing_mode="DELAY_N_BARS",
            fill_delay_bars=2,
            rules_version="edge_gate_rules_v1",
        )
    )

    gate_st = EdgeGate(store=store).status("BaselineStrategy_v1.0", "structure_atr_v1.1")
    assert gate_st.state is EdgeState.CANDIDATE
    assert gate_st.run_id == "EV-LEGACY-1"

    mon = build_backtest_monitor(runtime_dir=tmp_path)
    assert mon["edge_status"]["state"] == "CANDIDATE"
    assert mon["edge_status"]["validation_run_id"] == "EV-LEGACY-1"


def test_task4_intra_session_gap_allowlist_and_rejection() -> None:
    gap_allow = load_intra_session_gaps_allowlist()
    assert {"2022-03-07", "2024-03-02", "2024-05-18"}.issubset(gap_allow.keys())

    # Allowlisted gap date passes without allow_internal_gaps
    ts_ok = [
        pd.Timestamp("2022-03-07 09:25:00+05:30"),
        pd.Timestamp("2022-03-07 09:35:00+05:30"),
        pd.Timestamp("2022-03-07 15:25:00+05:30"),
    ]
    # Note: 09:35->15:25 is also a gap on 2022-03-07 (same allowlisted date)
    df_ok = pd.DataFrame(
        {"timestamp": ts_ok, "symbol": ["TCS"] * 3, "close": [3500.0] * 3, "volume": [1000.0] * 3}
    )
    rep_ok = check_market_data_integrity(df_ok)
    assert rep_ok.passed is True

    # Non-allowlisted gap date MUST fail
    ts_bad = [
        pd.Timestamp("2026-12-18 09:15:00+05:30"),
        pd.Timestamp("2026-12-18 09:30:00+05:30"),
        pd.Timestamp("2026-12-18 15:25:00+05:30"),
    ]
    df_bad = pd.DataFrame(
        {"timestamp": ts_bad, "symbol": ["TCS"] * 3, "close": [3500.0] * 3, "volume": [1000.0] * 3}
    )
    rep_bad = check_market_data_integrity(df_bad)
    assert rep_bad.passed is False
    assert any("unallowlisted" in r for r in rep_bad.reasons)


def test_task5_prospective_journal_and_registry_ignore_non_trading_days(tmp_path: Path) -> None:
    ProspectiveDecisionJournal.reset_instance_for_testing()
    journal = ProspectiveDecisionJournal(root_dir=tmp_path / "journal")
    # 2026-12-20 is Sunday -> must NOT be written
    rec = ProspectiveDecisionRecord(
        decision_id="DEC-SUN-TEST-1",
        symbol="RELIANCE",
        exchange="NSE",
        session_date="2026-12-20",
        decision_timestamp="2026-12-20T09:30:00+05:30",
        market_data_timestamp="2026-12-18T15:25:00+05:30",
        direction="NO_TRADE",
        entry_price=None,
        stop_loss=None,
        target_price=None,
        setup_family="NONE",
        market_regime="TRENDING_INTRADAY",
        model_version="v1",
        feature_schema_version="v1",
        model_probabilities={"p_up": 0.33, "p_down": 0.33, "p_flat": 0.34},
        first_passage_probabilities={"p_target_first": 0.33, "p_stop_first": 0.33, "p_neither": 0.34},
        expected_gross_return_bps=0.0,
        expected_transaction_costs_bps=14.0,
        expected_net_return_bps=-14.0,
        obstacle_clearance_r=None,
        structural_validation_status="UNKNOWN",
        risk_validation_status="WAIT",
        final_decision_status="NO_TRADE",
        rejection_reason="MARKET_CLOSED_WEEKEND",
    )
    journal.append(rec)
    assert not (tmp_path / "journal" / "prospective_decisions_20261220.jsonl").exists()

    reg = ShadowSessionRegistryManager(registry_path=tmp_path / "registry.json")
    data = reg.load_registry()
    data["daily_sessions"] = [
        {
            "session_id": "S-SUN",
            "exchange_date": "2026-12-20",
            "session_classification": SessionClassification.PROSPECTIVE_VALID_SESSION.value,
            "is_replay": False,
        },
        {
            "session_id": "S-FRI",
            "exchange_date": "2026-12-18",
            "session_classification": SessionClassification.PROSPECTIVE_VALID_SESSION.value,
            "is_replay": False,
        },
    ]
    reg.save_registry(data)
    reloaded = reg.load_registry()
    assert reloaded["c6_milestone"]["completed_prospective_sessions"] == 1


def test_task9_special_sessions_marked_unverified() -> None:
    allow = load_special_sessions_allowlist()
    for d in ("2024-03-02", "2024-05-18", "2025-10-21"):
        assert "UNVERIFIED" in allow[d]["source"]
