"""Deterministic tests for Milestone 4:
Optical & Semantic Extraction Reliability (S01, S06, S13).
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from screen_observer.contracts import (
    CandleObservation,
    FieldUncertainty,
    IndicatorPanel,
    ScreenConfidence,
    ScreenObservation,
    VisibleTradeFields,
    VisualContext,
    WindowObservation,
)
from screen_observer.evidence import IndicatorEvidence, TimeframeEvidence
from screen_observer.ocr import OCRToken
from screen_observer.observer import ScreenObserver
from screen_observer.parsers import (
    clean_ocr_numeric_text,
    parse_currency_amount,
    parse_indicator_evidence_robust,
    parse_symbol_robust,
    parse_trade_fields_robust,
)
from screen_observer.reconciliation import reconcile
from screen_observer.timeframe import detect_timeframe_evidence, normalize_timeframe
from screen_observer.vision import detect_symbol, detect_trade_fields


# ---------------------------------------------------------------------------
# Task 1: Optical Extraction Reliability & Number Normalization
# ---------------------------------------------------------------------------


def test_clean_ocr_numeric_text():
    assert clean_ocr_numeric_text("2,500.50") == "2500.50"
    assert clean_ocr_numeric_text("1,25,400.00") == "125400.00"
    assert clean_ocr_numeric_text("2500,50") == "2500.50"
    assert clean_ocr_numeric_text("25O0.50") == "2500.50"
    assert clean_ocr_numeric_text("I420.00") == "1420.00"
    assert clean_ocr_numeric_text("2S00.00") == "2500.00"


def test_parse_currency_amount_rupee_symbols_and_formats():
    amount, conf, diag = parse_currency_amount("₹ 2,500.50")
    assert amount == 2500.5
    assert conf == 0.90
    assert diag["has_prefix"] == "True"

    amount, conf, diag = parse_currency_amount("RS. 1,25,000.00")
    assert amount == 125000.0
    assert conf == 0.85

    amount, conf, diag = parse_currency_amount("LTP: 262.45")
    assert amount == 262.45
    assert conf == 0.85

    amount, conf, diag = parse_currency_amount("INR 2500,50")
    assert amount == 2500.5
    assert conf == 0.85


def test_parse_currency_amount_rejects_volume_and_percentages():
    amount, _, diag = parse_currency_amount("10M")
    assert amount is None
    assert diag["reason"] == "rejected_as_volume_or_scale"

    amount, _, diag = parse_currency_amount("2.5 Cr")
    assert amount is None
    assert diag["reason"] == "rejected_as_volume_or_scale"

    amount, _, diag = parse_currency_amount("250K shares")
    assert amount is None
    assert diag["reason"] == "rejected_as_volume_or_scale"

    amount, _, diag = parse_currency_amount("+1.5%")
    assert amount is None
    assert diag["reason"] == "rejected_as_percentage"

    amount, _, diag = parse_currency_amount("-0.45%")
    assert amount is None
    assert diag["reason"] == "rejected_as_percentage"


def test_parse_currency_amount_rejects_timestamps_and_brackets():
    amount, _, diag = parse_currency_amount("09:15:00")
    assert amount is None
    assert diag["reason"] == "rejected_as_timestamp"

    amount, _, diag = parse_currency_amount("(14)")
    assert amount is None
    assert diag["reason"] == "rejected_as_indicator_params"


def test_parse_currency_amount_bounds_validation():
    # Below min_value (0.05)
    amount, _, diag = parse_currency_amount("0.01")
    assert amount is None
    assert "value_out_of_bounds" in diag["reason"]

    # Above max_value (1_000_000.0)
    amount, _, diag = parse_currency_amount("2,000,000.00")
    assert amount is None
    assert "value_out_of_bounds" in diag["reason"]


# ---------------------------------------------------------------------------
# Task 2: Semantic Extraction & Field Association
# ---------------------------------------------------------------------------


def test_indicator_parameters_and_numerical_value_separation():
    # RSI with parameter 14 and reading 58.42
    tokens = [
        OCRToken(text="RSI", confidence=95.0, left=10, top=10, width=40, height=20, block_num=1, line_num=1),
        OCRToken(text="(14)", confidence=92.0, left=55, top=10, width=30, height=20, block_num=1, line_num=1),
        OCRToken(text="58.42", confidence=90.0, left=90, top=10, width=45, height=20, block_num=1, line_num=1),
    ]

    evidences, uncertainties = parse_indicator_evidence_robust(tokens)
    assert len(evidences) == 1
    rsi = evidences[0]
    assert rsi.name == "RSI"
    assert rsi.params == ("14",)
    assert rsi.numerical_value == 58.42
    assert rsi.is_authoritative is False

    fu = uncertainties["indicator_rsi"]
    assert fu.value["params"] == ["14"]
    assert fu.value["value"] == 58.42
    assert fu.status == "OK"


def test_macd_multi_parameter_extraction():
    tokens = [
        OCRToken(text="MACD", confidence=92.0, left=10, top=10, width=50, height=20, block_num=1, line_num=1),
        OCRToken(text="(12, 26, 9)", confidence=88.0, left=65, top=10, width=80, height=20, block_num=1, line_num=1),
        OCRToken(text="14.25", confidence=85.0, left=150, top=10, width=40, height=20, block_num=1, line_num=1),
    ]

    evidences, _ = parse_indicator_evidence_robust(tokens)
    assert len(evidences) == 1
    macd = evidences[0]
    assert macd.name == "MACD"
    assert macd.params == ("12", "26", "9")
    assert macd.numerical_value == 14.25


def test_indicator_panel_spatial_association():
    panel_price = IndicatorPanel(
        panel_id="main_price",
        panel_type="price",
        bbox=(0, 0, 800, 400),
        normalized_bbox=(0.0, 0.0, 1.0, 0.67),
    )
    panel_rsi = IndicatorPanel(
        panel_id="subpanel_rsi",
        panel_type="indicator",
        bbox=(0, 401, 800, 200),
        normalized_bbox=(0.0, 0.67, 1.0, 0.33),
    )

    tokens = [
        # EMA in main price panel (y=50)
        OCRToken(text="EMA", confidence=90.0, left=20, top=50, width=40, height=20, block_num=1, line_num=1),
        OCRToken(text="(20)", confidence=90.0, left=65, top=50, width=30, height=20, block_num=1, line_num=1),
        OCRToken(text="2510.30", confidence=90.0, left=100, top=50, width=50, height=20, block_num=1, line_num=1),
        # RSI in subpanel (y=450)
        OCRToken(text="RSI", confidence=92.0, left=20, top=450, width=40, height=20, block_num=2, line_num=1),
        OCRToken(text="(14)", confidence=90.0, left=65, top=450, width=30, height=20, block_num=2, line_num=1),
        OCRToken(text="64.10", confidence=88.0, left=100, top=450, width=45, height=20, block_num=2, line_num=1),
    ]

    evidences, _ = parse_indicator_evidence_robust(tokens, panels=[panel_price, panel_rsi])
    by_name = {e.name: e for e in evidences}

    assert by_name["EMA"].panel_id == "main_price"
    assert by_name["EMA"].params == ("20",)
    assert by_name["EMA"].numerical_value == 2510.30

    assert by_name["RSI"].panel_id == "subpanel_rsi"
    assert by_name["RSI"].params == ("14",)
    assert by_name["RSI"].numerical_value == 64.10


def test_indicator_reading_bounds_validation():
    # RSI out of [0, 100] bounds must be rejected as an indicator reading
    tokens = [
        OCRToken(text="RSI", confidence=90.0, left=10, top=10, width=40, height=20),
        OCRToken(text="(14)", confidence=90.0, left=55, top=10, width=30, height=20),
        OCRToken(text="158.42", confidence=90.0, left=90, top=10, width=50, height=20),
    ]
    evidences, _ = parse_indicator_evidence_robust(tokens)
    assert len(evidences) == 1
    assert evidences[0].numerical_value is None
    assert "INVALID" in evidences[0].diagnostics.get("reading_status", "")


# ---------------------------------------------------------------------------
# Task 3: Symbol and Timeframe Identity Validation
# ---------------------------------------------------------------------------


def test_symbol_extraction_rejects_ui_control_words():
    lines = ["BUY", "SELL", "WATCHLIST", "ORDERS", "SETTINGS", "TRADINGVIEW", "PORTFOLIO"]
    sym, conf, fu = parse_symbol_robust(lines)
    assert sym is None
    assert conf == 0.0
    assert fu.status == "UNAVAILABLE"


def test_symbol_extraction_parses_prefixed_and_standalone():
    lines = ["NSE:RELIANCE", "5m", "₹2500.00"]
    sym, conf, fu = parse_symbol_robust(lines)
    assert sym == "RELIANCE.NS"
    assert conf == 0.80
    assert fu.status == "OK"
    assert fu.diagnostics["method"] == "exchange_prefix"

    lines2 = ["TCS.BO", "15m"]
    sym2, conf2, fu2 = parse_symbol_robust(lines2)
    assert sym2 == "TCS.BO"
    assert conf2 == 0.85
    assert fu2.status == "OK"


def test_symbol_extraction_detects_conflicting_tickers():
    # Screen contains two contradictory tickers with equal prominence
    lines = ["NSE:RELIANCE", "NSE:TCS"]
    sym, conf, fu = parse_symbol_robust(lines)
    assert sym is None
    assert conf <= 0.35
    assert fu.status == "AMBIGUOUS"
    assert "multiple_conflicting_symbols_detected" in fu.diagnostics.get("reason", "")


def test_timeframe_extraction_rejects_volume_collisions():
    assert normalize_timeframe("10M shares") is None
    assert normalize_timeframe("Vol 1.5M") is None
    assert normalize_timeframe("2.4M") is None
    assert normalize_timeframe("5m") == "5m"
    assert normalize_timeframe("15m") == "15m"
    assert normalize_timeframe("1h") == "1h"
    assert normalize_timeframe("1D") == "1D"
    assert normalize_timeframe("1W") == "1W"
    assert normalize_timeframe("1M") == "1M"


# ---------------------------------------------------------------------------
# Task 4: Conflicting Price & Trade Field Disambiguation
# ---------------------------------------------------------------------------


def test_trade_fields_disambiguates_prefixed_ltp_over_unprefixed():
    # One number has explicit LTP prefix, another is unprefixed
    lines = ["High: 2520.00", "LTP: 2505.50", "Low: 2490.00"]
    fields, uncertainties = parse_trade_fields_robust(lines)
    assert fields.ltp == 2505.50
    assert uncertainties["ltp"].status == "OK"
    assert uncertainties["ltp"].confidence >= 0.80


def test_trade_fields_flags_ambiguity_when_multiple_unprefixed_prices():
    # Multiple unprefixed numbers with no distinguishing label
    lines = ["2520.00", "2505.50"]
    fields, uncertainties = parse_trade_fields_robust(lines)
    assert fields.ltp is None
    assert uncertainties["ltp"].status == "AMBIGUOUS"
    assert "conflicting_price_candidates" in uncertainties["ltp"].diagnostics.get("reason", "")


def test_trade_fields_detects_order_status_and_quantity():
    lines = ["LTP: 2500.00", "FILLED", "Qty: 100", "BUY"]
    fields, uncertainties = parse_trade_fields_robust(lines)
    assert fields.ltp == 2500.0
    assert fields.order_status == "FILLED"
    assert fields.quantity == 100.0
    assert fields.order_type == "BUY"

    assert uncertainties["order_status"].status == "OK"
    assert uncertainties["quantity"].status == "OK"
    assert uncertainties["order_type"].status == "OK"


# ---------------------------------------------------------------------------
# Task 5: Observer Integration, Caching, and Provenance
# ---------------------------------------------------------------------------


class _MockCaptureBackend:
    def __init__(self, frame: np.ndarray):
        self.frame = frame

    def capture(self, region=None):
        return self.frame.copy()


def test_observer_end_to_end_extraction_and_uncertainty():
    frame = np.full((300, 400, 3), 255, dtype=np.uint8)
    target = WindowObservation(
        title="TradingView — RELIANCE",
        application="TradingView",
        left=0,
        top=0,
        width=800,
        height=600,
    )
    observer = ScreenObserver(
        capture_backend=_MockCaptureBackend(frame),
        enable_frame_cache=True,
    )

    obs = observer.observe(
        observed_at=pd.Timestamp("2026-10-11T10:00:00+05:30"),
        windows=[target],
    )
    assert obs.status == "OBSERVED"
    assert "symbol" in obs.field_uncertainties
    assert "timeframe" in obs.field_uncertainties
    assert "ltp" in obs.field_uncertainties
    assert "chart" in obs.field_uncertainties
    assert "candles" in obs.field_uncertainties

    for name, fu in obs.field_uncertainties.items():
        assert fu.is_authoritative is False
        assert 0.0 <= fu.confidence <= 1.0

    # Ensure VisualContext forwards all field uncertainties and diagnostics
    vc = observer.to_visual_context(obs)
    d = vc.as_dict()
    assert "field_uncertainties" in d
    assert d["confidence"]["calibration_status"] == "NOT_ESTABLISHED"


def test_indicator_evidence_rejects_authoritative_flag():
    with pytest.raises(ValueError, match="cannot be authoritative"):
        IndicatorEvidence(
            name="RSI",
            confidence=0.9,
            is_authoritative=True,
        )

