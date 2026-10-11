"""Unified Screen Intelligence integration context and downstream adapter.

This module unifies visual observation, canonical reconciliation, chart
structure interpretation, and multi-timeframe analytical context into a single
strongly-typed, non-authoritative representation.

Boundary: OBSERVATION_ONLY. Broker execution remains locked (broker_orders=0).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
import pandas as pd

from .analysis import build_screen_analysis_context
from .context import build_visual_context
from .contracts import ScreenObservation, VisualContext
from .evidence import ScreenAnalysisContext
from .multi_timeframe import (
    MultiTimeframeAnalysisContext,
    evaluate_multi_timeframe_context,
)
from .reconciliation import ReconciliationResult, reconcile
from .structure import (
    ChartStructureInterpretation,
    interpret_chart_structure,
)


@dataclass(frozen=True, slots=True)
class ScreenIntelligenceContext:
    """Unified container for all screen-derived visual and analytical evidence."""

    observed_at: pd.Timestamp
    decision_timestamp: pd.Timestamp
    visual_context: VisualContext
    analysis_context: ScreenAnalysisContext
    reconciliation: ReconciliationResult
    structure: ChartStructureInterpretation
    multi_timeframe: MultiTimeframeAnalysisContext | None
    symbol: str
    timeframe: str
    market_price: float | None
    screen_ltp: float | None
    usable: bool
    authority: str = "OBSERVATION_ONLY"
    provenance: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.authority != "OBSERVATION_ONLY":
            raise ValueError("ScreenIntelligenceContext authority must strictly be OBSERVATION_ONLY")
        obs_t = pd.Timestamp(self.observed_at)
        dec_t = pd.Timestamp(self.decision_timestamp)
        if obs_t.tzinfo is None or dec_t.tzinfo is None:
            raise ValueError("Timestamps must be timezone-aware")
        object.__setattr__(self, "observed_at", obs_t)
        object.__setattr__(self, "decision_timestamp", dec_t)
        object.__setattr__(self, "provenance", dict(self.provenance))

    def as_dict(self) -> dict[str, Any]:
        """Serialize complete context into JSON-compatible dictionary."""
        return {
            "observed_at": self.observed_at.isoformat(),
            "decision_timestamp": self.decision_timestamp.isoformat(),
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "market_price": self.market_price,
            "screen_ltp": self.screen_ltp,
            "usable": self.usable,
            "authority": self.authority,
            "reconciliation": self.reconciliation.as_dict(),
            "visual_context": self.visual_context.as_dict(),
            "analysis_context": self.analysis_context.as_dict(),
            "structure": self.structure.as_dict(),
            "multi_timeframe": self.multi_timeframe.as_dict() if self.multi_timeframe else None,
            "provenance": dict(self.provenance),
        }


def get_screen_intelligence_context(
    observation_or_context: ScreenObservation | VisualContext,
    *,
    market_symbol: str,
    market_timeframe: str,
    decision_timestamp: pd.Timestamp | None = None,
    canonical_ohlcv: pd.DataFrame | None = None,
    canonical_higher_ohlcv: pd.DataFrame | None = None,
    higher_observation: ScreenObservation | VisualContext | None = None,
    market_price: float | None = None,
    max_age_seconds: float = 30.0,
    minimum_confidence: float = 0.55,
) -> ScreenIntelligenceContext:
    """Build unified screen intelligence context from observation and market parameters."""
    if isinstance(observation_or_context, ScreenObservation):
        obs: ScreenObservation = observation_or_context
        ctx: VisualContext = build_visual_context(obs)
    elif isinstance(observation_or_context, VisualContext):
        ctx = observation_or_context
        # Reconstruct minimal ScreenObservation if needed
        obs = ScreenObservation(
            observed_at=ctx.observed_at,
            chart=ChartObservation(
                detected=ctx.chart_detected,
                left=100 if ctx.chart_detected else None,
                top=60 if ctx.chart_detected else None,
                width=1720 if ctx.chart_detected else None,
                height=920 if ctx.chart_detected else None,
                confidence=ctx.confidence.chart,
                layout=ctx.layout,
                panels=ctx.panels,
            ),
            confidence=ctx.confidence,
            symbol=ctx.symbol,
            timeframe=ctx.timeframe,
            candles=ctx.candle_observation,
            trade_fields=ctx.trade_fields,
            order_form=ctx.order_form,
            indicators=ctx.indicators,
        )
    else:
        raise TypeError(f"Expected ScreenObservation or VisualContext, got {type(observation_or_context)}")

    if decision_timestamp is None:
        dec_time = pd.Timestamp.now(tz="UTC")
    else:
        dec_time = pd.Timestamp(decision_timestamp)
        if dec_time.tzinfo is None:
            dec_time = dec_time.tz_localize("UTC")

    # 1. Reconciliation
    recon_result = reconcile(
        ctx,
        market_symbol=market_symbol,
        market_timeframe=market_timeframe,
        decision_timestamp=dec_time,
        max_age_seconds=max_age_seconds,
        market_price=market_price,
    )

    # 2. Analysis Context
    analysis_ctx = build_screen_analysis_context(
        obs,
        market_symbol=market_symbol,
        market_timeframe=market_timeframe,
        decision_timestamp=dec_time,
        max_age_seconds=max_age_seconds,
        minimum_confidence=minimum_confidence,
        market_price=market_price,
    )

    # 3. Chart Structure
    structure_interpretation = interpret_chart_structure(
        ctx,
        canonical_ohlcv=canonical_ohlcv,
    )

    # 4. Multi-Timeframe Alignment
    mtf_context: MultiTimeframeAnalysisContext | None = None
    if higher_observation is not None:
        mtf_context = evaluate_multi_timeframe_context(
            ctx,
            higher_observation,
            decision_timestamp=dec_time,
            canonical_primary_ohlcv=canonical_ohlcv,
            canonical_higher_ohlcv=canonical_higher_ohlcv,
            max_age_seconds=max_age_seconds * 2.0,
        )

    # LTP extraction
    screen_ltp = None
    if ctx.trade_fields and ctx.trade_fields.ltp is not None:
        screen_ltp = float(ctx.trade_fields.ltp)

    usable = (
        analysis_ctx.usable
        and recon_result.usable
        and (mtf_context is None or mtf_context.quality_status != "INVALID")
    )

    provenance = {
        "source": "desktop_screen_intelligence",
        "module": "screen_observer.integration",
        "authority": "OBSERVATION_ONLY",
        "broker_locked": True,
        "max_age_seconds": max_age_seconds,
        "min_confidence": minimum_confidence,
    }

    return ScreenIntelligenceContext(
        observed_at=ctx.observed_at,
        decision_timestamp=dec_time,
        visual_context=ctx,
        analysis_context=analysis_ctx,
        reconciliation=recon_result,
        structure=structure_interpretation,
        multi_timeframe=mtf_context,
        symbol=market_symbol.upper().strip(),
        timeframe=market_timeframe,
        market_price=market_price,
        screen_ltp=screen_ltp,
        usable=usable,
        authority="OBSERVATION_ONLY",
        provenance=provenance,
    )


def screen_context_for_analysis(context: ScreenIntelligenceContext) -> dict[str, Any]:
    """Read-only adapter providing safe, advisory visual context to analysis consumers."""
    return {
        "visual_available": context.usable,
        "observed_symbol": context.visual_context.symbol,
        "observed_timeframe": context.visual_context.timeframe,
        "screen_ltp": context.screen_ltp,
        "reconciliation_status": context.reconciliation.status,
        "discrepancies": [d.as_dict() for d in context.reconciliation.discrepancies],
        "trend": context.structure.trend.value,
        "sr_zones": [z.as_dict() for z in context.structure.support_resistance_zones],
        "candle_ratio": context.structure.candle_ratio,
        "mtf_alignment": context.multi_timeframe.directional_alignment if context.multi_timeframe else "NEUTRAL",
        "mtf_contradictions": [c.as_dict() for c in context.multi_timeframe.contradictions] if context.multi_timeframe else [],
        "order_form_detected": bool(context.visual_context.order_form and context.visual_context.order_form.detected),
        "authority": "OBSERVATION_ONLY",
    }
