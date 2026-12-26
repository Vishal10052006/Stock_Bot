"""Step 1 Certification Tests: Post-partial Runner Fix, Realised R & V2 Robustness Gates."""

from __future__ import annotations

from datetime import date, datetime, timezone
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from backtesting.costs import CostConfig, TransactionCostModel
from backtesting.engine import BacktestConfig, FillTimingMode, HistoricalBacktestEngine
from backtesting.fills import FillConfig, FillModel
from backtesting.metrics import calculate_metrics
from core.fills import IntrabarOrder
from edge_validation import (
    DEFAULT_EDGE_GATE_V2_RULES_PATH,
    EdgeGate,
    EdgeState,
    EdgeValidationStore,
    GateRules,
    ValidationRun,
    run_phase2_validation,
    run_validation,
)
from market.data.historical.nse_calendar import NSETradingCalendar
from research.hypothesis.store import HypothesisStore
from trading.strategy.models import BaselineStrategyConfig, StrategyConfig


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


def _base_bar(
    ts: pd.Timestamp,
    symbol: str,
    *,
    open_p: float,
    high_p: float,
    low_p: float,
    close_p: float,
    pb_dir: int = 0,
    pb_sl_bps: float = 100.0,
    pb_tp_bps: float = 150.0,
    pb_trail_mult: float = 1.5,
    pb_eod_min: int = 15 * 60 + 10,
    atr: float = 10.0,
) -> dict:
    return {
        "timestamp": ts,
        "symbol": symbol,
        "open": open_p,
        "high": high_p,
        "low": low_p,
        "close": close_p,
        "volume": 500_000.0,
        "regime": "TREND_UP" if pb_dir > 0 else ("TREND_DOWN" if pb_dir < 0 else "RANGE"),
        "regime_probability": 0.90,
        "vwap_distance_pct": 0.5,
        "rvol_20": 1.8,
        "higher_high": pb_dir > 0,
        "higher_low": pb_dir > 0,
        "lower_low": pb_dir < 0,
        "lower_high": pb_dir < 0,
        "atr_14": atr,
        "atr_14_causal": atr,
        "support_20": close_p - 10.0,
        "resistance_20": close_p + 10.0,
        "playbook_dir": pb_dir,
        "playbook_name": "TEST_RUNNER" if pb_dir != 0 else "NONE",
        "playbook_stop_bps": pb_sl_bps,
        "playbook_target_bps": pb_tp_bps,
        "playbook_trail_atr_mult": pb_trail_mult,
        "playbook_eod_minute": pb_eod_min,
    }


