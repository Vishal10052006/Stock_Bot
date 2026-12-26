"""AB-41 backtest performance metrics."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any

import numpy as np

from backtesting.costs import breakeven_gross_bps
from trading.paper.lifecycle import TradeOutcome


@dataclass(frozen=True, slots=True)
class BacktestMetrics:
    """Immutable aggregate performance report."""

    trade_count: int
    winning_trades: int
    losing_trades: int
    gross_pnl: float
    net_pnl: float
    total_fees: float
    total_slippage: float
    win_rate: float
    average_win: float
    average_loss: float
    profit_factor: float
    expectancy: float
    maximum_drawdown: float
    sharpe_ratio: float
    sortino_ratio: float
    exposure_minutes: float
    turnover: float
    cost_breakdown: dict[str, float] = field(default_factory=dict)
    cost_summary: dict[str, Any] = field(default_factory=dict)
    deflated_sharpe_ratio: float | None = None
    pbo: float | None = None
    cpcv_mean_sharpe: float | None = None
    daily_sharpe_ratio: float | None = None
    planned_rr: float | None = None
    realized_avg_win_r: float | None = None
    realized_avg_loss_r: float | None = None
    expectancy_r: float | None = None


def _compute_entry_realized_r_stats(
    trades: tuple[TradeOutcome, ...],
) -> tuple[float | None, float | None, float | None]:
    """Roll up partial/full outcomes by parent (symbol, entry_time) into entry-level R stats."""
    if not trades:
        return None, None, None

    grouped: dict[tuple[str, object], list[float]] = {}
    for t in trades:
        key = (t.symbol.upper(), t.entry_time)
        rec = grouped.setdefault(key, [0.0, 0.0, 1.0])
        rec[0] += float(t.net_pnl)
        if t.risk_inr is not None and float(t.risk_inr) > 0:
            rec[1] += float(t.risk_inr)
        else:
            rec[2] = 0.0

    r_vals = [
        net_sum / risk_sum
        for net_sum, risk_sum, valid in grouped.values()
        if valid > 0.5 and risk_sum > 0.0
    ]
    if not r_vals:
        return None, None, None

    wins = [r for r in r_vals if r > 0.0]
    losses = [abs(r) for r in r_vals if r < 0.0]
    n_total = float(len(r_vals))
    win_rate = len(wins) / n_total
    loss_rate = len(losses) / n_total
    avg_win_r = float(np.mean(wins)) if wins else 0.0
    avg_loss_r = float(np.mean(losses)) if losses else 0.0
    expectancy_r = float(win_rate * avg_win_r - loss_rate * avg_loss_r)
    return avg_win_r, avg_loss_r, expectancy_r


def _build_cost_summary(
    *,
    turnover: float,
    fees: float,
    slippage: float,
    gross_pnl: float,
    net_pnl: float,
    profile: str = "navia_intraday_equity",
    slippage_source: str = "CONSERVATIVE_FALLBACK_LIQUIDITY_TIER",
) -> dict[str, Any]:
    """Compute realized cost bps and breakeven gross bps for backtest reporting."""
    half_turnover = 0.5 * turnover if turnover > 0 else 0.0
    realized_fee_bps = (fees / half_turnover) * 10_000.0 if half_turnover > 0 else 0.0
    realized_slip_rt_bps = (slippage / half_turnover) * 10_000.0 if half_turnover > 0 else 0.0
    slip_per_leg_bps = 0.5 * realized_slip_rt_bps
    try:
        be_bps = breakeven_gross_bps(
            profile=profile,
            slippage_bps_per_leg=slip_per_leg_bps,
        )
    except Exception:
        be_bps = realized_fee_bps + realized_slip_rt_bps
    return {
        "profile": profile,
        "slippage_source": slippage_source,
        "realized_fee_rt_bps": float(realized_fee_bps),
        "realized_slippage_per_leg_bps": float(slip_per_leg_bps),
        "realized_slippage_rt_bps": float(realized_slip_rt_bps),
        "breakeven_gross_bps": float(be_bps),
        "gross_pnl": float(gross_pnl),
        "total_fees": float(fees),
        "total_slippage": float(slippage),
        "net_pnl": float(net_pnl),
    }


def calculate_metrics(
    outcomes: tuple[TradeOutcome, ...] | list[TradeOutcome],
    *,
    n_trials: int = 1,
    cpcv_mean_sharpe: float | None = None,
    pbo: float | None = None,
    daily_returns: np.ndarray | list[float] | None = None,
    planned_rr: float | None = None,
) -> BacktestMetrics:
    """Calculate deterministic trade-level performance metrics."""

    trades = tuple(outcomes)

    if not trades:
        return BacktestMetrics(
            trade_count=0,
            winning_trades=0,
            losing_trades=0,
            gross_pnl=0.0,
            net_pnl=0.0,
            total_fees=0.0,
            total_slippage=0.0,
            win_rate=0.0,
            average_win=0.0,
            average_loss=0.0,
            profit_factor=0.0,
            expectancy=0.0,
            maximum_drawdown=0.0,
            sharpe_ratio=0.0,
            sortino_ratio=0.0,
            exposure_minutes=0.0,
            turnover=0.0,
            cost_summary=_build_cost_summary(
                turnover=0.0,
                fees=0.0,
                slippage=0.0,
                gross_pnl=0.0,
                net_pnl=0.0,
            ),
            planned_rr=planned_rr,
        )

    pnls = np.asarray(
        [trade.net_pnl for trade in trades],
        dtype=float,
    )

    wins = pnls[pnls > 0]
    losses = pnls[pnls < 0]

    gross_pnl = sum(trade.gross_pnl for trade in trades)
    net_pnl = sum(trade.net_pnl for trade in trades)
    fees = sum(trade.fees for trade in trades)
    slippage = sum(trade.slippage_cost for trade in trades)

    win_rate = float(len(wins) / len(pnls))

    average_win = (
        float(wins.mean())
        if len(wins)
        else 0.0
    )

    average_loss = (
        float(losses.mean())
        if len(losses)
        else 0.0
    )

    gross_wins = float(wins.sum()) if len(wins) else 0.0
    gross_losses = abs(float(losses.sum())) if len(losses) else 0.0

    if gross_losses > 0:
        profit_factor = gross_wins / gross_losses
    elif gross_wins > 0:
        profit_factor = math.inf
    else:
        profit_factor = 0.0

    expectancy = float(pnls.mean())

    equity = np.cumsum(pnls)
    peaks = np.maximum.accumulate(
        np.concatenate(([0.0], equity))
    )[1:]
    drawdowns = peaks - equity
    maximum_drawdown = (
        float(drawdowns.max())
        if len(drawdowns)
        else 0.0
    )

    if len(pnls) > 1 and float(pnls.std(ddof=1)) > 0:
        sharpe_ratio = float(
            pnls.mean() / pnls.std(ddof=1)
            * math.sqrt(len(pnls))
        )
    else:
        sharpe_ratio = 0.0

    downside = np.minimum(pnls, 0.0)
    downside_deviation = float(np.sqrt(np.mean(np.square(downside))))
    sortino_ratio = (
        float(pnls.mean() / downside_deviation * math.sqrt(len(pnls)))
        if downside_deviation > 0
        else 0.0
    )

    exposure_minutes = sum(
        trade.holding_minutes
        for trade in trades
    )

    turnover = sum(
        trade.entry_price * trade.quantity
        + trade.exit_price * trade.quantity
        for trade in trades
    )

    aggregated_breakdown: dict[str, float] = {}
    fee_keys = (
        "brokerage",
        "exchange_transaction",
        "stt",
        "gst",
        "sebi",
        "ipft",
        "stamp_duty",
    )
    if any(getattr(trade, "cost_breakdown", None) for trade in trades):
        for key in fee_keys:
            aggregated_breakdown[key] = float(
                sum(
                    float(trade.cost_breakdown.get(key, 0.0))
                    for trade in trades
                    if isinstance(getattr(trade, "cost_breakdown", None), dict)
                )
            )
        aggregated_breakdown["total"] = float(sum(aggregated_breakdown.values()))

    from .cpcv import compute_daily_sharpe, compute_deflated_sharpe_ratio

    dsr_series = np.asarray(daily_returns, dtype=float) if daily_returns is not None else pnls
    dsr = compute_deflated_sharpe_ratio(dsr_series, n_trials=n_trials)
    daily_sr = compute_daily_sharpe(daily_returns) if daily_returns is not None else None

    avg_win_r, avg_loss_r, expectancy_r = _compute_entry_realized_r_stats(trades)

    return BacktestMetrics(
        trade_count=len(trades),
        winning_trades=len(wins),
        losing_trades=len(losses),
        gross_pnl=float(gross_pnl),
        net_pnl=float(net_pnl),
        total_fees=float(fees),
        total_slippage=float(slippage),
        win_rate=win_rate,
        average_win=average_win,
        average_loss=average_loss,
        profit_factor=profit_factor,
        expectancy=expectancy,
        maximum_drawdown=maximum_drawdown,
        sharpe_ratio=sharpe_ratio,
        sortino_ratio=sortino_ratio,
        exposure_minutes=float(exposure_minutes),
        turnover=float(turnover),
        cost_breakdown=aggregated_breakdown,
        cost_summary=_build_cost_summary(
            turnover=float(turnover),
            fees=float(fees),
            slippage=float(slippage),
            gross_pnl=float(gross_pnl),
            net_pnl=float(net_pnl),
        ),
        deflated_sharpe_ratio=dsr,
        pbo=pbo,
        cpcv_mean_sharpe=cpcv_mean_sharpe,
        daily_sharpe_ratio=daily_sr,
        planned_rr=planned_rr,
        realized_avg_win_r=avg_win_r,
        realized_avg_loss_r=avg_loss_r,
        expectancy_r=expectancy_r,
    )
