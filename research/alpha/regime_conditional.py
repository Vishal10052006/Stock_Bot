"""Phase 12 — Regime-Conditional Alpha Research Engine.

Investigates whether conditioning existing price-structure and breakout signals
on a causal market-regime classification improves out-of-sample performance
after transaction costs.

Strict research constraints:
- Causal: Decisions consume only completed information available at the decision timestamp.
- No future returns, target labels, or final session statistics used for classification.
- Fail-closed: Missing, NaN, or insufficient warm-up data defaults to UNKNOWN (NO_TRADE).
- Frozen baseline preserved: baseline_trend_v1 is unchanged.
- Purely offline simulation: zero real-money broker orders. LIVE_LOCKED=True enforced.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd

from backtesting.costs import CostConfig, TransactionCostModel
from backtesting.fills import FillConfig, FillModel
from market.regime.models import MarketRegime
from trading.strategy.models import BaselineStrategyConfig, StrategyDirection


class CausalTrendRegime(str, Enum):
    """Causal trend strength classification."""
    STRONG_BULL = "STRONG_BULL"
    STRONG_BEAR = "STRONG_BEAR"
    WEAK_OR_CHOP = "WEAK_OR_CHOP"
    UNKNOWN = "UNKNOWN"


class CausalVolatilityRegime(str, Enum):
    """Causal volatility expansion classification."""
    EXPANSION = "EXPANSION"
    COMPRESSION = "COMPRESSION"
    EXHAUSTION = "EXHAUSTION"
    UNKNOWN = "UNKNOWN"


class CausalHeadroomRegime(str, Enum):
    """Causal price-structure headroom classification."""
    ADEQUATE_HEADROOM = "ADEQUATE_HEADROOM"
    CONSTRAINED_HEADROOM = "CONSTRAINED_HEADROOM"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True, slots=True)
class ExperimentSpec:
    """Specification of one regime-conditional research experiment."""
    config_id: str
    name: str
    description: str
    hypothesis: str
    requires_macro_regime: bool = False
    trend_filter_enabled: bool = False
    volatility_filter_enabled: bool = False
    headroom_filter_enabled: bool = False
    is_benchmark: bool = False
    minimum_rvol: float = 1.0
    minimum_regime_probability: float = 0.50
    headroom_threshold_pct: float = 0.50
    vol_min_realized: float = 0.0016
    vol_max_realized: float = 0.0060

    @property
    def fingerprint(self) -> str:
        s = f"{self.config_id}:{self.name}:{self.requires_macro_regime}:{self.trend_filter_enabled}:{self.volatility_filter_enabled}:{self.headroom_filter_enabled}:{self.minimum_rvol}:{self.minimum_regime_probability}:{self.headroom_threshold_pct}:{self.vol_min_realized}:{self.vol_max_realized}"
        return hashlib.sha256(s.encode("utf-8")).hexdigest()[:16]


# Standard 7-Configuration Experiment Matrix
EXPERIMENT_MATRIX: tuple[ExperimentSpec, ...] = (
    ExperimentSpec(
        config_id="config_1_frozen_baseline",
        name="1. Frozen Baseline (baseline_trend_v1)",
        description="Frozen baseline strategy requiring Phase 6 macro TREND_UP/DOWN and RVOL/structure.",
        hypothesis="Macro regime filtering (Phase 6 detector) is necessary to eliminate adverse trades.",
        requires_macro_regime=True,
    ),
    ExperimentSpec(
        config_id="config_2_unconditional_breakout",
        name="2. Unconditional Breakout (No Regime Filter)",
        description="Price structure (HH/HL or LL/LH) + VWAP + volume breakout without any regime filter.",
        hypothesis="Breakout structure has positive alpha unconditionally without macro regime dependencies.",
    ),
    ExperimentSpec(
        config_id="config_3_trend_strength",
        name="3. Breakout + Causal Trend Strength",
        description="Breakout signal filtered by causal EMA alignment and market trend confirmation.",
        hypothesis="Filtering breakouts by causal trend momentum reduces false breakouts during choppy markets.",
        trend_filter_enabled=True,
    ),
    ExperimentSpec(
        config_id="config_4_volatility_expansion",
        name="4. Breakout + Causal Volatility Expansion",
        description="Breakout signal filtered by realized volatility expansion relative to historical baseline.",
        hypothesis="Breakout follow-through requires expanding volatility, while volatility compression causes whipsaws.",
        volatility_filter_enabled=True,
    ),
    ExperimentSpec(
        config_id="config_5_resistance_headroom",
        name="5. Breakout + Resistance Headroom",
        description="Breakout signal filtered by distance to key resistance (Long) or support (Short).",
        hypothesis="Breakouts immediately below major resistance face unfavorable risk/reward due to immediate supply.",
        headroom_filter_enabled=True,
    ),
    ExperimentSpec(
        config_id="config_6_combined_filters",
        name="6. Combined (Trend + Vol + Headroom)",
        description="Breakout signal requiring simultaneous Trend Strength, Volatility Expansion, and Headroom.",
        hypothesis="Combining multiple orthogonal causal regime filters compounds alpha and minimizes false signals.",
        trend_filter_enabled=True,
        volatility_filter_enabled=True,
        headroom_filter_enabled=True,
    ),
    ExperimentSpec(
        config_id="config_7_no_trade_reference",
        name="7. No-Trade Reference Benchmark",
        description="Reference baseline where zero trades are taken (0 P&L, 0 turnover, 0 friction).",
        hypothesis="In negative-drift or high-friction environments, cash/no-trade outperforms active strategies.",
        is_benchmark=True,
    ),
)


@dataclass(frozen=True, slots=True)
class TradingEconomicsResult:
    """Position-level economic and trading performance metrics."""
    config_id: str
    config_name: str
    fingerprint: str
    total_candidates_evaluated: int
    long_signals_count: int
    short_signals_count: int
    no_trade_count: int
    completed_trades: int
    winning_trades: int
    losing_trades: int
    win_rate: float
    gross_pnl_bps: float
    slippage_bps: float
    fees_bps: float
    net_pnl_bps: float
    expectancy_bps: float
    profit_factor: float | None
    max_drawdown_bps: float
    holding_bars_mean: float
    per_session_net_bps: dict[str, float]
    cost_sensitivity: dict[str, float]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class RegimeAlphaResearchEngine:
    """Causal evaluation engine for regime-conditional trading strategies."""

    def __init__(
        self,
        *,
        slippage_bps_per_side: float = 5.0,
        fee_bps_per_side: float = 2.0,
        horizon_bars: int = 12,
    ) -> None:
        self.slippage_bps_per_side = slippage_bps_per_side
        self.fee_bps_per_side = fee_bps_per_side
        self.round_trip_cost_bps = 2 * (slippage_bps_per_side + fee_bps_per_side)
        self.horizon_bars = horizon_bars

    @staticmethod
    def classify_trend_regime(
        ema_9_20_dist: float,
        price_ema_20_dist: float,
        market_return_12: float,
    ) -> CausalTrendRegime:
        """Classify trend strength causally.
        
        Lookback: 20-50 bars.
        Missing data: fail-closed to UNKNOWN.
        """
        if (
            pd.isna(ema_9_20_dist)
            or pd.isna(price_ema_20_dist)
            or pd.isna(market_return_12)
            or not np.isfinite(ema_9_20_dist)
            or not np.isfinite(price_ema_20_dist)
            or not np.isfinite(market_return_12)
        ):
            return CausalTrendRegime.UNKNOWN

        if ema_9_20_dist > 0.0 and price_ema_20_dist > 0.0 and market_return_12 >= 0.0:
            return CausalTrendRegime.STRONG_BULL
        elif ema_9_20_dist < 0.0 and price_ema_20_dist < 0.0 and market_return_12 <= 0.0:
            return CausalTrendRegime.STRONG_BEAR
        return CausalTrendRegime.WEAK_OR_CHOP

    @staticmethod
    def classify_volatility_regime(
        realized_vol_20: float,
        min_threshold: float = 0.0016,
        max_threshold: float = 0.0060,
    ) -> CausalVolatilityRegime:
        """Classify volatility expansion causally.
        
        Lookback: 20 bars.
        Missing data: fail-closed to UNKNOWN.
        """
        if pd.isna(realized_vol_20) or not np.isfinite(realized_vol_20):
            return CausalVolatilityRegime.UNKNOWN

        if realized_vol_20 > max_threshold:
            return CausalVolatilityRegime.EXHAUSTION
        elif realized_vol_20 >= min_threshold:
            return CausalVolatilityRegime.EXPANSION
        return CausalVolatilityRegime.COMPRESSION

    @staticmethod
    def classify_headroom_regime(
        distance_pct: float,
        min_headroom_pct: float = 0.50,
    ) -> CausalHeadroomRegime:
        """Classify resistance/support headroom causally.
        
        Lookback: 20 bars.
        Missing data: fail-closed to UNKNOWN.
        """
        if pd.isna(distance_pct) or not np.isfinite(distance_pct):
            return CausalHeadroomRegime.UNKNOWN

        # Adequate if distance is at least threshold, or if price already cleared the level (<= 0)
        if distance_pct >= min_headroom_pct or distance_pct <= 0.0:
            return CausalHeadroomRegime.ADEQUATE_HEADROOM
        return CausalHeadroomRegime.CONSTRAINED_HEADROOM

    def evaluate_row_signal(
        self,
        row: pd.Series,
        spec: ExperimentSpec,
    ) -> StrategyDirection:
        """Evaluate one decision row under the specified experiment policy causally."""
        if spec.is_benchmark:
            return StrategyDirection.NO_TRADE

        # Extract features
        vwap_dist = row.get("vwap_distance_pct")
        rvol = row.get("rvol_20")
        hh = row.get("higher_high")
        hl = row.get("higher_low")
        ll = row.get("lower_low")
        lh = row.get("lower_high")

        # Fail-closed validation
        if (
            pd.isna(vwap_dist)
            or pd.isna(rvol)
            or pd.isna(hh)
            or pd.isna(hl)
            or pd.isna(ll)
            or pd.isna(lh)
            or not np.isfinite(float(vwap_dist))
            or not np.isfinite(float(rvol))
        ):
            return StrategyDirection.NO_TRADE

        vwap_dist = float(vwap_dist)
        rvol = float(rvol)
        hh = bool(hh)
        hl = bool(hl)
        ll = bool(ll)
        lh = bool(lh)

        # Base breakout checks
        long_candidate = (vwap_dist > 0.0) and (rvol >= spec.minimum_rvol) and hh and hl
        short_candidate = (vwap_dist < 0.0) and (rvol >= spec.minimum_rvol) and ll and lh

        if not long_candidate and not short_candidate:
            return StrategyDirection.NO_TRADE

        # Config 1: Macro Regime Filter
        if spec.requires_macro_regime:
            regime = str(row.get("regime", "UNKNOWN"))
            prob = float(row.get("regime_probability", 0.0))
            if pd.isna(prob) or prob < spec.minimum_regime_probability:
                return StrategyDirection.NO_TRADE
            if long_candidate and regime == MarketRegime.TREND_UP.value:
                return StrategyDirection.LONG
            elif short_candidate and regime == MarketRegime.TREND_DOWN.value:
                return StrategyDirection.SHORT
            return StrategyDirection.NO_TRADE

        # Config 3: Trend Strength Filter
        if spec.trend_filter_enabled:
            trend_regime = self.classify_trend_regime(
                ema_9_20_dist=float(row.get("ema_9_20_distance_pct", np.nan)),
                price_ema_20_dist=float(row.get("price_ema_20_distance_pct", np.nan)),
                market_return_12=float(row.get("market_return_12", np.nan)),
            )
            if trend_regime is CausalTrendRegime.UNKNOWN:
                return StrategyDirection.NO_TRADE
            if long_candidate and trend_regime is not CausalTrendRegime.STRONG_BULL:
                long_candidate = False
            if short_candidate and trend_regime is not CausalTrendRegime.STRONG_BEAR:
                short_candidate = False

        # Config 4: Volatility Expansion Filter
        if spec.volatility_filter_enabled:
            vol_regime = self.classify_volatility_regime(
                realized_vol_20=float(row.get("realized_volatility_20", np.nan)),
                min_threshold=spec.vol_min_realized,
                max_threshold=spec.vol_max_realized,
            )
            if vol_regime is not CausalVolatilityRegime.EXPANSION:
                return StrategyDirection.NO_TRADE

        # Config 5: Resistance / Support Headroom Filter
        if spec.headroom_filter_enabled:
            if long_candidate:
                headroom_l = self.classify_headroom_regime(
                    distance_pct=float(row.get("distance_to_resistance_pct", np.nan)),
                    min_headroom_pct=spec.headroom_threshold_pct,
                )
                if headroom_l is not CausalHeadroomRegime.ADEQUATE_HEADROOM:
                    long_candidate = False
            if short_candidate:
                headroom_s = self.classify_headroom_regime(
                    distance_pct=float(row.get("distance_to_support_pct", np.nan)),
                    min_headroom_pct=spec.headroom_threshold_pct,
                )
                if headroom_s is not CausalHeadroomRegime.ADEQUATE_HEADROOM:
                    short_candidate = False

        if long_candidate:
            return StrategyDirection.LONG
        elif short_candidate:
            return StrategyDirection.SHORT
        return StrategyDirection.NO_TRADE

    def evaluate_experiment(
        self,
        df: pd.DataFrame,
        spec: ExperimentSpec,
    ) -> TradingEconomicsResult:
        """Evaluate a complete dataset under one experiment specification."""
        n_total = len(df)
        if spec.is_benchmark or n_total == 0:
            return TradingEconomicsResult(
                config_id=spec.config_id,
                config_name=spec.name,
                fingerprint=spec.fingerprint,
                total_candidates_evaluated=n_total,
                long_signals_count=0,
                short_signals_count=0,
                no_trade_count=n_total,
                completed_trades=0,
                winning_trades=0,
                losing_trades=0,
                win_rate=0.0,
                gross_pnl_bps=0.0,
                slippage_bps=0.0,
                fees_bps=0.0,
                net_pnl_bps=0.0,
                expectancy_bps=0.0,
                profit_factor=None,
                max_drawdown_bps=0.0,
                holding_bars_mean=0.0,
                per_session_net_bps={},
                cost_sensitivity={"round_trip_14bps": 0.0, "round_trip_20bps": 0.0, "round_trip_28bps": 0.0},
            )

        # Generate signals causally
        df_eval = df.reset_index(drop=True).copy()
        signals = [self.evaluate_row_signal(row, spec) for _, row in df_eval.iterrows()]
        df_eval["signal"] = [s.value for s in signals]

        long_mask = df_eval["signal"] == "LONG"
        short_mask = df_eval["signal"] == "SHORT"
        n_long = int(long_mask.sum())
        n_short = int(short_mask.sum())
        n_trades = n_long + n_short
        n_no_trade = n_total - n_trades

        if n_trades == 0:
            return TradingEconomicsResult(
                config_id=spec.config_id,
                config_name=spec.name,
                fingerprint=spec.fingerprint,
                total_candidates_evaluated=n_total,
                long_signals_count=0,
                short_signals_count=0,
                no_trade_count=n_no_trade,
                completed_trades=0,
                winning_trades=0,
                losing_trades=0,
                win_rate=0.0,
                gross_pnl_bps=0.0,
                slippage_bps=0.0,
                fees_bps=0.0,
                net_pnl_bps=0.0,
                expectancy_bps=0.0,
                profit_factor=None,
                max_drawdown_bps=0.0,
                holding_bars_mean=0.0,
                per_session_net_bps={},
                cost_sensitivity={"round_trip_14bps": 0.0, "round_trip_20bps": 0.0, "round_trip_28bps": 0.0},
            )

        # Forward return in bps: Long = future_return, Short = -future_return
        fwd_returns = df_eval["future_return"].to_numpy(dtype=float)
        trade_returns_bps = np.zeros(n_total, dtype=float)
        trade_returns_bps[long_mask] = fwd_returns[long_mask] * 10_000.0
        trade_returns_bps[short_mask] = -fwd_returns[short_mask] * 10_000.0

        trade_indices = np.where(long_mask | short_mask)[0]
        trade_gross_bps = trade_returns_bps[trade_indices]

        # Calculate transaction costs
        slip_bps = 2.0 * self.slippage_bps_per_side
        fee_bps = 2.0 * self.fee_bps_per_side
        total_friction_bps = slip_bps + fee_bps

        trade_net_bps = trade_gross_bps - total_friction_bps
        wins = int((trade_net_bps > 0.0).sum())
        losses = int((trade_net_bps <= 0.0).sum())
        win_rate = float(wins / n_trades)

        gross_sum_bps = float(trade_gross_bps.sum())
        net_sum_bps = float(trade_net_bps.sum())
        slippage_sum_bps = float(n_trades * slip_bps)
        fees_sum_bps = float(n_trades * fee_bps)
        expectancy_bps = float(trade_net_bps.mean())

        # Profit factor
        gross_wins = trade_gross_bps[trade_gross_bps > 0.0].sum()
        gross_losses = abs(trade_gross_bps[trade_gross_bps < 0.0].sum())
        profit_factor = float(gross_wins / gross_losses) if gross_losses > 0 else (float("inf") if gross_wins > 0 else 0.0)

        # Max drawdown in basis points along cumulative trade sequence
        cum_net = np.cumsum(trade_net_bps)
        peak = np.maximum.accumulate(cum_net)
        drawdowns = peak - cum_net
        max_dd_bps = float(drawdowns.max()) if len(drawdowns) > 0 else 0.0

        # Per-session breakdown
        df_eval["trade_net_bps"] = np.nan
        df_eval.loc[trade_indices, "trade_net_bps"] = trade_net_bps
        session_col = "as_of_date" if "as_of_date" in df_eval.columns else "session"
        per_session_net: dict[str, float] = {}
        for s_id, s_group in df_eval.groupby(session_col):
            s_trades = s_group["trade_net_bps"].dropna()
            per_session_net[str(s_id)] = float(s_trades.sum()) if len(s_trades) > 0 else 0.0

        # Cost sensitivity
        cost_sensitivity = {
            "round_trip_10bps": round(float((trade_gross_bps - 10.0).sum()), 2),
            "round_trip_14bps": round(net_sum_bps, 2),
            "round_trip_20bps": round(float((trade_gross_bps - 20.0).sum()), 2),
            "round_trip_28bps": round(float((trade_gross_bps - 28.0).sum()), 2),
        }

        return TradingEconomicsResult(
            config_id=spec.config_id,
            config_name=spec.name,
            fingerprint=spec.fingerprint,
            total_candidates_evaluated=n_total,
            long_signals_count=n_long,
            short_signals_count=n_short,
            no_trade_count=n_no_trade,
            completed_trades=n_trades,
            winning_trades=wins,
            losing_trades=losses,
            win_rate=round(win_rate, 4),
            gross_pnl_bps=round(gross_sum_bps, 2),
            slippage_bps=round(slippage_sum_bps, 2),
            fees_bps=round(fees_sum_bps, 2),
            net_pnl_bps=round(net_sum_bps, 2),
            expectancy_bps=round(expectancy_bps, 2),
            profit_factor=round(profit_factor, 4) if profit_factor is not None else None,
            max_drawdown_bps=round(max_dd_bps, 2),
            holding_bars_mean=float(self.horizon_bars),
            per_session_net_bps=per_session_net,
            cost_sensitivity=cost_sensitivity,
        )