def test_post_partial_runner_ratchets_trailing_stop_and_rolls_up_realized_r() -> None:
    day = pd.Timestamp("2026-01-05 09:15:00+05:30")
    rows = [
        # Bar 0 (09:15): signal fires (100 bps SL, 150 bps TP -> 1.5R, trail=1.5*ATR=15)
        _base_bar(day, "RELIANCE", open_p=1000.0, high_p=1001.0, low_p=999.0, close_p=1000.0, pb_dir=1),
        # Bar 1 (09:20): NEXT_BAR_OPEN fills at 1000.0 (initial SL=990.0 -> risk=10/sh, TP=1015.0)
        _base_bar(day + pd.Timedelta(minutes=5), "RELIANCE", open_p=1000.0, high_p=1005.0, low_p=995.0, close_p=1004.0),
        # Bar 2 (09:25): hits 1.5R target 1015.0 -> 50% partial exit, SL moves to BE 1000.0, target=inf
        _base_bar(day + pd.Timedelta(minutes=10), "RELIANCE", open_p=1004.0, high_p=1016.0, low_p=1002.0, close_p=1015.5),
        # Bar 3 (09:30): runner surges to close=1030.0 -> trailing stop must ratchet to 1030 - 15 = 1015.0
        _base_bar(day + pd.Timedelta(minutes=15), "RELIANCE", open_p=1016.0, high_p=1031.0, low_p=1010.0, close_p=1030.0),
        # Bar 4 (09:35): pulls back to 1014.0 -> must trigger ratcheted stop at 1015.0
        _base_bar(day + pd.Timedelta(minutes=20), "RELIANCE", open_p=1028.0, high_p=1029.0, low_p=1014.0, close_p=1016.0),
        # Bar 5 (09:40): session tail
        _base_bar(day + pd.Timedelta(minutes=25), "RELIANCE", open_p=1016.0, high_p=1017.0, low_p=1015.0, close_p=1016.0),
    ]
    df = pd.DataFrame(rows)

    cfg = BacktestConfig(
        starting_equity=100_000.0,
        target_reward_risk=1.5,
        partial_exit_fraction=0.50,
        max_holding_minutes=180.0,
        cost_mode="legacy_bps",
        slippage_mode="legacy_fixed",
        fill_timing_mode=FillTimingMode.NEXT_BAR_OPEN,
        intrabar_order=IntrabarOrder.STOP_FIRST,
        sizing_policy="advisory_clamped_v1",
        advisory_position_cap_fraction=0.10,  # 10,000 INR -> 10 shares at 1000.0
    )
    engine = HistoricalBacktestEngine(
        config=cfg,
        strategy_config=StrategyConfig(playbook_id="PHASE4_ROUTED"),
        cost_model=TransactionCostModel(CostConfig.legacy(brokerage_bps=0.0)),
        fill_model=FillModel(FillConfig.legacy(slippage_bps=0.0)),
    )
    res = engine.run(df)

    assert len(res.outcomes) == 2
    partial_out, runner_out = res.outcomes
    assert partial_out.quantity == 5.0
    assert runner_out.quantity == 5.0
    assert partial_out.exit_price == pytest.approx(1015.0)
    # Without the fix, runner stop stayed at breakeven (1000.0) and never stopped out at 1015.0 on bar 4!
    assert runner_out.exit_price == pytest.approx(1015.0)
    assert runner_out.exit_time == day + pd.Timedelta(minutes=20)
    assert partial_out.stop_price == pytest.approx(990.0)
    assert runner_out.stop_price == pytest.approx(990.0)
    assert partial_out.risk_inr == pytest.approx(50.0)
    assert runner_out.risk_inr == pytest.approx(50.0)
    assert partial_out.realized_r == pytest.approx(1.5)
    assert runner_out.realized_r == pytest.approx(1.5)

    metrics = calculate_metrics(res.outcomes, planned_rr=1.5)
    assert metrics.planned_rr == pytest.approx(1.5)
    assert metrics.realized_avg_win_r == pytest.approx(1.5)
    assert metrics.realized_avg_loss_r == pytest.approx(0.0)
    assert metrics.expectancy_r == pytest.approx(1.5)


