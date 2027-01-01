"""Regression tests for Proof-of-Work fixes (Tasks 1, 2, 3, 5, 6, 8)."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import pytest

from desktop.workflow_read_model import build_daily_workflow_state
from edge_validation import (
    EdgeGate,
    EdgeState,
    EdgeValidationStore,
    GateRules,
    ValidationRun,
    check_market_data_integrity,
)
from edge_validation.calendar_check import load_special_sessions_allowlist
from monitoring.receipts import ReceiptReader, ReceiptStore
from monitoring.workflow_telemetry import build_backtest_monitor
from scripts.run_autonomous_learning_daemon import SingleInstanceLock


def _make_run(
    *,
    run_id: str,
    strategy_id: str = "TrendBreakoutStrategy",
    policy_version: str = "structure_atr_v1.1",
    net_exp: float = 120.0,
    ci_lower: float = 20.0,
    entries: int = 350,
    days: int = 70,
    pos_fold: float = 0.80,
    beats_null: bool = True,
    fill_timing_mode: str = "DELAY_N_BARS",
    fill_delay_bars: int = 2,
    created_at: str | None = None,
) -> ValidationRun:
    now_iso = created_at or datetime.now(timezone.utc).isoformat()
    return ValidationRun(
        run_id=run_id,
        strategy_id=strategy_id,
        policy_version=policy_version,
        fingerprint=f"fp-{run_id}",
        created_at=now_iso,
        data_as_of=now_iso,
        entries=entries,
        days=days,
        net_expectancy_per_entry=net_exp,
        ci_lower=ci_lower,
        ci_upper=net_exp + 100.0,
        positive_fold_fraction=pos_fold,
        fold_count=5,
        null_mean_expectancy=-10.0,
        beats_null=beats_null,
        gross_pnl=net_exp * entries + 5000.0,
        total_fees=2500.0,
        total_slippage=2500.0,
        net_pnl=net_exp * entries,
        fill_timing_mode=fill_timing_mode,
        fill_delay_bars=fill_delay_bars,
        rules_version="edge_gate_rules_v1",
        forward_shadow_passed=False,
        calendar_ok=True,
        error=None,
    )


def test_task1_workflow_edge_badge_reflects_stored_run(tmp_path: Path) -> None:
    store = EdgeValidationStore(tmp_path / "edge_validation")
    store.append(_make_run(run_id="EV-BADGE-1", net_exp=150.0, ci_lower=30.0))

    mon = build_backtest_monitor(runtime_dir=tmp_path)
    assert mon["edge_status"]["state"] == "CANDIDATE"
    assert mon["latest_run"]["run_id"] == "EV-BADGE-1"

    wf = build_daily_workflow_state(runtime_root=tmp_path)
    assert wf["edge_status"]["state"] == "CANDIDATE"
    assert wf["backtest_monitor"]["latest_run"]["run_id"] == "EV-BADGE-1"


def test_task2_rejected_vs_degraded_gate_states(tmp_path: Path) -> None:
    store = EdgeValidationStore(tmp_path / "edge_validation")
    rules = GateRules.from_json()
    gate = EdgeGate(store=store, rules=rules)

    # Never reached CANDIDATE + fails rules -> REJECTED (not DEGRADED / UNVALIDATED)
    store.append(_make_run(run_id="EV-FAIL-1", strategy_id="NewStrat", net_exp=-25.0, ci_lower=-60.0))
    st_rej = gate.status("NewStrat", "structure_atr_v1.1")
    assert st_rej.state is EdgeState.REJECTED

    # Previously reached CANDIDATE, then worsened -> DEGRADED
    store.append(_make_run(run_id="EV-CAND-1", strategy_id="GoodThenBad", net_exp=140.0, ci_lower=25.0))
    assert gate.status("GoodThenBad", "structure_atr_v1.1").state is EdgeState.CANDIDATE
    store.append(_make_run(run_id="EV-WORSEN-1", strategy_id="GoodThenBad", net_exp=-15.0, ci_lower=-40.0))
    st_deg = gate.status("GoodThenBad", "structure_atr_v1.1")
    assert st_deg.state is EdgeState.DEGRADED


def test_task3_n2_delay_is_gating_while_n1_n3_informational(tmp_path: Path) -> None:
    store = EdgeValidationStore(tmp_path / "edge_validation")
    store.append(_make_run(run_id="EV-N1", fill_delay_bars=1, net_exp=120.0, ci_lower=20.0))
    store.append(_make_run(run_id="EV-N2", fill_delay_bars=2, net_exp=-10.0, ci_lower=-30.0))
    store.append(_make_run(run_id="EV-N3", fill_delay_bars=3, net_exp=90.0, ci_lower=10.0))

    gate = EdgeGate(store=store)
    st = gate.status("TrendBreakoutStrategy", "structure_atr_v1.1")
    assert st.run_id == "EV-N2"
    assert st.state is EdgeState.REJECTED


def test_task5_active_and_post_market_receipts(tmp_path: Path) -> None:
    from maahi.lifecycle import MaahiLifecycleOrchestrator

    mgr = MaahiLifecycleOrchestrator.__new__(MaahiLifecycleOrchestrator)
    mgr._runtime_dir = tmp_path
    mgr._emit_market_receipt(
        "active_market",
        "RUN-AM-1",
        "start",
        stage="active_market_started",
        reason="Active market cycle",
        bars_ingested=120,
        last_bar_timestamp="2026-12-18T10:30:00+05:30",
        decisions_produced=4,
        errors=0,
    )
    mgr._emit_market_receipt(
        "post_market",
        "RUN-PM-1",
        "finish",
        stage="post_market_close",
        reason="Post-market reconciliation completed",
        bars_ingested=375,
        last_bar_timestamp="2026-12-18T15:25:00+05:30",
        decisions_produced=12,
        errors=0,
        state="SUCCEEDED",
    )

    reader = ReceiptReader(ReceiptStore(runtime_dir=tmp_path))
    am = reader.effective_status("active_market")
    pm = reader.effective_status("post_market")
    assert am.raw_state == "RUNNING"
    assert am.outputs["counters"]["bars_ingested"] == 120
    assert pm.effective_state == "SUCCEEDED"
    assert pm.outputs["counters"]["decisions_produced"] == 12


def test_task6_autonomous_daemon_single_instance_lock(tmp_path: Path) -> None:
    lock_file = tmp_path / "daemon.lock"
    l1 = SingleInstanceLock(lock_file)
    l2 = SingleInstanceLock(lock_file)
    assert l1.acquire() is True
    assert l2.acquire() is False
    l1.release()
    assert l2.acquire() is True
    l2.release()


def test_task8_special_sessions_allowlist_applied_and_reported() -> None:
    allowlist = load_special_sessions_allowlist()
    assert {"2024-03-02", "2024-05-18", "2025-10-21"}.issubset(allowlist.keys())
    for d in ("2024-03-02", "2024-05-18", "2025-10-21"):
        assert allowlist[d]["reason"] and allowlist[d]["source"]

    # Build a synthetic DataFrame containing 2024-03-02 ending at 12:30 IST (before 15:20)
    ts = [
        pd.Timestamp("2024-03-02 09:15:00+05:30"),
        pd.Timestamp("2024-03-02 09:20:00+05:30"),
    ]
    df = pd.DataFrame({
        "timestamp": ts,
        "symbol": ["RELIANCE", "RELIANCE"],
        "close": [2500.0, 2505.0],
        "volume": [1000.0, 1200.0],
    })
    rep = check_market_data_integrity(df, special_sessions=allowlist)
    assert rep.passed is True
    assert len(rep.applied_special_sessions) == 1
    assert rep.applied_special_sessions[0]["date"] == "2024-03-02"
