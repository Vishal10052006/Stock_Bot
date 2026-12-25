"""Phase 3 Volatility-Scaled Triple-Barrier Meta-Labeling (Causal & Cost-Aware).

Integrates directly with core/fills.py (STOP_FIRST + gap-through open) and
core/costs.py (CostModel2026) to generate binary meta-labels (y_meta in {0, 1})
and exact (entry_ts, exit_ts) spans for CPCV purging.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import time
import logging
import numpy as np
import pandas as pd

from core.costs import BrokerPreset, CostModel2026, LiquidityTier, estimate_all_in_round_trip_with_slippage
from core.fills import ExitReason, IntrabarOrder, resolve_intrabar_exit


logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class TripleBarrierConfig:
    min_stop_bps: float = 50.0
    k_sl: float = 1.5
    reward_risk_ratio: float = 1.5
    horizon_bars: int = 12
    eod_cutoff_ist: time = time(15, 10)
    min_net_edge_bps: float = 0.0
    notional_inr: float = 100_000.0
    preset: BrokerPreset = BrokerPreset.NAVIA_ZERO
    liquidity_tier: LiquidityTier = LiquidityTier.NIFTY50
    slippage_tier: str = "high"
    use_cost_bridge: bool = True
    intrabar_mode: IntrabarOrder = IntrabarOrder.STOP_FIRST


def build_triple_barrier_events(
    df: pd.DataFrame,
    *,
    signal_col: str = "m1_sleeve_dir",
    vol_bps_col: str = "atr_14_causal",
    stop_bps_col: str | None = None,
    target_bps_col: str | None = None,
    config: TripleBarrierConfig | None = None,
) -> pd.DataFrame:
    """Label every raw M1 signal row with Triple-Barrier outcomes & exact (entry_ts, exit_ts).

    Strict lag-1 execution: signal on closed bar t enters at bar[t+1].open.
    """
    cfg = config or TripleBarrierConfig()
    if df.empty or signal_col not in df.columns:
        return pd.DataFrame()

    work = df.sort_values(["symbol", "timestamp"], kind="stable").reset_index(drop=True)
    ts_series = pd.to_datetime(work["timestamp"])
    ts_ist = ts_series.dt.tz_convert("Asia/Kolkata") if ts_series.dt.tz is not None else ts_series
    dates = ts_ist.dt.strftime("%Y-%m-%d").to_numpy()
    times = ts_ist.dt.time.to_numpy()

    symbols = work["symbol"].to_numpy()
    opens = work["open"].to_numpy(dtype=np.float64)
    highs = work["high"].to_numpy(dtype=np.float64)
    lows = work["low"].to_numpy(dtype=np.float64)
    closes = work["close"].to_numpy(dtype=np.float64)
    sigs = work[signal_col].to_numpy(dtype=np.int32)

    if vol_bps_col in work.columns:
        raw_vol = work[vol_bps_col].to_numpy(dtype=np.float64)
        # If column is in price units (e.g. atr_14_causal), convert to bps relative to close
        vol_bps_arr = np.where(
            np.isfinite(raw_vol) & (closes > 0),
            np.where(raw_vol < 5.0, (raw_vol / closes) * 10_000.0, raw_vol),
            50.0,
        )
    else:
        vol_bps_arr = np.full(len(work), 50.0, dtype=np.float64)

    custom_sl_arr = (
        pd.to_numeric(work[stop_bps_col], errors="coerce").to_numpy(dtype=np.float64)
        if stop_bps_col and stop_bps_col in work.columns
        else None
    )
    custom_tp_arr = (
        pd.to_numeric(work[target_bps_col], errors="coerce").to_numpy(dtype=np.float64)
        if target_bps_col and target_bps_col in work.columns
        else None
    )

    cost_model = CostModel2026(cfg.preset, cfg.liquidity_tier)
    bridge_rt_bps: float | None = None
    if cfg.use_cost_bridge and cfg.preset == BrokerPreset.NAVIA_ZERO:
        bridge = estimate_all_in_round_trip_with_slippage(
            notional_inr=cfg.notional_inr,
            preset=cfg.preset,
            slippage_tier=cfg.slippage_tier,
        )
        bridge_rt_bps = float(bridge["all_in_bps"])
    events: list[dict[str, object]] = []
    n = len(work)

    for i in range(n - 2):
        sig = int(sigs[i])
        if sig == 0:
            continue
        if symbols[i + 1] != symbols[i] or dates[i + 1] != dates[i]:
            continue
        if times[i + 1] >= cfg.eod_cutoff_ist:
            continue
        entry_px = float(opens[i + 1])
        if not np.isfinite(entry_px) or entry_px <= 0:
            continue

        direction = "LONG" if sig > 0 else "SHORT"
        sl_bps = max(
            cfg.min_stop_bps,
            float(custom_sl_arr[i]) if (custom_sl_arr is not None and np.isfinite(custom_sl_arr[i]) and custom_sl_arr[i] > 0) else (cfg.k_sl * float(vol_bps_arr[i])),
        )
        tp_bps = (
            float(custom_tp_arr[i])
            if (custom_tp_arr is not None and np.isfinite(custom_tp_arr[i]) and custom_tp_arr[i] > 0)
            else max(cfg.reward_risk_ratio, 1.5) * sl_bps
        )
        sl_px = entry_px * (1.0 - sl_bps / 10_000.0) if direction == "LONG" else entry_px * (1.0 + sl_bps / 10_000.0)
        tp_px = entry_px * (1.0 + tp_bps / 10_000.0) if direction == "LONG" else entry_px * (1.0 - tp_bps / 10_000.0)

        exit_px = float(closes[i + 1])
        exit_idx = i + 1
        exit_reason = "TIME_STOP"

        for j in range(i + 1, min(n, i + 1 + cfg.horizon_bars)):
            if symbols[j] != symbols[i] or dates[j] != dates[i]:
                break
            exit_idx = j
            res = resolve_intrabar_exit(
                direction=direction,
                bar_open=float(opens[j]),
                bar_high=float(highs[j]),
                bar_low=float(lows[j]),
                stop_price=sl_px,
                target_price=tp_px,
                mode=cfg.intrabar_mode,
            )
            if res.triggered:
                exit_px = res.exit_price
                exit_reason = res.reason.value
                break
            exit_px = float(closes[j])
            if times[j] >= cfg.eod_cutoff_ist:
                exit_reason = "EOD_CUTOFF"
                break

        gross_bps = (
            ((exit_px - entry_px) / entry_px) * 10_000.0
            if direction == "LONG"
            else ((entry_px - exit_px) / entry_px) * 10_000.0
        )
        if bridge_rt_bps is not None:
            total_cost_bps = bridge_rt_bps
        else:
            bar_vol_bps = max(0.0, ((highs[i] - lows[i]) / closes[i]) * 10_000.0) if closes[i] > 0 else 0.0
            qty = cfg.notional_inr / entry_px
            bd = cost_model.round_trip_cost(
                entry_price=entry_px,
                exit_price=exit_px,
                quantity=qty,
                direction=direction,
                volatility_bps=bar_vol_bps,
            )
            total_cost_bps = bd.all_in_bps
        net_bps = gross_bps - total_cost_bps
        y_meta = 1 if (exit_reason == ExitReason.TARGET_PROFIT.value and net_bps > cfg.min_net_edge_bps) else 0

        events.append(
            {
                "row_idx": i,
                "symbol": symbols[i],
                "date": dates[i],
                "decision_ts": ts_series.iloc[i],
                "entry_ts": ts_series.iloc[i + 1],
                "exit_ts": ts_series.iloc[exit_idx],
                "direction": sig,
                "entry_price": entry_px,
                "exit_price": exit_px,
                "sl_bps": sl_bps,
                "tp_bps": tp_bps,
                "gross_bps": gross_bps,
                "cost_bps": total_cost_bps,
                "net_bps": net_bps,
                "y_meta": y_meta,
                "exit_reason": exit_reason,
            }
        )

    if len(events) < 1000:
        logger.warning("Triple-barrier M1 event count (%d) is below recommended 1,000 minimum", len(events))

    return pd.DataFrame(events)
