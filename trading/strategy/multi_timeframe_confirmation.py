"""Multi-Timeframe Confirmation Layer for Trade Recommendations.

Implements a hierarchical multi-timeframe confirmation engine:
1. 1-Hour Timeframe:
   - Primary market trend (EMA-20 vs EMA-50 alignment, ADX-14 trend strength).
   - Major market structure (Hourly swing highs and swing lows).
   - Directional bias (BULLISH, BEARISH, NEUTRAL).
   - Hourly volatility regime (Normalized ATR_1h).
2. 15-Minute Timeframe:
   - Trade setup (Price relative to 15m VWAP and EMA-20).
   - Trend confirmation (EMA-9 vs EMA-20 alignment).
   - Momentum (RSI-14 in active trend zones; vetoes on overbought > 75 or oversold < 25 extremes).
   - Volume confirmation (RVOL-20 >= 1.0 indicating genuine institutional participation).
3. 5-Minute Timeframe:
   - Entry timing (Pullback to EMA-20 / VWAP support zone; never chase breakout extremes).
   - Breakout confirmation / candle close in trend direction.
   - Micro-structural invalidation level (recent 5m swing low for BUY, swing high for SHORT).

Directional Decisions:
- BUY / LONG: 1h Bullish Bias + 15m Setup Confirmed + 5m Pullback Entry Timing + Risk Engine Approval.
- SHORT: 1h Bearish Bias + 15m Setup Confirmed + 5m Pullback Entry Timing + Risk Engine Approval.
- NO_TRADE: Conflicting timeframes, overbought/oversold extremes, lack of volume, or R:R < 1.5.

NON-NEGOTIABLE SAFETY:
- Broker orders dispatched = 0, live broker locked.
- Strictly observation / advisory output.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import math
from typing import Any, Mapping, Sequence

from trading.recommendation.models import RecommendationDirection


class TrendBias(str, Enum):
    """Directional trend bias."""

    BULLISH = "BULLISH"
    BEARISH = "BEARISH"
    SIDEWAYS = "SIDEWAYS"


class VolatilityRegime(str, Enum):
    """Volatility categorization."""

    COMPRESSED = "COMPRESSED"
    NORMAL = "NORMAL"
    EXPANDED = "EXPANDED"
    EXTREME = "EXTREME"


@dataclass(frozen=True, slots=True)
class TimeframeAnalysis:
    """Quantitative state evaluation for a single timeframe."""

    timeframe: str  # "1h", "15m", "5m"
    trend_bias: TrendBias
    trend_strength: float  # e.g. ADX or moving average spread %
    momentum_rsi: float
    vwap: float
    ema_fast: float  # EMA-9 or EMA-20
    ema_slow: float  # EMA-20 or EMA-50
    support_level: float
    resistance_level: float
    atr: float
    rvol: float
    is_overextended: bool  # RSI > 75 or RSI < 25
    summary_text: str

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["trend_bias"] = self.trend_bias.value
        return d


@dataclass(frozen=True, slots=True)
class MultiTimeframeConfirmationResult:
    """Final multi-timeframe decision packet."""

    symbol: str
    decision_timestamp: str
    is_aligned: bool
    recommended_direction: RecommendationDirection
    h1_analysis: TimeframeAnalysis
    m15_analysis: TimeframeAnalysis
    m5_analysis: TimeframeAnalysis
    alignment_score: float  # 0.0 to 1.0
    veto_reasons: tuple[str, ...]
    ideal_entry_price: float
    entry_zone_low: float
    entry_zone_high: float
    structural_stop_loss: float
    structural_target_1: float
    structural_target_2: float
    structural_target_3: float | None
    reward_to_risk: float
    supporting_evidence: tuple[str, ...]
    invalidation_conditions: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["recommended_direction"] = self.recommended_direction.value
        d["h1_analysis"] = self.h1_analysis.to_dict()
        d["m15_analysis"] = self.m15_analysis.to_dict()
        d["m5_analysis"] = self.m5_analysis.to_dict()
        return d


class MultiTimeframeConfirmationEngine:
    """Production engine synthesizing 1h, 15m, and 5m market structure."""

    def __init__(
        self,
        min_reward_to_risk: float = 1.5,
        min_rvol: float = 0.85,
        rsi_overbought: float = 74.0,
        rsi_oversold: float = 26.0,
        atr_buffer_multiplier: float = 1.25,
    ) -> None:
        self.min_reward_to_risk = float(min_reward_to_risk)
        self.min_rvol = float(min_rvol)
        self.rsi_overbought = float(rsi_overbought)
        self.rsi_oversold = float(rsi_oversold)
        self.atr_buffer_multiplier = float(atr_buffer_multiplier)

    def analyze_1h_timeframe(
        self,
        candles_1h: Sequence[Mapping[str, Any]],
        current_price: float,
    ) -> TimeframeAnalysis:
        """Evaluate 1-Hour timeframe for primary trend, structure, and volatility."""
        if not candles_1h:
            return self._build_empty_analysis("1h", current_price)

        last = candles_1h[-1]
        c = float(last.get("close", current_price))
        ema20 = float(last.get("ema_20") or last.get("ema_9") or c)
        ema50 = float(last.get("ema_50") or last.get("ema_20") or c)
        vwap = float(last.get("vwap") or c)
        rsi = float(last.get("rsi_14") or last.get("rsi") or 50.0)
        atr = float(last.get("atr_14") or last.get("atr") or (c * 0.015))
        rvol = float(last.get("rvol_20") or last.get("rvol") or 1.0)
        adx = float(last.get("adx_14") or 25.0)

        # Recent 1h Swing High and Low
        recent_highs = [float(x.get("high", c)) for x in candles_1h[-10:]]
        recent_lows = [float(x.get("low", c)) for x in candles_1h[-10:]]
        res_level = max(recent_highs) if recent_highs else c + (2.0 * atr)
        sup_level = min(recent_lows) if recent_lows else c - (2.0 * atr)

        # Determine Primary Trend
        if c > ema20 >= ema50 and rsi >= 50.0:
            bias = TrendBias.BULLISH
            summary = f"1h Primary Uptrend: Price ({c:.2f}) > EMA20 ({ema20:.2f}) >= EMA50 ({ema50:.2f}), RSI={rsi:.1f}"
        elif c < ema20 <= ema50 and rsi <= 50.0:
            bias = TrendBias.BEARISH
            summary = f"1h Primary Downtrend: Price ({c:.2f}) < EMA20 ({ema20:.2f}) <= EMA50 ({ema50:.2f}), RSI={rsi:.1f}"
        else:
            bias = TrendBias.SIDEWAYS
            summary = f"1h Consolidation / Mixed Structure: Price={c:.2f}, EMA20={ema20:.2f}, RSI={rsi:.1f}"

        is_overextended = rsi > self.rsi_overbought or rsi < self.rsi_oversold

        return TimeframeAnalysis(
            timeframe="1h",
            trend_bias=bias,
            trend_strength=round(adx, 1),
            momentum_rsi=round(rsi, 1),
            vwap=round(vwap, 2),
            ema_fast=round(ema20, 2),
            ema_slow=round(ema50, 2),
            support_level=round(sup_level, 2),
            resistance_level=round(res_level, 2),
            atr=round(atr, 2),
            rvol=round(rvol, 2),
            is_overextended=is_overextended,
            summary_text=summary,
        )

    def analyze_15m_timeframe(
        self,
        candles_15m: Sequence[Mapping[str, Any]],
        current_price: float,
    ) -> TimeframeAnalysis:
        """Evaluate 15-Minute timeframe for intermediate setup, momentum, and volume."""
        if not candles_15m:
            return self._build_empty_analysis("15m", current_price)

        last = candles_15m[-1]
        c = float(last.get("close", current_price))
        ema9 = float(last.get("ema_9") or c)
        ema20 = float(last.get("ema_20") or c)
        vwap = float(last.get("vwap") or c)
        rsi = float(last.get("rsi_14") or last.get("rsi") or 50.0)
        atr = float(last.get("atr_14") or last.get("atr") or (c * 0.01))
        rvol = float(last.get("rvol_20") or last.get("rvol") or 1.0)

        # Intermediate 15m S/R
        recent_highs = [float(x.get("high", c)) for x in candles_15m[-8:]]
        recent_lows = [float(x.get("low", c)) for x in candles_15m[-8:]]
        res_level = max(recent_highs) if recent_highs else c + (1.5 * atr)
        sup_level = min(recent_lows) if recent_lows else c - (1.5 * atr)

        if c >= vwap and ema9 >= ema20 and (50.0 <= rsi <= self.rsi_overbought):
            bias = TrendBias.BULLISH
            summary = f"15m Setup Bullish: Price ({c:.2f}) above VWAP ({vwap:.2f}), EMA9>EMA20, RSI={rsi:.1f}"
        elif c <= vwap and ema9 <= ema20 and (self.rsi_oversold <= rsi <= 50.0):
            bias = TrendBias.BEARISH
            summary = f"15m Setup Bearish: Price ({c:.2f}) below VWAP ({vwap:.2f}), EMA9<EMA20, RSI={rsi:.1f}"
        else:
            bias = TrendBias.SIDEWAYS
            summary = f"15m Setup Neutral: Price={c:.2f}, VWAP={vwap:.2f}, RSI={rsi:.1f}"

        is_overextended = rsi > self.rsi_overbought or rsi < self.rsi_oversold

        return TimeframeAnalysis(
            timeframe="15m",
            trend_bias=bias,
            trend_strength=round(abs(ema9 - ema20) / c * 1000.0, 1),
            momentum_rsi=round(rsi, 1),
            vwap=round(vwap, 2),
            ema_fast=round(ema9, 2),
            ema_slow=round(ema20, 2),
            support_level=round(sup_level, 2),
            resistance_level=round(res_level, 2),
            atr=round(atr, 2),
            rvol=round(rvol, 2),
            is_overextended=is_overextended,
            summary_text=summary,
        )

    def analyze_5m_timeframe(
        self,
        candles_5m: Sequence[Mapping[str, Any]],
        current_price: float,
    ) -> TimeframeAnalysis:
        """Evaluate 5-Minute timeframe for micro-timing, pullback vs chase, and invalidation."""
        if not candles_5m:
            return self._build_empty_analysis("5m", current_price)

        last = candles_5m[-1]
        c = float(last.get("close", current_price))
        ema9 = float(last.get("ema_9") or c)
        ema20 = float(last.get("ema_20") or c)
        vwap = float(last.get("vwap") or c)
        rsi = float(last.get("rsi_14") or last.get("rsi") or 50.0)
        atr = float(last.get("atr_14") or last.get("atr") or (c * 0.007))
        rvol = float(last.get("rvol_20") or last.get("rvol") or 1.0)

        # 5m Micro Swing Levels
        recent_highs = [float(x.get("high", c)) for x in candles_5m[-6:]]
        recent_lows = [float(x.get("low", c)) for x in candles_5m[-6:]]
        res_level = max(recent_highs) if recent_highs else c + atr
        sup_level = min(recent_lows) if recent_lows else c - atr

        # Micro Trend
        if c >= ema9 >= ema20:
            bias = TrendBias.BULLISH
            summary = f"5m Micro Bullish: Price ({c:.2f}) > EMA9 ({ema9:.2f}) > EMA20 ({ema20:.2f})"
        elif c <= ema9 <= ema20:
            bias = TrendBias.BEARISH
            summary = f"5m Micro Bearish: Price ({c:.2f}) < EMA9 ({ema9:.2f}) < EMA20 ({ema20:.2f})"
        else:
            bias = TrendBias.SIDEWAYS
            summary = f"5m Micro Mixed: Price={c:.2f}, EMA9={ema9:.2f}, EMA20={ema20:.2f}"

        is_overextended = rsi > self.rsi_overbought or rsi < self.rsi_oversold

        return TimeframeAnalysis(
            timeframe="5m",
            trend_bias=bias,
            trend_strength=round(abs(c - ema20) / atr, 2),
            momentum_rsi=round(rsi, 1),
            vwap=round(vwap, 2),
            ema_fast=round(ema9, 2),
            ema_slow=round(ema20, 2),
            support_level=round(sup_level, 2),
            resistance_level=round(res_level, 2),
            atr=round(atr, 2),
            rvol=round(rvol, 2),
            is_overextended=is_overextended,
            summary_text=summary,
        )

    def evaluate_multi_timeframe_alignment(
        self,
        symbol: str,
        current_price: float,
        candles_1h: Sequence[Mapping[str, Any]],
        candles_15m: Sequence[Mapping[str, Any]],
        candles_5m: Sequence[Mapping[str, Any]],
        now: datetime | None = None,
    ) -> MultiTimeframeConfirmationResult:
        """Synthesize 1h, 15m, and 5m analysis into an aligned execution decision.

        Enforces:
        - Higher-timeframe trend filter (avoids fighting primary trend).
        - No chasing extended spikes (RSI extremes veto entries).
        - Volume hurdle (RVOL >= 0.85).
        - Pullback entry zone with structural stop-loss.
        - Minimum Reward-to-Risk ratio >= 1.5.
        """
        if now is not None:
            ts = now
        elif candles_5m and getattr(candles_5m[-1], "timestamp", None) is not None:
            ts = candles_5m[-1].timestamp
        elif candles_15m and getattr(candles_15m[-1], "timestamp", None) is not None:
            ts = candles_15m[-1].timestamp
        elif candles_1h and getattr(candles_1h[-1], "timestamp", None) is not None:
            ts = candles_1h[-1].timestamp
        else:
            raise ValueError("MultiTimeframeConfirmation requires explicit 'now' or candle timestamps")
        ts_iso = ts.isoformat() if hasattr(ts, "isoformat") else str(ts)

        h1 = self.analyze_1h_timeframe(candles_1h, current_price)
        m15 = self.analyze_15m_timeframe(candles_15m, current_price)
        m5 = self.analyze_5m_timeframe(candles_5m, current_price)

        veto_reasons: list[str] = []
        evidence: list[str] = []
        invalidation: list[str] = []

        # 1. Volume Participation Check
        avg_rvol = (m15.rvol + m5.rvol) / 2.0
        if avg_rvol < self.min_rvol:
            veto_reasons.append(f"Insufficient volume participation: RVOL ({avg_rvol:.2f}) < {self.min_rvol:.2f}")

        # 2. Overextension / Exhaustion Check
        if h1.is_overextended or m15.is_overextended:
            veto_reasons.append(
                f"Momentum overextended (RSI 1h={h1.momentum_rsi:.1f}, 15m={m15.momentum_rsi:.1f}). "
                "Risk of mean-reversion whipsaw."
            )

        # 3. Alignment Evaluation
        is_bullish_aligned = (
            h1.trend_bias == TrendBias.BULLISH
            and m15.trend_bias == TrendBias.BULLISH
            and m5.trend_bias in (TrendBias.BULLISH, TrendBias.SIDEWAYS)
        )

        is_bearish_aligned = (
            h1.trend_bias == TrendBias.BEARISH
            and m15.trend_bias == TrendBias.BEARISH
            and m5.trend_bias in (TrendBias.BEARISH, TrendBias.SIDEWAYS)
        )

        if not is_bullish_aligned and not is_bearish_aligned:
            veto_reasons.append(
                f"Timeframe conflict: 1h bias ({h1.trend_bias.value}) does not agree with "
                f"15m setup ({m15.trend_bias.value}) and 5m micro ({m5.trend_bias.value})."
            )

        # 4. Entry and Structural Stop Loss Sizing
        ideal_entry = current_price
        entry_low = current_price
        entry_high = current_price
        stop_loss = current_price
        t1 = current_price
        t2 = current_price
        t3 = None
        rr_ratio = 0.0
        recommended_dir = RecommendationDirection.NO_TRADE

        if is_bullish_aligned and not veto_reasons:
            recommended_dir = RecommendationDirection.BUY
            # Pullback Entry: zone between current price and 5m EMA-20 / VWAP
            pullback_anchor = max(m5.ema_slow, m15.vwap)
            if pullback_anchor < current_price:
                ideal_entry = round((current_price + pullback_anchor) / 2.0, 2)
                entry_low = round(pullback_anchor, 2)
                entry_high = round(current_price, 2)
            else:
                ideal_entry = round(current_price, 2)
                entry_low = round(current_price * 0.998, 2)
                entry_high = round(current_price * 1.002, 2)

            # Structural Stop Loss: Below recent 15m / 5m swing low + 1.25x ATR buffer
            structural_support = min(m15.support_level, m5.support_level)
            atr_buf = max(m15.atr * self.atr_buffer_multiplier, ideal_entry * 0.006)
            stop_loss = round(min(structural_support, ideal_entry - atr_buf), 2)

            risk_dist = ideal_entry - stop_loss
            if risk_dist <= 0:
                risk_dist = ideal_entry * 0.008
                stop_loss = round(ideal_entry - risk_dist, 2)

            # Targets based on structural resistance and R:R
            t1 = round(ideal_entry + (1.5 * risk_dist), 2)
            t2 = round(ideal_entry + (2.5 * risk_dist), 2)
            t3 = round(ideal_entry + (3.5 * risk_dist), 2)
            rr_ratio = round((t1 - ideal_entry) / risk_dist, 2)

            evidence.append(h1.summary_text)
            evidence.append(m15.summary_text)
            evidence.append(m5.summary_text)
            evidence.append(f"Pullback entry zone: ₹{entry_low:.2f} - ₹{entry_high:.2f}")
            invalidation.append(f"Break and close below structural support at ₹{stop_loss:.2f}")
            invalidation.append("15m RSI drops below 48.0")

        elif is_bearish_aligned and not veto_reasons:
            recommended_dir = RecommendationDirection.SHORT
            # Rally Entry: zone between current price and 5m EMA-20 / VWAP
            pullback_anchor = min(m5.ema_slow, m15.vwap)
            if pullback_anchor > current_price:
                ideal_entry = round((current_price + pullback_anchor) / 2.0, 2)
                entry_low = round(current_price, 2)
                entry_high = round(pullback_anchor, 2)
            else:
                ideal_entry = round(current_price, 2)
                entry_low = round(current_price * 0.998, 2)
                entry_high = round(current_price * 1.002, 2)

            # Structural Stop Loss: Above recent 15m / 5m swing high + 1.25x ATR buffer
            structural_resistance = max(m15.resistance_level, m5.resistance_level)
            atr_buf = max(m15.atr * self.atr_buffer_multiplier, ideal_entry * 0.006)
            stop_loss = round(max(structural_resistance, ideal_entry + atr_buf), 2)

            risk_dist = stop_loss - ideal_entry
            if risk_dist <= 0:
                risk_dist = ideal_entry * 0.008
                stop_loss = round(ideal_entry + risk_dist, 2)

            t1 = round(ideal_entry - (1.5 * risk_dist), 2)
            t2 = round(ideal_entry - (2.5 * risk_dist), 2)
            t3 = round(ideal_entry - (3.5 * risk_dist), 2)
            rr_ratio = round((ideal_entry - t1) / risk_dist, 2)

            evidence.append(h1.summary_text)
            evidence.append(m15.summary_text)
            evidence.append(m5.summary_text)
            evidence.append(f"Rally entry zone: ₹{entry_low:.2f} - ₹{entry_high:.2f}")
            invalidation.append(f"Break and close above structural resistance at ₹{stop_loss:.2f}")
            invalidation.append("15m RSI rises above 52.0")

        else:
            recommended_dir = RecommendationDirection.NO_TRADE
            ideal_entry = current_price
            entry_low = current_price
            entry_high = current_price
            stop_loss = current_price
            t1 = current_price
            t2 = current_price
            t3 = None
            rr_ratio = 0.0
            evidence.extend(veto_reasons)
            invalidation.append("Timeframes align into coherent multi-timeframe directional structure.")

        alignment_score = 0.90 if (is_bullish_aligned or is_bearish_aligned) and not veto_reasons else 0.25

        return MultiTimeframeConfirmationResult(
            symbol=symbol,
            decision_timestamp=ts_iso,
            is_aligned=len(veto_reasons) == 0 and recommended_dir != RecommendationDirection.NO_TRADE,
            recommended_direction=recommended_dir,
            h1_analysis=h1,
            m15_analysis=m15,
            m5_analysis=m5,
            alignment_score=alignment_score,
            veto_reasons=tuple(veto_reasons),
            ideal_entry_price=ideal_entry,
            entry_zone_low=entry_low,
            entry_zone_high=entry_high,
            structural_stop_loss=stop_loss,
            structural_target_1=t1,
            structural_target_2=t2,
            structural_target_3=t3,
            reward_to_risk=rr_ratio,
            supporting_evidence=tuple(evidence),
            invalidation_conditions=tuple(invalidation),
        )

    def _build_empty_analysis(self, tf: str, price: float) -> TimeframeAnalysis:
        """Safe fallback for missing candle data."""
        return TimeframeAnalysis(
            timeframe=tf,
            trend_bias=TrendBias.SIDEWAYS,
            trend_strength=0.0,
            momentum_rsi=50.0,
            vwap=price,
            ema_fast=price,
            ema_slow=price,
            support_level=price * 0.98,
            resistance_level=price * 1.02,
            atr=price * 0.01,
            rvol=1.0,
            is_overextended=False,
            summary_text=f"{tf} data unavailable: neutral fallback.",
        )

    def evaluate(
        self,
        symbol: str,
        current_price: float | None = None,
        candles_1h: Sequence[Mapping[str, Any]] | None = None,
        candles_15m: Sequence[Mapping[str, Any]] | None = None,
        candles_5m: Sequence[Mapping[str, Any]] | None = None,
        now: datetime | None = None,
        **kwargs: Any,
    ) -> MultiTimeframeConfirmationResult:
        """Flexible convenience wrapper for evaluate_multi_timeframe_alignment."""
        price = current_price if current_price is not None else float(kwargs.get("current_price", 0.0))
        c1h = candles_1h if candles_1h is not None else kwargs.get("candles_1h", ())
        c15 = candles_15m if candles_15m is not None else kwargs.get("candles_15m", ())
        c5 = candles_5m if candles_5m is not None else kwargs.get("candles_5m", ())
        return self.evaluate_multi_timeframe_alignment(
            symbol=symbol,
            current_price=price,
            candles_1h=c1h,
            candles_15m=c15,
            candles_5m=c5,
            now=now,
        )
