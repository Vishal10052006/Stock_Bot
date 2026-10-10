"""Phase 3: Screen Intelligence tests for MAAHI in STOCK_BOT.

Validates:
1. Permission-controlled desktop observation interface for explicitly selected windows.
2. Window identification, observation timestamps, confidence, extraction provenance (OBSERVED_SCREEN).
3. OCR / vision extraction of visible symbol, LTP, order status, quantities, order form controls.
4. Ambiguous OCR, stale screens, partial windows, pop-ups return UNKNOWN rather than guessing.
5. Safeguard: Order form / Buy / Sell button visibility NEVER infers executed trade.
6. Reconciliation and discrepancy detection against canonical market snapshot when incompatible.
7. Screen observation never grants trading authority (authority="OBSERVATION_ONLY", broker_execution=False).
8. Synthetic images and mocked OCR tests without requiring a live desktop display or broker account.
"""

from __future__ import annotations

import pandas as pd
import pytest
from PIL import Image, ImageDraw

from screen_observer.contracts import (
    CandleObservation,
    OrderFormObservation,
    ScreenConfidence,
    ScreenObservation,
    VisibleTradeFields,
    VisualContext,
    WindowObservation,
)
from screen_observer.context import build_visual_context
from screen_observer.detection import WindowDetector
from screen_observer.observer import ScreenObserver
from screen_observer.ocr import OCRResult, OCRToken
from screen_observer.reconciliation import ReconciliationResult, reconcile
from screen_observer.vision import detect_order_form, detect_symbol, detect_trade_fields


def _make_synthetic_image(width: int = 800, height: int = 600) -> Image.Image:
    img = Image.new("RGB", (width, height), (30, 30, 30))
    draw = ImageDraw.Draw(img)
    # Draw simple grid
    for y in range(50, height, 50):
        draw.line((20, y, width - 20, y), fill=(60, 60, 60), width=1)
    return img


class MockCaptureBackend:
    def __init__(self, image: Image.Image | None = None) -> None:
        self.image = image or _make_synthetic_image()

    def capture(self, region: tuple[int, int, int, int] | None = None) -> Image.Image:
        return self.image


def test_permission_controlled_window_whitelist():
    """Requirement 1: Permission-controlled observation for explicitly selected windows."""
    detector = WindowDetector(
        applications=("tradingview", "upstox"),
        allowed_titles=("tradingview", "chart", "pro-trader"),
        min_width=500,
        min_height=400,
    )

    # 1. Permitted TradingView window
    w1 = WindowObservation(
        title="RELIANCE.NS 5m TradingView",
        application="tradingview",
        left=0,
        top=0,
        width=1920,
        height=1080,
    )
    assert detector.is_permitted(w1) is True

    # 2. Unpermitted application (e.g. browser showing arbitrary page)
    w2 = WindowObservation(
        title="Google Search - Python",
        application="chrome",
        left=0,
        top=0,
        width=1920,
        height=1080,
    )
    assert detector.is_permitted(w2) is False

    # 3. Permitted app but rejected title (e.g. settings / login dialog)
    w3 = WindowObservation(
        title="Settings Dialog - Popup",
        application="tradingview",
        left=100,
        top=100,
        width=600,
        height=500,
    )
    assert detector.is_permitted(w3) is False

    # 4. Partial or minimized tiny window (below min dimensions)
    w4 = WindowObservation(
        title="TradingView Quick Widget",
        application="tradingview",
        left=0,
        top=0,
        width=200,
        height=150,
    )
    assert detector.is_permitted(w4) is False

    # Selection picks the permitted window from the list
    selected = detector.select([w2, w3, w4, w1])
    assert selected == w1


def test_trade_fields_extraction_and_unknown_handling():
    """Requirement 2 & 6: OCR extraction of symbol, LTP, order status, quantities; UNKNOWN on ambiguous."""
    # Clear text with LTP, Status, and Qty
    text_clear = [
        "NSE:ITC",
        "LTP: 262.45",
        "STATUS: PENDING",
        "QTY: 100",
        "BUY LIMIT",
    ]
    ltp, status, qty, order_type, conf = detect_trade_fields(text_clear)
    assert ltp == 262.45
    assert status == "PENDING"
    assert qty == 100.0
    assert order_type == "BUY"
    assert conf > 0.70

    # Ambiguous / noise text: must return UNKNOWN and None rather than hallucinating
    text_noise = [
        "Lorem ipsum dolor sit amet",
        "Random numbers 123 456",
        "Nothing to see here",
    ]
    ltp_n, status_n, qty_n, order_type_n, conf_n = detect_trade_fields(text_noise)
    assert ltp_n is None
    assert status_n == "UNKNOWN"
    assert qty_n is None
    assert conf_n == 0.0


