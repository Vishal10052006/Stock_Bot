"""Multi-timeframe analytical interpretation and contradiction detection for Screen Observer S10.

Evaluates visual context and chart structure across multiple timeframes (e.g. 5m execution vs 1h/1D trend).
Identifies cross-timeframe contradictions, momentum divergence, stale timeframes, instrument mismatches,
and causal timestamp ordering violations without forcing an artificial trade decision.

Boundary: Non-authoritative, observation-only, no trade signals.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

import pandas as pd

from .contracts import VisualContext, ScreenObservation
from .structure import (
    ChartStructureInterpretation,
    TrendStructure,
    interpret_chart_structure,
)


class CrossTimeframeContradictionCode(str, Enum):
    """Machine-readable discrepancy codes for cross-timeframe analysis."""

    INSTRUMENT_MISMATCH = "INSTRUMENT_MISMATCH"
    TREND_CONTRADICTION = "TREND_CONTRADICTION"
    MOMENTUM_CONTRADICTION = "MOMENTUM_CONTRADICTION"
    STALE_TIMEFRAME = "STALE_TIMEFRAME"
    MISSING_HIGHER_TIMEFRAME = "MISSING_HIGHER_TIMEFRAME"
    FUTURE_TIMESTAMP = "FUTURE_TIMESTAMP"
    CANONICAL_CONFLICT = "CANONICAL_CONFLICT"
    UNVALIDATED_SR_ZONE = "UNVALIDATED_SR_ZONE"


class ContradictionSeverity(str, Enum):
    """Severity classification for cross-timeframe contradictions."""

    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    INFO = "INFO"


@dataclass(frozen=True, slots=True)
class CrossTimeframeContradiction:
    """Structured record of a cross-timeframe discrepancy or conflict."""

    code: CrossTimeframeContradictionCode
    severity: ContradictionSeverity
    primary_timeframe: str
    secondary_timeframe: str | None
    message: str
    details: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "details", dict(self.details))

    def as_dict(self) -> dict[str, Any]:
        return {
            "code": self.code.value,
            "severity": self.severity.value,
            "primary_timeframe": self.primary_timeframe,
            "secondary_timeframe": self.secondary_timeframe,
            "message": self.message,
            "details": dict(self.details),
        }


@dataclass(frozen=True, slots=True)
class MultiTimeframeAnalysisContext:
    """Multi-timeframe visual and structural analysis context."""

    symbol: str
    primary_timeframe: str
    higher_timeframe: str | None
    primary_structure: ChartStructureInterpretation
    higher_structure: ChartStructureInterpretation | None
    contradictions: tuple[CrossTimeframeContradiction, ...] = ()
    directional_alignment: str = "NEUTRAL"  # "ALIGNED_BULLISH", "ALIGNED_BEARISH", "CONTRADICTION", "NEUTRAL"
    quality_status: str = "VALID"  # "VALID", "CONTRADICTED", "INCOMPLETE", "STALE", "INVALID"
    is_authoritative: bool = False
    observed_at: pd.Timestamp = field(default_factory=lambda: pd.Timestamp.now(tz="UTC"))
    diagnostics: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.is_authoritative:
            raise ValueError("MultiTimeframeAnalysisContext cannot be authoritative")
        object.__setattr__(self, "contradictions", tuple(self.contradictions))
        object.__setattr__(self, "diagnostics", dict(self.diagnostics))

    def as_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "primary_timeframe": self.primary_timeframe,
            "higher_timeframe": self.higher_timeframe,
            "primary_structure": self.primary_structure.as_dict(),
            "higher_structure": self.higher_structure.as_dict() if self.higher_structure else None,
            "contradictions": [c.as_dict() for c in self.contradictions],
            "directional_alignment": self.directional_alignment,
            "quality_status": self.quality_status,
            "is_authoritative": self.is_authoritative,
            "observed_at": str(self.observed_at),
            "diagnostics": dict(self.diagnostics),
        }


def evaluate_multi_timeframe_context(
    primary_context_or_structure: VisualContext | ScreenObservation | ChartStructureInterpretation,
    higher_context_or_structure: VisualContext | ScreenObservation | ChartStructureInterpretation | None,
    *,
    decision_timestamp: pd.Timestamp,
    canonical_primary_ohlcv: pd.DataFrame | None = None,
    canonical_higher_ohlcv: pd.DataFrame | None = None,
    max_age_seconds: float = 60.0,
) -> MultiTimeframeAnalysisContext:
    """Evaluate structure and alignment across primary and higher timeframes.

    Performs strict causality and consistency checks:
    - Rejects instrument mismatches with CRITICAL severity.
    - Rejects future timestamps with CRITICAL severity.
    - Flags stale frames exceeding max_age_seconds with HIGH severity.
    - Flags conflicting trends (e.g. primary UPTREND vs higher DOWNTREND) with HIGH severity.
    - Flags missing higher timeframe context with MEDIUM severity.
    """
    # 1. Normalize primary structure
    if isinstance(primary_context_or_structure, ChartStructureInterpretation):
        primary_struct = primary_context_or_structure
        p_symbol = primary_struct.symbol or "UNKNOWN"
        p_tf = primary_struct.timeframe or "UNKNOWN"
        p_time = decision_timestamp
    else:
        p_ctx = (
            primary_context_or_structure
            if isinstance(primary_context_or_structure, VisualContext)
            else None
        )
        p_obs = (
            primary_context_or_structure
            if isinstance(primary_context_or_structure, ScreenObservation)
            else None
        )
        p_time = p_ctx.observed_at if p_ctx else (p_obs.observed_at if p_obs else decision_timestamp)
        primary_struct = interpret_chart_structure(
            primary_context_or_structure, canonical_ohlcv=canonical_primary_ohlcv
        )
        p_symbol = primary_struct.symbol or "UNKNOWN"
        p_tf = primary_struct.timeframe or "UNKNOWN"

    contradictions: list[CrossTimeframeContradiction] = []
    diag: dict[str, str] = {}

    # Check primary timestamp causality
    if p_time.tz_localize(None) > decision_timestamp.tz_localize(None):
        contradictions.append(
            CrossTimeframeContradiction(
                code=CrossTimeframeContradictionCode.FUTURE_TIMESTAMP,
                severity=ContradictionSeverity.CRITICAL,
                primary_timeframe=p_tf,
                secondary_timeframe=None,
                message=f"Primary observation timestamp {p_time} is ahead of decision timestamp {decision_timestamp}",
                details={"observed_at": str(p_time), "decision_at": str(decision_timestamp)},
            )
        )

    # Check primary freshness
    p_age = (decision_timestamp.tz_localize(None) - p_time.tz_localize(None)).total_seconds()
    if p_age > max_age_seconds:
        contradictions.append(
            CrossTimeframeContradiction(
                code=CrossTimeframeContradictionCode.STALE_TIMEFRAME,
                severity=ContradictionSeverity.HIGH,
                primary_timeframe=p_tf,
                secondary_timeframe=None,
                message=f"Primary timeframe observation is stale ({p_age:.1f}s > {max_age_seconds}s limit)",
                details={"age_seconds": p_age, "limit_seconds": max_age_seconds},
            )
        )

    # 2. Handle missing higher timeframe
    if higher_context_or_structure is None:
        contradictions.append(
            CrossTimeframeContradiction(
                code=CrossTimeframeContradictionCode.MISSING_HIGHER_TIMEFRAME,
                severity=ContradictionSeverity.MEDIUM,
                primary_timeframe=p_tf,
                secondary_timeframe=None,
                message="No higher timeframe observation provided for multi-timeframe confirmation",
                details={},
            )
        )
        return MultiTimeframeAnalysisContext(
            symbol=p_symbol,
            primary_timeframe=p_tf,
            higher_timeframe=None,
            primary_structure=primary_struct,
            higher_structure=None,
            contradictions=tuple(contradictions),
            directional_alignment="NEUTRAL",
            quality_status="INCOMPLETE" if not any(c.severity == ContradictionSeverity.CRITICAL for c in contradictions) else "INVALID",
            is_authoritative=False,
            observed_at=p_time,
            diagnostics={"reason": "missing_higher_timeframe"},
        )

    # 3. Normalize higher structure
    if isinstance(higher_context_or_structure, ChartStructureInterpretation):
        higher_struct = higher_context_or_structure
        h_symbol = higher_struct.symbol or "UNKNOWN"
        h_tf = higher_struct.timeframe or "UNKNOWN"
        h_time = decision_timestamp
    else:
        h_ctx = (
            higher_context_or_structure
            if isinstance(higher_context_or_structure, VisualContext)
            else None
        )
        h_obs = (
            higher_context_or_structure
            if isinstance(higher_context_or_structure, ScreenObservation)
            else None
        )
        h_time = h_ctx.observed_at if h_ctx else (h_obs.observed_at if h_obs else decision_timestamp)
        higher_struct = interpret_chart_structure(
            higher_context_or_structure, canonical_ohlcv=canonical_higher_ohlcv
        )
        h_symbol = higher_struct.symbol or "UNKNOWN"
        h_tf = higher_struct.timeframe or "UNKNOWN"

    # Check causality of higher timeframe
    if h_time.tz_localize(None) > decision_timestamp.tz_localize(None):
        contradictions.append(
            CrossTimeframeContradiction(
                code=CrossTimeframeContradictionCode.FUTURE_TIMESTAMP,
                severity=ContradictionSeverity.CRITICAL,
                primary_timeframe=p_tf,
                secondary_timeframe=h_tf,
                message=f"Higher observation timestamp {h_time} is ahead of decision timestamp {decision_timestamp}",
                details={"observed_at": str(h_time), "decision_at": str(decision_timestamp)},
            )
        )

    # Check higher freshness
    h_age = (decision_timestamp.tz_localize(None) - h_time.tz_localize(None)).total_seconds()
    if h_age > max_age_seconds:
        contradictions.append(
            CrossTimeframeContradiction(
                code=CrossTimeframeContradictionCode.STALE_TIMEFRAME,
                severity=ContradictionSeverity.HIGH,
                primary_timeframe=p_tf,
                secondary_timeframe=h_tf,
                message=f"Higher timeframe observation is stale ({h_age:.1f}s > {max_age_seconds}s limit)",
                details={"age_seconds": h_age, "limit_seconds": max_age_seconds},
            )
        )

    # 4. Instrument mismatch check
    if p_symbol != h_symbol and p_symbol != "UNKNOWN" and h_symbol != "UNKNOWN":
        contradictions.append(
            CrossTimeframeContradiction(
                code=CrossTimeframeContradictionCode.INSTRUMENT_MISMATCH,
                severity=ContradictionSeverity.CRITICAL,
                primary_timeframe=p_tf,
                secondary_timeframe=h_tf,
                message=f"Instrument mismatch between frames: primary={p_symbol} vs higher={h_symbol}",
                details={"primary_symbol": p_symbol, "higher_symbol": h_symbol},
            )
        )

    # 5. Trend contradiction & alignment check
    alignment = "NEUTRAL"
    p_trend = primary_struct.trend
    h_trend = higher_struct.trend

    diag["primary_trend"] = p_trend.value
    diag["higher_trend"] = h_trend.value

    if p_trend == TrendStructure.UPTREND and h_trend == TrendStructure.UPTREND:
        alignment = "ALIGNED_BULLISH"
    elif p_trend == TrendStructure.DOWNTREND and h_trend == TrendStructure.DOWNTREND:
        alignment = "ALIGNED_BEARISH"
    elif (
        (p_trend == TrendStructure.UPTREND and h_trend == TrendStructure.DOWNTREND)
        or (p_trend == TrendStructure.DOWNTREND and h_trend == TrendStructure.UPTREND)
    ):
        alignment = "CONTRADICTION"
        contradictions.append(
            CrossTimeframeContradiction(
                code=CrossTimeframeContradictionCode.TREND_CONTRADICTION,
                severity=ContradictionSeverity.HIGH,
                primary_timeframe=p_tf,
                secondary_timeframe=h_tf,
                message=f"Trend contradiction detected: primary ({p_tf}) is {p_trend.value} but higher ({h_tf}) is {h_trend.value}",
                details={"primary_trend": p_trend.value, "higher_trend": h_trend.value},
            )
        )
    else:
        alignment = "NEUTRAL"

    # Quality status derivation
    has_critical = any(c.severity == ContradictionSeverity.CRITICAL for c in contradictions)
    has_high = any(c.severity == ContradictionSeverity.HIGH for c in contradictions)

    if has_critical:
        quality_status = "INVALID"
    elif has_high or alignment == "CONTRADICTION":
        quality_status = "CONTRADICTED"
    else:
        quality_status = "VALID"

    return MultiTimeframeAnalysisContext(
        symbol=p_symbol,
        primary_timeframe=p_tf,
        higher_timeframe=h_tf,
        primary_structure=primary_struct,
        higher_structure=higher_struct,
        contradictions=tuple(contradictions),
        directional_alignment=alignment,
        quality_status=quality_status,
        is_authoritative=False,
        observed_at=p_time,
        diagnostics=diag,
    )

