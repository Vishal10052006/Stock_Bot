"""S09 visual-context builder."""

from __future__ import annotations

from .contracts import ScreenObservation, VisualContext


VISUAL_CONTEXT_VERSION = "1"


def build_visual_context(observation: ScreenObservation) -> VisualContext:
    prov = {
        "source": "desktop_screen",
        "authority": "OBSERVATION_ONLY",
        "module": "screen_observer",
        "context_version": VISUAL_CONTEXT_VERSION,
    }
    if observation.frame_hash is not None:
        prov["frame_hash"] = observation.frame_hash
    if observation.status != "OBSERVED":
        prov["observation_status"] = observation.status
    if observation.chart.layout is not None:
        prov["layout_type"] = observation.chart.layout.layout_type
        prov["panel_count"] = str(len(observation.chart.panels))

    return VisualContext(
        observed_at=observation.observed_at,
        symbol=observation.symbol,
        timeframe=observation.timeframe,
        indicators=observation.indicators,
        chart_detected=observation.chart.detected,
        candle_observation=observation.candles,
        confidence=observation.confidence,
        trade_fields=observation.trade_fields,
        order_form=observation.order_form,
        field_uncertainties=observation.field_uncertainties,
        provenance=prov,
        status=observation.status,
        error=observation.error,
        frame_hash=observation.frame_hash,
        layout=observation.chart.layout,
        panels=observation.chart.panels,
    )
