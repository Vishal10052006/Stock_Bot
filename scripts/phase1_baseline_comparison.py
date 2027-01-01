"""Phase 1 Baseline Comparison: Stop-First vs Target-First under 2026 NSE Costs.

Uses:
- core/data_pipeline.py (DuckDB + Polars over Parquet)
- core/fills.py (STOP_FIRST vs TARGET_FIRST + gap-through open)
- core/costs.py (zerodha_discount vs navia_zero 2026 NSE schedule)
Logs every run to experiments/trial_ledger.jsonl.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path

import numpy as np
import pandas as pd

from core.costs import BrokerPreset, CostModel2026, LiquidityTier, break_even_win_rate
from core.data_pipeline import ParquetDataPipeline
from core.fills import ExitReason, IntrabarOrder, resolve_intrabar_exit


OHLCV_PATH = Path("data/paper/ohlcv_5m_20220101_20261208.parquet")
STRAT_PATH = Path("data/paper/strategy_ready_5m_20220101_20261208.parquet")
LEDGER_PATH = Path("experiments/trial_ledger.jsonl")


def run_baseline_matrix() -> list[dict[str, object]]:
    pipe = ParquetDataPipeline()
    ohlcv_pl = pipe.load_polars(
        str(OHLCV_PATH),
        start_ts="2024-12-18",
        columns=["timestamp", "symbol", "open", "high", "low", "close", "volume"],
    )
    strat_pl = pipe.load_polars(
        str(STRAT_PATH),
        start_ts="2024-12-18",
        columns=[
            "timestamp", "symbol", "vwap_distance_pct", "rvol_20",
            "higher_high", "higher_low", "lower_low", "lower_high",
        ],
    )
    joined_pl = ohlcv_pl.join(strat_pl, on=["symbol", "timestamp"], how="inner")
    df = pipe.to_pandas_zero_copy(joined_pl)
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    df["date"] = df["timestamp"].dt.strftime("%Y-%m-%d")
    df = df.sort_values(["symbol", "timestamp"]).reset_index(drop=True)

    # Causal M1 signal on closed bar t -> enter at bar[t+1].open
    long_sig = (
        (df["vwap_distance_pct"] > 0.0)
        & (df["rvol_20"] >= 1.0)
        & (df["higher_high"] == True)
        & (df["higher_low"] == True)
    ).to_numpy()
    short_sig = (
        (df["vwap_distance_pct"] < 0.0)
        & (df["rvol_20"] >= 1.0)
        & (df["lower_low"] == True)
        & (df["lower_high"] == True)
    ).to_numpy()

    symbols = df["symbol"].to_numpy()
    dates = df["date"].to_numpy()
    opens = df["open"].to_numpy(dtype=np.float64)
    highs = df["high"].to_numpy(dtype=np.float64)
    lows = df["low"].to_numpy(dtype=np.float64)
    closes = df["close"].to_numpy(dtype=np.float64)

    all_dates = sorted(set(dates))
    n_days = len(all_dates)
    stop_bps = 50.0
    target_bps = 75.0  # R = 1.5
    horizon = 12
    notional_inr = 100_000.0

    results: list[dict[str, object]] = []
    for preset in (BrokerPreset.ZERODHA_DISCOUNT, BrokerPreset.NAVIA_ZERO):
        cost_model = CostModel2026(preset, LiquidityTier.NIFTY50)
        for mode in (IntrabarOrder.STOP_FIRST, IntrabarOrder.TARGET_FIRST):
            daily_pnl = {d: 0.0 for d in all_dates}
            trade_rets_bps: list[float] = []
            ambiguous_count = 0
            wins = 0

            i = 0
            n = len(df)
            while i < n - 2:
                direction = "LONG" if long_sig[i] else ("SHORT" if short_sig[i] else "")
                if not direction:
                    i += 1
                    continue
                # Strict lag-1 entry at bar[i+1].open on same symbol & same trading day
                if symbols[i + 1] != symbols[i] or dates[i + 1] != dates[i]:
                    i += 1
                    continue
                entry_px = opens[i + 1]
                if not np.isfinite(entry_px) or entry_px <= 0:
                    i += 1
                    continue

                qty = notional_inr / entry_px
                sl_px = entry_px * (1.0 - stop_bps / 10_000.0) if direction == "LONG" else entry_px * (1.0 + stop_bps / 10_000.0)
                tp_px = entry_px * (1.0 + target_bps / 10_000.0) if direction == "LONG" else entry_px * (1.0 - target_bps / 10_000.0)

                exit_px = closes[i + 1]
                exit_j = i + 1
                for j in range(i + 1, min(n, i + 1 + horizon)):
                    if symbols[j] != symbols[i] or dates[j] != dates[i]:
                        break
                    exit_j = j
                    res = resolve_intrabar_exit(
                        direction=direction,
                        bar_open=opens[j],
                        bar_high=highs[j],
                        bar_low=lows[j],
                        stop_price=sl_px,
                        target_price=tp_px,
                        mode=mode,
                    )
                    if res.ambiguous_bar:
                        ambiguous_count += 1
                    if res.triggered:
                        exit_px = res.exit_price
                        break
                    exit_px = closes[j]

                gross_bps = (
                    ((exit_px - entry_px) / entry_px) * 10_000.0
                    if direction == "LONG"
                    else ((entry_px - exit_px) / entry_px) * 10_000.0
                )
                vol_bps = ((highs[i] - lows[i]) / closes[i]) * 10_000.0
                bd = cost_model.round_trip_cost(
                    entry_price=entry_px,
                    exit_price=exit_px,
                    quantity=qty,
                    direction=direction,
                    volatility_bps=max(0.0, vol_bps),
                )
                net_bps = gross_bps - bd.all_in_bps
                trade_rets_bps.append(net_bps)
                if net_bps > 0:
                    wins += 1
                daily_pnl[dates[i + 1]] += notional_inr * (net_bps / 10_000.0)
                i = exit_j + 1  # no overlapping positions on same symbol bar

            n_trades = len(trade_rets_bps)
            arr = np.array(trade_rets_bps, dtype=np.float64)
            win_rate = (wins / n_trades) if n_trades else 0.0
            pos_sum = float(np.sum(arr[arr > 0])) if n_trades else 0.0
            neg_sum = float(-np.sum(arr[arr < 0])) if n_trades else 0.0
            pf = (pos_sum / neg_sum) if neg_sum > 0 else 0.0
            daily_ret = np.array([daily_pnl[d] / notional_inr for d in all_dates], dtype=np.float64)
            std = float(np.std(daily_ret, ddof=1)) if len(daily_ret) > 1 else 0.0
            sharpe = (float(np.mean(daily_ret)) / std * np.sqrt(252.0)) if std > 0 else 0.0
            cum_return_bps = float(np.sum(arr)) if n_trades else 0.0

            # Compounded daily equity curve (starts at 100,000 INR, floored at 0)
            eq_curve = [100_000.0]
            for r in daily_ret:
                eq_curve.append(max(0.0, eq_curve[-1] * (1.0 + float(r))))
            eq_arr = np.array(eq_curve[1:], dtype=np.float64)
            total_ret_pct = float(((eq_arr[-1] / 100_000.0) - 1.0) * 100.0) if len(eq_arr) else 0.0
            peak = np.maximum.accumulate(np.insert(eq_arr, 0, 100_000.0))[1:]
            max_dd_pct = float(np.max((peak - eq_arr) / np.where(peak > 0, peak, 1.0)) * 100.0) if len(eq_arr) else 0.0
            avg_cost_bps = cost_model.explicit_round_trip_bps(notional_inr=notional_inr) + 4.0
            p_be = break_even_win_rate(stop_bps=stop_bps, reward_risk_ratio=1.5, friction_bps=avg_cost_bps)

            row = {
                "trial_id": f"phase1_m1_{preset.value}_{mode.value.lower()}",
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "phase": "Phase1",
                "preset": preset.value,
                "intrabar_mode": mode.value,
                "oos_days": n_days,
                "oos_trades": n_trades,
                "ambiguous_bars": ambiguous_count,
                "win_rate": round(win_rate, 4),
                "p_be": round(p_be, 4),
                "net_exp_bps": round(float(np.mean(arr)) if n_trades else 0.0, 2),
                "cum_return_bps": round(cum_return_bps, 2),
                "profit_factor": round(pf, 3),
                "total_return_pct": round(total_ret_pct, 2),
                "max_dd_pct": round(max_dd_pct, 2),
                "daily_sharpe": round(sharpe, 3),
                "sr_daily_unannualized": round(sharpe / np.sqrt(252.0), 6),
                "trial_category": "diagnostic_baseline",
                "status": "PHASE1_BASELINE",
            }
            results.append(row)

    with LEDGER_PATH.open("a", encoding="utf-8") as f:
        for row in results:
            f.write(json.dumps(row) + "\n")

    return results


if __name__ == "__main__":
    rows = run_baseline_matrix()
    print(json.dumps(rows, indent=2))