def test_post_partial_runner_honors_eod_cutoff_minute() -> None:
    day = pd.Timestamp("2026-01-05 09:15:00+05:30")
    eod_min = 9 * 60 + 35  # 09:35 IST runner square-off (session ends later at 09:45)
    rows = [
        _base_bar(day, "TCS", open_p=1000.0, high_p=1001.0, low_p=999.0, close_p=1000.0, pb_dir=1, pb_eod_min=eod_min, pb_trail_mult=0.0),
        _base_bar(day + pd.Timedelta(minutes=5), "TCS", open_p=1000.0, high_p=1005.0, low_p=996.0, close_p=1004.0),
        # Partial target at 09:25
        _base_bar(day + pd.Timedelta(minutes=10), "TCS", open_p=1004.0, high_p=1016.0, low_p=1002.0, close_p=1015.0),
        # 09:30 stays inside [BE=1000, open]
        _base_bar(day + pd.Timedelta(minutes=15), "TCS", open_p=1015.0, high_p=1020.0, low_p=1005.0, close_p=1018.0),
        # 09:35 reaches eod_cutoff_minute -> runner must close at 09:35 close=1022.0
        _base_bar(day + pd.Timedelta(minutes=20), "TCS", open_p=1018.0, high_p=1024.0, low_p=1012.0, close_p=1022.0),
        # 09:40 & 09:45 after cutoff
        _base_bar(day + pd.Timedelta(minutes=25), "TCS", open_p=1022.0, high_p=1025.0, low_p=1020.0, close_p=1023.0),
        _base_bar(day + pd.Timedelta(minutes=30), "TCS", open_p=1023.0, high_p=1025.0, low_p=1021.0, close_p=1024.0),
    ]
    df = pd.DataFrame(rows)
    cfg = BacktestConfig(
        starting_equity=100_000.0,
        target_reward_risk=1.5,
        partial_exit_fraction=0.50,
        max_holding_minutes=180.0,
        cost_mode="legacy_bps",
        slippage_mode="legacy_fixed",
        fill_timing_mode=FillTimingMode.NEXT_BAR_OPEN,
        intrabar_order=IntrabarOrder.STOP_FIRST,
        sizing_policy="advisory_clamped_v1",
        advisory_position_cap_fraction=0.10,
    )
    res = HistoricalBacktestEngine(
        config=cfg,
        strategy_config=StrategyConfig(playbook_id="PHASE4_ROUTED"),
        cost_model=TransactionCostModel(CostConfig.legacy(brokerage_bps=0.0)),
        fill_model=FillModel(FillConfig.legacy(slippage_bps=0.0)),
    ).run(df)

    assert len(res.outcomes) == 2
    partial_out, runner_out = res.outcomes
    assert runner_out.exit_time == day + pd.Timedelta(minutes=20)  # 09:35 IST cutoff, not 09:45!
    assert runner_out.exit_price == pytest.approx(1022.0)


def test_entry_level_r_rollup_in_edge_runner_no_double_counting(tmp_path: Path) -> None:
    days = _nse_trading_days("2026-01-05", 10)
    rows: list[dict] = []
    for d in days:
        for b in range(75):
            ts = d + pd.Timedelta(minutes=5 * b)
            # Place signal after 60m fold purge window (b=20 -> 10:55 IST)
            if b == 20:
                rows.append(_base_bar(ts, "ITC", open_p=1000.0, high_p=1001.0, low_p=999.0, close_p=1000.0, pb_dir=1))
            elif b == 21:
                rows.append(_base_bar(ts, "ITC", open_p=1000.0, high_p=1004.0, low_p=996.0, close_p=1003.0))
            elif b == 22:
                rows.append(_base_bar(ts, "ITC", open_p=1003.0, high_p=1016.0, low_p=1001.0, close_p=1015.0))
            elif b == 23:
                rows.append(_base_bar(ts, "ITC", open_p=1016.0, high_p=1032.0, low_p=1012.0, close_p=1030.0))
            elif b == 24:
                rows.append(_base_bar(ts, "ITC", open_p=1028.0, high_p=1029.0, low_p=1014.0, close_p=1016.0))
            else:
                rows.append(_base_bar(ts, "ITC", open_p=1000.0, high_p=1001.0, low_p=999.0, close_p=1000.0))
    df = pd.DataFrame(rows)

    store = EdgeValidationStore(tmp_path / "edge_r")
    run = run_validation(
        df,
        strategy_id="PHASE4_R_ROLLUP",
        policy_version="v1",
        store=store,
        folds=3,
        train_ratio=0.5,
        sizing_policy="advisory_clamped_v1",
        advisory_position_cap_fraction=0.10,
        partial_exit_fraction=0.50,
        max_holding_minutes=120.0,
        strategy_config=StrategyConfig(strategy_id="PHASE4_R_ROLLUP", playbook_id="PHASE4_ROUTED"),
        cost_config=CostConfig.legacy(brokerage_bps=0.0),
        fill_config=FillConfig.legacy(slippage_bps=0.0),
    )
    # 5 OOS days -> 1 entry per day = 5 entries (NOT 10 outcomes!)
    assert run.entries == 5
    assert run.expectancy_r == pytest.approx(1.5, rel=1e-6)
    assert run.realized_avg_win_r == pytest.approx(1.5, rel=1e-6)


