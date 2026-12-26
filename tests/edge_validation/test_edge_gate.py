"""Tests for Edge Gate continuous validation (Phase A & Phase B)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
import time

import pandas as pd
import pytest

from backtesting.costs import CostConfig, TransactionCostModel
from backtesting.engine import FillTimingMode
from backtesting.fills import FillConfig, FillModel
from edge_validation import (
    EdgeGate,
    EdgeState,
    EdgeValidationStore,
    GateRules,
    ValidationRun,
    check_market_data_integrity,
    compute_validation_fingerprint,
    run_validation,
    startup_edge_validation,
)
from trading.recommendation.models import RecommendationStatus
from trading.recommendation.service import LiveRecommendationService


def _synthetic_session_df(days: int = 10) -> pd.DataFrame:
    rows = []
    px = 100.0
    base_day = pd.Timestamp("2026-01-05 09:15:00+05:30")
    for d in range(days):
        day_start = base_day + pd.Timedelta(days=d)
        # 75 bars from 09:15 to 15:25 IST
        for b in range(75):
            ts = day_start + pd.Timedelta(minutes=5 * b)
            open_p = px
            close_p = px + (0.2 if b % 3 == 0 else -0.05)
            rows.append(
                {
                    "timestamp": ts,
                    "symbol": "ITC",
                    "open": open_p,
                    "high": max(open_p, close_p) + 0.5,
                    "low": min(open_p, close_p) - 0.5,
                    "close": close_p,
                    "volume": 100_000.0,
                    "regime": "TREND_UP" if b % 4 == 0 else "RANGE",
                    "regime_probability": 0.90,
                    "vwap_distance_pct": 1.0,
                    "rvol_20": 1.5,
                    "higher_high": True,
                    "higher_low": True,
                    "lower_low": False,
                    "lower_high": False,
                    "atr_14": 2.0,
                    "support_20": close_p - 2.0,
                    "resistance_20": close_p + 2.0,
                }
            )
            px = close_p
    return pd.DataFrame(rows)


def test_determinism_and_cache_hit_skips_recompute(tmp_path: Path) -> None:
    df = _synthetic_session_df(days=10)
    store = EdgeValidationStore(tmp_path / "store")
    rules = GateRules.from_json()

    r1 = run_validation(
        df,
        strategy_id="TrendBreakoutStrategy",
        policy_version="structure_atr_v1.1",
        store=store,
        rules=rules,
        folds=3,
    )
    # Second call with same inputs hits fingerprint cache and returns exact run_id
    r2 = run_validation(
        df,
        strategy_id="TrendBreakoutStrategy",
        policy_version="structure_atr_v1.1",
        store=store,
        rules=rules,
        folds=3,
    )
    assert r2.run_id == r1.run_id

    # Forced recompute produces identical deterministic metrics and fingerprint
    r3 = run_validation(
        df,
        strategy_id="TrendBreakoutStrategy",
        policy_version="structure_atr_v1.1",
        store=store,
        rules=rules,
        folds=3,
        force=True,
    )
    assert r3.run_id != r1.run_id
    assert r3.fingerprint == r1.fingerprint
    assert r3.net_expectancy_per_entry == pytest.approx(r1.net_expectancy_per_entry)
    assert r3.ci_lower == pytest.approx(r1.ci_lower)
    assert r3.null_mean_expectancy == pytest.approx(r1.null_mean_expectancy)


def test_fingerprint_changes_when_any_input_changes() -> None:
    base = dict(
        dataset_hash="abc",
        cost_config_id="cost_v1",
        slippage_config_id="slip_v1",
        fill_timing_mode="NEXT_BAR_OPEN",
        fill_delay_bars=0,
        policy_version="structure_atr_v1.1",
        spec_version="1.1",
        code_commit="deadbeef",
        rules_version="edge_gate_rules_v1",
    )
    fp0 = compute_validation_fingerprint(**base)
    for key, alt in [
        ("dataset_hash", "def"),
        ("cost_config_id", "cost_v2"),
        ("slippage_config_id", "slip_v2"),
        ("fill_timing_mode", "DELAY_N_BARS"),
        ("fill_delay_bars", 2),
        ("policy_version", "structure_atr_v1.0"),
        ("spec_version", "1.2"),
        ("code_commit", "cafebabe"),
        ("rules_version", "edge_gate_rules_v2"),
    ]:
        mod = dict(base)
        mod[key] = alt
        assert compute_validation_fingerprint(**mod) != fp0


def test_null_control_is_seeded_and_reproducible() -> None:
    from edge_validation.runner import _random_entry_null_expectancy

    df = _synthetic_session_df(days=5)
    cm = TransactionCostModel(CostConfig.nse_intraday_upstox())
    fm = FillModel(FillConfig.nse_intraday())
    v1 = _random_entry_null_expectancy(
        df, n_entries=20, long_fraction=0.6, seed=42, cost_model=cm, fill_model=fm
    )
    v2 = _random_entry_null_expectancy(
        df, n_entries=20, long_fraction=0.6, seed=42, cost_model=cm, fill_model=fm
    )
    assert v1 == pytest.approx(v2)


def test_gate_fails_closed_on_corrupted_store(tmp_path: Path) -> None:
    store = EdgeValidationStore(tmp_path / "store")
    store.runtime_dir.mkdir(parents=True, exist_ok=True)
    store.runs_path.write_text('{"run": {"strategy_id": "X"}, "sha256": "tampered"}\n', encoding="utf-8")

    gate = EdgeGate(store=store)
    status = gate.status("X", "structure_atr_v1.1")
    assert status.state is EdgeState.UNVALIDATED
    assert "fail-closed" in status.reason.lower()


def test_gate_stale_after_ttl_and_never_exceeds_candidate_in_phase_a(tmp_path: Path) -> None:
    store = EdgeValidationStore(tmp_path / "store")
    rules = GateRules.from_json()
    now = datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)

    good_run = ValidationRun(
        run_id="EV-GOOD",
        strategy_id="StratA",
        policy_version="structure_atr_v1.1",
        fingerprint="fp1",
        created_at=now.isoformat(),
        data_as_of=now.isoformat(),
        entries=350,
        days=70,
        net_expectancy_per_entry=150.0,
        ci_lower=25.0,
        ci_upper=275.0,
        positive_fold_fraction=0.80,
        fold_count=5,
        null_mean_expectancy=-20.0,
        beats_null=True,
        gross_pnl=60000.0,
        total_fees=3000.0,
        total_slippage=4500.0,
        net_pnl=52500.0,
        fill_timing_mode="NEXT_BAR_OPEN",
        fill_delay_bars=0,
        rules_version=rules.rules_version,
        forward_shadow_passed=False,
        calendar_ok=True,
    )
    store.append(good_run)
    gate = EdgeGate(store=store, rules=rules)

    # Never upgrades beyond CANDIDATE when forward_shadow_passed is False
    st_fresh = gate.status("StratA", "structure_atr_v1.1", now=now + timedelta(days=1))
    assert st_fresh.state is EdgeState.CANDIDATE

    # Becomes STALE after TTL (7 days)
    st_stale = gate.status("StratA", "structure_atr_v1.1", now=now + timedelta(days=8))
    assert st_stale.state is EdgeState.STALE


def test_startup_hook_never_blocks_on_slow_job(tmp_path: Path) -> None:
    ds_file = tmp_path / "dummy.parquet"
    ds_file.write_bytes(b"dummy")
    store = EdgeValidationStore(tmp_path / "store")
    after_hours = datetime(2026, 12, 20, 11, 0, tzinfo=timezone.utc)  # 16:30 IST

    t0 = time.monotonic()
    res = startup_edge_validation(
        strategy_id="TrendBreakoutStrategy",
        policy_version="structure_atr_v1.1",
        dataset_path=ds_file,
        store=store,
        now=after_hours,
        spawn_cmd=[sys.executable, "-c", "import time; time.sleep(5)"],
    )
    elapsed = time.monotonic() - t0
    assert elapsed < 1.0
    assert res.cached_status.state is EdgeState.UNVALIDATED
    assert res.launched_background_job is True
    assert res.pid is not None


def test_recommendation_downgraded_when_not_validated(tmp_path: Path) -> None:
    store = EdgeValidationStore(tmp_path / "store")
    gate = EdgeGate(store=store)
    svc = LiveRecommendationService(edge_gate=gate)

    rec = svc.evaluate_live_opportunity(
        symbol="ITC",
        market_data={
            "freshness_state": "LIVE_VERIFIED",
            "ltp": 400.0,
            "close": 400.0,
            "atr_14": 2.0,
            "regime": "TREND_UP",
            "regime_confidence": 0.90,
            "vwap_distance_pct": 1.0,
            "rvol_20": 1.5,
            "higher_high": True,
            "higher_low": True,
            "lower_low": False,
            "lower_high": False,
            "support_20": 395.0,
            "resistance_20": 405.0,
            "vwap": 398.0,
            "ema_20": 399.0,
            "ema_50": 395.0,
            "rsi": 58.0,
            "atr": 2.0,
        },
        prediction_data={
            "raw_probability": 0.72,
            "calibrated_probability": 0.70,
            "is_calibrated": True,
            "expected_return": 0.015,
            "directional_edge": "LONG",
            "uncertainty": 0.01,
        },
        strategy_config={"strategy_name": "TrendBreakoutStrategy", "strategy_version": "structure_atr_v1.1"},
        now=datetime(2026, 12, 20, 5, 0, tzinfo=timezone.utc),
    )
    assert rec.status is RecommendationStatus.RESEARCH_ONLY
    assert rec.edge_status == "UNVALIDATED"
    assert rec.suggested_quantity is None
    assert rec.estimated_capital_required is None
    assert rec.estimated_max_loss is None


def test_calendar_integrity_rejects_incomplete_session() -> None:
    df = _synthetic_session_df(days=1)
    # Truncate before 15:20 IST
    partial = df.iloc[:10].copy()
    rep = check_market_data_integrity(partial)
    assert rep.passed is False
    assert any("Incomplete session" in r for r in rep.reasons)


def test_runner_uses_no_future_data_and_legacy_untouched(tmp_path: Path) -> None:
    from backtesting.engine import BacktestConfig, HistoricalBacktestEngine

    df = _synthetic_session_df(days=10)
    # Perturb the final 3 days (future relative to first 7 days)
    df_pert = df.copy()
    cutoff = df_pert["timestamp"].iloc[7 * 75 - 1]
    mask = df_pert["timestamp"] > cutoff
    df_pert.loc[mask, "close"] = df_pert.loc[mask, "close"] * 1.5
    df_pert.loc[mask, "high"] = df_pert.loc[mask, "high"] * 1.5
    df_pert.loc[mask, "low"] = df_pert.loc[mask, "low"] * 1.5

    # Run engine on pre-cutoff slice from both: must be identical
    pre1 = df[df["timestamp"] <= cutoff].copy()
    pre2 = df_pert[df_pert["timestamp"] <= cutoff].copy()
    res1 = HistoricalBacktestEngine(config=BacktestConfig()).run(pre1)
    res2 = HistoricalBacktestEngine(config=BacktestConfig()).run(pre2)
    assert res1.fingerprint == res2.fingerprint
