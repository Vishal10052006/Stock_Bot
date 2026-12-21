"""Clean, Leak-Free Date-Grouped Multi-Year Ablation Benchmark (2022–2026).

Enforces:
- Strict trading_date-grouped train/test split & CPCV (1-full-day purge/embargo gap).
- Strict next-bar execution: signal at bar[t].close -> enter at bar[t+1].open + taker slippage.
- Barrier checks start at bar[t+1], pessimistic SL tie-breaking, gap-through stops at open[k],
  and actual close[t+horizon] time-stop returns.
- Daily portfolio mark-to-market Sharpe (* sqrt(252)) across ALL OOS trading days.
- No 5m OHLCV passive-limit row (passive limit is restricted to tick/LOB replay).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from sklearn.ensemble import HistGradientBoostingClassifier

from backtesting.cpcv import (
    CombinatorialPurgedCV,
    compute_cpcv_daily_sharpe,
    compute_daily_sharpe,
    compute_deflated_sharpe_ratio,
    compute_pbo,
)
from market.features.builder import FEATURE_COLUMNS
from prediction_engine.config import ScalpingConfig
from prediction_engine.features import RobustZScoreNorm
from prediction_engine.models import Stage1AlphaModel, Stage2MetaLabeler
from scripts.audit_ablation_leakage import simulate_realistic_trade_outcomes


def _date_grouped_oof_probs(
    X_tr: np.ndarray,
    y_tr: np.ndarray,
    dates_tr: np.ndarray,
    *,
    n_splits: int = 3,
) -> np.ndarray:
    """Out-of-fold Stage 1 probabilities grouped strictly by trading_date."""
    unique_dates = np.array(sorted(set(dates_tr)))
    date_folds = np.array_split(unique_dates, n_splits)
    oof = np.zeros((len(X_tr), 3), dtype=np.float64)
    for f_dates in date_folds:
        f_set = set(f_dates)
        va_mask = np.array([d in f_set for d in dates_tr], dtype=bool)
        tr_mask = ~va_mask
        if np.sum(tr_mask) < 50 or np.sum(va_mask) == 0:
            continue
        m = Stage1AlphaModel("lightgbm", random_state=42).fit(X_tr[tr_mask], y_tr[tr_mask])
        oof[va_mask] = m.predict_proba_aligned(X_tr[va_mask])
    return oof


def evaluate_leak_free_row(
    name: str,
    X: np.ndarray,
    symbols: np.ndarray,
    dates: np.ndarray,
    open_px: np.ndarray,
    high_px: np.ndarray,
    low_px: np.ndarray,
    close_px: np.ndarray,
    atr_pct: np.ndarray,
    *,
    use_atr_barriers: bool,
    use_net_edge_gate: bool,
    use_calibration: bool,
    cfg: ScalpingConfig,
    use_net_ev_gate: bool = False,
    n_trials: int = 4,
    placebo_shift_features: int = 0,
    log_first_n_trades: int = 0,
) -> dict[str, Any]:
    n = len(X)
    if placebo_shift_features > 0:
        X = np.roll(X, shift=-placebo_shift_features, axis=0)

    if use_atr_barriers:
        sl_arr = np.array([cfg.compute_atr_barriers(a)[0] for a in atr_pct], dtype=np.float64)
        tp_arr = np.array([cfg.compute_atr_barriers(a)[1] for a in atr_pct], dtype=np.float64)
    else:
        sl_arr = np.full(n, 0.0030, dtype=np.float64)
        tp_arr = np.full(n, 0.0045, dtype=np.float64)

    long_bps, short_bps, exit_idx, entry_idx, entry_px_arr = simulate_realistic_trade_outcomes(
        symbols, dates, open_px, high_px, low_px, close_px,
        sl_pct_arr=sl_arr, tp_pct_arr=tp_arr, horizon=12,
    )

    # Strict trading_date-grouped 60/40 split with 1-full-day purge/embargo gap
    all_dates = sorted(set(dates))
    split_day_idx = int(len(all_dates) * 0.60)
    train_end_date = all_dates[split_day_idx - 1]
    oos_start_date = all_dates[min(len(all_dates) - 1, split_day_idx + 1)]  # 1-day purge gap

    tr_idx = np.where(dates <= train_end_date)[0]
    te_idx = np.where(dates >= oos_start_date)[0]
    assert len(set(dates[tr_idx]).intersection(set(dates[te_idx]))) == 0, "Date leakage!"

    norm = RobustZScoreNorm(clip=3.0).fit(X[tr_idx])
    X_tr = norm.transform(X[tr_idx])
    X_te = norm.transform(X[te_idx])

    # Training labels from strict next-bar realistic outcomes
    cost_bps = (cfg.statutory_cost_pct + cfg.slippage_pct) * 10000.0 + 2.0  # 3.55 + 3.0 + 2.0 = 8.55 bps
    y_tr = np.where(
        long_bps[tr_idx] > cost_bps, 1,
        np.where(short_bps[tr_idx] > cost_bps, -1, 0),
    ).astype(np.int32)

    # Date-grouped OOF Stage 1 probabilities (zero leakage into Stage 2)
    p_tr_oof = _date_grouped_oof_probs(X_tr, y_tr, dates[tr_idx], n_splits=3)
    s1_full = Stage1AlphaModel("lightgbm", random_state=42).fit(X_tr, y_tr)
    p_te = s1_full.predict_proba_aligned(X_te)

    dir_tr = np.where(p_tr_oof[:, 2] >= p_tr_oof[:, 0], 1, -1)
    gross_tr = np.where(dir_tr == 1, long_bps[tr_idx], short_bps[tr_idx])
    y_meta_tr = ((gross_tr - cost_bps) > 0.0).astype(np.int32)

    dir_te = np.where(p_te[:, 2] >= p_te[:, 0], 1, -1)
    gross_te = np.where(dir_te == 1, long_bps[te_idx], short_bps[te_idx])
    y_meta_te = ((gross_te - cost_bps) > 0.0).astype(np.int32)

    X_meta_tr = np.hstack([p_tr_oof, np.abs(p_tr_oof[:, 2:3] - p_tr_oof[:, 0:1]), atr_pct[tr_idx, None]])
    X_meta_te = np.hstack([p_te, np.abs(p_te[:, 2:3] - p_te[:, 0:1]), atr_pct[te_idx, None]])

    if use_calibration:
        s2 = Stage2MetaLabeler("isotonic", random_state=42).fit(X_meta_tr, y_meta_tr)
        meta_probs = s2.predict_proba(X_meta_te)
        prob_thresh = min(0.55, float(np.mean(y_meta_tr)) + 0.03)
    else:
        raw_clf = HistGradientBoostingClassifier(max_iter=80, learning_rate=0.04, max_depth=3, min_samples_leaf=30, l2_regularization=5.0, random_state=42)
        raw_clf.fit(X_meta_tr, y_meta_tr)
        classes = list(raw_clf.classes_)
        meta_probs = raw_clf.predict_proba(X_meta_te)[:, classes.index(1)] if 1 in classes else np.zeros(len(X_meta_te))
        prob_thresh = min(0.55, float(np.mean(y_meta_tr)) + 0.03)

    brier, ece = Stage2MetaLabeler._compute_brier_and_ece(y_meta_te, meta_probs)

    # Simulate OOS chronologically with portfolio constraints
    oos_dates = sorted(set(dates[te_idx]))
    daily_net_pnl: dict[Any, float] = {d: 0.0 for d in oos_dates}
    daily_trade_count: dict[Any, int] = {d: 0 for d in oos_dates}
    symbol_busy_until: dict[str, int] = {}

    gross_bps_list: list[float] = []
    net_bps_list: list[float] = []
    gross_inr_list: list[float] = []
    net_inr_list: list[float] = []
    trade_sample_log: list[dict[str, Any]] = []
    base_notional = cfg.capital_inr * 0.25

    te_chrono = np.argsort(dates[te_idx], kind="mergesort")
    for pos_idx in te_chrono:
        g_idx = int(te_idx[pos_idx])
        if entry_idx[g_idx] < 0:
            continue
        sym = str(symbols[g_idx])
        d = dates[g_idx]
        if g_idx < symbol_busy_until.get(sym, -1):
            continue
        if daily_trade_count[d] >= cfg.max_trades_per_day:
            continue
        if meta_probs[pos_idx] < prob_thresh:
            continue
        tp_bps = tp_arr[g_idx] * 10000.0
        sl_bps = sl_arr[g_idx] * 10000.0
        if use_net_edge_gate and tp_bps < cfg.net_edge_cost_mult * cost_bps:
            continue
        if use_net_ev_gate:
            ev_net_bps = cfg.compute_net_ev_bps(float(meta_probs[pos_idx]), sl_bps, tp_bps, cost_bps)
            if ev_net_bps < cfg.min_ev_bps:
                continue

        scale = min(1.0, max(0.25, (meta_probs[pos_idx] - 0.35) * 2.0)) if use_calibration else 1.0
        notional = base_notional * scale
        g_bps = float(gross_te[pos_idx])
        n_bps = g_bps - cost_bps
        g_inr = notional * (g_bps / 10000.0)
        n_inr = notional * (n_bps / 10000.0)

        gross_bps_list.append(g_bps)
        net_bps_list.append(n_bps)
        gross_inr_list.append(g_inr)
        net_inr_list.append(n_inr)
        daily_net_pnl[d] += n_inr
        daily_trade_count[d] += 1
        symbol_busy_until[sym] = int(exit_idx[g_idx]) + 3

        if len(trade_sample_log) < log_first_n_trades:
            trade_sample_log.append({
                "signal_bar": g_idx,
                "entry_bar": int(entry_idx[g_idx]),
                "first_barrier_bar": int(entry_idx[g_idx]),
                "exit_bar": int(exit_idx[g_idx]),
                "symbol": sym,
                "date": str(d),
                "entry_open": round(float(entry_px_arr[g_idx]), 2),
                "signal_close": round(float(close_px[g_idx]), 2),
                "side": "BUY" if dir_te[pos_idx] == 1 else "SHORT",
                "gross_bps": round(g_bps, 2),
                "net_bps": round(n_bps, 2),
            })

    trades = len(net_inr_list)
    arr_inr = np.asarray(net_inr_list, dtype=np.float64)
    arr_bps = np.asarray(net_bps_list, dtype=np.float64)
    wins = arr_inr[arr_inr > 0]
    losses = arr_inr[arr_inr < 0]
    win_rate = float(len(wins) / trades * 100.0) if trades > 0 else 0.0
    pf = float(np.sum(wins) / abs(np.sum(losses))) if len(losses) > 0 and np.sum(losses) != 0 else (float("inf") if len(wins) > 0 else 0.0)

    eq = cfg.capital_inr + np.cumsum(arr_inr) if trades > 0 else np.array([cfg.capital_inr])
    peaks = np.maximum.accumulate(np.concatenate(([cfg.capital_inr], eq)))[1:]
    max_dd_pct = float(np.max((peaks - eq) / np.maximum(peaks, 1.0)) * 100.0) if trades > 0 else 0.0
    total_ret_pct = float((eq[-1] - cfg.capital_inr) / cfg.capital_inr * 100.0) if trades > 0 else 0.0

    # Daily portfolio returns across ALL OOS calendar trading days (including flat 0% days)
    daily_rets = np.asarray([daily_net_pnl[d] / cfg.capital_inr for d in oos_dates], dtype=np.float64)
    active_days = int(sum(1 for d in oos_dates if daily_trade_count[d] > 0))
    flat_days = len(oos_dates) - active_days
    daily_mean = float(np.mean(daily_rets)) if len(daily_rets) else 0.0
    daily_std = float(np.std(daily_rets, ddof=1)) if len(daily_rets) > 1 else 0.0
    daily_sharpe = compute_daily_sharpe(daily_rets, annualization_days=252)

    # Date-grouped CPCV across OOS daily returns (1-day purge & embargo)
    cpcv_mean_sharpe, is_sharpes, oos_sharpes = compute_cpcv_daily_sharpe(
        daily_rets, n_folds=5, n_test_folds=2, purge_days=1, embargo_days=1,
    )
    dsr = compute_deflated_sharpe_ratio(daily_rets, n_trials=n_trials)
    pbo = compute_pbo(np.asarray(is_sharpes), np.asarray(oos_sharpes))

    # Year-by-year OOS breakdown
    yearly: dict[int, dict[str, Any]] = {}
    for yr in sorted({d.year for d in oos_dates}):
        yr_rets = np.asarray([daily_net_pnl[d] / cfg.capital_inr for d in oos_dates if d.year == yr], dtype=np.float64)
        yr_trades = int(sum(daily_trade_count[d] for d in oos_dates if d.year == yr))
        yearly[yr] = {
            "days": len(yr_rets),
            "trades": yr_trades,
            "return_pct": round(float(np.sum(yr_rets) * 100.0), 2),
            "daily_sharpe": round(compute_daily_sharpe(yr_rets), 3),
        }

    return {
        "tier": name,
        "oos_start": str(oos_dates[0]),
        "oos_end": str(oos_dates[-1]),
        "oos_days": len(oos_dates),
        "active_days": active_days,
        "flat_days": flat_days,
        "trade_count": trades,
        "win_rate_pct": round(win_rate, 2),
        "gross_exp_bps": round(float(np.mean(gross_bps_list)) if trades else 0.0, 2),
        "net_exp_bps": round(float(np.mean(arr_bps)) if trades else 0.0, 2),
        "net_exp_inr": round(float(np.mean(arr_inr)) if trades else 0.0, 2),
        "total_ret_pct": round(total_ret_pct, 2),
        "profit_factor": round(pf, 3) if np.isfinite(pf) else "inf",
        "max_dd_pct": round(max_dd_pct, 2),
        "daily_mean_ret_pct": round(daily_mean * 100.0, 4),
        "daily_std_ret_pct": round(daily_std * 100.0, 4),
        "daily_sharpe": round(daily_sharpe, 3),
        "cpcv_mean_sharpe": round(cpcv_mean_sharpe, 3),
        "dsr": round(dsr, 4),
        "pbo": round(pbo, 4),
        "brier_score": round(brier, 4),
        "ece": round(ece, 4),
        "yearly_oos": yearly,
        "first_trades": trade_sample_log,
    }


def main() -> None:
    strat_df = pq.read_table("data/paper/strategy_ready_5m_20220101_20261208.parquet").to_pandas()
    ohlcv_df = pq.read_table("data/paper/ohlcv_5m_20220101_20261208.parquet").to_pandas()

    # Merge full OHLCV (open, high, low, volume) onto strategy_ready_5m sorted by ["symbol", "timestamp"]
    df = strat_df.merge(
        ohlcv_df[["symbol", "timestamp", "open", "high", "low", "volume"]],
        on=["symbol", "timestamp"],
        how="inner",
    ).sort_values(["symbol", "timestamp"]).reset_index(drop=True)

    # Use strictly prefix-invariant features (exclude swing_*/support_20/resistance_20 which failed prefix test)
    v1_causal = [c for c in ("vwap_distance_pct", "rvol_20", "higher_high", "higher_low", "lower_low", "lower_high") if c in df.columns]
    X_v1 = df[v1_causal].apply(pd.to_numeric, errors="coerce").fillna(0.0).to_numpy(dtype=np.float64)

    symbols = df["symbol"].astype(str).to_numpy()
    dates = pd.to_datetime(df["timestamp"]).dt.date.to_numpy()
    open_px = df["open"].to_numpy(dtype=np.float64)
    high_px = df["high"].to_numpy(dtype=np.float64)
    low_px = df["low"].to_numpy(dtype=np.float64)
    close_px = df["close"].to_numpy(dtype=np.float64)
    atr_pct = (df["atr_14"] / np.maximum(close_px, 1e-8)).fillna(0.0025).to_numpy(dtype=np.float64)

    bar_range_pct = (high_px - low_px) / np.maximum(close_px, 1e-8)
    clv_position = ((close_px - low_px) - (high_px - close_px)) / np.maximum(high_px - low_px, 1e-8)
    vol_log = np.log1p(np.maximum(df["volume"].to_numpy(dtype=np.float64), 0.0))
    X_p2 = np.column_stack([X_v1, atr_pct, bar_range_pct, clv_position, vol_log])

    cfg = ScalpingConfig()
    rows = [
        evaluate_leak_free_row("Row A: Baseline (v1.0 causal + 30/45bps + Taker)", X_v1, symbols, dates, open_px, high_px, low_px, close_px, atr_pct, use_atr_barriers=False, use_net_edge_gate=False, use_calibration=False, cfg=cfg),
        evaluate_leak_free_row("Row B: + Phase 1/2 (OHLCV-valid context)", X_p2, symbols, dates, open_px, high_px, low_px, close_px, atr_pct, use_atr_barriers=False, use_net_edge_gate=False, use_calibration=False, cfg=cfg),
        evaluate_leak_free_row("Row C: + ATR Barrier + Net-Edge Gate (Taker)", X_p2, symbols, dates, open_px, high_px, low_px, close_px, atr_pct, use_atr_barriers=True, use_net_edge_gate=True, use_calibration=False, cfg=cfg, log_first_n_trades=5),
        evaluate_leak_free_row("Row D: + OOF Calibration + Conf Sizing (Taker)", X_p2, symbols, dates, open_px, high_px, low_px, close_px, atr_pct, use_atr_barriers=True, use_net_edge_gate=True, use_calibration=True, cfg=cfg),
        evaluate_leak_free_row("Row D2: + Calibrated Net-EV Gate (ev >= 3.0 bps)", X_p2, symbols, dates, open_px, high_px, low_px, close_px, atr_pct, use_atr_barriers=True, use_net_edge_gate=True, use_calibration=True, use_net_ev_gate=True, cfg=cfg),
    ]
    placebo = evaluate_leak_free_row(
        "Placebo: Row C (+100-bar shifted features)", X_p2, symbols, dates, open_px, high_px, low_px, close_px, atr_pct,
        use_atr_barriers=True, use_net_edge_gate=True, use_calibration=False, cfg=cfg, placebo_shift_features=100,
    )

    out = {"ablation_results": rows, "placebo_test": placebo}
    Path("artifacts/ablation_benchmark_report.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