def _build_multi_year_multi_stock_dataset(
    *,
    symbols: tuple[str, ...] = ("RELIANCE", "TCS", "HDFCBANK", "ICICIBANK", "INFY"),
    years: tuple[int, ...] = (2021, 2022, 2023, 2024, 2025, 2026),
    days_per_year: int = 30,
    signals_per_day: int = 1,
    win_prob: float = 0.78,
    tp_move: float = 15.0,
    sl_move: float = 10.0,
    dominant_symbol: str | None = None,
    dominant_year: int | None = None,
    include_trap_windows: bool = False,
    seed: int = 2026,
) -> pd.DataFrame:
    """Build deterministic staggered multi-stock, multi-year 5m OHLCV + decision dataframe."""
    rng = np.random.default_rng(seed)
    session_starts: list[pd.Timestamp] = []
    for yr in years:
        yr_days: list[pd.Timestamp] = []
        cur = pd.Timestamp(f"{yr}-03-01").date()
        while len(yr_days) < days_per_year:
            if cur.weekday() < 5:
                yr_days.append(pd.Timestamp(f"{cur.isoformat()} 09:15:00+05:30"))
            cur = (pd.Timestamp(cur) + pd.Timedelta(days=1)).date()
        session_starts.extend(yr_days)

    rows: list[dict] = []
    base = 1000.0

    for sym_idx, sym in enumerate(symbols):
        sym_tp = tp_move * 4.5 if (dominant_symbol is not None and sym == dominant_symbol) else tp_move
        # Stagger each symbol by 4 bars so open positions never overlap and hit max_open_positions=3
        sig_slots = [16 + sym_idx * 4 + (20 * i) for i in range(signals_per_day)]
        sig_set = set(sig_slots)
        bar_indices: list[int] = [8, 9, 10, 11, 12, 13, 15] if include_trap_windows else [15]
        for s_b in sig_slots:
            bar_indices.extend((s_b, s_b + 1, s_b + 2))
        bar_indices.append(74)

        for day_open in session_starts:
            eff_tp = sym_tp
            if dominant_year is not None and day_open.year == dominant_year:
                eff_tp = sym_tp * 5.0
            eff_win_prob = win_prob
            if dominant_symbol is not None and sym != dominant_symbol:
                eff_win_prob = 0.45
            if dominant_year is not None and day_open.year != dominant_year:
                eff_win_prob = 0.45

            outcomes = {
                sb: (bool(rng.random() < eff_win_prob), bool(rng.random() < 0.52))
                for sb in sig_slots
            }
            pos_i = 0
            while pos_i < len(bar_indices):
                b = bar_indices[pos_i]
                ts = day_open + pd.Timedelta(minutes=5 * b)
                if b in sig_set:
                    won, is_long = outcomes[b]
                    rows.append(
                        {
                            "timestamp": ts,
                            "symbol": sym,
                            "open": base,
                            "high": base + 2.0,
                            "low": base - 2.0,
                            "close": base,
                            "volume": 250_000.0,
                            "regime": "TREND_UP" if is_long else "TREND_DOWN",
                            "regime_probability": 0.92,
                            "vwap_distance_pct": 0.8 if is_long else -0.8,
                            "rvol_20": 1.85,
                            "higher_high": bool(is_long),
                            "higher_low": bool(is_long),
                            "lower_low": bool(not is_long),
                            "lower_high": bool(not is_long),
                            "atr_14": sl_move / 1.5,
                            "support_20": base - sl_move,
                            "resistance_20": base + sl_move,
                        }
                    )
                    # Entry bar (b+1)
                    ts1 = day_open + pd.Timedelta(minutes=5 * (b + 1))
                    dir_sign = 1.0 if is_long else -1.0
                    rows.append(
                        {
                            "timestamp": ts1,
                            "symbol": sym,
                            "open": base,
                            "high": base + 2.0,
                            "low": base - 2.0,
                            "close": base + dir_sign * 1.5,
                            "volume": 250_000.0,
                            "regime": "RANGE",
                            "regime_probability": 0.60,
                            "vwap_distance_pct": 0.05,
                            "rvol_20": 1.0,
                            "higher_high": False,
                            "higher_low": False,
                            "lower_low": False,
                            "lower_high": False,
                            "atr_14": sl_move / 1.5,
                            "support_20": base - sl_move,
                            "resistance_20": base + sl_move,
                        }
                    )
                    # Resolution bar (b+2)
                    ts2 = day_open + pd.Timedelta(minutes=5 * (b + 2))
                    if (is_long and won) or ((not is_long) and (not won)):
                        rows.append(
                            {
                                "timestamp": ts2,
                                "symbol": sym,
                                "open": base + 3.0,
                                "high": base + max(eff_tp, sl_move) + 3.0,
                                "low": base + 1.5,
                                "close": base + eff_tp,
                                "volume": 250_000.0,
                                "regime": "RANGE",
                                "regime_probability": 0.60,
                                "vwap_distance_pct": 0.05,
                                "rvol_20": 1.0,
                                "higher_high": False,
                                "higher_low": False,
                                "lower_low": False,
                                "lower_high": False,
                                "atr_14": sl_move / 1.5,
                                "support_20": base - sl_move,
                                "resistance_20": base + sl_move,
                            }
                        )
                    else:
                        rows.append(
                            {
                                "timestamp": ts2,
                                "symbol": sym,
                                "open": base - 3.0,
                                "high": base - 1.5,
                                "low": base - max(eff_tp, sl_move) - 3.0,
                                "close": base - eff_tp,
                                "volume": 250_000.0,
                                "regime": "RANGE",
                                "regime_probability": 0.60,
                                "vwap_distance_pct": -0.05,
                                "rvol_20": 1.0,
                                "higher_high": False,
                                "higher_low": False,
                                "lower_low": False,
                                "lower_high": False,
                                "atr_14": sl_move / 1.5,
                                "support_20": base - sl_move,
                                "resistance_20": base + sl_move,
                            }
                        )
                    pos_i += 3
                    continue

                rows.append(
                    {
                        "timestamp": ts,
                        "symbol": sym,
                        "open": base,
                        "high": base + 1.0,
                        "low": base - 1.0,
                        "close": base,
                        "volume": 200_000.0,
                        "regime": "RANGE",
                        "regime_probability": 0.60,
                        "vwap_distance_pct": 0.0,
                        "rvol_20": 0.9,
                        "higher_high": False,
                        "higher_low": False,
                        "lower_low": False,
                        "lower_high": False,
                        "atr_14": sl_move / 1.5,
                        "support_20": base - sl_move,
                        "resistance_20": base + sl_move,
                    }
                )
                pos_i += 1

    return pd.DataFrame(rows)


