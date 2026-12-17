#!/usr/bin/env python3
"""Phase F Conditional Strategy Discovery, Non-Overlapping Backtest,
and Expected Net Value Engine.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
import sys
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import numpy as np
import pandas as pd
from scipy.stats import t as t_dist
from sklearn.linear_model import LogisticRegression
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import accuracy_score, balanced_accuracy_score, log_loss

def run_conditional_strategy_discovery():
    print("=================================================================")
    print("   STOCK_BOT PHASE F: CONDITIONAL STRATEGY DISCOVERY ENGINE     ")
    print("=================================================================")

    dataset_path = Path("data/research/phase_e_expanded_dataset.parquet")
    df = pd.read_parquet(dataset_path).sort_values(["timestamp", "symbol"]).reset_index(drop=True)

    # Calculate additional conditional features:
    # 1. ATR-normalized VWAP distance:
    df["vwap_dist_atr"] = (df["close"] - (df["close"] / (1.0 + df["vwap_distance_pct"]))) / np.maximum(df["atr_14"], 1e-4)
    # 2. Candle wick features:
    # Upper wick pct of ATR, lower wick pct of ATR
    body_high = np.maximum(df["open"], df["close"])
    body_low = np.minimum(df["open"], df["close"])
    df["upper_wick_atr"] = (df["high"] - body_high) / np.maximum(df["atr_14"], 1e-4)
    df["lower_wick_atr"] = (body_low - df["low"]) / np.maximum(df["atr_14"], 1e-4)
    df["body_atr"] = (body_high - body_low) / np.maximum(df["atr_14"], 1e-4)

    all_dates = sorted(df["date"].unique())
    train_dates = all_dates[:int(len(all_dates) * 0.80)] # 120 sessions
    holdout_dates = all_dates[int(len(all_dates) * 0.80):] # 30 sessions untouched holdout

    print(f"Total sessions: {len(all_dates)} | Train/Dev sessions: {len(train_dates)} | Untouched Holdout: {len(holdout_dates)}")

    # =========================================================================
    # SIMULATION FUNCTION WITH NON-OVERLAPPING TRADES & FIRST-PASSAGE DYNAMICS
    # =========================================================================
    def backtest_setup(
        eval_df: pd.DataFrame,
        setup_name: str,
        entry_condition_fn,
        direction: str = "LONG",
        target_mult: float = 1.5,
        stop_mult: float = 1.0,
        friction_bps: float = 14.0,
        max_holding_bars: int = 12,
    ) -> dict[str, Any]:
        """Simulate setup with strict non-overlapping trades per symbol."""
        trades = []
        for sym, grp in eval_df.groupby("symbol"):
            g = grp.sort_values("timestamp").reset_index(drop=True)
            N = len(g)
            close = g["close"].values
            high = g["high"].values
            low = g["low"].values
            open_px = g["open"].values
            atr = g["atr_14"].values
            dates = g["date"].values
            ts = g["timestamp"].values

            cond_mask = entry_condition_fn(g)
            active_until_idx = -1

            for i in range(N - max_holding_bars):
                # Cannot enter if a previous trade in this symbol is still active
                if i < active_until_idx:
                    continue
                if not cond_mask[i]:
                    continue

                curr_date = dates[i]
                entry_px = close[i]
                bar_atr = max(atr[i], entry_px * 0.003)

                if direction == "LONG":
                    target_px = entry_px + (target_mult * bar_atr)
                    stop_px = entry_px - (stop_mult * bar_atr)
                else:
                    target_px = entry_px - (target_mult * bar_atr)
                    stop_px = entry_px + (stop_mult * bar_atr)

                outcome = "TIME_EXPIRY"
                exit_px = entry_px
                holding_bars = max_holding_bars

                for step in range(1, max_holding_bars + 1):
                    j = i + step
                    if dates[j] != curr_date:
                        # Intraday boundary reached
                        outcome = "SESSION_CUTOFF"
                        exit_px = close[j - 1]
                        holding_bars = step - 1
                        break

                    bh = high[j]
                    bl = low[j]
                    bo = open_px[j]

                    if direction == "LONG":
                        # Check gaps through stop
                        if bo <= stop_px:
                            outcome = "STOP_FIRST_GAP"
                            exit_px = bo
                            holding_bars = step
                            break
                        hit_target = bh >= target_px
                        hit_stop = bl <= stop_px

                        if hit_target and hit_stop:
                            # Conservative ambiguity: stop first
                            outcome = "STOP_FIRST_AMBIGUOUS"
                            exit_px = stop_px
                            holding_bars = step
                            break
                        elif hit_target:
                            outcome = "TARGET_FIRST"
                            exit_px = target_px
                            holding_bars = step
                            break
                        elif hit_stop:
                            outcome = "STOP_FIRST"
                            exit_px = stop_px
                            holding_bars = step
                            break
                    else: # SHORT
                        if bo >= stop_px:
                            outcome = "STOP_FIRST_GAP"
                            exit_px = bo
                            holding_bars = step
                            break
                        hit_target = bl <= target_px
                        hit_stop = bh >= stop_px

                        if hit_target and hit_stop:
                            outcome = "STOP_FIRST_AMBIGUOUS"
                            exit_px = stop_px
                            holding_bars = step
                            break
                        elif hit_target:
                            outcome = "TARGET_FIRST"
                            exit_px = target_px
                            holding_bars = step
                            break
                        elif hit_stop:
                            outcome = "STOP_FIRST"
                            exit_px = stop_px
                            holding_bars = step
                            break

                if outcome in ("TIME_EXPIRY", "SESSION_CUTOFF"):
                    last_bar = min(N - 1, i + holding_bars)
                    exit_px = close[last_bar]

                # Update lock
                active_until_idx = i + max(1, holding_bars)

                # Return calculation
                if direction == "LONG":
                    gross_ret = (exit_px - entry_px) / entry_px
                else:
                    gross_ret = (entry_px - exit_px) / entry_px

                net_pnl_bps = (gross_ret * 10000.0) - friction_bps

                trades.append({
                    "symbol": sym,
                    "date": curr_date,
                    "entry_time": str(ts[i]),
                    "direction": direction,
                    "entry_price": float(entry_px),
                    "exit_price": float(exit_px),
                    "outcome": outcome,
                    "holding_bars": int(holding_bars),
                    "gross_return_bps": float(gross_ret * 10000.0),
                    "friction_bps": float(friction_bps),
                    "net_pnl_bps": float(net_pnl_bps),
                    "is_win": bool(net_pnl_bps > 0),
                })

        if not trades:
            return {"name": setup_name, "trade_count": 0, "status": "NO_TRADES"}

        df_tr = pd.DataFrame(trades)
        n_tr = len(df_tr)
        n_sess = df_tr["date"].nunique()
        wins = int(df_tr["is_win"].sum())
        win_rate = float(wins / n_tr)
        gross_exp = float(df_tr["gross_return_bps"].mean())
        net_exp = float(df_tr["net_pnl_bps"].mean())

        gross_wins = df_tr[df_tr["net_pnl_bps"] > 0]["net_pnl_bps"].sum()
        gross_losses = abs(df_tr[df_tr["net_pnl_bps"] < 0]["net_pnl_bps"].sum())
        pf = float(gross_wins / gross_losses) if gross_losses > 0 else 99.0

        # Session-clustered inference
        session_means = df_tr.groupby("date")["net_pnl_bps"].mean().values
        se_clustered = float(np.std(session_means, ddof=1) / np.sqrt(len(session_means))) if len(session_means) > 1 else float(df_tr["net_pnl_bps"].std() / np.sqrt(n_tr))
        ci_lower = net_exp - 1.96 * se_clustered
        ci_upper = net_exp + 1.96 * se_clustered

        # Outcome rates
        tgt_rate = float((df_tr["outcome"] == "TARGET_FIRST").mean())
        stp_rate = float(df_tr["outcome"].str.startswith("STOP_FIRST").mean())
        exp_rate = float(df_tr["outcome"].isin(["TIME_EXPIRY", "SESSION_CUTOFF"]).mean())

        return {
            "name": setup_name,
            "direction": direction,
            "trade_count": n_tr,
            "independent_sessions": n_sess,
            "target_first_rate": round(tgt_rate, 4),
            "stop_first_rate": round(stp_rate, 4),
            "expiry_rate": round(exp_rate, 4),
            "win_rate": round(win_rate, 4),
            "gross_expectancy_bps": round(gross_exp, 2),
            "friction_bps": float(friction_bps),
            "net_expectancy_bps": round(net_exp, 2),
            "profit_factor": round(pf, 2),
            "clustered_se": round(se_clustered, 2),
            "ci_95_lower_bps": round(ci_lower, 2),
            "ci_95_upper_bps": round(ci_upper, 2),
            "status": "APPROVED_STATISTICALLY_VALID" if ci_lower > 0 else ("POSITIVE_UNPROVEN" if net_exp > 0 else "REJECTED_NEGATIVE_EDGE"),
            "trades_df": df_tr,
        }

    # =========================================================================
    # DEFINING CANDIDATE CONDITIONAL SETUPS
    # =========================================================================
    # Setup 1: VWAP Mean Reversion (SHORT on extreme high extension + rejection wick)
    def cond_vwap_rev_short(g):
        return (g["vwap_dist_atr"] > 1.5) & (g["upper_wick_atr"] > 0.4) & (g["close"] < g["open"]) & (g["trend_15m"] < 0.005)

    # Setup 2: VWAP Mean Reversion (LONG on extreme low extension + rejection wick)
    def cond_vwap_rev_long(g):
        return (g["vwap_dist_atr"] < -1.5) & (g["lower_wick_atr"] > 0.4) & (g["close"] > g["open"]) & (g["trend_15m"] > -0.005)

    # Setup 3: Structural Breakout Retest with Contracting Volume
    def cond_retest_long(g):
        return (g["distance_to_support_pct"] < 0.002) & (g["rvol_20"] < 0.65) & (g["trend_60m"] > 0) & (g["lower_wick_atr"] > 0.3)

    # Setup 4: Trend Pullback Continuation to EMA 21 in Bullish Regime
    def cond_trend_pullback_long(g):
        return (g["dist_ema_21"] > -0.002) & (g["dist_ema_21"] < 0.003) & (g["trend_15m"] > 0.001) & (g["trend_60m"] > 0.001) & (g["rvol_20"] > 1.2) & (g["close"] > g["open"])

    # Setup 5: High-Momentum Exhaustion Reversal (SHORT)
    def cond_exhaustion_short(g):
        return (g["vwap_dist_atr"] > 2.0) & (g["dist_ema_50"] > 0.02) & (g["upper_wick_atr"] > 0.5)

    setups_to_test = [
        ("VWAP_Mean_Reversion_SHORT", cond_vwap_rev_short, "SHORT", 1.5, 1.0),
        ("VWAP_Mean_Reversion_LONG", cond_vwap_rev_long, "LONG", 1.5, 1.0),
        ("Structural_Retest_LONG", cond_retest_long, "LONG", 2.0, 1.0),
        ("Trend_Pullback_Continuation_LONG", cond_trend_pullback_long, "LONG", 1.5, 1.0),
        ("Exhaustion_Reversal_SHORT", cond_exhaustion_short, "SHORT", 1.5, 1.0),
    ]

    # Evaluate on Train/Dev (120 sessions)
    train_df = df[df["date"].isin(train_dates)].copy()
    holdout_df = df[df["date"].isin(holdout_dates)].copy()

    print("\n--- Evaluating Conditional Setups on Train/Dev (120 Sessions) at 14 bps friction ---")
    dev_results = {}
    for name, cond_fn, direction, t_mult, s_mult in setups_to_test:
        res = backtest_setup(train_df, name, cond_fn, direction, t_mult, s_mult, friction_bps=14.0)
        dev_results[name] = res
        print(f"Setup: {name:32s} | N={res['trade_count']:4d} | Sessions={res['independent_sessions']:3d} | WinRate={res['win_rate']*100:5.1f}% | NetExp={res['net_expectancy_bps']:+5.1f} bps | 95% CI=[{res['ci_95_lower_bps']:+5.1f}, {res['ci_95_upper_bps']:+5.1f}] | PF={res['profit_factor']:4.2f} | Status={res['status']}")

    print("\n--- Evaluating Conditional Setups on UNTOUCHED HOLDOUT (30 Sessions) at 14 bps & 20 bps ---")
    holdout_results = {}
    for name, cond_fn, direction, t_mult, s_mult in setups_to_test:
        res_14 = backtest_setup(holdout_df, name, cond_fn, direction, t_mult, s_mult, friction_bps=14.0)
        res_20 = backtest_setup(holdout_df, name, cond_fn, direction, t_mult, s_mult, friction_bps=20.0)
        holdout_results[name] = {
            "at_14_bps": {k: v for k, v in res_14.items() if k != "trades_df"},
            "at_20_bps": {k: v for k, v in res_20.items() if k != "trades_df"},
        }
        print(f"Holdout: {name:30s} | N={res_14['trade_count']:3d} | NetExp(14bps)={res_14['net_expectancy_bps']:+5.1f} bps (CI=[{res_14['ci_95_lower_bps']:+5.1f}, {res_14['ci_95_upper_bps']:+5.1f}]) | NetExp(20bps)={res_20['net_expectancy_bps']:+5.1f} bps | Status={res_14['status']}")

    # Save comprehensive report
    report_dict = {
        "metadata": {
            "title": "Phase F Conditional Strategy Discovery & Verification Report",
            "timestamp": pd.Timestamp.now(tz="UTC").isoformat(),
            "total_sessions": len(all_dates),
            "dev_sessions": len(train_dates),
            "holdout_sessions": len(holdout_dates),
        },
        "dev_evaluation_120_sessions": {k: {kk: vv for kk, vv in v.items() if kk != "trades_df"} for k, v in dev_results.items()},
        "holdout_evaluation_30_sessions": holdout_results,
    }

    out_file = Path("data/research/phase_f_conditional_strategy_report.json")
    out_file.write_text(json.dumps(report_dict, indent=2))
    print(f"\nPhase F research report saved to {out_file}")

if __name__ == "__main__":
    run_conditional_strategy_discovery()
