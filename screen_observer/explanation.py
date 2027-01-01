"""Decision explanation and visual evidence interpretation synthesizer.

Answers the critical operator questions:
1. What was observed on screen?
2. What parts of the observation are reliable vs uncertain?
3. Does the screen observation agree with the canonical market feed?
4. What chart structure (trend, S/R, swings) was detected?
5. Does the multi-timeframe context confirm or contradict?
6. Are there any active discrepancies or alerts?
7. What is the explicit non-authoritative boundary?

Boundary: OBSERVATION_ONLY. Purely diagnostic and explanatory.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
import pandas as pd

from .alerts import ScreenAlert
from .integration import ScreenIntelligenceContext


@dataclass(frozen=True, slots=True)
class ScreenDecisionExplanation:
    """Structured decision explanation synthesizing visual observation and canonical validation."""

    verdict: str  # "CONFIRMED", "DIVERGENT", "CONTRADICTED", "DEGRADED", "DISCONNECTED"
    summary: str
    symbol: str
    timeframe: str
    observed_price: float | None
    canonical_price: float | None
    price_delta_pct: float | None
    reconciliation_status: str
    confidence_overall: float
    reliable_fields: tuple[str, ...]
    uncertain_fields: tuple[str, ...]
    trend_direction: str
    support_resistance_summary: tuple[str, ...]
    multi_timeframe_alignment: str
    contradictions: tuple[str, ...]
    active_alerts: tuple[str, ...]
    order_form_detected: bool
    broker_locked: bool = True
    authority: str = "OBSERVATION_ONLY"
    narrative_markdown: str = ""
    details: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.authority != "OBSERVATION_ONLY":
            raise ValueError("Explanation authority must strictly be OBSERVATION_ONLY")
        object.__setattr__(self, "reliable_fields", tuple(self.reliable_fields))
        object.__setattr__(self, "uncertain_fields", tuple(self.uncertain_fields))
        object.__setattr__(self, "support_resistance_summary", tuple(self.support_resistance_summary))
        object.__setattr__(self, "contradictions", tuple(self.contradictions))
        object.__setattr__(self, "active_alerts", tuple(self.active_alerts))
        object.__setattr__(self, "details", dict(self.details))

    def as_dict(self) -> dict[str, Any]:
        return {
            "verdict": self.verdict,
            "summary": self.summary,
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "observed_price": self.observed_price,
            "canonical_price": self.canonical_price,
            "price_delta_pct": self.price_delta_pct,
            "reconciliation_status": self.reconciliation_status,
            "confidence_overall": self.confidence_overall,
            "reliable_fields": list(self.reliable_fields),
            "uncertain_fields": list(self.uncertain_fields),
            "trend_direction": self.trend_direction,
            "support_resistance_summary": list(self.support_resistance_summary),
            "multi_timeframe_alignment": self.multi_timeframe_alignment,
            "contradictions": list(self.contradictions),
            "active_alerts": list(self.active_alerts),
            "order_form_detected": self.order_form_detected,
            "broker_locked": self.broker_locked,
            "authority": self.authority,
            "narrative_markdown": self.narrative_markdown,
            "details": dict(self.details),
        }


def explain_screen_decision(
    context: ScreenIntelligenceContext,
    alerts: list[ScreenAlert] | None = None,
) -> ScreenDecisionExplanation:
    """Generate structured decision explanation and readable narrative from context."""
    ctx = context.visual_context
    reconciliation = context.reconciliation
    structure = context.structure
    mtf = context.multi_timeframe
    active_alerts_list = alerts or []

    # 1. Price delta
    p_delta_pct: float | None = None
    if context.market_price and context.screen_ltp and context.market_price > 0:
        p_delta_pct = (context.screen_ltp - context.market_price) / context.market_price

    # 2. Reliable vs uncertain fields
    reliable: list[str] = []
    uncertain: list[str] = []

    # Symbol uncertainty
    if ctx.field_uncertainties and "symbol" in ctx.field_uncertainties:
        u_sym = ctx.field_uncertainties["symbol"]
        if u_sym.status == "OK" and u_sym.confidence >= 0.70:
            reliable.append(f"symbol ({ctx.symbol}, {u_sym.confidence:.0%})")
        else:
            reason = u_sym.error or u_sym.status
            uncertain.append(f"symbol ({ctx.symbol or 'NONE'}, {u_sym.confidence:.0%}: {reason})")
    elif ctx.symbol:
        reliable.append(f"symbol ({ctx.symbol})")

    # Timeframe uncertainty
    if ctx.field_uncertainties and "timeframe" in ctx.field_uncertainties:
        u_tf = ctx.field_uncertainties["timeframe"]
        if u_tf.status == "OK" and u_tf.confidence >= 0.70:
            reliable.append(f"timeframe ({ctx.timeframe}, {u_tf.confidence:.0%})")
        else:
            reason = u_tf.error or u_tf.status
            uncertain.append(f"timeframe ({ctx.timeframe or 'NONE'}, {u_tf.confidence:.0%}: {reason})")
    elif ctx.timeframe:
        reliable.append(f"timeframe ({ctx.timeframe})")

    # Price uncertainty
    if ctx.field_uncertainties and "ltp" in ctx.field_uncertainties:
        u_ltp = ctx.field_uncertainties["ltp"]
        if u_ltp.status == "OK" and u_ltp.confidence >= 0.70:
            reliable.append(f"ltp (₹{context.screen_ltp}, {u_ltp.confidence:.0%})")
        else:
            reason = u_ltp.error or u_ltp.status
            uncertain.append(f"ltp (₹{context.screen_ltp or 'NONE'}, {u_ltp.confidence:.0%}: {reason})")
    elif context.screen_ltp is not None:
        reliable.append(f"ltp (₹{context.screen_ltp})")

    # 3. Support / Resistance summaries
    sr_summaries: list[str] = []
    for z in structure.support_resistance_zones:
        sr_summaries.append(f"{z.zone_type} ₹{z.level:.2f} [{z.status}, conf={z.confidence:.0%}]")

    # 4. Multi-timeframe contradictions
    mtf_contradictions: list[str] = []
    if mtf and mtf.contradictions:
        for c in mtf.contradictions:
            mtf_contradictions.append(f"[{c.severity.value}] {c.message}")

    # 5. Alert strings
    alert_strings: list[str] = [f"[{a.severity}] {a.title}: {a.description}" for a in active_alerts_list]

    delta_str = f"{p_delta_pct:+.2%}" if p_delta_pct is not None else "+0.00%"

    # 6. Overall verdict derivation
    if ctx.status in ("NO_TARGET_WINDOW", "CAPTURE_FAILED"):
        verdict = "DISCONNECTED"
        summary = f"Visual capture unavailable ({ctx.status}). Pipeline operates solely on canonical feed."
    elif reconciliation.status == "MISMATCH":
        verdict = "DIVERGENT"
        reasons_str = ", ".join(reconciliation.reasons) or "Discrepancy detected"
        summary = f"Screen observation diverges from canonical market data: {reasons_str}."
    elif mtf and any(c.severity.value == "CRITICAL" for c in mtf.contradictions):
        verdict = "CONTRADICTED"
        summary = f"Higher timeframe contradicts primary chart ({mtf_contradictions[0] if mtf_contradictions else ''})."
    elif not context.usable:
        verdict = "DEGRADED"
        summary = f"Screen observation quality degraded (confidence {ctx.confidence.overall:.0%})."
    else:
        verdict = "CONFIRMED"
        summary = (
            f"Visual observation confirms canonical market context for {context.symbol} on {context.timeframe} "
            f"(trend={structure.trend.value}, price match delta={delta_str})."
        )

    # 7. Formulate markdown narrative
    lines = [
        f"### Screen Intelligence Review: **{verdict}**",
        f"- **Symbol & Timeframe**: `{context.symbol}` ({context.timeframe}) | Observed: `{ctx.symbol}` ({ctx.timeframe})",
        f"- **Reconciliation Status**: `{reconciliation.status}` (Overall Confidence: `{ctx.confidence.overall:.1%}`)",
        f"- **Price Check**: Canonical `₹{context.market_price or 'N/A'}` vs Screen `₹{context.screen_ltp or 'N/A'}`"
        + (f" (Delta: `{p_delta_pct:+.2%}`)" if p_delta_pct is not None else ""),
        f"- **Observable Trend**: `{structure.trend.value}` (Candle Ratio: `{structure.candle_ratio:.1%} bullish`)",
    ]
    if sr_summaries:
        lines.append(f"- **Key S/R Zones**: {', '.join(sr_summaries[:3])}")
    if mtf:
        lines.append(f"- **Multi-Timeframe Alignment**: `{mtf.directional_alignment}` (Quality: `{mtf.quality_status}`)")
    if mtf_contradictions:
        lines.append(f"- **Contradictions**: {'; '.join(mtf_contradictions)}")
    if alert_strings:
        lines.append(f"- **Active Alerts**: {'; '.join(alert_strings)}")
    if ctx.order_form and ctx.order_form.detected:
        lines.append(f"- **Order Form**: Visible on screen (`{ctx.order_form.button_label}`). *Broker execution strictly locked.*")
    lines.append(f"- **Safety Invariant**: Subsystem is `OBSERVATION_ONLY`. `broker_orders = 0`.")

    narrative = "\n".join(lines)

    return ScreenDecisionExplanation(
        verdict=verdict,
        summary=summary,
        symbol=context.symbol,
        timeframe=context.timeframe,
        observed_price=context.screen_ltp,
        canonical_price=context.market_price,
        price_delta_pct=p_delta_pct,
        reconciliation_status=reconciliation.status,
        confidence_overall=float(ctx.confidence.overall),
        reliable_fields=tuple(reliable),
        uncertain_fields=tuple(uncertain),
        trend_direction=structure.trend.value,
        support_resistance_summary=tuple(sr_summaries),
        multi_timeframe_alignment=mtf.directional_alignment if mtf else "NEUTRAL",
        contradictions=tuple(mtf_contradictions),
        active_alerts=tuple(alert_strings),
        order_form_detected=bool(ctx.order_form and ctx.order_form.detected),
        broker_locked=True,
        authority="OBSERVATION_ONLY",
        narrative_markdown=narrative,
        details={
            "observed_at": context.observed_at.isoformat(),
            "decision_timestamp": context.decision_timestamp.isoformat(),
        },
    )
