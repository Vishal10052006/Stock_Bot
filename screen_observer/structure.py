"""Chart structure interpretation for Screen Observer S02-S03.

Evaluates observable chart structure (trend direction, support/resistance zones,
local extrema, candle distribution) from visual context and validates against
canonical OHLCV data when available.

Preserves observation-only boundary: non-authoritative, no trade generation.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

import numpy as np
import pandas as pd

from .contracts import VisualContext, ScreenObservation


class TrendStructure(str, Enum):
    """Categorical classification of observable chart price trend."""

    UPTREND = "UPTREND"
    DOWNTREND = "DOWNTREND"
    RANGE_BOUND = "RANGE_BOUND"
    AMBIGUOUS = "AMBIGUOUS"
    UNAVAILABLE = "UNAVAILABLE"


@dataclass(frozen=True, slots=True)
class SupportResistanceZone:
    """Observable price support or resistance boundary/zone."""

    level: float
    zone_type: str  # "SUPPORT" or "RESISTANCE"
    status: str  # "VALIDATED", "HYPOTHESIS", "UNVALIDATED", "AMBIGUOUS"
    confidence: float
    touch_count: int = 1
    source: str = "visual"  # "canonical", "visual", "hybrid"
    is_authoritative: bool = False
    diagnostics: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.is_authoritative:
            raise ValueError("SupportResistanceZone cannot be authoritative")
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError("confidence must be in [0, 1]")
        if self.zone_type not in ("SUPPORT", "RESISTANCE"):
            raise ValueError(f"invalid zone_type: {self.zone_type}")
        object.__setattr__(self, "diagnostics", dict(self.diagnostics))

    def as_dict(self) -> dict[str, Any]:
        return {
            "level": self.level,
            "zone_type": self.zone_type,
            "status": self.status,
            "confidence": self.confidence,
            "touch_count": self.touch_count,
            "source": self.source,
            "is_authoritative": self.is_authoritative,
            "diagnostics": dict(self.diagnostics),
        }


@dataclass(frozen=True, slots=True)
class PriceExtremum:
    """Local price peak or trough identified on chart."""

    price: float
    kind: str  # "HIGH", "LOW"
    confidence: float
    source: str = "visual"  # "visual", "canonical"
    timestamp: Any | None = None

    def __post_init__(self) -> None:
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError("confidence must be in [0, 1]")
        if self.kind not in ("HIGH", "LOW"):
            raise ValueError(f"invalid extremum kind: {self.kind}")

    def as_dict(self) -> dict[str, Any]:
        return {
            "price": self.price,
            "kind": self.kind,
            "confidence": self.confidence,
            "source": self.source,
            "timestamp": str(self.timestamp) if self.timestamp is not None else None,
        }


@dataclass(frozen=True, slots=True)
class ChartStructureInterpretation:
    """Observable chart structure representation with uncertainty and provenance."""

    symbol: str | None
    timeframe: str | None
    trend: TrendStructure
    support_resistance_zones: tuple[SupportResistanceZone, ...] = ()
    swing_extrema: tuple[PriceExtremum, ...] = ()
    candle_ratio: float = 0.5  # bullish / total
    confidence: float = 0.0
    uncertainty_status: str = "OK"  # "OK", "AMBIGUOUS", "UNAVAILABLE"
    source: str = "visual"
    is_authoritative: bool = False
    diagnostics: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.is_authoritative:
            raise ValueError("ChartStructureInterpretation cannot be authoritative")
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError("confidence must be in [0, 1]")
        object.__setattr__(
            self, "support_resistance_zones", tuple(self.support_resistance_zones)
        )
        object.__setattr__(self, "swing_extrema", tuple(self.swing_extrema))
        object.__setattr__(self, "diagnostics", dict(self.diagnostics))

    def as_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "trend": self.trend.value,
            "support_resistance_zones": [z.as_dict() for z in self.support_resistance_zones],
            "swing_extrema": [e.as_dict() for e in self.swing_extrema],
            "candle_ratio": self.candle_ratio,
            "confidence": self.confidence,
            "uncertainty_status": self.uncertainty_status,
            "source": self.source,
            "is_authoritative": self.is_authoritative,
            "diagnostics": dict(self.diagnostics),
        }


def interpret_chart_structure(
    context_or_obs: VisualContext | ScreenObservation,
    *,
    canonical_ohlcv: pd.DataFrame | None = None,
    visual_price_levels: tuple[float, ...] = (),
) -> ChartStructureInterpretation:
    """Interpret observable chart structure and optionally reconcile with canonical OHLCV.

    Prefers canonical OHLCV data for structure confirmation when provided.
    Visual-only detections are strictly hypotheses with confidence caps.
    """
    from .context import build_visual_context

    if isinstance(context_or_obs, ScreenObservation):
        context = build_visual_context(context_or_obs)
    else:
        context = context_or_obs

    symbol = context.symbol
    timeframe = context.timeframe
    candles = context.candle_observation

    # Fail closed if chart was not detected or invalid
    if not context.chart_detected or context.status in ("NO_TARGET_WINDOW", "CAPTURE_FAILED"):
        return ChartStructureInterpretation(
            symbol=symbol,
            timeframe=timeframe,
            trend=TrendStructure.UNAVAILABLE,
            confidence=0.0,
            uncertainty_status="UNAVAILABLE",
            source="visual",
            diagnostics={"reason": "chart_not_detected_or_capture_failed"},
        )

    # 1. Determine visual trend & candle ratio
    total_candles = candles.bullish + candles.bearish
    bullish_ratio = (
        candles.bullish / total_candles if total_candles > 0 else 0.5
    )

    visual_trend = TrendStructure.AMBIGUOUS
    if total_candles < 3 or candles.confidence < 0.20:
        visual_trend = TrendStructure.AMBIGUOUS
    elif bullish_ratio >= 0.65:
        visual_trend = TrendStructure.UPTREND
    elif bullish_ratio <= 0.35:
        visual_trend = TrendStructure.DOWNTREND
    else:
        visual_trend = TrendStructure.RANGE_BOUND

    # 2. Check canonical OHLCV if available
    sr_zones: list[SupportResistanceZone] = []
    extrema: list[PriceExtremum] = []
    final_trend = visual_trend
    final_confidence = min(0.60, candles.confidence)
    source = "visual"
    diag: dict[str, str] = {
        "visual_candles": f"{candles.bullish}B_{candles.bearish}S",
        "visual_trend": visual_trend.value,
    }

    if canonical_ohlcv is not None and not canonical_ohlcv.empty:
        source = "hybrid"
        try:
            from market.indicators.structure import support_resistance, swing_levels

            # Run causal support_resistance
            sr_df = support_resistance(canonical_ohlcv, period=min(20, max(5, len(canonical_ohlcv) - 1)))
            last_support = sr_df.iloc[:, 0].dropna().iloc[-1] if not sr_df.empty else None
            last_resistance = sr_df.iloc[:, 1].dropna().iloc[-1] if not sr_df.empty else None

            if last_support is not None and not np.isnan(last_support):
                sr_zones.append(
                    SupportResistanceZone(
                        level=float(last_support),
                        zone_type="SUPPORT",
                        status="VALIDATED",
                        confidence=0.85,
                        touch_count=1,
                        source="canonical",
                        diagnostics={"engine": "market.indicators.structure"},
                    )
                )
            if last_resistance is not None and not np.isnan(last_resistance):
                sr_zones.append(
                    SupportResistanceZone(
                        level=float(last_resistance),
                        zone_type="RESISTANCE",
                        status="VALIDATED",
                        confidence=0.85,
                        touch_count=1,
                        source="canonical",
                        diagnostics={"engine": "market.indicators.structure"},
                    )
                )

            # Extract swing extrema if possible
            if len(canonical_ohlcv) >= 10:
                swings = swing_levels(canonical_ohlcv, left_bars=2, right_bars=2)
                if not swings.empty:
                    sh = swings["swing_high"].dropna() if "swing_high" in swings else pd.Series(dtype=float)
                    sl = swings["swing_low"].dropna() if "swing_low" in swings else pd.Series(dtype=float)
                    if not sh.empty:
                        extrema.append(
                            PriceExtremum(
                                price=float(sh.iloc[-1]),
                                kind="HIGH",
                                confidence=0.85,
                                source="canonical",
                            )
                        )
                    if not sl.empty:
                        extrema.append(
                            PriceExtremum(
                                price=float(sl.iloc[-1]),
                                kind="LOW",
                                confidence=0.85,
                                source="canonical",
                            )
                        )

            # Canonical trend confirmation using close vs rolling mean
            closes = canonical_ohlcv["close"].dropna()
            if len(closes) >= 10:
                sma_short = closes.rolling(5).mean().iloc[-1]
                sma_long = closes.rolling(10).mean().iloc[-1]
                if sma_short > sma_long * 1.002:
                    canonical_trend = TrendStructure.UPTREND
                elif sma_short < sma_long * 0.998:
                    canonical_trend = TrendStructure.DOWNTREND
                else:
                    canonical_trend = TrendStructure.RANGE_BOUND

                diag["canonical_trend"] = canonical_trend.value

                # Reconcile trend: If visual and canonical agree, increase confidence
                if visual_trend == canonical_trend:
                    final_trend = canonical_trend
                    final_confidence = min(0.90, max(0.70, candles.confidence + 0.2))
                    diag["trend_reconciliation"] = "AGREEMENT"
                elif visual_trend == TrendStructure.AMBIGUOUS:
                    final_trend = canonical_trend
                    final_confidence = 0.70
                    diag["trend_reconciliation"] = "CANONICAL_PRIMARY"
                else:
                    # Contradiction between visual and canonical
                    final_trend = TrendStructure.AMBIGUOUS
                    final_confidence = 0.40
                    diag["trend_reconciliation"] = "CONTRADICTION"
            else:
                final_confidence = min(0.65, candles.confidence)
        except Exception as e:
            diag["canonical_error"] = str(e)
            final_confidence = min(0.50, candles.confidence)

    # 3. Add visual price level hypotheses if provided
    for lvl in visual_price_levels:
        # Check if near an existing validated zone
        is_near = any(abs(lvl - z.level) / z.level < 0.005 for z in sr_zones)
        if not is_near:
            # Add as hypothesis with capped confidence
            sr_zones.append(
                SupportResistanceZone(
                    level=float(lvl),
                    zone_type="SUPPORT" if lvl < (sr_zones[0].level if sr_zones else lvl) else "RESISTANCE",
                    status="HYPOTHESIS",
                    confidence=min(0.50, candles.confidence),
                    touch_count=1,
                    source="visual",
                    diagnostics={"reason": "visual_price_level_unvalidated"},
                )
            )

    uncertainty_status = "OK"
    if final_trend == TrendStructure.AMBIGUOUS:
        uncertainty_status = "AMBIGUOUS"
    elif final_confidence < 0.50:
        uncertainty_status = "AMBIGUOUS"

    return ChartStructureInterpretation(
        symbol=symbol,
        timeframe=timeframe,
        trend=final_trend,
        support_resistance_zones=tuple(sr_zones),
        swing_extrema=tuple(extrema),
        candle_ratio=bullish_ratio,
        confidence=final_confidence,
        uncertainty_status=uncertainty_status,
        source=source,
        is_authoritative=False,
        diagnostics=diag,
    )
