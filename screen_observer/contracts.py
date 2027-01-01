"""Typed contracts for Screen Observer.

The observer is an information producer only. It has no strategy, risk,
safety, broker, or execution authority.

References:
- Screen Intelligence roadmap: S09 Visual-context contract, S11 confidence.
- TRADING_SPECIFICATION.md: causality and timestamp rules.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Mapping, Sequence

from .ocr import OCRResult
from .evidence import CandleVisualEvidence, IndicatorEvidence, TimeframeEvidence

import pandas as pd


class ObserverState(str, Enum):
    """Observable lifecycle states for Screen Observer."""
    STOPPED = "STOPPED"
    READY = "READY"
    CAPTURING = "CAPTURING"
    DEGRADED = "DEGRADED"
    STALE = "STALE"
    NO_WINDOW = "NO_WINDOW"
    PAUSED = "PAUSED"
    ERROR = "ERROR"



def _timestamp(value: pd.Timestamp) -> pd.Timestamp:
    ts = pd.Timestamp(value)
    if ts.tzinfo is None:
        raise ValueError("screen timestamps must be timezone-aware")
    return ts


@dataclass(frozen=True, slots=True)
class WindowObservation:
    title: str
    application: str
    left: int
    top: int
    width: int
    height: int
    is_active: bool = True

    def __post_init__(self) -> None:
        if not self.title.strip():
            raise ValueError("window title must not be empty")
        if self.width <= 0 or self.height <= 0:
            raise ValueError("window dimensions must be positive")


@dataclass(frozen=True, slots=True)
class IndicatorPanel:
    """Localized indicator sub-panel or main price panel on a chart."""

    panel_id: str                      # e.g. "main_price", "subpanel_1"
    panel_type: str                    # "price" or "indicator"
    bbox: tuple[int, int, int, int]    # (left, top, width, height) in pixels
    normalized_bbox: tuple[float, float, float, float]  # (norm_left, norm_top, norm_width, norm_height)
    indicators: tuple[str, ...] = ()
    raw_labels: tuple[str, ...] = ()
    params: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    confidence: float = 0.0
    status: str = "ok"                 # "ok", "occluded", "ambiguous", "unavailable"

    def __post_init__(self) -> None:
        object.__setattr__(self, "indicators", tuple(self.indicators))
        object.__setattr__(self, "raw_labels", tuple(self.raw_labels))
        object.__setattr__(self, "params", dict(self.params))
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError("panel confidence must be in [0, 1]")
        if len(self.bbox) != 4 or any(x < 0 for x in self.bbox[:2]) or any(x <= 0 for x in self.bbox[2:]):
            raise ValueError("panel bbox must contain non-negative coordinates and positive dimensions")


@dataclass(frozen=True, slots=True)
class ChartLayout:
    """Overall chart window layout and panel arrangement."""

    layout_type: str = "single"        # "single", "split_horizontal", "split_vertical", "upstox_dock", "unknown"
    panels: tuple[IndicatorPanel, ...] = ()
    main_chart_bbox: tuple[int, int, int, int] | None = None
    normalized_main_bbox: tuple[float, float, float, float] | None = None
    confidence: float = 0.0
    status: str = "ok"                 # "ok", "clipped", "occluded", "ambiguous", "unavailable"
    provenance: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "panels", tuple(self.panels))
        object.__setattr__(self, "provenance", dict(self.provenance))
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError("layout confidence must be in [0, 1]")


@dataclass(frozen=True, slots=True)
class ChartObservation:
    detected: bool
    left: int | None = None
    top: int | None = None
    width: int | None = None
    height: int | None = None
    confidence: float = 0.0
    status: str = "ok"                 # "ok", "clipped", "occluded", "ambiguous", "not_detected"
    normalized_bbox: tuple[float, float, float, float] | None = None
    layout: ChartLayout | None = None
    panels: tuple[IndicatorPanel, ...] = ()

    def __post_init__(self) -> None:
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError("chart confidence must be in [0, 1]")
        if self.detected and any(
            value is None for value in (self.left, self.top, self.width, self.height)
        ):
            raise ValueError("detected chart requires a complete region")
        object.__setattr__(self, "panels", tuple(self.panels))


@dataclass(frozen=True, slots=True)
class FieldUncertainty:
    """Field-level uncertainty contract for screen-derived observations.

    Distinguishes extraction confidence from semantic interpretation and canonical reconciliation.
    States: OK, UNKNOWN, UNAVAILABLE, AMBIGUOUS, INVALID.
    """

    field_name: str
    value: Any
    confidence: float
    status: str = "OK"  # "OK", "UNKNOWN", "UNAVAILABLE", "AMBIGUOUS", "INVALID"
    source: str = "ocr"  # "ocr", "layout", "visual_detector", "derived"
    is_authoritative: bool = False
    error: str | None = None
    diagnostics: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not 0.0 <= float(self.confidence) <= 1.0:
            raise ValueError(f"{self.field_name} confidence must be in [0, 1]")
        if self.is_authoritative:
            raise ValueError("screen observation fields cannot be authoritative")
        object.__setattr__(self, "diagnostics", dict(self.diagnostics))

    def as_dict(self) -> dict[str, Any]:
        return {
            "field_name": self.field_name,
            "value": self.value,
            "confidence": self.confidence,
            "status": self.status,
            "source": self.source,
            "is_authoritative": self.is_authoritative,
            "error": self.error,
            "diagnostics": dict(self.diagnostics),
        }


class ReconciliationReasonCode(str, Enum):
    """Machine-readable discrepancy codes for screen-to-market reconciliation."""

    SYMBOL_MISMATCH = "SYMBOL_MISMATCH"
    TIMEFRAME_MISMATCH = "TIMEFRAME_MISMATCH"
    STALE_OBSERVATION = "STALE_OBSERVATION"
    AMBIGUOUS_CHART = "AMBIGUOUS_CHART"
    PRICE_MISMATCH = "PRICE_MISMATCH"
    MISSING_CANONICAL_DATA = "MISSING_CANONICAL_DATA"
    LOW_EXTRACTION_CONFIDENCE = "LOW_EXTRACTION_CONFIDENCE"
    REGION_OCCLUDED = "REGION_OCCLUDED"
    REGION_CLIPPED = "REGION_CLIPPED"
    TIMESTAMP_UNAVAILABLE = "TIMESTAMP_UNAVAILABLE"
    INVALID_FIELD_VALUE = "INVALID_FIELD_VALUE"
    FUTURE_TIMESTAMP = "FUTURE_TIMESTAMP"


class ReconciliationSeverity(str, Enum):
    """Severity classification for reconciliation discrepancies."""

    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    INFO = "INFO"


@dataclass(frozen=True, slots=True)
class ReconciliationDiscrepancy:
    """Structured machine-readable discrepancy for reconciliation failures."""

    code: ReconciliationReasonCode
    field_name: str
    severity: ReconciliationSeverity
    message: str
    screen_value: Any = None
    canonical_value: Any = None
    diagnostics: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "diagnostics", dict(self.diagnostics))

    def as_dict(self) -> dict[str, Any]:
        return {
            "code": self.code.value if hasattr(self.code, "value") else str(self.code),
            "field": self.field_name,
            "severity": self.severity.value if hasattr(self.severity, "value") else str(self.severity),
            "message": self.message,
            "screen_value": self.screen_value,
            "canonical_value": self.canonical_value,
            "diagnostics": dict(self.diagnostics),
        }


@dataclass(frozen=True, slots=True)
class CandleObservation:
    bullish: int = 0
    bearish: int = 0
    confidence: float = 0.0

    def __post_init__(self) -> None:
        if self.bullish < 0 or self.bearish < 0:
            raise ValueError("candle counts cannot be negative")
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError("candle confidence must be in [0, 1]")


@dataclass(frozen=True, slots=True)
class ScreenConfidence:
    overall: float
    symbol: float = 0.0
    timeframe: float = 0.0
    chart: float = 0.0
    candles: float = 0.0
    indicators: float = 0.0
    ocr: float = 0.0
    fields: Mapping[str, FieldUncertainty] = field(default_factory=dict)
    calibration_status: str = "NOT_ESTABLISHED"  # NOT_ESTABLISHED, CALIBRATED, UNCALIBRATED

    def __post_init__(self) -> None:
        for value in (
            self.overall,
            self.symbol,
            self.timeframe,
            self.chart,
            self.candles,
            self.indicators,
            self.ocr,
        ):
            if not 0.0 <= float(value) <= 1.0:
                raise ValueError("screen confidence values must be in [0, 1]")
        object.__setattr__(self, "fields", dict(self.fields))

    def as_dict(self) -> dict[str, Any]:
        return {
            "overall": self.overall,
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "chart": self.chart,
            "candles": self.candles,
            "indicators": self.indicators,
            "ocr": self.ocr,
            "calibration_status": self.calibration_status,
            "fields": {k: v.as_dict() for k, v in self.fields.items()},
        }


@dataclass(frozen=True, slots=True)
class VisibleTradeFields:
    """Visually observed UI trade/order fields.
    
    All values are OBSERVED_SCREEN data only. Never authoritative exchange data.
    """
    ltp: float | None = None
    order_status: str = "UNKNOWN"  # PENDING, FILLED, CANCELLED, REJECTED, OPEN, UNKNOWN
    quantity: float | None = None
    order_type: str | None = None   # BUY, SELL, LIMIT, MARKET, etc.
    confidence: float = 0.0
    provenance: str = "OBSERVED_SCREEN"

    def __post_init__(self) -> None:
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError("confidence must be in [0, 1]")
        if self.ltp is not None and self.ltp < 0:
            raise ValueError("ltp cannot be negative")
        if self.quantity is not None and self.quantity < 0:
            raise ValueError("quantity cannot be negative")


@dataclass(frozen=True, slots=True)
class OrderFormObservation:
    """Detected order entry form or buy/sell controls.
    
    CRITICAL SAFEGUARD:
    An order form or Buy/Sell button visible on screen NEVER implies
    that an order was executed, filled, or placed. It indicates ONLY that
    the controls are visually rendered in the UI.
    """
    detected: bool = False
    button_label: str | None = None  # e.g. "BUY", "SELL", "PLACE ORDER"
    has_input_fields: bool = False
    confidence: float = 0.0
    is_executed_trade: bool = False  # Enforced False: UI controls NEVER imply execution

    def __post_init__(self) -> None:
        if self.is_executed_trade:
            raise ValueError("OrderFormObservation cannot represent an executed trade")
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError("order form confidence must be in [0, 1]")


@dataclass(frozen=True, slots=True)
class ScreenObservation:
    observed_at: pd.Timestamp
    image: Any = None
    windows: tuple[WindowObservation, ...] = ()
    target_window: WindowObservation | None = None
    chart: ChartObservation = field(default_factory=lambda: ChartObservation(False))
    ocr_text: tuple[str, ...] = ()
    symbol: str | None = None
    timeframe: str | None = None
    indicators: tuple[str, ...] = ()
    candles: CandleObservation = field(default_factory=CandleObservation)
    confidence: ScreenConfidence = field(
        default_factory=lambda: ScreenConfidence(overall=0.0)
    )
    ocr_result: OCRResult | None = None
    candle_evidence: CandleVisualEvidence | None = None
    indicator_evidence: tuple[IndicatorEvidence, ...] = ()
    timeframe_evidence: TimeframeEvidence | None = None
    trade_fields: VisibleTradeFields = field(default_factory=VisibleTradeFields)
    order_form: OrderFormObservation = field(default_factory=OrderFormObservation)
    field_uncertainties: Mapping[str, FieldUncertainty] = field(default_factory=dict)
    status: str = "OBSERVED"  # OBSERVED, NO_TARGET_WINDOW, CAPTURE_FAILED, PERMISSION_DENIED, DUPLICATE_FRAME
    error: str | None = None
    frame_hash: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "observed_at", _timestamp(self.observed_at))
        if self.symbol is not None:
            object.__setattr__(self, "symbol", self.symbol.strip().upper())
        object.__setattr__(self, "ocr_text", tuple(self.ocr_text))
        object.__setattr__(self, "indicators", tuple(self.indicators))
        object.__setattr__(self, "indicator_evidence", tuple(self.indicator_evidence))
        object.__setattr__(self, "field_uncertainties", dict(self.field_uncertainties))


@dataclass(frozen=True, slots=True)
class VisualContext:
    """Validated visual context passed downstream as observation data."""

    observed_at: pd.Timestamp
    symbol: str | None
    timeframe: str | None
    indicators: tuple[str, ...]
    chart_detected: bool
    candle_observation: CandleObservation
    confidence: ScreenConfidence
    trade_fields: VisibleTradeFields = field(default_factory=VisibleTradeFields)
    order_form: OrderFormObservation = field(default_factory=OrderFormObservation)
    field_uncertainties: Mapping[str, FieldUncertainty] = field(default_factory=dict)
    provenance: Mapping[str, str] = field(default_factory=dict)
    status: str = "OBSERVED"
    error: str | None = None
    frame_hash: str | None = None
    layout: ChartLayout | None = None
    panels: tuple[IndicatorPanel, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "observed_at", _timestamp(self.observed_at))
        if self.symbol is not None:
            object.__setattr__(self, "symbol", self.symbol.strip().upper())
        object.__setattr__(self, "indicators", tuple(self.indicators))
        object.__setattr__(self, "panels", tuple(self.panels))
        object.__setattr__(self, "provenance", dict(self.provenance))
        object.__setattr__(self, "field_uncertainties", dict(self.field_uncertainties))

    def as_dict(self) -> dict[str, Any]:
        result = {
            "observed_at": self.observed_at.isoformat(),
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "indicators": list(self.indicators),
            "chart_detected": self.chart_detected,
            "candle_bullish": self.candle_observation.bullish,
            "candle_bearish": self.candle_observation.bearish,
            "confidence": self.confidence.as_dict(),
            "field_uncertainties": {k: v.as_dict() for k, v in self.field_uncertainties.items()},
            "trade_fields": {
                "ltp": self.trade_fields.ltp,
                "order_status": self.trade_fields.order_status,
                "quantity": self.trade_fields.quantity,
                "order_type": self.trade_fields.order_type,
                "confidence": self.trade_fields.confidence,
                "provenance": self.trade_fields.provenance,
            },
            "order_form": {
                "detected": self.order_form.detected,
                "button_label": self.order_form.button_label,
                "has_input_fields": self.order_form.has_input_fields,
                "confidence": self.order_form.confidence,
                "is_executed_trade": False,
            },
            "status": self.status,
            "error": self.error,
            "frame_hash": self.frame_hash,
            "layout_type": self.layout.layout_type if self.layout else "unknown",
            "panels": [p.panel_id for p in self.panels],
            "provenance": dict(self.provenance),
        }
        return result
