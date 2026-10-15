"""Phase 14 — Daily Cross-Sectional Factor-Ranked Portfolio Feasibility Research Engine.

Investigates whether a low-turnover, cross-sectional daily or multi-day equity-ranking
portfolio (momentum, trend persistence, volatility penalty, composite) can outperform
a no-trade cash reference and equal-weight benchmark after realistic transaction costs
and portfolio risk constraints.

Key design features:
1. Causal Daily Bar Aggregation: Aggregates 5m bars strictly within exchange session
   boundaries (09:15 to 15:30 IST) without forward lookahead.
2. Causal Point-in-Time Factors: Computes 5-day momentum, 10-day momentum, 10-day trend EMA,
   and 5-day realized volatility penalty strictly using historical bars available at day t close.
3. Cross-Sectional Ranking & Z-Scoring: Computes cross-sectional ranks and composite z-scores
   across the active universe at each rebalance date.
4. Turnover & Slippage Accounting: Accurately tracks drifting weights between rebalance
   intervals, computing true turnover and deducting delivery round-trip frictions (30 bps baseline,
   with 0, 20, 40, 50 bps sensitivity analysis).
5. Chronological Portfolio Metrics: Computes true mark-to-market equity curve, high-water mark,
   maximum drawdown, Sharpe, Sortino, Calmar, and break-even transaction costs.
6. Strict Invariance: LIVE_LOCKED=True, zero broker orders, offline simulation only.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time, timezone
from enum import Enum
import hashlib
import json
from pathlib import Path
from typing import Any, Mapping, Sequence
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd


IST = ZoneInfo("Asia/Kolkata")
NSE_MARKET_OPEN = time(9, 15)
NSE_MARKET_CLOSE = time(15, 30)


class RebalanceFrequency(str, Enum):
    DAILY = "1D"
    WEEKLY = "5D"
    BI_WEEKLY = "10D"


class FactorName(str, Enum):
    MOM_5D = "MOM_5D"
    MOM_10D = "MOM_10D"
    TREND_EMA = "TREND_EMA"
    VOL_PENALTY = "VOL_PENALTY"
    COMPOSITE = "COMPOSITE"


class PortfolioType(str, Enum):
    LONG_ONLY = "LONG_ONLY"
    LONG_SHORT = "LONG_SHORT"
    BENCHMARK_EW = "BENCHMARK_EW"
    BENCHMARK_CASH = "BENCHMARK_CASH"


@dataclass(frozen=True, slots=True)
class PortfolioExperimentSpec:
    """Specification of one Phase 14 portfolio experiment."""
    spec_id: str
    name: str
    factor_name: FactorName | None
    frequency: RebalanceFrequency
    top_k: int
    portfolio_type: PortfolioType
    round_trip_cost_bps: float = 30.0
    single_stock_cap: float = 0.35
    gross_exposure_cap: float = 1.0


@dataclass(frozen=True, slots=True)
class DailyBar:
    """Canonical point-in-time daily bar aggregated from session candles."""
    timestamp: datetime
    date: date
    symbol: str
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass(frozen=True, slots=True)
class FactorScore:
    """Point-in-time cross-sectional factor score for a symbol on a given date."""
    date: date
    symbol: str
    factor_name: str
    raw_value: float
    z_score: float
    rank: int


@dataclass(frozen=True, slots=True)
class DailySnapshot:
    """Daily mark-to-market portfolio state."""
    date: str
    equity: float
    cash: float
    holdings_value: float
    gross_return_pct: float
    net_return_pct: float
    drawdown_pct: float
    turnover_pct: float
    friction_cost: float


@dataclass(frozen=True, slots=True)
class PortfolioPerformanceMetrics:
    """Comprehensive performance and risk metrics for a portfolio simulation."""
    spec_id: str
    name: str
    portfolio_type: str
    factor_name: str | None
    frequency: str
    round_trip_cost_bps: float
    start_date: str
    end_date: str
    total_sessions: int
    initial_equity: float
    final_equity: float
    total_gross_return_pct: float
    total_net_return_pct: float
    annualized_net_return_pct: float
    annualized_volatility_pct: float
    sharpe_ratio: float
    sortino_ratio: float
    calmar_ratio: float
    max_drawdown_pct: float
    positive_sessions: int
    win_rate_pct: float
    gain_to_pain_ratio: float
    total_turnover_pct: float
    total_friction_cost: float
    break_even_friction_bps: float
    alpha_vs_cash_pct: float
    alpha_vs_ew_pct: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class CausalDailyAggregator:
    """Aggregates intrabar 5m OHLCV candles into point-in-time daily candles."""

    @staticmethod
    def aggregate(df_5m: pd.DataFrame) -> pd.DataFrame:
        """Aggregate 5m dataframe with columns [timestamp, symbol, open, high, low, close, volume].

        Returns dataframe indexed by (symbol, date) sorted strictly chronologically.
        """
        required_cols = {"timestamp", "symbol", "open", "high", "low", "close", "volume"}
        missing = required_cols - set(df_5m.columns)
        if missing:
            raise ValueError(f"Missing required columns in 5m dataframe: {missing}")

        df = df_5m.copy()
        if not pd.api.types.is_datetime64_any_dtype(df["timestamp"]):
            df["timestamp"] = pd.to_datetime(df["timestamp"])

        # Convert to IST if timezone-aware, otherwise localize
        if df["timestamp"].dt.tz is None:
            df["timestamp_ist"] = df["timestamp"].dt.tz_localize(timezone.utc).dt.tz_convert(IST)
        else:
            df["timestamp_ist"] = df["timestamp"].dt.tz_convert(IST)

        df["date"] = df["timestamp_ist"].dt.date
        df["time"] = df["timestamp_ist"].dt.time

        # Filter strictly within exchange session
        mask_session = (df["time"] >= NSE_MARKET_OPEN) & (df["time"] <= NSE_MARKET_CLOSE)
        df_session = df[mask_session].sort_values(["symbol", "timestamp_ist"])

        daily = df_session.groupby(["symbol", "date"]).agg(
            open=("open", "first"),
            high=("high", "max"),
            low=("low", "min"),
            close=("close", "last"),
            volume=("volume", "sum"),
            bar_count=("close", "count"),
        ).reset_index()

        daily = daily.sort_values(["date", "symbol"]).reset_index(drop=True)
        return daily


class CausalFactorEngine:
    """Computes point-in-time cross-sectional alpha factors without lookahead."""

    def __init__(self, daily_df: pd.DataFrame) -> None:
        self.daily_df = daily_df.sort_values(["date", "symbol"]).reset_index(drop=True)
        self.symbols = sorted(self.daily_df["symbol"].unique())
        self.dates = sorted(self.daily_df["date"].unique())
        self.close_pivot = self.daily_df.pivot(index="date", columns="symbol", values="close")
        self.volume_pivot = self.daily_df.pivot(index="date", columns="symbol", values="volume")

    def compute_factors(self) -> dict[FactorName, pd.DataFrame]:
        """Compute point-in-time factors for all symbols across all dates.

        Factors:
        - MOM_5D: 5-day close percentage change (close_t - close_{t-5}) / close_{t-5}
        - MOM_10D: 10-day close percentage change (close_t - close_{t-10}) / close_{t-10}
        - TREND_EMA: Normalized distance from 10-day EMA: (close_t - EMA_10_t) / EMA_10_t
        - VOL_PENALTY: Negative 5-day realized volatility: -1.0 * std(returns_{t-4..t}) * sqrt(252)
        - COMPOSITE: Equal-weighted cross-sectional z-score of MOM_5D, TREND_EMA, and VOL_PENALTY
        """
        piv = self.close_pivot

        # 1. MOM_5D
        mom_5d = piv.pct_change(5)

        # 2. MOM_10D
        mom_10d = piv.pct_change(10)

        # 3. TREND_EMA (10-day EMA)
        ema_10 = piv.ewm(span=10, min_periods=10).mean()
        trend_ema = (piv - ema_10) / ema_10

        # 4. VOL_PENALTY (-1 * annualized 5-day realized daily return volatility)
        daily_ret = piv.pct_change()
        realized_vol = daily_ret.rolling(5).std() * np.sqrt(252)
        vol_penalty = -1.0 * realized_vol

        # 5. COMPOSITE (Equal-weighted cross-sectional Z-score)
        z_mom = mom_5d.sub(mom_5d.mean(axis=1), axis=0).div(mom_5d.std(axis=1), axis=0)
        z_trend = trend_ema.sub(trend_ema.mean(axis=1), axis=0).div(trend_ema.std(axis=1), axis=0)
        z_vol = vol_penalty.sub(vol_penalty.mean(axis=1), axis=0).div(vol_penalty.std(axis=1), axis=0)
        composite = (z_mom + z_trend + z_vol) / 3.0

        return {
            FactorName.MOM_5D: mom_5d,
            FactorName.MOM_10D: mom_10d,
            FactorName.TREND_EMA: trend_ema,
            FactorName.VOL_PENALTY: vol_penalty,
            FactorName.COMPOSITE: composite,
        }


class CrossSectionalPortfolioSimulator:
    """Simulates portfolio execution, weight drift, turnover, and realistic frictions."""

    def __init__(
        self,
        daily_df: pd.DataFrame,
        factor_dict: dict[FactorName, pd.DataFrame],
        initial_capital: float = 100_000.0,
    ) -> None:
        self.daily_df = daily_df
        self.factor_dict = factor_dict
        self.initial_capital = initial_capital
        self.close_pivot = daily_df.pivot(index="date", columns="symbol", values="close")
        self.dates = sorted(self.close_pivot.index)
        self.symbols = sorted(self.close_pivot.columns)

    def run_simulation(
        self,
        spec: PortfolioExperimentSpec,
        eval_start_idx: int = 10,
        eval_end_idx: int | None = None,
    ) -> tuple[PortfolioPerformanceMetrics, list[DailySnapshot]]:
        """Run a discrete-time chronological simulation for the given experiment specification.

        Signals are generated using information up to day t close.
        Position weights are established for holding over day t+1.
        Drift is tracked during multi-day holding intervals.
        """
        if eval_end_idx is None:
            eval_end_idx = len(self.dates) - 1

        piv = self.close_pivot
        dates = self.dates
        eval_dates = dates[eval_start_idx:eval_end_idx]

        # Rebalance interval step
        if spec.frequency == RebalanceFrequency.DAILY:
            step = 1
        elif spec.frequency == RebalanceFrequency.WEEKLY:
            step = 5
        elif spec.frequency == RebalanceFrequency.BI_WEEKLY:
            step = 10
        else:
            step = 1

        curr_weights = pd.Series(0.0, index=self.symbols)
        equity = self.initial_capital
        cash = equity
        holdings_value = 0.0

        daily_snapshots: list[DailySnapshot] = []
        peak_equity = equity
        total_turnover = 0.0
        total_friction = 0.0
        rebalance_counter = 0

        # One-way cost rate from round-trip bps: cost_per_unit_turnover = (cost_bps / 10000) / 2
        one_way_cost_rate = (spec.round_trip_cost_bps / 10000.0) / 2.0

        for t_idx, d in enumerate(eval_dates):
            next_d = dates[eval_start_idx + t_idx + 1]
            day_fwd_ret = (piv.loc[next_d] - piv.loc[d]) / piv.loc[d]

            # Determine whether today (day t) is a rebalance day
            is_rebalance_day = (rebalance_counter % step == 0)
            day_turnover = 0.0
            day_friction = 0.0

            if spec.portfolio_type == PortfolioType.BENCHMARK_CASH:
                target_weights = pd.Series(0.0, index=self.symbols)
            elif spec.portfolio_type == PortfolioType.BENCHMARK_EW:
                target_weights = pd.Series(1.0 / len(self.symbols), index=self.symbols)
            else:
                assert spec.factor_name is not None
                f_df = self.factor_dict[spec.factor_name]
                scores = f_df.loc[d].dropna()

                if len(scores) < len(self.symbols):
                    # Incomplete factor scores, preserve current weights
                    target_weights = curr_weights.copy()
                else:
                    target_weights = pd.Series(0.0, index=self.symbols)
                    if spec.portfolio_type == PortfolioType.LONG_ONLY:
                        top_syms = scores.nlargest(spec.top_k).index.tolist()
                        alloc_per_stock = min(1.0 / spec.top_k, spec.single_stock_cap)
                        target_weights[top_syms] = alloc_per_stock
                    elif spec.portfolio_type == PortfolioType.LONG_SHORT:
                        # Top K/2 long, Bottom K/2 short
                        k_half = max(1, spec.top_k // 2)
                        top_syms = scores.nlargest(k_half).index.tolist()
                        bot_syms = scores.nsmallest(k_half).index.tolist()
                        weight_per_stock = 0.5 / k_half  # 50% long total, 50% short total
                        target_weights[top_syms] = weight_per_stock
                        target_weights[bot_syms] = -weight_per_stock

            if is_rebalance_day:
                # Turnover = sum(|target_weight - current_weight|)
                day_turnover = (target_weights - curr_weights).abs().sum()
                day_friction = equity * day_turnover * one_way_cost_rate
                curr_weights = target_weights.copy()
                total_turnover += day_turnover
                total_friction += day_friction
                equity -= day_friction

            rebalance_counter += 1

            # Hold return over day t+1
            portfolio_day_gross_ret = (curr_weights * day_fwd_ret).sum()
            equity_before_day = equity
            equity = equity * (1.0 + portfolio_day_gross_ret)
            portfolio_day_net_ret = (equity - (equity_before_day + day_friction)) / (equity_before_day + day_friction)

            # Update peak and drawdown
            if equity > peak_equity:
                peak_equity = equity
            drawdown = (peak_equity - equity) / peak_equity * 100.0

            # Weight drift at the end of day t+1:
            # w_{i, t+1}^- = w_{i, t} * (1 + R_{i, t+1}) / (1 + R_{p, t+1})
            denom = 1.0 + portfolio_day_gross_ret
            if denom > 1e-6:
                curr_weights = curr_weights * (1.0 + day_fwd_ret) / denom

            holdings_value = equity * curr_weights.abs().sum()
            cash = equity - holdings_value

            daily_snapshots.append(
                DailySnapshot(
                    date=str(next_d),
                    equity=round(equity, 2),
                    cash=round(cash, 2),
                    holdings_value=round(holdings_value, 2),
                    gross_return_pct=round(portfolio_day_gross_ret * 100.0, 4),
                    net_return_pct=round(portfolio_day_net_ret * 100.0, 4),
                    drawdown_pct=round(drawdown, 4),
                    turnover_pct=round(day_turnover * 100.0, 2),
                    friction_cost=round(day_friction, 2),
                )
            )

        # Aggregate metrics
        net_returns = pd.Series([s.net_return_pct / 100.0 for s in daily_snapshots])
        gross_returns = pd.Series([s.gross_return_pct / 100.0 for s in daily_snapshots])
        drawdowns = pd.Series([s.drawdown_pct for s in daily_snapshots])

        total_net_return_pct = (equity / self.initial_capital - 1.0) * 100.0
        total_gross_equity = self.initial_capital * np.prod(1.0 + gross_returns)
        total_gross_return_pct = (total_gross_equity / self.initial_capital - 1.0) * 100.0

        n_sessions = len(daily_snapshots)
        ann_factor = 252.0 / max(1, n_sessions)
        ann_net_return_pct = ((1.0 + total_net_return_pct / 100.0) ** ann_factor - 1.0) * 100.0 if total_net_return_pct > -100.0 else -100.0

        daily_std = net_returns.std()
        ann_vol_pct = (daily_std * np.sqrt(252.0) * 100.0) if daily_std > 0 else 0.0

        # Sharpe ratio (excess over 0%)
        sharpe = (net_returns.mean() / daily_std * np.sqrt(252.0)) if daily_std > 1e-8 else 0.0

        # Downside deviation for Sortino
        downside_std = net_returns[net_returns < 0].std()
        sortino = (net_returns.mean() / downside_std * np.sqrt(252.0)) if downside_std > 1e-8 else 0.0

        max_dd_pct = drawdowns.max() if len(drawdowns) > 0 else 0.0
        calmar = (ann_net_return_pct / max_dd_pct) if max_dd_pct > 1e-4 else 0.0

        pos_sessions = int((net_returns > 0).sum())
        win_rate = (pos_sessions / n_sessions * 100.0) if n_sessions > 0 else 0.0

        sum_gains = net_returns[net_returns > 0].sum()
        sum_losses = abs(net_returns[net_returns < 0].sum())
        gain_to_pain = (sum_gains / sum_losses) if sum_losses > 1e-8 else 0.0

        # Break-even friction: (gross_profit / (turnover * initial_capital / 2)) * 10000
        # If gross return is negative, break-even is 0.0 bps
        gross_profit = total_gross_equity - self.initial_capital
        if gross_profit > 0 and total_turnover > 0:
            be_bps = (gross_profit / (total_turnover * self.initial_capital * 0.5)) * 10000.0
        else:
            be_bps = 0.0

        metrics = PortfolioPerformanceMetrics(
            spec_id=spec.spec_id,
            name=spec.name,
            portfolio_type=spec.portfolio_type.value,
            factor_name=spec.factor_name.value if spec.factor_name else None,
            frequency=spec.frequency.value,
            round_trip_cost_bps=spec.round_trip_cost_bps,
            start_date=str(eval_dates[0]),
            end_date=str(dates[eval_start_idx + len(eval_dates)]),
            total_sessions=n_sessions,
            initial_equity=self.initial_capital,
            final_equity=round(equity, 2),
            total_gross_return_pct=round(total_gross_return_pct, 4),
            total_net_return_pct=round(total_net_return_pct, 4),
            annualized_net_return_pct=round(ann_net_return_pct, 4),
            annualized_volatility_pct=round(ann_vol_pct, 4),
            sharpe_ratio=round(sharpe, 4),
            sortino_ratio=round(sortino, 4),
            calmar_ratio=round(calmar, 4),
            max_drawdown_pct=round(max_dd_pct, 4),
            positive_sessions=pos_sessions,
            win_rate_pct=round(win_rate, 2),
            gain_to_pain_ratio=round(gain_to_pain, 4),
            total_turnover_pct=round(total_turnover * 100.0, 2),
            total_friction_cost=round(total_friction, 2),
            break_even_friction_bps=round(be_bps, 2),
            alpha_vs_cash_pct=round(total_net_return_pct - 0.0, 4),
            alpha_vs_ew_pct=0.0,  # updated later when benchmarks are ready
        )

        return metrics, daily_snapshots


def generate_phase14_experiment_matrix() -> list[PortfolioExperimentSpec]:
    """Build the comprehensive Phase 14 research experiment matrix.

    Covers:
    - 5 factors: MOM_5D, MOM_10D, TREND_EMA, VOL_PENALTY, COMPOSITE
    - 3 frequencies: 1D, 5D, 10D
    - 2 architectures: Long-Only (Top 3), Long-Short (Top 2 Long, Bottom 2 Short)
    - 2 reference benchmarks: Cash, Equal-Weight
    """
    matrix: list[PortfolioExperimentSpec] = []

    # Benchmarks
    matrix.append(
        PortfolioExperimentSpec(
            spec_id="BENCHMARK_CASH",
            name="No-Trade Cash Reference",
            factor_name=None,
            frequency=RebalanceFrequency.DAILY,
            top_k=0,
            portfolio_type=PortfolioType.BENCHMARK_CASH,
            round_trip_cost_bps=0.0,
        )
    )
    matrix.append(
        PortfolioExperimentSpec(
            spec_id="BENCHMARK_EW",
            name="Equal-Weight 10 Stocks Reference",
            factor_name=None,
            frequency=RebalanceFrequency.DAILY,
            top_k=10,
            portfolio_type=PortfolioType.BENCHMARK_EW,
            round_trip_cost_bps=0.0,
        )
    )

    factors = [
        FactorName.MOM_5D,
        FactorName.MOM_10D,
        FactorName.TREND_EMA,
        FactorName.VOL_PENALTY,
        FactorName.COMPOSITE,
    ]
    frequencies = [
        RebalanceFrequency.DAILY,
        RebalanceFrequency.WEEKLY,
        RebalanceFrequency.BI_WEEKLY,
    ]

    # Long-Only Top 3
    for f in factors:
        for freq in frequencies:
            spec_id = f"LO_{f.value}_{freq.value}"
            matrix.append(
                PortfolioExperimentSpec(
                    spec_id=spec_id,
                    name=f"Long-Only {f.value} ({freq.value})",
                    factor_name=f,
                    frequency=freq,
                    top_k=3,
                    portfolio_type=PortfolioType.LONG_ONLY,
                    round_trip_cost_bps=30.0,
                )
            )

    # Long-Short Market Neutral (Top 2 Long, Bottom 2 Short)
    for f in factors:
        for freq in frequencies:
            spec_id = f"LS_{f.value}_{freq.value}"
            matrix.append(
                PortfolioExperimentSpec(
                    spec_id=spec_id,
                    name=f"Long-Short {f.value} ({freq.value})",
                    factor_name=f,
                    frequency=freq,
                    top_k=4,
                    portfolio_type=PortfolioType.LONG_SHORT,
                    round_trip_cost_bps=30.0,
                )
            )

    return matrix
