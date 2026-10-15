"""Phase 13 — Horizon Expansion & Cost-Aware Strategy Feasibility Research Engine.

Investigates whether longer-horizon (15m, 60m) trading setups produce better net
expectancy than the baseline 5m setup by generating larger gross price moves
that can overcome realistic execution frictions (14 bps round trip).

Key design features:
1. Causal Bar Aggregation: Constructs 15m and 60m candles strictly within
   exchange session boundaries (09:15 to 15:30 IST) without future lookahead.
2. Horizon Feasibility: Evaluates 5m (75 bars/session), 15m (25 bars/session),
   and 60m (6 full bars/session) with strict warm-up handling.
3. Cost-Aware Payoffs: Simulates asymmetric reward-to-risk brackets (1.5R, 2.0R, 2.5R)
   with conservative intrabar stop precedence and realistic transaction costs.
4. Chronological Portfolio Metrics: Computes chronological portfolio equity curves,
   true portfolio drawdown, gross-to-net cost decomposition, and break-even frictions.
5. Strict Invariance: LIVE_LOCKED=True, zero broker orders, offline simulation only.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from enum import Enum
import hashlib
import json
from pathlib import Path
from typing import Any, Mapping, Sequence
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from market.indicators.engine import IndicatorEngine
from market.indicators.structure import structure_flags
from market.indicators.volatility import atr
from market.indicators.volume import rvol
from trading.strategy.models import StrategyDirection


IST = ZoneInfo("Asia/Kolkata")
NSE_MARKET_OPEN = time(9, 15)
NSE_MARKET_CLOSE = time(15, 30)


class TimeframeHorizon(str, Enum):
    M5 = "5m"
    M15 = "15m"
    M60 = "60m"


class PayoffRatio(str, Enum):
    R1_5 = "1.5R"
    R2_0 = "2.0R"
    R2_5 = "2.5R"


@dataclass(frozen=True, slots=True)
class HorizonExperimentSpec:
    """Specification of one Phase 13 horizon & payoff experiment."""
    config_id: str
    name: str
    timeframe: TimeframeHorizon
    reward_risk_ratio: float
    max_holding_bars: int
    headroom_filter_enabled: bool = False
    is_benchmark: bool = False
    minimum_rvol: float = 1.0
    headroom_threshold_pct: float = 0.50
    slippage_bps_per_side: float = 5.0
    fee_bps_per_side: float = 2.0

    @property
    def round_trip_cost_bps(self) -> float:
        return 2.0 * (self.slippage_bps_per_side + self.fee_bps_per_side)

    @property
    def fingerprint(self) -> str:
        s = f"{self.config_id}:{self.timeframe.value}:{self.reward_risk_ratio}:{self.max_holding_bars}:{self.headroom_filter_enabled}:{self.minimum_rvol}:{self.headroom_threshold_pct}:{self.round_trip_cost_bps}"
        return hashlib.sha256(s.encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True, slots=True)
class SimulatedTrade:
    """Record of one completed simulated trade with full auditability."""
    entry_timestamp: pd.Timestamp
    exit_timestamp: pd.Timestamp
    symbol: str
    direction: StrategyDirection
    timeframe: str
    entry_price: float
    exit_price: float
    stop_price: float
    target_price: float
    gross_return_pct: float
    slippage_cost_pct: float
    fee_cost_pct: float
    net_return_pct: float
    holding_bars: int
    exit_reason: str
    session_date: date

    @property
    def gross_bps(self) -> float:
        return self.gross_return_pct * 10_000.0

    @property
    def net_bps(self) -> float:
        return self.net_return_pct * 10_000.0

    @property
    def is_win(self) -> bool:
        return self.net_return_pct > 0.0


@dataclass(frozen=True, slots=True)
class HorizonEvaluationMetrics:
    """Comprehensive performance and economics metrics for one experiment."""
    config_id: str
    config_name: str
    timeframe: str
    reward_risk_ratio: float
    fingerprint: str
    eligible_signals: int
    executed_trades: int
    independent_sessions: int
    symbols_traded: int
    winning_trades: int
    losing_trades: int
    win_rate: float
    gross_pnl_bps: float
    total_slippage_bps: float
    total_fees_bps: float
    net_pnl_bps: float
    gross_expectancy_bps: float
    net_expectancy_bps: float
    average_win_bps: float
    average_loss_bps: float
    profit_factor: float | None
    max_portfolio_drawdown_bps: float
    average_holding_bars: float
    average_holding_minutes: float
    break_even_cost_bps: float
    per_session_net_bps: dict[str, float]
    cost_sensitivity: dict[str, float]
    rupee_pnl_on_100k: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class CausalBarAggregator:
    """Causally resamples 5-minute candles into 15-minute and 60-minute session-bound bars."""

    @staticmethod
    def aggregate_candles(
        df_5m: pd.DataFrame,
        timeframe: TimeframeHorizon,
    ) -> pd.DataFrame:
        """Aggregate 5-minute OHLCV candles strictly within exchange sessions.
        
        Session boundaries: 09:15 to 15:30 IST.
        - 5m: 75 bars per regular session.
        - 15m: 25 bars per regular session (3 x 5m).
        - 60m: 6 complete bars per regular session (12 x 5m: 09:15-10:15 .. 14:15-15:15).
        """
        if df_5m.empty:
            return df_5m.copy()

        df = df_5m.copy()
        df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
        df["ts_ist"] = df["timestamp"].dt.tz_convert(IST)
        df["session_date"] = df["ts_ist"].dt.date

        if timeframe == TimeframeHorizon.M5:
            # 5m is identity with sorting and validation
            return df.sort_values(["symbol", "timestamp"], kind="stable").reset_index(drop=True)

        frames: list[pd.DataFrame] = []
        for symbol, group in df.groupby("symbol", sort=True):
            ordered = group.sort_values("timestamp", kind="stable").reset_index(drop=True)
            minute_of_session = (
                ordered["ts_ist"].dt.hour * 60
                + ordered["ts_ist"].dt.minute
                - (9 * 60 + 15)
            )

            if timeframe == TimeframeHorizon.M15:
                # 15m bar index: 0..24
                ordered["bar_idx"] = minute_of_session // 15
                agg = ordered.groupby(["session_date", "bar_idx"], sort=True).agg({
                    "timestamp": "first",
                    "open": "first",
                    "high": "max",
                    "low": "min",
                    "close": "last",
                    "volume": "sum",
                }).reset_index(drop=True)
                agg["symbol"] = symbol
                frames.append(agg)

            elif timeframe == TimeframeHorizon.M60:
                # 60m bar index: 0..5 (09:15 to 15:15). Incomplete tail (15:15-15:30) excluded for full 60m integrity.
                ordered["bar_idx"] = minute_of_session // 60
                valid_60m = ordered[ordered["bar_idx"] < 6].copy()
                agg = valid_60m.groupby(["session_date", "bar_idx"], sort=True).agg({
                    "timestamp": "first",
                    "open": "first",
                    "high": "max",
                    "low": "min",
                    "close": "last",
                    "volume": "sum",
                }).reset_index(drop=True)
                agg["symbol"] = symbol
                frames.append(agg)

        result = pd.concat(frames, ignore_index=True)
        return result.sort_values(["symbol", "timestamp"], kind="stable").reset_index(drop=True)


class HorizonFeaturePipeline:
    """Computes technical and price structure features causally on any timeframe."""

    def __init__(self) -> None:
        self.indicator_engine = IndicatorEngine()

    def process_symbol_candles(self, candles: pd.DataFrame) -> pd.DataFrame:
        """Compute EMA, VWAP, RVOL, ATR, and structural levels causally."""
        if candles.empty:
            return candles.copy()

        df = candles.sort_values("timestamp", kind="stable").reset_index(drop=True)

        # 1. Base technical indicators from Phase 4 engine
        ind_df = self.indicator_engine.calculate(df)

        # 2. Extract key columns
        df["ema_9"] = ind_df["ema_9"]
        df["ema_20"] = ind_df["ema_20"]
        df["ema_50"] = ind_df["ema_50"]
        df["vwap"] = ind_df["vwap"]
        df["atr_14"] = ind_df["atr_14"]
        df["rvol_20"] = ind_df["rvol_20"]
        df["support_20"] = ind_df["support_20"]
        df["resistance_20"] = ind_df["resistance_20"]
        df["higher_high"] = ind_df["higher_high"]
        df["higher_low"] = ind_df["higher_low"]
        df["lower_low"] = ind_df["lower_low"]
        df["lower_high"] = ind_df["lower_high"]

        # 3. Distance metrics
        df["vwap_distance_pct"] = (df["close"] - df["vwap"]) / df["vwap"] * 100.0
        df["distance_to_resistance_pct"] = (df["resistance_20"] - df["close"]) / df["close"] * 100.0
        df["distance_to_support_pct"] = (df["close"] - df["support_20"]) / df["close"] * 100.0

        return df


class HorizonBracketSimulator:
    """Simulates causal trade lifecycle with bracket orders, holding horizons, and friction."""

    def __init__(
        self,
        *,
        slippage_bps_per_side: float = 5.0,
        fee_bps_per_side: float = 2.0,
    ) -> None:
        self.slippage_bps_per_side = slippage_bps_per_side
        self.fee_bps_per_side = fee_bps_per_side
        self.round_trip_cost_pct = 2.0 * (slippage_bps_per_side + fee_bps_per_side) / 10_000.0

    def evaluate_signals(
        self,
        features_df: pd.DataFrame,
        spec: HorizonExperimentSpec,
    ) -> list[SimulatedTrade]:
        """Causally evaluate signals and simulate forward bracket outcomes per symbol."""
        if spec.is_benchmark or features_df.empty:
            return []

        all_trades: list[SimulatedTrade] = []

        for symbol, group in features_df.groupby("symbol", sort=True):
            df = group.sort_values("timestamp", kind="stable").reset_index(drop=True)
            n_bars = len(df)
            active_trade_until_idx = -1

            for i in range(n_bars - 1):
                # Cannot open a new trade if an existing position is open for this symbol
                if i < active_trade_until_idx:
                    continue

                row = df.iloc[i]

                # Fail closed on missing features
                vwap_dist = row.get("vwap_distance_pct")
                rvol_val = row.get("rvol_20")
                atr_val = row.get("atr_14")
                close_price = row.get("close")
                hh = row.get("higher_high")
                hl = row.get("higher_low")
                ll = row.get("lower_low")
                lh = row.get("lower_high")

                if (
                    pd.isna(vwap_dist)
                    or pd.isna(rvol_val)
                    or pd.isna(atr_val)
                    or pd.isna(close_price)
                    or pd.isna(hh)
                    or pd.isna(hl)
                    or pd.isna(ll)
                    or pd.isna(lh)
                    or atr_val <= 0.0
                    or close_price <= 0.0
                ):
                    continue

                # Signal check
                long_signal = (vwap_dist > 0.0) and (rvol_val >= spec.minimum_rvol) and bool(hh) and bool(hl)
                short_signal = (vwap_dist < 0.0) and (rvol_val >= spec.minimum_rvol) and bool(ll) and bool(lh)

                # Headroom filter check
                if spec.headroom_filter_enabled:
                    dist_res = row.get("distance_to_resistance_pct")
                    dist_sup = row.get("distance_to_support_pct")
                    if long_signal:
                        if pd.isna(dist_res) or (dist_res > 0.0 and dist_res < spec.headroom_threshold_pct):
                            long_signal = False
                    if short_signal:
                        if pd.isna(dist_sup) or (dist_sup > 0.0 and dist_sup < spec.headroom_threshold_pct):
                            short_signal = False

                if not long_signal and not short_signal:
                    continue

                direction = StrategyDirection.LONG if long_signal else StrategyDirection.SHORT

                # Next bar fill (causal execution: enter at next candle's open)
                next_row = df.iloc[i + 1]
                entry_price = float(next_row["open"])
                entry_ts = pd.Timestamp(next_row["timestamp"])
                session_d = entry_ts.tz_convert(IST).date()

                # ATR-based bracket levels
                stop_dist = float(atr_val) * 1.5
                target_dist = stop_dist * spec.reward_risk_ratio

                if direction is StrategyDirection.LONG:
                    stop_price = entry_price - stop_dist
                    target_price = entry_price + target_dist
                else:
                    stop_price = entry_price + stop_dist
                    target_price = entry_price - target_dist

                # Walk forward through subsequent completed bars
                exit_price = entry_price
                exit_ts = entry_ts
                exit_reason = "HORIZON_EXPIRY"
                bars_held = 0

                max_fwd_idx = min(n_bars, i + 1 + spec.max_holding_bars)
                for fwd_idx in range(i + 1, max_fwd_idx):
                    bars_held += 1
                    bar = df.iloc[fwd_idx]
                    bar_high = float(bar["high"])
                    bar_low = float(bar["low"])
                    bar_close = float(bar["close"])
                    bar_ts = pd.Timestamp(bar["timestamp"])
                    bar_session = bar_ts.tz_convert(IST).date()

                    # Intraday square-off at session boundary
                    if bar_session != session_d:
                        exit_price = float(df.iloc[fwd_idx - 1]["close"])
                        exit_ts = pd.Timestamp(df.iloc[fwd_idx - 1]["timestamp"])
                        exit_reason = "SESSION_SQUARE_OFF"
                        break

                    # Bracket check with conservative stop precedence
                    if direction is StrategyDirection.LONG:
                        stop_hit = bar_low <= stop_price
                        target_hit = bar_high >= target_price

                        if stop_hit:
                            exit_price = stop_price
                            exit_ts = bar_ts
                            exit_reason = "STOP_LOSS"
                            break
                        elif target_hit:
                            exit_price = target_price
                            exit_ts = bar_ts
                            exit_reason = "TARGET_HIT"
                            break
                    else:
                        stop_hit = bar_high >= stop_price
                        target_hit = bar_low <= target_price

                        if stop_hit:
                            exit_price = stop_price
                            exit_ts = bar_ts
                            exit_reason = "STOP_LOSS"
                            break
                        elif target_hit:
                            exit_price = target_price
                            exit_ts = bar_ts
                            exit_reason = "TARGET_HIT"
                            break

                    # If reached final holding bar
                    if bars_held >= spec.max_holding_bars:
                        exit_price = bar_close
                        exit_ts = bar_ts
                        exit_reason = "HORIZON_EXPIRY"
                        break

                active_trade_until_idx = i + 1 + bars_held

                # Calculate returns and transaction costs
                if direction is StrategyDirection.LONG:
                    gross_ret = (exit_price - entry_price) / entry_price
                else:
                    gross_ret = (entry_price - exit_price) / entry_price

                slippage_pct = 2.0 * (self.slippage_bps_per_side / 10_000.0)
                fee_pct = 2.0 * (self.fee_bps_per_side / 10_000.0)
                net_ret = gross_ret - (slippage_pct + fee_pct)

                trade = SimulatedTrade(
                    entry_timestamp=entry_ts,
                    exit_timestamp=exit_ts,
                    symbol=symbol,
                    direction=direction,
                    timeframe=spec.timeframe.value,
                    entry_price=entry_price,
                    exit_price=exit_price,
                    stop_price=stop_price,
                    target_price=target_price,
                    gross_return_pct=gross_ret,
                    slippage_cost_pct=slippage_pct,
                    fee_cost_pct=fee_pct,
                    net_return_pct=net_ret,
                    holding_bars=bars_held,
                    exit_reason=exit_reason,
                    session_date=session_d,
                )
                all_trades.append(trade)

        # Sort all trades chronologically across the portfolio
        all_trades.sort(key=lambda t: t.entry_timestamp)
        return all_trades

    def compute_metrics(
        self,
        trades: list[SimulatedTrade],
        spec: HorizonExperimentSpec,
        total_signals: int,
    ) -> HorizonEvaluationMetrics:
        """Compute chronological portfolio equity metrics, drawdowns, and friction break-even."""
        n_trades = len(trades)
        if n_trades == 0:
            return HorizonEvaluationMetrics(
                config_id=spec.config_id,
                config_name=spec.name,
                timeframe=spec.timeframe.value,
                reward_risk_ratio=spec.reward_risk_ratio,
                fingerprint=spec.fingerprint,
                eligible_signals=total_signals,
                executed_trades=0,
                independent_sessions=0,
                symbols_traded=0,
                winning_trades=0,
                losing_trades=0,
                win_rate=0.0,
                gross_pnl_bps=0.0,
                total_slippage_bps=0.0,
                total_fees_bps=0.0,
                net_pnl_bps=0.0,
                gross_expectancy_bps=0.0,
                net_expectancy_bps=0.0,
                average_win_bps=0.0,
                average_loss_bps=0.0,
                profit_factor=None,
                max_portfolio_drawdown_bps=0.0,
                average_holding_bars=0.0,
                average_holding_minutes=0.0,
                break_even_cost_bps=0.0,
                per_session_net_bps={},
                cost_sensitivity={"10bps": 0.0, "14bps": 0.0, "20bps": 0.0, "28bps": 0.0},
                rupee_pnl_on_100k=0.0,
            )

        unique_sessions = {t.session_date for t in trades}
        unique_symbols = {t.symbol for t in trades}
        wins = [t for t in trades if t.is_win]
        losses = [t for t in trades if not t.is_win]
        win_rate = len(wins) / n_trades

        gross_bps_array = np.array([t.gross_bps for t in trades], dtype=float)
        net_bps_array = np.array([t.net_bps for t in trades], dtype=float)

        gross_pnl_bps = float(gross_bps_array.sum())
        net_pnl_bps = float(net_bps_array.sum())
        total_slippage_bps = float(sum(t.slippage_cost_pct * 10_000.0 for t in trades))
        total_fees_bps = float(sum(t.fee_cost_pct * 10_000.0 for t in trades))

        gross_exp_bps = float(gross_bps_array.mean())
        net_exp_bps = float(net_bps_array.mean())

        avg_win_bps = float(np.mean([t.net_bps for t in wins])) if wins else 0.0
        avg_loss_bps = float(np.mean([t.net_bps for t in losses])) if losses else 0.0

        gross_wins = gross_bps_array[gross_bps_array > 0.0].sum()
        gross_losses = abs(gross_bps_array[gross_bps_array < 0.0].sum())
        profit_factor = float(gross_wins / gross_losses) if gross_losses > 0 else (float("inf") if gross_wins > 0 else 0.0)

        # Chronological portfolio equity curve & drawdown
        cum_net_bps = np.cumsum(net_bps_array)
        running_peak = np.maximum.accumulate(cum_net_bps)
        drawdowns_bps = running_peak - cum_net_bps
        max_dd_bps = float(drawdowns_bps.max()) if len(drawdowns_bps) > 0 else 0.0

        avg_bars = float(np.mean([t.holding_bars for t in trades]))
        minutes_per_bar = 5 if spec.timeframe == TimeframeHorizon.M5 else (15 if spec.timeframe == TimeframeHorizon.M15 else 60)
        avg_minutes = avg_bars * minutes_per_bar

        # Break-even cost: the round-trip friction at which net expectancy becomes 0
        break_even_cost_bps = gross_exp_bps

        # Per-session breakdown
        per_session_net: dict[str, float] = {}
        for sess in sorted(unique_sessions):
            sess_trades = [t for t in trades if t.session_date == sess]
            per_session_net[sess.isoformat()] = round(float(sum(t.net_bps for t in sess_trades)), 2)

        # Cost sensitivity
        cost_sensitivity = {
            "10bps": round(float(sum(t.gross_bps - 10.0 for t in trades)), 2),
            "14bps": round(net_pnl_bps, 2),
            "20bps": round(float(sum(t.gross_bps - 20.0 for t in trades)), 2),
            "28bps": round(float(sum(t.gross_bps - 28.0 for t in trades)), 2),
        }

        # Rupee PnL on standard ₹100k equity allocation assuming 1 unit of capital per trade
        rupee_pnl_100k = round(float(sum(t.net_return_pct * 100_000.0 for t in trades)), 2)

        return HorizonEvaluationMetrics(
            config_id=spec.config_id,
            config_name=spec.name,
            timeframe=spec.timeframe.value,
            reward_risk_ratio=spec.reward_risk_ratio,
            fingerprint=spec.fingerprint,
            eligible_signals=total_signals,
            executed_trades=n_trades,
            independent_sessions=len(unique_sessions),
            symbols_traded=len(unique_symbols),
            winning_trades=len(wins),
            losing_trades=len(losses),
            win_rate=round(win_rate, 4),
            gross_pnl_bps=round(gross_pnl_bps, 2),
            total_slippage_bps=round(total_slippage_bps, 2),
            total_fees_bps=round(total_fees_bps, 2),
            net_pnl_bps=round(net_pnl_bps, 2),
            gross_expectancy_bps=round(gross_exp_bps, 2),
            net_expectancy_bps=round(net_exp_bps, 2),
            average_win_bps=round(avg_win_bps, 2),
            average_loss_bps=round(avg_loss_bps, 2),
            profit_factor=round(profit_factor, 4) if profit_factor is not None else None,
            max_portfolio_drawdown_bps=round(max_dd_bps, 2),
            average_holding_bars=round(avg_bars, 2),
            average_holding_minutes=round(avg_minutes, 1),
            break_even_cost_bps=round(break_even_cost_bps, 2),
            per_session_net_bps=per_session_net,
            cost_sensitivity=cost_sensitivity,
            rupee_pnl_on_100k=rupee_pnl_100k,
        )


# Predeclared Phase 13 Orthogonal Experiment Matrix
PHASE13_EXPERIMENT_MATRIX: tuple[HorizonExperimentSpec, ...] = (
    # Horizon 1: 5-Minute Baseline Reference (Max holding: 12 bars = 60 mins)
    HorizonExperimentSpec(
        config_id="exp_5m_1_5r_baseline",
        name="1. 5m Baseline (1.5R Payoff)",
        timeframe=TimeframeHorizon.M5,
        reward_risk_ratio=1.5,
        max_holding_bars=12,
    ),
    HorizonExperimentSpec(
        config_id="exp_5m_2_0r",
        name="2. 5m Asymmetric (2.0R Payoff)",
        timeframe=TimeframeHorizon.M5,
        reward_risk_ratio=2.0,
        max_holding_bars=12,
    ),
    HorizonExperimentSpec(
        config_id="exp_5m_2_5r",
        name="3. 5m Asymmetric (2.5R Payoff)",
        timeframe=TimeframeHorizon.M5,
        reward_risk_ratio=2.5,
        max_holding_bars=12,
    ),

    # Horizon 2: 15-Minute Expanded (Max holding: 8 bars = 120 mins)
    HorizonExperimentSpec(
        config_id="exp_15m_1_5r",
        name="4. 15m Horizon (1.5R Payoff)",
        timeframe=TimeframeHorizon.M15,
        reward_risk_ratio=1.5,
        max_holding_bars=8,
    ),
    HorizonExperimentSpec(
        config_id="exp_15m_2_0r",
        name="5. 15m Horizon (2.0R Payoff)",
        timeframe=TimeframeHorizon.M15,
        reward_risk_ratio=2.0,
        max_holding_bars=8,
    ),
    HorizonExperimentSpec(
        config_id="exp_15m_2_5r",
        name="6. 15m Horizon (2.5R Payoff)",
        timeframe=TimeframeHorizon.M15,
        reward_risk_ratio=2.5,
        max_holding_bars=8,
    ),

    # Horizon 3: 60-Minute Expanded (Max holding: 4 bars = 240 mins)
    HorizonExperimentSpec(
        config_id="exp_60m_1_5r",
        name="7. 60m Horizon (1.5R Payoff)",
        timeframe=TimeframeHorizon.M60,
        reward_risk_ratio=1.5,
        max_holding_bars=4,
    ),
    HorizonExperimentSpec(
        config_id="exp_60m_2_0r",
        name="8. 60m Horizon (2.0R Payoff)",
        timeframe=TimeframeHorizon.M60,
        reward_risk_ratio=2.0,
        max_holding_bars=4,
    ),
    HorizonExperimentSpec(
        config_id="exp_60m_2_5r",
        name="9. 60m Horizon (2.5R Payoff)",
        timeframe=TimeframeHorizon.M60,
        reward_risk_ratio=2.5,
        max_holding_bars=4,
    ),

    # Structural Headroom Conditioning on Optimal Horizon (60m + 2.5R + Headroom)
    HorizonExperimentSpec(
        config_id="exp_60m_2_5r_headroom",
        name="10. 60m Horizon (2.5R + Resistance Headroom)",
        timeframe=TimeframeHorizon.M60,
        reward_risk_ratio=2.5,
        max_holding_bars=4,
        headroom_filter_enabled=True,
    ),

    # Benchmark: Cash / No-Trade
    HorizonExperimentSpec(
        config_id="exp_no_trade_benchmark",
        name="11. No-Trade Reference Benchmark",
        timeframe=TimeframeHorizon.M5,
        reward_risk_ratio=1.5,
        max_holding_bars=0,
        is_benchmark=True,
    ),
)
