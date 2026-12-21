"""Passive Limit Execution Research Harness over Captured L2 LOB Sessions.

Wires `core/fills.py` (`simulate_passive_limit_fill`, >= 1 tick ₹0.05 trade-through)
and `core/costs.py` (`navia_zero` + `zerodha_discount`) to compare Taker vs.
Passive Limit execution on captured UPSTOX_FEED_MODE=full sessions.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

import numpy as np
import pandas as pd

from core.costs import BrokerPreset, CostModel2026, LiquidityTier
from core.fills import simulate_passive_limit_fill


@dataclass(frozen=True, slots=True)
class PassiveEvalConfig:
    tick_size: float = 0.05
    quote_ttl_ticks: int = 10
    horizon_ticks: int = 60
    adverse_30s_ticks: int = 30
    adverse_60s_ticks: int = 60
    max_spread_bps: float = 15.0
    notional_inr: float = 100_000.0
    paper_trading: bool = True


@dataclass(frozen=True, slots=True)
class PassiveEvalReport:
    paper_trading: bool
    total_signals: int
    passive_fills: int
    fill_rate_pct: float
    adverse_selection_30s_bps: float
    adverse_selection_60s_bps: float
    taker_net_exp_navia_bps: float
    passive_net_exp_navia_bps: float
    taker_net_exp_zerodha_bps: float
    passive_net_exp_zerodha_bps: float
    taker_win_rate_navia: float
    passive_win_rate_navia: float
    taker_pf_navia: float
    passive_pf_navia: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def evaluate_passive_vs_taker_lob(
    lob_df: pd.DataFrame,
    *,
    signal_col: str = "signal_dir",
    config: PassiveEvalConfig | None = None,
) -> PassiveEvalReport:
    """Replay L2 LOB ticks comparing Passive Limit (>=1 tick trade-through) vs Taker."""
    cfg = config or PassiveEvalConfig()
    if not cfg.paper_trading:
        raise RuntimeError("PassiveEvalReport is research/paper-only; keep paper_trading=True")
    if lob_df.empty or signal_col not in lob_df.columns:
        return PassiveEvalReport(True, 0, 0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)

    work = lob_df.copy()
    if "bid_p1" not in work.columns and "bid_p_1" in work.columns:
        work["bid_p1"] = work["bid_p_1"]
    if "ask_p1" not in work.columns and "ask_p_1" in work.columns:
        work["ask_p1"] = work["ask_p_1"]
    if "event_ts" not in work.columns and "timestamp_ms" in work.columns:
        work["event_ts"] = pd.to_datetime(work["timestamp_ms"], unit="ms", utc=True).dt.tz_convert("Asia/Kolkata")
    work = work.sort_values(["symbol", "event_ts"], kind="stable").reset_index(drop=True)
    syms = work["symbol"].to_numpy()
    bid1 = work["bid_p1"].to_numpy(dtype=np.float64)
    ask1 = work["ask_p1"].to_numpy(dtype=np.float64)
    mid = 0.5 * (bid1 + ask1)
    sigs = work[signal_col].to_numpy(dtype=np.int32)
    spread_bps = np.full(len(mid), 999.0, dtype=np.float64)
    valid_book = (mid > 0) & (bid1 > 0) & (ask1 > bid1)
    np.divide((ask1 - bid1) * 10_000.0, mid, out=spread_bps, where=valid_book)

    c_navia = CostModel2026(BrokerPreset.NAVIA_ZERO, LiquidityTier.NIFTY50)
    c_zerodha = CostModel2026(BrokerPreset.ZERODHA_DISCOUNT, LiquidityTier.NIFTY50)

    total_sigs = 0
    passive_fills = 0
    adv_30: list[float] = []
    adv_60: list[float] = []
    taker_n: list[float] = []
    taker_z: list[float] = []
    pass_n: list[float] = []
    pass_z: list[float] = []

    n = len(work)
    for i in range(n - 2):
        sig = int(sigs[i])
        if sig == 0 or spread_bps[i] > cfg.max_spread_bps:
            continue
        if syms[i + 1] != syms[i]:
            continue
        total_sigs += 1
        direction = "LONG" if sig > 0 else "SHORT"
        entry_side = "BUY" if sig > 0 else "SELL"

        # 1. Taker benchmark: cross spread at bar[i+1]
        if bid1[i + 1] <= 0 or ask1[i + 1] <= 0:
            continue
        tk_entry = float(ask1[i + 1]) if sig > 0 else float(bid1[i + 1])
        exit_idx = min(n - 1, i + 1 + cfg.horizon_ticks)
        while exit_idx > i + 1 and (syms[exit_idx] != syms[i] or bid1[exit_idx] <= 0 or ask1[exit_idx] <= 0):
            exit_idx -= 1
        if bid1[exit_idx] <= 0 or ask1[exit_idx] <= 0:
            continue
        tk_exit = float(bid1[exit_idx]) if sig > 0 else float(ask1[exit_idx])
        tk_gross = (
            ((tk_exit - tk_entry) / tk_entry) * 10_000.0
            if sig > 0
            else ((tk_entry - tk_exit) / tk_entry) * 10_000.0
        )
        qty_tk = cfg.notional_inr / tk_entry
        tk_cost_n = c_navia.round_trip_cost(entry_price=tk_entry, exit_price=tk_exit, quantity=qty_tk, direction=direction).explicit_bps
        tk_cost_z = c_zerodha.round_trip_cost(entry_price=tk_entry, exit_price=tk_exit, quantity=qty_tk, direction=direction).explicit_bps
        taker_n.append(tk_gross - tk_cost_n)
        taker_z.append(tk_gross - tk_cost_z)

        # 2. Passive limit: post at best bid (BUY) or best ask (SELL), require >= 1 tick trade-through
        limit_px = float(bid1[i]) if sig > 0 else float(ask1[i])
        fill_idx = -1
        fill_px = 0.0
        for j in range(i + 1, min(n, i + 1 + cfg.quote_ttl_ticks)):
            if syms[j] != syms[i]:
                break
            res = simulate_passive_limit_fill(
                side=entry_side,
                limit_price=limit_px,
                bar_low=float(bid1[j]),
                bar_high=float(ask1[j]),
                tick_size=cfg.tick_size,
            )
            if res.filled and res.fill_price is not None:
                fill_idx = j
                fill_px = res.fill_price
                break

        if fill_idx >= 0:
            passive_fills += 1
            # Adverse selection: midprice move against position at +30s and +60s post-fill
            for horizon_t, bucket in ((cfg.adverse_30s_ticks, adv_30), (cfg.adverse_60s_ticks, adv_60)):
                k = min(n - 1, fill_idx + horizon_t)
                while k > fill_idx and (syms[k] != syms[i] or mid[k] <= 0):
                    k -= 1
                if mid[k] > 0:
                    m_move = (
                        ((mid[k] - fill_px) / fill_px) * 10_000.0
                        if sig > 0
                        else ((fill_px - mid[k]) / fill_px) * 10_000.0
                    )
                    bucket.append(float(m_move))

            p_exit_idx = min(n - 1, fill_idx + cfg.horizon_ticks)
            while p_exit_idx > fill_idx and (syms[p_exit_idx] != syms[i] or bid1[p_exit_idx] <= 0 or ask1[p_exit_idx] <= 0):
                p_exit_idx -= 1
            if bid1[p_exit_idx] <= 0 or ask1[p_exit_idx] <= 0:
                continue
            p_exit = float(bid1[p_exit_idx]) if sig > 0 else float(ask1[p_exit_idx])
            p_gross = (
                ((p_exit - fill_px) / fill_px) * 10_000.0
                if sig > 0
                else ((fill_px - p_exit) / fill_px) * 10_000.0
            )
            qty_p = cfg.notional_inr / fill_px
            p_cost_n = c_navia.round_trip_cost(entry_price=fill_px, exit_price=p_exit, quantity=qty_p, direction=direction).explicit_bps
            p_cost_z = c_zerodha.round_trip_cost(entry_price=fill_px, exit_price=p_exit, quantity=qty_p, direction=direction).explicit_bps
            pass_n.append(p_gross - p_cost_n)
            pass_z.append(p_gross - p_cost_z)

    def _pf(arr: list[float]) -> float:
        a = np.array(arr, dtype=np.float64)
        if len(a) == 0:
            return 0.0
        pos = float(np.sum(a[a > 0]))
        neg = float(-np.sum(a[a < 0]))
        return (pos / neg) if neg > 0 else 0.0

    fill_rate = (passive_fills / total_sigs * 100.0) if total_sigs else 0.0
    return PassiveEvalReport(
        paper_trading=True,
        total_signals=total_sigs,
        passive_fills=passive_fills,
        fill_rate_pct=round(fill_rate, 2),
        adverse_selection_30s_bps=round(float(np.mean(adv_30)) if adv_30 else 0.0, 2),
        adverse_selection_60s_bps=round(float(np.mean(adv_60)) if adv_60 else 0.0, 2),
        taker_net_exp_navia_bps=round(float(np.mean(taker_n)) if taker_n else 0.0, 2),
        passive_net_exp_navia_bps=round(float(np.mean(pass_n)) if pass_n else 0.0, 2),
        taker_net_exp_zerodha_bps=round(float(np.mean(taker_z)) if taker_z else 0.0, 2),
        passive_net_exp_zerodha_bps=round(float(np.mean(pass_z)) if pass_z else 0.0, 2),
        taker_win_rate_navia=round(float(np.mean(np.array(taker_n) > 0)) if taker_n else 0.0, 4),
        passive_win_rate_navia=round(float(np.mean(np.array(pass_n) > 0)) if pass_n else 0.0, 4),
        taker_pf_navia=round(_pf(taker_n), 3),
        passive_pf_navia=round(_pf(pass_n), 3),
    )