def _seed_ledger(path: Path) -> None:
    lines = [
        json.dumps({"trial_id": "t1", "experiment_family": "ohlcv_v2", "trial_category": "strategy_search", "sr_daily_unannualized": 0.01}),
        json.dumps({"trial_id": "t2", "experiment_family": "ohlcv_v2", "trial_category": "strategy_search", "sr_daily_unannualized": -0.03}),
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _register_and_run_v2(
    tmp_path: Path,
    *,
    name: str,
    df: pd.DataFrame,
    strategy_id: str = "BaselineStrategy_v1.0",
    strategy_config: StrategyConfig | None = None,
    target_reward_risk: float = 1.50,
    fill_config: FillConfig | None = None,
    is_benchmark_only: bool = False,
    rules: GateRules | None = None,
    param_perturbation_variants=None,
):
    hstore = HypothesisStore(tmp_path / f"{name}_hypo.jsonl")
    ledger = tmp_path / f"{name}_ledger.jsonl"
    _seed_ledger(ledger)
    estore = EdgeValidationStore(tmp_path / f"{name}_edge")
    hypo = hstore.register_phase2_hypothesis(
        hypothesis_id=f"HYPO-{name.upper()}",
        title=name,
        target_symbol="RELIANCE",
        universe=("RELIANCE", "TCS", "HDFCBANK", "ICICIBANK", "INFY"),
        experiment_family="ohlcv_v2",
        signal_spec={
            "strategy_id": strategy_id,
            "policy_version": "structure_atr_v2",
            "fill_timing_mode": "NEXT_BAR_OPEN",
            "partial_exit_fraction": 1.0,
            "target_reward_risk": target_reward_risk,
            "is_benchmark_only": is_benchmark_only,
        },
        cost_preset="navia_intraday_equity",
        slippage_tier="high",
    )
    return run_phase2_validation(
        df,
        hypothesis_id=hypo.hypothesis_id,
        hypothesis_store_path=hstore.path,
        store=estore,
        rules=rules,
        rules_profile="v2" if rules is None else None,
        trial_ledger_path=ledger,
        strategy_config=strategy_config,
        folds=5,
        train_ratio=0.35,
        advisory_position_cap_fraction=0.50,
        advisory_max_concurrent_positions=1,
        null_replications=100,
        fill_config=fill_config,
        param_perturbation_variants=param_perturbation_variants,
        is_benchmark_only=is_benchmark_only,
        allow_internal_gaps=True,
    )


def test_v2_rules_file_loads_and_preserves_v1() -> None:
    v1 = GateRules.from_profile("v1")
    v2 = GateRules.from_profile("v2")
    assert DEFAULT_EDGE_GATE_V2_RULES_PATH.is_file()
    assert v1.rules_version == "edge_gate_rules_v1"
    assert v1.min_entries == 300
    assert v1.min_expectancy_r is None
    assert v2.rules_version == "edge_gate_rules_v2"
    assert v2.min_entries == 500
    assert v2.min_expectancy_r == pytest.approx(0.10)
    assert v2.min_profit_factor == pytest.approx(1.30)
    assert v2.max_drawdown_pct == pytest.approx(15.0)
    assert v2.min_positive_fold_fraction == pytest.approx(0.70)
    assert v2.require_2x_slippage_positive is True
    assert v2.param_perturbation_pct == pytest.approx(0.20)
    assert v2.min_param_perturbation_pass_fraction == pytest.approx(0.75)
    assert v2.max_single_stock_profit_share == pytest.approx(0.30)
    assert v2.max_single_year_profit_share == pytest.approx(0.30)
    assert v2.require_beats_coin_toss is True
    assert v2.use_ml is False


def test_v2_accepts_clean_multi_stock_multi_year_planted_edge(tmp_path: Path) -> None:
    df = _build_multi_year_multi_stock_dataset(
        days_per_year=30,
        signals_per_day=1,
        win_prob=0.80,
        tp_move=16.0,
        sl_move=10.0,
        seed=101,
    )
    run, status = _register_and_run_v2(tmp_path, name="v2_accept", df=df)

    assert status.decision == "ACCEPTED", f"Unexpected v2 rejection: {status.reason}"
    assert status.state is EdgeState.CANDIDATE
    assert run.entries >= 500
    assert run.expectancy_r is not None and run.expectancy_r >= 0.10
    assert run.profit_factor is not None and run.profit_factor >= 1.30
    assert run.max_drawdown_pct is not None and run.max_drawdown_pct <= 15.0
    assert run.stress_2x_net_expectancy_bps is not None and run.stress_2x_net_expectancy_bps > 0.0
    assert run.param_perturbation_pass_fraction is not None and run.param_perturbation_pass_fraction >= 0.75
    assert run.max_stock_profit_share is not None and run.max_stock_profit_share <= 0.30
    assert run.max_year_profit_share is not None and run.max_year_profit_share <= 0.30
    assert run.beats_coin_toss is True
    assert run.is_benchmark_only is False


_FAST_RR_VARIANTS = (
    {"label": "target_reward_risk*0.80", "target_reward_risk": 1.20},
    {"label": "target_reward_risk*1.20", "target_reward_risk": 1.80},
)


def test_v2_rejects_low_expectancy_r(tmp_path: Path) -> None:
    # Tiny win margin: ~58% win at 0.9R vs -1.0R gives >0 nominal bps under low slip, but < +0.10R
    df = _build_multi_year_multi_stock_dataset(
        days_per_year=30,
        signals_per_day=1,
        win_prob=0.58,
        tp_move=9.0,
        sl_move=10.0,
        seed=102,
    )
    run, status = _register_and_run_v2(
        tmp_path,
        name="low_exp_r",
        df=df,
        target_reward_risk=0.90,
        fill_config=FillConfig.legacy(slippage_bps=0.5),
        param_perturbation_variants=(
            {"label": "target_reward_risk*0.80", "target_reward_risk": 0.72},
            {"label": "target_reward_risk*1.20", "target_reward_risk": 1.08},
        ),
    )
    assert status.decision == "REJECTED"
    assert "expectancy_r=" in status.reason


def test_v2_rejects_2x_slippage_failure(tmp_path: Path) -> None:
    # 51% win at +150bps / -100bps => +27.5 bps gross; 10 bps/leg slip (+3.55 Navia = 23.55 RT)
    # stays positive (+3.95 bps) at 1x, but flips negative (-16.05 bps) under 2x stress!
    df = _build_multi_year_multi_stock_dataset(
        days_per_year=30,
        signals_per_day=1,
        win_prob=0.52,
        tp_move=16.0,
        sl_move=10.0,
        seed=103,
    )
    run, status = _register_and_run_v2(
        tmp_path,
        name="fail_2x_slip",
        df=df,
        fill_config=FillConfig.legacy(slippage_bps=10.5),
        param_perturbation_variants=_FAST_RR_VARIANTS,
    )
    assert run.net_expectancy_per_entry > 0.0
    assert run.stress_2x_net_expectancy_bps is not None and run.stress_2x_net_expectancy_bps <= 0.0
    assert status.decision == "REJECTED"
    assert "STRESS_2X_SLIPPAGE_FAIL" in status.reason


def test_v2_rejects_single_stock_and_single_year_concentration(tmp_path: Path) -> None:
    df_stock = _build_multi_year_multi_stock_dataset(
        days_per_year=30,
        signals_per_day=1,
        win_prob=0.80,
        tp_move=16.0,
        sl_move=10.0,
        dominant_symbol="RELIANCE",
        seed=104,
    )
    run_s, status_s = _register_and_run_v2(
        tmp_path,
        name="conc_stock",
        df=df_stock,
        param_perturbation_variants=_FAST_RR_VARIANTS,
    )
    assert run_s.max_stock_profit_share is not None and run_s.max_stock_profit_share > 0.30
    assert status_s.decision == "REJECTED"
    assert "max_stock_profit_share=" in status_s.reason

    df_year = _build_multi_year_multi_stock_dataset(
        days_per_year=30,
        signals_per_day=1,
        win_prob=0.80,
        tp_move=16.0,
        sl_move=10.0,
        dominant_year=2024,
        seed=105,
    )
    run_y, status_y = _register_and_run_v2(
        tmp_path,
        name="conc_year",
        df=df_year,
        param_perturbation_variants=_FAST_RR_VARIANTS,
    )
    assert run_y.max_year_profit_share is not None and run_y.max_year_profit_share > 0.30
    assert status_y.decision == "REJECTED"
    assert "max_year_profit_share=" in status_y.reason


def test_v2_rejects_failed_param_perturbation(tmp_path: Path) -> None:
    df = _build_multi_year_multi_stock_dataset(
        days_per_year=30,
        signals_per_day=1,
        win_prob=0.80,
        tp_move=16.0,
        sl_move=10.0,
        include_trap_windows=True,
        seed=106,
    )
    fragile_cfg = StrategyConfig(
        baseline=BaselineStrategyConfig(minimum_rvol=1.80, minimum_regime_probability=0.90)
    )
    # Trap A (09:55->10:05): rvol=1.55, prob=0.92 (hits when rvol drops -20% to 1.44)
    # Trap B (10:10->10:20): rvol=1.85, prob=0.78 (hits when prob drops -20% to 0.72)
    df_knife = df.copy()
    hhmm = pd.to_datetime(df_knife["timestamp"], utc=True).dt.tz_convert("Asia/Kolkata").dt.strftime("%H:%M")

    for sig_t, hit_t, rvol_v, prob_v in (("09:55", "10:05", 1.55, 0.92), ("10:10", "10:20", 1.85, 0.78)):
        m_sig = hhmm == sig_t
        m_hit = hhmm == hit_t
        df_knife.loc[m_sig, "regime"] = "TREND_UP"
        df_knife.loc[m_sig, "regime_probability"] = prob_v
        df_knife.loc[m_sig, "rvol_20"] = rvol_v
        df_knife.loc[m_sig, "higher_high"] = True
        df_knife.loc[m_sig, "higher_low"] = True
        df_knife.loc[m_sig, "vwap_distance_pct"] = 0.6
        df_knife.loc[m_hit, "low"] = 975.0
        df_knife.loc[m_hit, "close"] = 980.0

    run, status = _register_and_run_v2(
        tmp_path,
        name="fragile_pert",
        df=df_knife,
        strategy_config=fragile_cfg,
    )
    assert run.param_perturbation_pass_fraction is not None
    assert run.param_perturbation_pass_fraction < 0.75
    assert status.decision == "REJECTED"
    assert "param_perturbation_pass_fraction=" in status.reason


def test_coin_toss_benchmark_always_blocked_from_promotion(tmp_path: Path) -> None:
    # Even if a ValidationRun has stellar synthetic numbers, Coin Toss / is_benchmark_only is hard-blocked
    v2 = GateRules.from_profile("v2")
    store = EdgeValidationStore(tmp_path / "coin_store")
    stellar_coin = ValidationRun(
        run_id="EV-COIN-STELLAR",
        strategy_id="COIN_TOSS",
        policy_version="coin_v1",
        fingerprint="a" * 64,
        created_at=datetime.now(timezone.utc).isoformat(),
        data_as_of=datetime.now(timezone.utc).isoformat(),
        entries=700,
        days=150,
        net_expectancy_per_entry=50.0,
        ci_lower=20.0,
        ci_upper=80.0,
        positive_fold_fraction=0.80,
        fold_count=5,
        null_mean_expectancy=0.0,
        beats_null=True,
        gross_pnl=40_000.0,
        total_fees=2000.0,
        total_slippage=3000.0,
        net_pnl=35_000.0,
        fill_timing_mode="NEXT_BAR_OPEN",
        fill_delay_bars=0,
        rules_version="edge_gate_rules_v2",
        beats_shifted_placebo=True,
        wfe_pct=90.0,
        wfa_passed=True,
        cpcv_pbo=0.0,
        dsr=0.99,
        profit_factor=2.1,
        expectancy_r=0.45,
        max_drawdown_pct=5.0,
        stress_2x_net_expectancy_bps=12.0,
        param_perturbation_pass_fraction=1.0,
        max_stock_profit_share=0.22,
        max_year_profit_share=0.25,
        universe_symbol_count=5,
        beats_coin_toss=False,
        is_benchmark_only=True,
    )
    store.append(stellar_coin)
    status = EdgeGate(store=store, rules=v2).status("COIN_TOSS", "coin_v1")
    assert status.decision == "REJECTED"
    assert status.state is EdgeState.REJECTED
    assert "BENCHMARK_ONLY_PROMOTION_BLOCKED" in status.reason


def test_ml_strictly_disabled_in_v2_hypothesis_runner(tmp_path: Path) -> None:
    df = _build_multi_year_multi_stock_dataset(days_per_year=10, signals_per_day=1)
    hstore = HypothesisStore(tmp_path / "ml_hypo.jsonl")
    hstore.register_phase2_hypothesis(
        hypothesis_id="HYPO-ML-BLOCKED",
        title="ML Forbidden Check",
        target_symbol="RELIANCE",
        universe=("RELIANCE",),
        signal_spec={"strategy_id": "BaselineStrategy_v1.0", "use_ml": True},
    )
    with pytest.raises(ValueError, match="use_ml=False"):
        run_phase2_validation(
            df,
            hypothesis_id="HYPO-ML-BLOCKED",
            hypothesis_store_path=hstore.path,
            store=EdgeValidationStore(tmp_path / "ml_store"),
            rules_profile="v2",
            trial_ledger_path=tmp_path / "ml_ledger.jsonl",
        )


def test_safety_invariants_preserved() -> None:
    assert not Path("experiments/holdout_consumed.json").exists()
