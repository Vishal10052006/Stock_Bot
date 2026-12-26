"""S10/S14 screen-to-market reconciliation.

S14 hardens identity and temporal causality checks. The market feed remains
authoritative; screen evidence can only become usable contextual evidence when
identity and freshness checks pass.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any

import pandas as pd

from .contracts import (
    ReconciliationDiscrepancy,
    ReconciliationReasonCode,
    ReconciliationSeverity,
    VisualContext,
)
from .timeframe import normalize_timeframe

_SEVERITY_ORDER = {
    ReconciliationSeverity.CRITICAL: 4,
    ReconciliationSeverity.HIGH: 3,
    ReconciliationSeverity.MEDIUM: 2,
    ReconciliationSeverity.LOW: 1,
    ReconciliationSeverity.INFO: 0,
}


@dataclass(frozen=True, slots=True)
class ReconciliationResult:
    status: str
    symbol_match: bool | None
    timeframe_match: bool | None
    age_seconds: float
    reasons: tuple[str, ...] = ()
    price_match: bool | None = None
    price_discrepancy_pct: float | None = None
    screen_ltp: float | None = None
    market_price: float | None = None
    discrepancies: tuple[ReconciliationDiscrepancy, ...] = ()
    severity: ReconciliationSeverity = ReconciliationSeverity.INFO

    @property
    def usable(self) -> bool:
        return self.status == "MATCH"

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "usable": self.usable,
            "symbol_match": self.symbol_match,
            "timeframe_match": self.timeframe_match,
            "age_seconds": self.age_seconds,
            "reasons": list(self.reasons),
            "severity": self.severity.value if hasattr(self.severity, "value") else str(self.severity),
            "price_match": self.price_match,
            "price_discrepancy_pct": self.price_discrepancy_pct,
            "screen_ltp": self.screen_ltp,
            "market_price": self.market_price,
            "discrepancies": [d.as_dict() for d in self.discrepancies],
        }


def _normalize_instrument_symbol(s: str | None) -> str:
    if not s:
        return ""
    clean = s.strip().upper()
    for suff in (".NS", ".BO", ".BSE", ".NSE"):
        if clean.endswith(suff):
            clean = clean[:-len(suff)]
    clean = re.sub(r"[^A-Z0-9]", "", clean)
    if clean in ("NIFTY", "NIFTY50", "NIFTYINDEX"):
        return "NIFTY50"
    if clean in ("BANKNIFTY", "NIFTYBANK"):
        return "BANKNIFTY"
    return clean


def reconcile(
    context: VisualContext,
    *,
    market_symbol: str,
    market_timeframe: str,
    decision_timestamp: pd.Timestamp,
    max_age_seconds: float = 30.0,
    market_price: float | None = None,
    max_price_discrepancy_pct: float = 0.015,  # 1.5% max price divergence between screen and feed
    min_confidence: float | None = None,
    require_chart: bool = False,
) -> ReconciliationResult:
    """Reconcile screen identity/freshness/price against authoritative market context.

    Freshness is inclusive at the configured boundary: age == max_age_seconds
    is usable. Any future observation, stale observation, missing identity,
    invalid timeframe, or explicit identity/price mismatch fails closed.
    """

    decision_timestamp = pd.Timestamp(decision_timestamp)
    if decision_timestamp.tzinfo is None:
        raise ValueError("decision_timestamp must be timezone-aware")
    if max_age_seconds < 0:
        raise ValueError("max_age_seconds must be non-negative")

    market_symbol = market_symbol.strip().upper()
    market_timeframe = market_timeframe.strip()
    reasons: list[str] = []
    discrepancies: list[ReconciliationDiscrepancy] = []

    if not market_symbol:
        reasons.append("MARKET_SYMBOL_INVALID")
        discrepancies.append(
            ReconciliationDiscrepancy(
                code=ReconciliationReasonCode.MISSING_CANONICAL_DATA,
                field_name="symbol",
                severity=ReconciliationSeverity.HIGH,
                message="Canonical market symbol is empty or invalid",
                canonical_value=market_symbol,
            )
        )
    if not market_timeframe:
        reasons.append("MARKET_TIMEFRAME_INVALID")
        discrepancies.append(
            ReconciliationDiscrepancy(
                code=ReconciliationReasonCode.MISSING_CANONICAL_DATA,
                field_name="timeframe",
                severity=ReconciliationSeverity.HIGH,
                message="Canonical market timeframe is empty",
                canonical_value=market_timeframe,
            )
        )

    normalized_market_timeframe = normalize_timeframe(market_timeframe)
    if market_timeframe and normalized_market_timeframe is None:
        reasons.append("MARKET_TIMEFRAME_INVALID")
        discrepancies.append(
            ReconciliationDiscrepancy(
                code=ReconciliationReasonCode.INVALID_FIELD_VALUE,
                field_name="timeframe",
                severity=ReconciliationSeverity.HIGH,
                message=f"Canonical market timeframe '{market_timeframe}' cannot be normalized",
                canonical_value=market_timeframe,
            )
        )

    observed_at = pd.Timestamp(context.observed_at)
    if observed_at.tzinfo is None:
        reasons.append("SCREEN_TIMESTAMP_UNAVAILABLE")
        discrepancies.append(
            ReconciliationDiscrepancy(
                code=ReconciliationReasonCode.TIMESTAMP_UNAVAILABLE,
                field_name="observed_at",
                severity=ReconciliationSeverity.CRITICAL,
                message="Screen observation timestamp is missing timezone information",
            )
        )
        age = 0.0
    else:
        age = (decision_timestamp - observed_at).total_seconds()
        if age < 0:
            reasons.append("SCREEN_OBSERVATION_FROM_FUTURE")
            discrepancies.append(
                ReconciliationDiscrepancy(
                    code=ReconciliationReasonCode.FUTURE_TIMESTAMP,
                    field_name="observed_at",
                    severity=ReconciliationSeverity.CRITICAL,
                    message=(
                        f"Screen observation timestamp ({observed_at.isoformat()}) "
                        f"is in the future relative to decision timestamp ({decision_timestamp.isoformat()})"
                    ),
                    screen_value=observed_at.isoformat(),
                    canonical_value=decision_timestamp.isoformat(),
                )
            )
        elif age > max_age_seconds:
            reasons.append("SCREEN_OBSERVATION_STALE")
            discrepancies.append(
                ReconciliationDiscrepancy(
                    code=ReconciliationReasonCode.STALE_OBSERVATION,
                    field_name="observed_at",
                    severity=ReconciliationSeverity.HIGH,
                    message=f"Screen observation age ({age:.1f}s) exceeds maximum allowed age ({max_age_seconds:.1f}s)",
                    screen_value=age,
                    canonical_value=max_age_seconds,
                )
            )

    screen_symbol = (
        context.symbol.strip().upper() if context.symbol is not None else None
    )
    screen_timeframe = (
        normalize_timeframe(context.timeframe)
        if context.timeframe is not None
        else None
    )

    norm_screen_sym = _normalize_instrument_symbol(screen_symbol)
    norm_market_sym = _normalize_instrument_symbol(market_symbol)
    symbol_match = (
        None
        if screen_symbol is None
        else bool(norm_screen_sym and norm_market_sym and norm_screen_sym == norm_market_sym)
    )
    timeframe_match = (
        None
        if context.timeframe is None
        else screen_timeframe is not None
        and normalized_market_timeframe is not None
        and screen_timeframe == normalized_market_timeframe
    )

    if screen_symbol is None or not screen_symbol:
        reasons.append("SCREEN_SYMBOL_MISSING")
        discrepancies.append(
            ReconciliationDiscrepancy(
                code=ReconciliationReasonCode.INVALID_FIELD_VALUE,
                field_name="symbol",
                severity=ReconciliationSeverity.HIGH,
                message="Screen observation has missing or empty symbol",
                screen_value=None,
                canonical_value=market_symbol,
            )
        )
    elif symbol_match is False:
        reasons.append("SCREEN_SYMBOL_MISMATCH")
        discrepancies.append(
            ReconciliationDiscrepancy(
                code=ReconciliationReasonCode.SYMBOL_MISMATCH,
                field_name="symbol",
                severity=ReconciliationSeverity.CRITICAL,
                message=f"Screen symbol '{screen_symbol}' does not match canonical market symbol '{market_symbol}'",
                screen_value=screen_symbol,
                canonical_value=market_symbol,
            )
        )

    if context.timeframe is None or not context.timeframe.strip():
        reasons.append("SCREEN_TIMEFRAME_MISSING")
        discrepancies.append(
            ReconciliationDiscrepancy(
                code=ReconciliationReasonCode.INVALID_FIELD_VALUE,
                field_name="timeframe",
                severity=ReconciliationSeverity.HIGH,
                message="Screen observation timeframe is missing",
                screen_value=None,
                canonical_value=market_timeframe,
            )
        )
    elif screen_timeframe is None:
        reasons.append("SCREEN_TIMEFRAME_INVALID")
        discrepancies.append(
            ReconciliationDiscrepancy(
                code=ReconciliationReasonCode.INVALID_FIELD_VALUE,
                field_name="timeframe",
                severity=ReconciliationSeverity.HIGH,
                message=f"Screen timeframe '{context.timeframe}' cannot be normalized",
                screen_value=context.timeframe,
                canonical_value=market_timeframe,
            )
        )
    elif timeframe_match is False:
        reasons.append("SCREEN_TIMEFRAME_MISMATCH")
        discrepancies.append(
            ReconciliationDiscrepancy(
                code=ReconciliationReasonCode.TIMEFRAME_MISMATCH,
                field_name="timeframe",
                severity=ReconciliationSeverity.HIGH,
                message=f"Screen timeframe '{screen_timeframe}' does not match canonical timeframe '{normalized_market_timeframe}'",
                screen_value=screen_timeframe,
                canonical_value=normalized_market_timeframe,
            )
        )

    # Chart detection validation
    if require_chart and not context.chart_detected:
        reasons.append("SCREEN_CHART_NOT_DETECTED")
        discrepancies.append(
            ReconciliationDiscrepancy(
                code=ReconciliationReasonCode.AMBIGUOUS_CHART,
                field_name="chart",
                severity=ReconciliationSeverity.MEDIUM,
                message="Chart region was not detected in screen observation",
                screen_value=False,
                canonical_value=True,
            )
        )

    # Region occlusion / clipping validation from layout if present
    if context.layout is not None:
        layout_status = str(getattr(context.layout, "status", "ok")).upper()
        if layout_status == "OCCLUDED":
            reasons.append("SCREEN_CHART_OCCLUDED")
            discrepancies.append(
                ReconciliationDiscrepancy(
                    code=ReconciliationReasonCode.REGION_OCCLUDED,
                    field_name="layout",
                    severity=ReconciliationSeverity.MEDIUM,
                    message="Chart region is occluded by overlaying window or panel",
                    screen_value=layout_status,
                    diagnostics={"layout_type": context.layout.layout_type},
                )
            )
        elif layout_status == "CLIPPED":
            reasons.append("SCREEN_CHART_CLIPPED")
            discrepancies.append(
                ReconciliationDiscrepancy(
                    code=ReconciliationReasonCode.REGION_CLIPPED,
                    field_name="layout",
                    severity=ReconciliationSeverity.MEDIUM,
                    message="Chart region is clipped at display or window boundary",
                    screen_value=layout_status,
                    diagnostics={"layout_type": context.layout.layout_type},
                )
            )

    # Price reconciliation when both market_price and screen LTP are available
    price_match: bool | None = None
    price_discrepancy_pct: float | None = None
    screen_ltp = context.trade_fields.ltp if hasattr(context, "trade_fields") else None

    if market_price is not None and screen_ltp is not None and market_price > 0:
        price_discrepancy_pct = abs(screen_ltp - market_price) / market_price
        if price_discrepancy_pct > max_price_discrepancy_pct:
            price_match = False
            reasons.append(f"SCREEN_PRICE_DISCREPANCY_{price_discrepancy_pct*100:.1f}PCT")
            discrepancies.append(
                ReconciliationDiscrepancy(
                    code=ReconciliationReasonCode.PRICE_MISMATCH,
                    field_name="ltp",
                    severity=ReconciliationSeverity.HIGH,
                    message=(
                        f"Screen LTP {screen_ltp} diverges by {price_discrepancy_pct*100:.2f}% "
                        f"from canonical price {market_price} (max allowed {max_price_discrepancy_pct*100:.2f}%)"
                    ),
                    screen_value=screen_ltp,
                    canonical_value=market_price,
                    diagnostics={"discrepancy_pct": str(round(price_discrepancy_pct, 4))},
                )
            )
        else:
            price_match = True

    # Minimum confidence validation
    if min_confidence is not None and context.confidence.overall < min_confidence:
        reasons.append("SCREEN_CONFIDENCE_LOW")
        discrepancies.append(
            ReconciliationDiscrepancy(
                code=ReconciliationReasonCode.LOW_EXTRACTION_CONFIDENCE,
                field_name="confidence",
                severity=ReconciliationSeverity.MEDIUM,
                message=f"Screen overall confidence {context.confidence.overall:.2f} is below threshold {min_confidence:.2f}",
                screen_value=context.confidence.overall,
                canonical_value=min_confidence,
            )
        )

    # Deterministic highest severity resolution
    if discrepancies:
        severity = max(
            (d.severity for d in discrepancies),
            key=lambda s: _SEVERITY_ORDER.get(s, 0),
        )
    else:
        severity = ReconciliationSeverity.INFO

    status = "MATCH" if not reasons else "MISMATCH"
    return ReconciliationResult(
        status=status,
        symbol_match=symbol_match,
        timeframe_match=timeframe_match,
        age_seconds=age,
        reasons=tuple(reasons),
        price_match=price_match,
        price_discrepancy_pct=price_discrepancy_pct,
        screen_ltp=screen_ltp,
        market_price=market_price,
        discrepancies=tuple(discrepancies),
        severity=severity,
    )
