"""Phase 2 Hard Gate Tests: End-to-End Known-Bad Rejection & Planted-Edge Acceptance.

Exercises the complete bar-level Phase 2 pipeline end-to-end:
    HypothesisStore -> HistoricalBacktestEngine (STOP_FIRST & TARGET_FIRST)
    -> Shifted-Signal + Null-Permutation Placebos -> WFA + CPCV + DSR -> EdgeGate
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from backtesting.costs import CostConfig
from backtesting.engine import BacktestConfig, FillTimingMode, HistoricalBacktestEngine
from backtesting.fills import FillConfig
from core.fills import IntrabarOrder
from edge_validation import (
    EdgeGate,
    EdgeState,
    EdgeValidationStore,
    GateRules,
    build_shifted_signal_placebo_dataset,
    run_phase2_validation,
)
from market.data.historical.nse_calendar import NSETradingCalendar
from research.hypothesis.store import HypothesisStore, UnregisteredHypothesisError


def _nse_trading_days(start: str, count: int) -> list[pd.Timestamp]:
    cal = NSETradingCalendar()
    days: list[pd.Timestamp] = []
    cur = pd.Timestamp(start).date()
    while len(days) < count:
        if cur.year == 2026:
            if cal.is_trading_day(cur):
                days.append(pd.Timestamp(f"{cur.isoformat()} 09:15:00+05:30"))
        elif cur.weekday() < 5:
            days.append(pd.Timestamp(f"{cur.isoformat()} 09:15:00+05:30"))
        cur = (pd.Timestamp(cur) + pd.Timedelta(days=1)).date()
    return days


def _build_multi_symbol_5m_dataset(
    *,
    n_days: int = 180,
    mode: str = "planted_edge",
    seed: int = 123,
) -> pd.DataFrame:
    """Construct realistic 5m OHLCV + decision feature sessions for NSE intraday tests.

    Modes:
    - ``planted_edge``: causal setup on decision bar ``b`` precedes a multi-bar drift
      with ~74% win rate at +150 bps TP vs -100 bps SL, separated from unbiased noise bars.
    - ``known_bad``: choppy adverse noise on baseline setups (~30% win rate)
      bleeding under verified Mar 1 2026 Navia + conservative fallback slippage.
    """
    rng = np.random.default_rng(seed)
    session_starts = _nse_trading_days("2026-01-02", n_days)
    win_prob = 0.74 if mode == "planted_edge" else 0.30
    candidate_anchors = np.arange(3, 66)

    rows: list[dict] = []
    for day_open in session_starts:
        base = 1000.0
        # Vary intraday setup timing (>= 8-bar spacing) & LONG/SHORT direction across sessions
        chosen: list[int] = []
        for idx in rng.permutation(candidate_anchors):
            b_idx = int(idx)
            if all(abs(b_idx - prev) >= 8 for prev in chosen):
                chosen.append(b_idx)
                if len(chosen) == 5:
                    break
        sig_bars = sorted(chosen)
        sig_set = set(sig_bars)
        trade_outcomes = {
            s_b: (bool(rng.random() < win_prob), bool(rng.random() < 0.55))
            for s_b in sig_bars
        }

        b = 0
        while b < 75:
            ts = day_open + pd.Timedelta(minutes=5 * b)
            if b in sig_set:
                won, is_long = trade_outcomes[b]
                # Bar b: CAUSAL decision bar (atr=7.0 -> stop_dist=10.0 -> qty=50=₹50k)
                rows.append(
                    {
                        "timestamp": ts,
                        "symbol": "RELIANCE",
                        "open": base,
                        "high": base + 2.0,
                        "low": base - 2.0,
                        "close": base,
                        "volume": 200_000.0,
                        "regime": "TREND_UP" if is_long else "TREND_DOWN",
                        "regime_probability": 0.92,
                        "vwap_distance_pct": 0.85 if is_long else -0.85,
                        "rvol_20": 1.85,
                        "higher_high": bool(is_long),
                        "higher_low": bool(is_long),
                        "lower_low": bool(not is_long),
                        "lower_high": bool(not is_long),
                        "atr_14": 7.0,
                        "support_20": base - 10.0 if is_long else base - 20.0,
                        "resistance_20": base + 20.0 if is_long else base + 10.0,
                    }
                )
                # Bar b+1: NEXT_BAR_OPEN entry fills cleanly at ~base without prematurely hitting TP/SL
                ts1 = day_open + pd.Timedelta(minutes=5 * (b + 1))
                fav = won
                dir_sign = 1.0 if is_long else -1.0
                bar1_move = dir_sign * (3.0 if fav else -3.0)
                rows.append(
                    {
                        "timestamp": ts1,
                        "symbol": "RELIANCE",
                        "open": base,
                        "high": base + (4.0 if (is_long and fav) or (not is_long and not fav) else 1.5),
                        "low": base - (4.0 if (is_long and not fav) or (not is_long and fav) else 1.5),
                        "close": base + bar1_move,
                        "volume": 200_000.0,
                        "regime": "RANGE",
                        "regime_probability": 0.60,
                        "vwap_distance_pct": 0.10,
                        "rvol_20": 1.0,
                        "higher_high": False,
                        "higher_low": False,
                        "lower_low": False,
                        "lower_high": False,
                        "atr_14": 7.0,
                        "support_20": base - 10.0,
                        "resistance_20": base + 10.0,
                    }
                )
                # Bar b+2: Clean TP (+15.0 => +150 bps) or SL (-10.0 => -100 bps) hit along trade direction
                ts2 = day_open + pd.Timedelta(minutes=5 * (b + 2))
                if (is_long and won) or ((not is_long) and (not won)):
                    # Price rallies +15/+17 (LONG win or SHORT stop)
                    rows.append(
                        {
                            "timestamp": ts2,
                            "symbol": "RELIANCE",
                            "open": base + 4.0,
                            "high": base + 17.0,
                            "low": base + 2.0,
                            "close": base + 15.5,
                            "volume": 200_000.0,
                            "regime": "RANGE",
                            "regime_probability": 0.60,
                            "vwap_distance_pct": 0.10,
                            "rvol_20": 1.0,
                            "higher_high": False,
                            "higher_low": False,
                            "lower_low": False,
                            "lower_high": False,
                            "atr_14": 7.0,
                            "support_20": base - 10.0,
                            "resistance_20": base + 10.0,
                        }
                    )
                else:
                    # Price drops -12/-17 (LONG stop or SHORT target -15)
                    rows.append(
                        {
                            "timestamp": ts2,
                            "symbol": "RELIANCE",
                            "open": base - 4.0,
                            "high": base - 2.0,
                            "low": base - 17.0,
                            "close": base - 15.5,
                            "volume": 200_000.0,
                            "regime": "RANGE",
                            "regime_probability": 0.60,
                            "vwap_distance_pct": -0.10,
                            "rvol_20": 1.0,
                            "higher_high": False,
                            "higher_low": False,
                            "lower_low": False,
                            "lower_high": False,
                            "atr_14": 7.0,
                            "support_20": base - 10.0,
                            "resistance_20": base + 10.0,
                        }
                    )
                b += 3
                continue

            # Non-signal background noise bar: unbiased oscillation around base
            drift = float(rng.normal(0.0, 1.0))
            open_p = max(100.0, base + drift)
            close_p = max(100.0, base - drift * 0.5)
            rows.append(
                {
                    "timestamp": ts,
                    "symbol": "RELIANCE",
                    "open": open_p,
                    "high": max(open_p, close_p) + 1.5,
                    "low": min(open_p, close_p) - 1.5,
                    "close": close_p,
                    "volume": 150_000.0,
                    "regime": "RANGE",
                    "regime_probability": 0.60,
                    "vwap_distance_pct": 0.05,
                    "rvol_20": 0.9,
                    "higher_high": False,
                    "higher_low": False,
                    "lower_low": False,
                    "lower_high": False,
                    "atr_14": 7.0,
                    "support_20": close_p - 10.0,
                    "resistance_20": close_p + 20.0,
                }
            )
            b += 1

    return pd.DataFrame(rows)


def _seed_trial_ledger(path: Path) -> None:
    lines = [
        json.dumps({"trial_id": "prior_1", "experiment_family": "ohlcv_v1", "trial_category": "strategy_search", "sr_daily_unannualized": 0.02}),
        json.dumps({"trial_id": "prior_2", "experiment_family": "ohlcv_v1", "trial_category": "strategy_search", "sr_daily_unannualized": -0.04}),
        json.dumps({"trial_id": "prior_3", "experiment_family": "ohlcv_v1", "trial_category": "strategy_search", "sr_daily_unannualized": 0.05}),
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_unregistered_hypothesis_blocked_before_evaluation(tmp_path: Path) -> None:
    df = _build_multi_symbol_5m_dataset(n_days=20, mode="planted_edge")
    hstore = HypothesisStore(tmp_path / "hypothesis_registry.jsonl")
    estore = EdgeValidationStore(tmp_path / "edge_store")

    with pytest.raises(UnregisteredHypothesisError, match="Unregistered hypothesis_id"):
        run_phase2_validation(
            df,
            hypothesis_id="UNREGISTERED-AD-HOC-1",
            hypothesis_store_path=hstore.path,
            store=estore,
            trial_ledger_path=tmp_path / "trial_ledger.jsonl",
        )


def test_known_bad_negative_expectancy_signal_is_rejected_end_to_end(tmp_path: Path) -> None:
    df = _build_multi_symbol_5m_dataset(n_days=180, mode="known_bad", seed=7)
    hstore = HypothesisStore(tmp_path / "hypothesis_registry.jsonl")
    ledger = tmp_path / "trial_ledger.jsonl"
    _seed_trial_ledger(ledger)
    estore = EdgeValidationStore(tmp_path / "edge_store")

    hypo = hstore.register_phase2_hypothesis(
        hypothesis_id="HYPO-KNOWN-BAD-V1",
        title="Known-Bad Mean-Reverting Choppy Baseline",
        target_symbol="RELIANCE",
        universe=("RELIANCE", "INFY"),
        signal_spec={
            "strategy_id": "BaselineStrategy_v1.0",
            "policy_version": "structure_atr_v1.1",
            "fill_timing_mode": "NEXT_BAR_OPEN",
            "fill_delay_bars": 0,
            "partial_exit_fraction": 1.0,
        },
        cost_preset="navia_intraday_equity",
        slippage_tier="high",
    )

    run, status = run_phase2_validation(
        df,
        hypothesis_id=hypo.hypothesis_id,
        hypothesis_store_path=hstore.path,
        store=estore,
        trial_ledger_path=ledger,
        folds=5,
        null_replications=500,
    )

    assert status.state is EdgeState.REJECTED
    assert status.decision == "REJECTED"
    assert run.entries >= 300
    assert run.days >= 60
    assert run.net_expectancy_per_entry < 0.0
    assert run.profit_factor is not None and run.profit_factor <= 1.3
    assert run.cost_profile == "navia_intraday_equity"
    assert "CONSERVATIVE_FALLBACK_LIQUIDITY_TIER" in str(run.slippage_source)

    # Rejected run must still be appended to trial_ledger.jsonl with honest sr_daily_unannualized
    ledger_lines = [json.loads(line) for line in ledger.read_text(encoding="utf-8").splitlines() if line.strip()]
    last_rec = ledger_lines[-1]
    assert last_rec["hypothesis_id"] == "HYPO-KNOWN-BAD-V1"
    assert last_rec["trial_category"] == "strategy_search"
    assert last_rec["decision"] == "REJECTED"
    assert "sr_daily_unannualized" in last_rec
    assert not (Path("experiments/holdout_consumed.json")).exists()


def test_planted_edge_synthetic_acceptance_and_shifted_placebo_rejection(tmp_path: Path) -> None:
    df = _build_multi_symbol_5m_dataset(n_days=180, mode="planted_edge", seed=99)
    hstore = HypothesisStore(tmp_path / "hypothesis_registry.jsonl")
    ledger = tmp_path / "trial_ledger.jsonl"
    _seed_trial_ledger(ledger)
    estore = EdgeValidationStore(tmp_path / "edge_store")

    hypo = hstore.register_phase2_hypothesis(
        hypothesis_id="HYPO-PLANTED-EDGE-V1",
        title="Planted Causal 5m Breakout Drift (Zero Leakage)",
        target_symbol="RELIANCE",
        universe=("RELIANCE", "INFY"),
        signal_spec={
            "strategy_id": "BaselineStrategy_v1.0",
            "policy_version": "structure_atr_v1.1",
            "fill_timing_mode": "NEXT_BAR_OPEN",
            "fill_delay_bars": 0,
            "partial_exit_fraction": 1.0,
        },
        cost_preset="navia_intraday_equity",
        slippage_tier="high",
    )

    run, status = run_phase2_validation(
        df,
        hypothesis_id=hypo.hypothesis_id,
        hypothesis_store_path=hstore.path,
        store=estore,
        trial_ledger_path=ledger,
        folds=5,
        null_replications=500,
    )

    assert status.decision == "ACCEPTED", f"Unexpected rejection: {status.reason}"
    assert status.state is EdgeState.CANDIDATE
    assert run.entries >= 350
    assert run.days >= 60
    assert run.profit_factor is not None and run.profit_factor > 1.3
    assert run.ci_lower_bps is not None and run.ci_lower_bps > 0.0
    assert run.beats_shifted_placebo is True
    assert run.beats_null is True
    assert run.null_p_value is not None and run.null_p_value < 0.05
    assert run.wfa_passed is True and (run.wfe_pct or 0.0) >= 50.0
    assert run.cpcv_pbo is not None and run.cpcv_pbo < 0.35
    assert run.dsr is not None and run.dsr >= 0.95
    assert run.intrabar_order == "STOP_FIRST"
    assert run.target_first_net_expectancy_bps is not None

    # Shifted-signal placebo on the EXACT SAME synthetic dataset must be REJECTED (zero simulator leakage)
    shifted_df = build_shifted_signal_placebo_dataset(df, seed=42)
    hstore_sh = HypothesisStore(tmp_path / "hypo_shifted.jsonl")
    sh_hypo = hstore_sh.register_phase2_hypothesis(
        hypothesis_id="HYPO-PLANTED-SHIFTED-PLACEBO",
        title="Shifted Placebo Control on Planted Dataset",
        target_symbol="RELIANCE",
        universe=("RELIANCE", "INFY"),
        signal_spec={
            "strategy_id": "BaselineStrategy_v1.0",
            "policy_version": "structure_atr_v1.1",
            "fill_timing_mode": "NEXT_BAR_OPEN",
            "fill_delay_bars": 0,
            "partial_exit_fraction": 1.0,
        },
        cost_preset="navia_intraday_equity",
        slippage_tier="high",
    )
    sh_run, sh_status = run_phase2_validation(
        shifted_df,
        hypothesis_id=sh_hypo.hypothesis_id,
        hypothesis_store_path=hstore_sh.path,
        store=EdgeValidationStore(tmp_path / "edge_store_shifted"),
        trial_ledger_path=ledger,
        folds=5,
        null_replications=500,
    )
    assert sh_status.decision == "REJECTED"
    assert sh_run.net_expectancy_per_entry < run.net_expectancy_per_entry
    assert not (Path("experiments/holdout_consumed.json")).exists()


def test_dual_mode_fills_flag_ambiguity_above_5bps(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    # Build 8 days with deliberately ambiguous non-gapped bar hitting both SL and TP
    session_starts = _nse_trading_days("2026-02-02", 8)
    rows: list[dict] = []
    for d in session_starts:
        for b in range(75):
            ts = d + pd.Timedelta(minutes=5 * b)
            is_sig = b in (5, 25, 45)
            is_ambig = b in (7, 27, 47)
            base = 1000.0
            rows.append(
                {
                    "timestamp": ts,
                    "symbol": "ITC",
                    "open": base,
                    "high": base + 20.0 if is_ambig else base + 1.0,
                    "low": base - 15.0 if is_ambig else base - 1.0,
                    "close": base,
                    "volume": 200_000.0,
                    "regime": "TREND_UP" if is_sig else "RANGE",
                    "regime_probability": 0.92 if is_sig else 0.60,
                    "vwap_distance_pct": 0.8 if is_sig else 0.0,
                    "rvol_20": 1.8 if is_sig else 0.9,
                    "higher_high": is_sig,
                    "higher_low": is_sig,
                    "lower_low": False,
                    "lower_high": False,
                    "atr_14": 7.0,
                    "support_20": base - 10.0,
                    "resistance_20": base + 20.0,
                }
            )
    df = pd.DataFrame(rows)

    res_sf = HistoricalBacktestEngine(
        config=BacktestConfig.realistic(
            fill_timing_mode=FillTimingMode.NEXT_BAR_OPEN,
            partial_exit_fraction=1.0,
            intrabar_order=IntrabarOrder.STOP_FIRST,
        ),
    ).run(df)
    res_tf = HistoricalBacktestEngine(
        config=BacktestConfig.realistic(
            fill_timing_mode=FillTimingMode.NEXT_BAR_OPEN,
            partial_exit_fraction=1.0,
            intrabar_order=IntrabarOrder.TARGET_FIRST,
        ),
    ).run(df)
    assert res_sf.ambiguous_bar_count > 0
    assert res_sf.ambiguous_bar_rate > 0.0
    assert res_tf.net_pnl > res_sf.net_pnl

    hstore = HypothesisStore(tmp_path / "hypo.jsonl")
    hypo = hstore.register_phase2_hypothesis(
        hypothesis_id="HYPO-AMBIG-TEST",
        title="Ambiguous Bar Warning Check",
        target_symbol="ITC",
        universe=("ITC",),
        signal_spec={
            "strategy_id": "BaselineStrategy_v1.0",
            "policy_version": "structure_atr_v1.1",
            "fill_timing_mode": "NEXT_BAR_OPEN",
            "partial_exit_fraction": 1.0,
        },
    )
    caplog.set_level("WARNING")
    run, _ = run_phase2_validation(
        df,
        hypothesis_id=hypo.hypothesis_id,
        hypothesis_store_path=hstore.path,
        store=EdgeValidationStore(tmp_path / "edge_ambig"),
        trial_ledger_path=tmp_path / "ledger.jsonl",
        folds=3,
        train_ratio=0.50,
        null_replications=50,
    )
    assert run.ambiguous_bar_count > 0
    assert run.fill_mode_expectancy_gap_bps is not None and run.fill_mode_expectancy_gap_bps > 5.0
    assert run.ambiguity_warning is True
    assert any("ambiguity gap" in rec.message.lower() for rec in caplog.records)
