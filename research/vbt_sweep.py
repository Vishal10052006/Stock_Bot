"""VectorBT Fast Sensitivity Sweep Helper (Phase 2 Research Diagnostic Only).

Guarantees:
- Uses installed ``vectorbt`` (1.2.2) strictly for rapid Development-slice
  parameter sensitivity sweeps across pre-registered hypothesis grids.
- Applies exact March 1, 2026 statutory/brokerage rates via ``core/costs.py``
  plus ``backtesting/slippage.py`` conservative fallback or calibrated liquidity.
- Shifts bar-t signal decisions to bar t+1 execution cleanly (zero same-bar
  lookahead leakage).
- Enforces Development data boundaries strictly without ever opening or
  unlocking ``experiments/holdout_split.json``.
- Tags all sweep results as research diagnostics requiring downstream bar-level
  ``STOP_FIRST`` Edge Gate verification via ``HypothesisStore``.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime
import itertools
import math
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import numpy as np
import pandas as pd

from core.costs import BrokerPreset, LiquidityTier, estimate_all_in_round_trip_with_slippage
from research.hypothesis.models import StrategyHypothesis
from research.hypothesis.store import HypothesisStore

try:
    import vectorbt as vbt  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover
    vbt = None


@dataclass(frozen=True, slots=True)
class VbtSweepPointResult:
    params: dict[str, Any]
    trade_count: int
    win_rate: float
    profit_factor: float
    total_return_pct: float
    sharpe_ratio: float
    max_drawdown_pct: float
    fee_per_leg_bps: float
    slippage_per_leg_bps: float
    research_diagnostic_only: bool = True
    requires_stop_first_verification: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class VbtSweepReport:
    base_strategy_id: str
    total_grid_points: int
    profitable_points: int
    pf_above_1_3_points: int
    stability_fraction: float
    cost_profile: str
    slippage_source: str
    points: tuple[VbtSweepPointResult, ...]
    research_diagnostic_only: bool = True
    requires_stop_first_verification: bool = True

    def best_point(self) -> VbtSweepPointResult | None:
        valid = [p for p in self.points if p.trade_count > 0]
        if not valid:
            return None
        return max(valid, key=lambda p: (p.profit_factor > 1.3, p.sharpe_ratio, p.total_return_pct))


def _require_vbt() -> Any:
    if vbt is None:
        raise ImportError("vectorbt is required for research.vbt_sweep")
    return vbt


def _enforce_dev_boundary(
    df: pd.DataFrame,
    *,
    max_dev_date: str | date | datetime | pd.Timestamp | None,
    allow_holdout: bool = False,
) -> pd.DataFrame:
    if allow_holdout:
        raise PermissionError("Holdout slice access is strictly prohibited in research/vbt_sweep.py")
    if df.empty:
        return df.copy()
    work = df.copy()
    work["timestamp"] = pd.to_datetime(work["timestamp"], utc=True)
    work = work.sort_values(["symbol", "timestamp"], kind="stable").reset_index(drop=True)
    if max_dev_date is not None:
        cutoff = pd.Timestamp(max_dev_date)
        if cutoff.tzinfo is None:
            cutoff = cutoff.tz_localize("Asia/Kolkata")
        cutoff_utc = cutoff.tz_convert("UTC")
        if (work["timestamp"] > cutoff_utc).any():
            raise ValueError(
                f"Dataset contains rows past Development boundary max_dev_date={cutoff.isoformat()}; refusing Holdout contamination."
            )
    return work


def run_causal_vbt_sensitivity_sweep(
    dev_df: pd.DataFrame,
    *,
    signal_builder: Callable[[pd.DataFrame, Mapping[str, Any]], tuple[pd.Series, pd.Series]],
    param_grid: Mapping[str, Sequence[Any]],
    base_strategy_id: str = "BaselineStrategy_v1.0",
    preset: BrokerPreset | str = BrokerPreset.NAVIA_ZERO,
    slippage_tier: str = "high",
    notional_inr: float = 100_000.0,
    max_dev_date: str | date | datetime | pd.Timestamp | None = None,
    allow_holdout: bool = False,
    sl_stop_grid: Sequence[float | None] | None = None,
    tp_stop_grid: Sequence[float | None] | None = None,
    freq: str = "5min",
) -> VbtSweepReport:
    """Execute a causal VectorBT grid sweep on Development data under Phase 1 Navia + slippage costs.

    ``signal_builder(symbol_df, params)`` must return strictly causal boolean Series
    ``(entries, exits)`` indexed identically to ``symbol_df``. Internally shifts both
    by 1 bar so bar-t signals execute causally at bar t+1 open.
    """
    vbt_mod = _require_vbt()
    clean_df = _enforce_dev_boundary(dev_df, max_dev_date=max_dev_date, allow_holdout=allow_holdout)
    if clean_df.empty:
        raise ValueError("dev_df must not be empty")

    cost_est = estimate_all_in_round_trip_with_slippage(
        notional_inr=notional_inr,
        preset=preset,
        slippage_tier=slippage_tier,
    )
    fee_per_leg_rate = (float(cost_est["explicit_bps"]) / 2.0) / 10_000.0
    slip_per_leg_rate = float(cost_est["slippage_entry_bps"]) / 10_000.0

    # Group by single symbol or pivot closes for clean vectorized simulation
    symbols = clean_df["symbol"].astype(str).str.upper().unique().tolist()
    sym_frames = {
        sym: clean_df.loc[clean_df["symbol"].astype(str).str.upper() == sym].set_index("timestamp").sort_index()
        for sym in symbols
    }

    keys = list(param_grid.keys())
    value_lists = [list(param_grid[k]) for k in keys]
    base_combos = [dict(zip(keys, vals)) for vals in itertools.product(*value_lists)] if keys else [{}]
    sl_list = list(sl_stop_grid) if sl_stop_grid is not None else [None]
    tp_list = list(tp_stop_grid) if tp_stop_grid is not None else [None]

    point_results: list[VbtSweepPointResult] = []
    for base_params in base_combos:
        for sl_val in sl_list:
            for tp_val in tp_list:
                combo = dict(base_params)
                if sl_val is not None:
                    combo["sl_stop"] = float(sl_val)
                if tp_val is not None:
                    combo["tp_stop"] = float(tp_val)

                all_pnls: list[float] = []
                all_rets: list[float] = []
                all_dds: list[float] = []

                for sym in symbols:
                    sdf = sym_frames[sym]
                    raw_entries, raw_exits = signal_builder(sdf, combo)
                    # Strict causal shift(1): bar t decision enters at bar t+1 open price
                    entries_c = raw_entries.astype(bool).shift(1, fill_value=False)
                    exits_c = raw_exits.astype(bool).shift(1, fill_value=False)
                    exec_open = sdf["open"] if "open" in sdf.columns else sdf["close"]
                    # Clear entries on final bar of any session to avoid overnight holds
                    ist_dates = sdf.index.tz_convert("Asia/Kolkata").date
                    is_session_end = pd.Series(ist_dates, index=sdf.index) != pd.Series(ist_dates, index=sdf.index).shift(-1)
                    entries_c = entries_c & (~is_session_end)
                    exits_c = exits_c | is_session_end

                    pf = vbt_mod.Portfolio.from_signals(
                        close=sdf["close"],
                        open=exec_open,
                        high=sdf["high"] if "high" in sdf.columns else sdf["close"],
                        low=sdf["low"] if "low" in sdf.columns else sdf["close"],
                        price=exec_open,
                        entries=entries_c,
                        exits=exits_c,
                        sl_stop=sl_val,
                        tp_stop=tp_val,
                        init_cash=notional_inr,
                        fees=fee_per_leg_rate,
                        slippage=slip_per_leg_rate,
                        freq=freq,
                    )
                    trades_df = pf.trades.records_readable
                    if len(trades_df) > 0:
                        all_pnls.extend(trades_df["PnL"].to_numpy(dtype=float).tolist())
                    all_rets.append(float(pf.total_return()))
                    all_dds.append(float(pf.max_drawdown()))

                arr = np.asarray(all_pnls, dtype=float)
                n_tr = int(len(arr))
                wins = arr[arr > 0.0]
                losses = arr[arr < 0.0]
                win_rate = float(len(wins) / n_tr) if n_tr > 0 else 0.0
                gross_w = float(np.sum(wins)) if len(wins) else 0.0
                gross_l = abs(float(np.sum(losses))) if len(losses) else 0.0
                pf_val = (gross_w / gross_l) if gross_l > 0.0 else (9999.0 if gross_w > 0.0 else 0.0)
                mean_ret_pct = float(np.mean(all_rets) * 100.0) if all_rets else 0.0
                max_dd_pct = float(np.max(np.abs(all_dds)) * 100.0) if all_dds else 0.0
                sr = (
                    float(np.mean(arr) / np.std(arr, ddof=1) * math.sqrt(len(arr)))
                    if len(arr) > 1 and float(np.std(arr, ddof=1)) > 0
                    else 0.0
                )

                point_results.append(
                    VbtSweepPointResult(
                        params=combo,
                        trade_count=n_tr,
                        win_rate=round(win_rate, 4),
                        profit_factor=round(pf_val, 4),
                        total_return_pct=round(mean_ret_pct, 4),
                        sharpe_ratio=round(sr, 4),
                        max_drawdown_pct=round(max_dd_pct, 4),
                        fee_per_leg_bps=round(float(cost_est["explicit_bps"]) / 2.0, 5),
                        slippage_per_leg_bps=round(float(cost_est["slippage_entry_bps"]), 5),
                    )
                )

    total_pts = len(point_results)
    profitable = sum(1 for p in point_results if p.total_return_pct > 0.0 and p.trade_count > 0)
    pf_ok = sum(1 for p in point_results if p.profit_factor > 1.3 and p.trade_count > 0)
    return VbtSweepReport(
        base_strategy_id=base_strategy_id,
        total_grid_points=total_pts,
        profitable_points=profitable,
        pf_above_1_3_points=pf_ok,
        stability_fraction=round(float(profitable) / float(max(1, total_pts)), 4),
        cost_profile=str(cost_est["preset"]),
        slippage_source=str(cost_est["slippage_source"]),
        points=tuple(point_results),
    )


def register_best_sweep_hypothesis(
    report: VbtSweepReport,
    *,
    hypothesis_id: str,
    target_symbol: str,
    universe: Sequence[str],
    store: HypothesisStore | None = None,
    decision_timestamp: str | None = None,
) -> StrategyHypothesis:
    """Promote top VectorBT diagnostic grid point into a pre-registered STOP_FIRST hypothesis."""
    best = report.best_point()
    if best is None:
        raise ValueError("No valid sweep trades found to register a hypothesis")
    hstore = store or HypothesisStore()
    return hstore.register_phase2_hypothesis(
        hypothesis_id=hypothesis_id,
        title=f"VBT Sensitivity Sweep Candidate: {report.base_strategy_id}",
        target_symbol=target_symbol,
        universe=universe,
        signal_spec={
            "strategy_id": report.base_strategy_id,
            "policy_version": "structure_atr_v1.1",
            "fill_timing_mode": "NEXT_BAR_OPEN",
            "vbt_sweep_params": dict(best.params),
            "requires_stop_first_verification": True,
        },
        cost_preset="navia_intraday_equity",
        decision_timestamp=decision_timestamp,
    )