def test_order_form_detection_never_infers_execution():
    """Requirement 7: CRITICAL SAFEGUARD: Buy/Sell button or order form NEVER implies executed trade."""
    text_with_order_form = [
        "ITC 5m",
        "BUY",
        "LIMIT",
        "QTY: 50",
        "INTRADAY MIS",
        "PLACE ORDER",
    ]
    detected, btn_label, has_inputs, conf = detect_order_form(text_with_order_form)
    assert detected is True
    assert btn_label in ("BUY", "PLACE ORDER")
    assert has_inputs is True

    # Build OrderFormObservation
    form_obs = OrderFormObservation(
        detected=detected,
        button_label=btn_label,
        has_input_fields=has_inputs,
        confidence=conf,
        is_executed_trade=False,
    )
    assert form_obs.is_executed_trade is False

    # Attempting to set is_executed_trade=True MUST raise ValueError
    with pytest.raises(ValueError, match="cannot represent an executed trade"):
        OrderFormObservation(
            detected=True,
            button_label="BUY",
            is_executed_trade=True,
        )


def test_observed_screen_provenance_and_zero_authority():
    """Requirement 3, 4, 10: Screen data carries OBSERVED_SCREEN provenance and OBSERVATION_ONLY authority."""
    now = pd.Timestamp.now(tz="UTC")
    trade_fields = VisibleTradeFields(
        ltp=262.50,
        order_status="PENDING",
        quantity=50.0,
        confidence=0.85,
        provenance="OBSERVED_SCREEN",
    )
    assert trade_fields.provenance == "OBSERVED_SCREEN"

    obs = ScreenObservation(
        observed_at=now,
        image=None,
        symbol="ITC.NS",
        timeframe="5m",
        trade_fields=trade_fields,
    )
    context = build_visual_context(obs)
    d = context.as_dict()

    # Verify provenance and authority
    assert d["provenance"]["authority"] == "OBSERVATION_ONLY"
    assert d["provenance"]["source"] == "desktop_screen"
    assert d["trade_fields"]["provenance"] == "OBSERVED_SCREEN"
    assert d["order_form"]["is_executed_trade"] is False


def test_reconciliation_and_discrepancy_with_canonical_snapshot():
    """Requirement 5 & 9: Compare extracted values with canonical snapshot and flag discrepancies."""
    decision_time = pd.Timestamp("2026-10-10T10:00:05+05:30")
    screen_time = pd.Timestamp("2026-10-10T10:00:00+05:30")

    # Case 1: Matching symbol, timeframe, and matching price (within 1.5% tolerance)
    trade_fields_match = VisibleTradeFields(
        ltp=262.45,
        order_status="UNKNOWN",
        confidence=0.85,
    )
    ctx_match = VisualContext(
        observed_at=screen_time,
        symbol="ITC.NS",
        timeframe="5m",
        indicators=(),
        chart_detected=True,
        candle_observation=CandleObservation(),
        confidence=ScreenConfidence(overall=0.8),
        trade_fields=trade_fields_match,
    )

    res_match = reconcile(
        ctx_match,
        market_symbol="ITC.NS",
        market_timeframe="5m",
        decision_timestamp=decision_time,
        market_price=262.40,
    )
    assert res_match.status == "MATCH"
    assert res_match.price_match is True
    assert res_match.price_discrepancy_pct < 0.005

    # Case 2: Severe price discrepancy between screen LTP and authoritative feed
    trade_fields_divergent = VisibleTradeFields(
        ltp=285.00,  # ~8.6% higher than feed price of 262.40
        order_status="UNKNOWN",
        confidence=0.85,
    )
    ctx_divergent = VisualContext(
        observed_at=screen_time,
        symbol="ITC.NS",
        timeframe="5m",
        indicators=(),
        chart_detected=True,
        candle_observation=CandleObservation(),
        confidence=ScreenConfidence(overall=0.8),
        trade_fields=trade_fields_divergent,
    )

    res_divergent = reconcile(
        ctx_divergent,
        market_symbol="ITC.NS",
        market_timeframe="5m",
        decision_timestamp=decision_time,
        market_price=262.40,
        max_price_discrepancy_pct=0.015,
    )
    assert res_divergent.status == "MISMATCH"
    assert res_divergent.price_match is False
    assert any("SCREEN_PRICE_DISCREPANCY" in r for r in res_divergent.reasons)


def test_stale_screen_and_incompatible_symbols_fail_closed():
    """Requirement 6: Incompatible symbols or stale observation fail closed."""
    decision_time = pd.Timestamp("2026-10-10T10:05:00+05:30")
    stale_screen_time = pd.Timestamp("2026-10-10T10:00:00+05:30")  # 5 minutes stale

    ctx_stale = VisualContext(
        observed_at=stale_screen_time,
        symbol="ITC.NS",
        timeframe="5m",
        indicators=(),
        chart_detected=True,
        candle_observation=CandleObservation(),
        confidence=ScreenConfidence(overall=0.8),
    )

    # 30 seconds max age
    res_stale = reconcile(
        ctx_stale,
        market_symbol="ITC.NS",
        market_timeframe="5m",
        decision_timestamp=decision_time,
        max_age_seconds=30.0,
    )
    assert res_stale.status == "MISMATCH"
    assert "SCREEN_OBSERVATION_STALE" in res_stale.reasons

    # Incompatible symbol
    res_symbol = reconcile(
        ctx_stale,
        market_symbol="RELIANCE.NS",
        market_timeframe="5m",
        decision_timestamp=pd.Timestamp("2026-10-10T10:00:10+05:30"),
    )
    assert res_symbol.status == "MISMATCH"
    assert "SCREEN_SYMBOL_MISMATCH" in res_symbol.reasons

