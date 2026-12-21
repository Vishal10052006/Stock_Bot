"""Independent cross-check of Stock_Bot HistoricalBacktestEngine against vectorbt.

Optional dependency: requires ``vectorbt`` (see ``requirements-research.txt``).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from backtesting.costs import CostConfig, TransactionCostModel
from backtesting.engine import (
    BacktestConfig,
    FillTimingMode,
    HistoricalBacktestEngine,
)
from backtesting.fills import FillConfig, FillModel
from backtesting.metrics import calculate_metrics
from paper.runtime import PaperTradingConfig, PaperTradingRuntime

try:
    import vectorbt as vbt  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover
    vbt = None

DEFAULT_FIXTURE_PATH = (
    Path(__file__).resolve().parents[1]
    / "tests"
    / "fixtures"
    / "synthetic_intraday_ema_fixture.csv"
)


@dataclass(frozen=True, slots=True)
class CrossCheckScenarioResult:
    name: str
    sb_trade_count: int
    vbt_trade_count: int
    sb_total_pnl: float
    vbt_total_pnl: float
    pnl_diff: float
    max_per_trade_pnl_diff: float
    entry_timestamps_match: bool
    exit_timestamps_match: bool
    sb_max_drawdown_inr: float
    vbt_max_drawdown_inr: float
    trade_comparisons: tuple[dict[str, Any], ...]


def _require_vectorbt() -> Any:
    if vbt is None:
        raise ImportError(
            "vectorbt is not installed; install requirements-research.txt to run cross-checks"
        )
    return vbt


def _closed_trade_drawdown_inr(pnls: list[float] | np.ndarray) -> float:
    arr = np.asarray(pnls, dtype=float)
    if len(arr) == 0:
        return 0.0
    equity = np.cumsum(arr)
    peaks = np.maximum.accumulate(np.concatenate(([0.0], equity)))[1:]
    drawdowns = peaks - equity
    return float(drawdowns.max()) if len(drawdowns) else 0.0


def run_scenario(
    df: pd.DataFrame,
    *,
    name: str,
    fee_bps: float,
    slippage_bps: float,
    starting_equity: float = 100_000.0,
    fill_timing_mode: FillTimingMode = FillTimingMode.SAME_BAR_CLOSE,
) -> CrossCheckScenarioResult:
    vbt_mod = _require_vectorbt()

    working = df.copy()
    working["timestamp"] = pd.to_datetime(working["timestamp"], utc=True)
    working = working.sort_values("timestamp").reset_index(drop=True)

    # 1. Run Stock_Bot HistoricalBacktestEngine
    runtime = PaperTradingRuntime(
        config=PaperTradingConfig(
            slippage_bps=slippage_bps,
            fee_bps=fee_bps,
            initial_equity=starting_equity,
        )
    )
    engine = HistoricalBacktestEngine(
        config=BacktestConfig(
            starting_equity=starting_equity,
            max_holding_minutes=600.0,  # Only EOD flatten closes
            fill_timing_mode=fill_timing_mode,
            cost_mode="legacy_bps",
            slippage_mode="legacy_fixed",
        ),
        runtime=runtime,
        cost_model=TransactionCostModel(CostConfig.legacy(brokerage_bps=fee_bps)),
        fill_model=FillModel(FillConfig.legacy(slippage_bps=slippage_bps)),
    )
    sb_res = engine.run(working)
    sb_metrics = calculate_metrics(sb_res.outcomes)

    # 2. Align signals & quantities for vectorbt on the exact same bars
    close_series = pd.Series(
        working["close"].to_numpy(dtype=float),
        index=working["timestamp"],
    )
    open_series = pd.Series(
        working["open"].to_numpy(dtype=float)
        if "open" in working.columns
        else working["close"].to_numpy(dtype=float),
        index=working["timestamp"],
    )

    entries = pd.Series(False, index=close_series.index)
    exits = pd.Series(False, index=close_series.index)
    size_series = pd.Series(0.0, index=close_series.index)

    for outcome in sb_res.outcomes:
        entries.loc[outcome.entry_time] = True
        exits.loc[outcome.exit_time] = True
        size_series.loc[outcome.entry_time] = float(outcome.quantity)

    exec_price = close_series.copy()
    if fill_timing_mode is not FillTimingMode.SAME_BAR_CLOSE:
        # Entry fills at open on the shifted fill bar; exit fills at close on EOD bar.
        exec_price.loc[entries] = open_series.loc[entries]

    pf = vbt_mod.Portfolio.from_signals(
        close=exec_price,
        entries=entries,
        exits=exits,
        size=size_series,
        size_type="amount",
        init_cash=starting_equity,
        fees=fee_bps / 10_000.0,
        slippage=slippage_bps / 10_000.0,
        freq="5min",
    )

    vbt_trades = pf.trades.records_readable
    vbt_trade_count = int(len(vbt_trades))
    sb_trade_count = len(sb_res.outcomes)

    vbt_pnls = (
        vbt_trades["PnL"].to_numpy(dtype=float).tolist()
        if vbt_trade_count > 0
        else []
    )
    sb_pnls = [float(o.net_pnl) for o in sb_res.outcomes]

    vbt_entry_ts = (
        [pd.Timestamp(t) for t in vbt_trades["Entry Timestamp"]]
        if vbt_trade_count > 0
        else []
    )
    vbt_exit_ts = (
        [pd.Timestamp(t) for t in vbt_trades["Exit Timestamp"]]
        if vbt_trade_count > 0
        else []
    )
    sb_entry_ts = [pd.Timestamp(o.entry_time) for o in sb_res.outcomes]
    sb_exit_ts = [pd.Timestamp(o.exit_time) for o in sb_res.outcomes]

    entry_ts_match = sb_entry_ts == vbt_entry_ts
    exit_ts_match = sb_exit_ts == vbt_exit_ts

    per_trade_diffs: list[float] = []
    comparisons: list[dict[str, Any]] = []
    for idx in range(min(sb_trade_count, vbt_trade_count)):
        diff = abs(sb_pnls[idx] - vbt_pnls[idx])
        per_trade_diffs.append(diff)
        comparisons.append(
            {
                "trade_idx": idx,
                "entry_ts": sb_entry_ts[idx].isoformat(),
                "exit_ts": sb_exit_ts[idx].isoformat(),
                "qty": float(sb_res.outcomes[idx].quantity),
                "sb_pnl": sb_pnls[idx],
                "vbt_pnl": vbt_pnls[idx],
                "abs_diff": diff,
            }
        )

    vbt_total_pnl = float(pf.total_profit())
    sb_total_pnl = float(sb_metrics.net_pnl)

    return CrossCheckScenarioResult(
        name=name,
        sb_trade_count=sb_trade_count,
        vbt_trade_count=vbt_trade_count,
        sb_total_pnl=sb_total_pnl,
        vbt_total_pnl=vbt_total_pnl,
        pnl_diff=abs(sb_total_pnl - vbt_total_pnl),
        max_per_trade_pnl_diff=max(per_trade_diffs) if per_trade_diffs else 0.0,
        entry_timestamps_match=entry_ts_match,
        exit_timestamps_match=exit_ts_match,
        sb_max_drawdown_inr=float(sb_metrics.maximum_drawdown),
        vbt_max_drawdown_inr=_closed_trade_drawdown_inr(vbt_pnls),
        trade_comparisons=tuple(comparisons),
    )


def run_crosscheck(
    fixture_path: Path = DEFAULT_FIXTURE_PATH,
) -> tuple[CrossCheckScenarioResult, CrossCheckScenarioResult, CrossCheckScenarioResult]:
    df = pd.read_csv(fixture_path)
    zero_cost = run_scenario(
        df,
        name="zero_cost_zero_slippage_same_bar_close",
        fee_bps=0.0,
        slippage_bps=0.0,
        fill_timing_mode=FillTimingMode.SAME_BAR_CLOSE,
    )
    simple_cost = run_scenario(
        df,
        name="simplified_5bps_same_bar_close",
        fee_bps=5.0,
        slippage_bps=5.0,
        fill_timing_mode=FillTimingMode.SAME_BAR_CLOSE,
    )
    next_bar_open = run_scenario(
        df,
        name="zero_cost_next_bar_open",
        fee_bps=0.0,
        slippage_bps=0.0,
        fill_timing_mode=FillTimingMode.NEXT_BAR_OPEN,
    )
    return zero_cost, simple_cost, next_bar_open


def format_crosscheck_report(
    results: tuple[CrossCheckScenarioResult, ...],
) -> str:
    lines = [
        "| Scenario | SB Trades | VBT Trades | SB Net PnL | VBT Net PnL | Abs Diff | Max Trade Diff | Entry TS Match | Exit TS Match | SB MaxDD | VBT MaxDD |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | :---: | :---: | ---: | ---: |",
    ]
    for r in results:
        lines.append(
            f"| {r.name} | {r.sb_trade_count} | {r.vbt_trade_count} | "
            f"{r.sb_total_pnl:.4f} | {r.vbt_total_pnl:.4f} | {r.pnl_diff:.6f} | "
            f"{r.max_per_trade_pnl_diff:.6f} | {r.entry_timestamps_match} | "
            f"{r.exit_timestamps_match} | {r.sb_max_drawdown_inr:.4f} | {r.vbt_max_drawdown_inr:.4f} |"
        )
    return "\n".join(lines)


if __name__ == "__main__":
    res = run_crosscheck()
    print(format_crosscheck_report(res))
    for scenario in res:
        print(f"\n--- {scenario.name} trades ---")
        for t in scenario.trade_comparisons:
            print(t)
