"""Structured Market Bot observability metrics."""
from __future__ import annotations

from dataclasses import dataclass
from time import perf_counter
from typing import Any, Mapping

from .contracts import MarketContext


@dataclass(frozen=True, slots=True)
class MarketBotMetrics:
    success: bool
    latency_seconds: float
    timestamp: str
    benchmark: str
    availability: str
    quality: float | None
    regime: str | None
    market_version: str
    component_availability: Mapping[str, str]
    input_counts: Mapping[str, int]


def measure_context(
    context: MarketContext,
    started_at: float,
    *,
    input_counts: Mapping[str, int] | None = None,
) -> MarketBotMetrics:
    state = context.state
    components = {
        "trend": state.trend_state,
        "structure": state.range_state,
        "volatility": state.volatility_state,
        "breadth": state.breadth_state,
        "sectors": state.sector_state,
        "rotation": state.rotation_state,
        "correlation": state.correlation_state,
        "liquidity": state.liquidity_state,
        "strength": state.strength_state,
        "regime": state.regime,
    }
    component_availability = {
        name: (
            "UNAVAILABLE"
            if value is None or value == "" or value == "UNAVAILABLE"
            else "AVAILABLE"
        )
        for name, value in components.items()
    }
    return MarketBotMetrics(
        success=True,
        latency_seconds=max(0.0, perf_counter() - started_at),
        timestamp=context.timestamp.isoformat(),
        benchmark=context.benchmark,
        availability=state.availability,
        quality=state.quality,
        regime=state.regime,
        market_version=context.metadata.market_version,
        component_availability=component_availability,
        input_counts={str(k): max(0, int(v)) for k, v in (input_counts or {}).items()},
    )


def health_payload(metrics: MarketBotMetrics) -> dict[str, Any]:
    return {
        "component": "market_bot",
        "success": metrics.success,
        "latency_seconds": metrics.latency_seconds,
        "timestamp": metrics.timestamp,
        "benchmark": metrics.benchmark,
        "availability": metrics.availability,
        "quality": metrics.quality,
        "regime": metrics.regime,
        "market_version": metrics.market_version,
        "component_availability": dict(metrics.component_availability),
        "input_counts": dict(metrics.input_counts),
    }
