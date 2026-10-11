"""Deterministic verification for Milestone 3:
Visual Evidence Contracts, Uncertainty & Authority Boundary (S09, S11, S12, S15).
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from monitoring.screen_reviewer import ScreenReviewer
from screen_observer.contracts import (
    CandleObservation,
    ChartLayout,
    ChartObservation,
    FieldUncertainty,
    IndicatorPanel,
    OrderFormObservation,
    ReconciliationDiscrepancy,
    ReconciliationReasonCode,
    ReconciliationSeverity,
    ScreenConfidence,
    ScreenObservation,
    VisibleTradeFields,
    VisualContext,
    WindowObservation,
)
from screen_observer.confidence import (
    CalibrationReport,
    LabelledSample,
    calculate_screen_confidence,
    evaluate_confidence_calibration,
)
from screen_observer.context import build_visual_context
from screen_observer.observer import ScreenObserver
from screen_observer.reconciliation import ReconciliationResult, reconcile


def _sample_context(
    *,
    observed_at: str = "2026-10-11T09:30:00+05:30",
    symbol: str | None = "RELIANCE",
    timeframe: str | None = "5m",
    confidence: float = 0.90,
    ltp: float | None = 2500.0,
    chart_detected: bool = True,
    layout_status: str = "VALID",
) -> VisualContext:
    layout = ChartLayout(
        layout_type="single",
        main_chart_bbox=(100, 100, 800, 500),
        status=layout_status,
        normalized_main_bbox=(0.1, 0.1, 0.8, 0.5),
    ) if chart_detected else None

    uncertainties = {
        "symbol": FieldUncertainty(
            field_name="symbol",
            value=symbol,
            confidence=confidence,
            status="OK" if symbol else "UNAVAILABLE",
            source="ocr",
            is_authoritative=False,
        ),
        "timeframe": FieldUncertainty(
            field_name="timeframe",
            value=timeframe,
            confidence=confidence,
            status="OK" if timeframe else "UNAVAILABLE",
            source="ocr",
            is_authoritative=False,
        ),
        "ltp": FieldUncertainty(
            field_name="ltp",
            value=ltp,
            confidence=confidence,
            status="OK" if ltp is not None else "UNAVAILABLE",
            source="ocr",
            is_authoritative=False,
        ),
    }

    return VisualContext(
        observed_at=pd.Timestamp(observed_at),
        symbol=symbol,
        timeframe=timeframe,
        indicators=("RSI", "MACD"),
        chart_detected=chart_detected,
        candle_observation=CandleObservation(bullish=3, bearish=2, confidence=0.85),
        confidence=ScreenConfidence(
            overall=confidence,
            symbol=confidence,
            timeframe=confidence,
            chart=confidence,
            candles=0.85,
            indicators=0.80,
            ocr=0.90,
            fields=uncertainties,
            calibration_status="NOT_ESTABLISHED",
        ),
        trade_fields=VisibleTradeFields(ltp=ltp, confidence=confidence),
        field_uncertainties=uncertainties,
        layout=layout,
        provenance={"source": "desktop_screen", "authority": "OBSERVATION_ONLY"},
    )


# ---------------------------------------------------------------------------
# Task 1: Field-Level Uncertainty Contracts
# ---------------------------------------------------------------------------


def test_field_uncertainty_valid_construction():
    fu = FieldUncertainty(
        field_name="symbol",
        value="INFY",
        confidence=0.95,
        status="OK",
        source="ocr",
        is_authoritative=False,
        diagnostics={"raw_token": "INFY"},
    )
    assert fu.field_name == "symbol"
    assert fu.value == "INFY"
    assert fu.confidence == 0.95
    assert fu.status == "OK"
    assert fu.source == "ocr"
    assert fu.is_authoritative is False
    assert fu.diagnostics["raw_token"] == "INFY"

    d = fu.as_dict()
    assert d["field_name"] == "symbol"
    assert d["confidence"] == 0.95
    assert d["is_authoritative"] is False


def test_field_uncertainty_rejects_authoritative_flag():
    with pytest.raises(ValueError, match="cannot be authoritative"):
        FieldUncertainty(
            field_name="symbol",
            value="INFY",
            confidence=0.95,
            is_authoritative=True,
        )


def test_field_uncertainty_bounds_check():
    with pytest.raises(ValueError, match="confidence must be in"):
        FieldUncertainty(field_name="symbol", value="INFY", confidence=-0.1)

    with pytest.raises(ValueError, match="confidence must be in"):
        FieldUncertainty(field_name="symbol", value="INFY", confidence=1.05)


def test_screen_confidence_fields_and_calibration_status():
    fu = FieldUncertainty(field_name="symbol", value="TCS", confidence=0.88)
    conf = ScreenConfidence(
        overall=0.85,
        fields={"symbol": fu},
        calibration_status="NOT_ESTABLISHED",
    )
    assert conf.fields["symbol"].value == "TCS"
    assert conf.calibration_status == "NOT_ESTABLISHED"

    d = conf.as_dict()
    assert d["overall"] == 0.85
    assert d["calibration_status"] == "NOT_ESTABLISHED"
    assert "symbol" in d["fields"]
    assert d["fields"]["symbol"]["confidence"] == 0.88


def test_visual_context_serializes_uncertainty_and_fields():
    ctx = _sample_context()
    d = ctx.as_dict()
    assert "field_uncertainties" in d
    assert d["field_uncertainties"]["symbol"]["value"] == "RELIANCE"
    assert d["field_uncertainties"]["symbol"]["is_authoritative"] is False
    assert d["confidence"]["calibration_status"] == "NOT_ESTABLISHED"
    assert "symbol" in d["confidence"]["fields"]


# ---------------------------------------------------------------------------
# Task 2: Reason Codes & Machine-Readable Discrepancies
# ---------------------------------------------------------------------------


def test_reconciliation_reason_codes_and_severity_enums():
    codes = {c.value for c in ReconciliationReasonCode}
    required_codes = {
        "SYMBOL_MISMATCH",
        "TIMEFRAME_MISMATCH",
        "STALE_OBSERVATION",
        "AMBIGUOUS_CHART",
        "PRICE_MISMATCH",
        "MISSING_CANONICAL_DATA",
        "LOW_EXTRACTION_CONFIDENCE",
        "REGION_OCCLUDED",
        "REGION_CLIPPED",
        "TIMESTAMP_UNAVAILABLE",
        "INVALID_FIELD_VALUE",
        "FUTURE_TIMESTAMP",
    }
    assert required_codes.issubset(codes)

    severities = {s.value for s in ReconciliationSeverity}
    assert {"CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO"}.issubset(severities)


def test_reconcile_future_timestamp_severity_is_critical():
    ctx = _sample_context(observed_at="2026-10-11T09:30:10+05:30")
    result = reconcile(
        ctx,
        market_symbol="RELIANCE",
        market_timeframe="5m",
        decision_timestamp=pd.Timestamp("2026-10-11T09:30:00+05:30"),
    )
    assert result.status == "MISMATCH"
    assert result.severity == ReconciliationSeverity.CRITICAL
    assert "SCREEN_OBSERVATION_FROM_FUTURE" in result.reasons
    assert any(d.code == ReconciliationReasonCode.FUTURE_TIMESTAMP for d in result.discrepancies)


def test_reconcile_symbol_mismatch_severity_is_critical():
    ctx = _sample_context(symbol="TCS")
    result = reconcile(
        ctx,
        market_symbol="RELIANCE",
        market_timeframe="5m",
        decision_timestamp=pd.Timestamp("2026-10-11T09:30:10+05:30"),
    )
    assert result.status == "MISMATCH"
    assert result.severity == ReconciliationSeverity.CRITICAL
    assert "SCREEN_SYMBOL_MISMATCH" in result.reasons
    disc = next(d for d in result.discrepancies if d.code == ReconciliationReasonCode.SYMBOL_MISMATCH)
    assert disc.screen_value == "TCS"
    assert disc.canonical_value == "RELIANCE"
    assert disc.field_name == "symbol"


def test_reconcile_stale_observation_severity_is_high():
    ctx = _sample_context(observed_at="2026-10-11T09:29:00+05:30")
    result = reconcile(
        ctx,
        market_symbol="RELIANCE",
        market_timeframe="5m",
        decision_timestamp=pd.Timestamp("2026-10-11T09:30:00+05:30"),
        max_age_seconds=30.0,
    )
    assert result.status == "MISMATCH"
    assert result.severity == ReconciliationSeverity.HIGH
    assert "SCREEN_OBSERVATION_STALE" in result.reasons
    assert any(d.code == ReconciliationReasonCode.STALE_OBSERVATION for d in result.discrepancies)


def test_reconcile_price_mismatch_severity_is_high():
    ctx = _sample_context(ltp=2500.0)
    result = reconcile(
        ctx,
        market_symbol="RELIANCE",
        market_timeframe="5m",
        decision_timestamp=pd.Timestamp("2026-10-11T09:30:10+05:30"),
        market_price=2400.0,  # ~4.17% divergence > 1.5% limit
    )
    assert result.status == "MISMATCH"
    assert result.severity == ReconciliationSeverity.HIGH
    assert result.price_match is False
    disc = next(d for d in result.discrepancies if d.code == ReconciliationReasonCode.PRICE_MISMATCH)
    assert disc.screen_value == 2500.0
    assert disc.canonical_value == 2400.0


def test_reconcile_missing_chart_severity_is_medium():
    ctx = _sample_context(chart_detected=False)
    result = reconcile(
        ctx,
        market_symbol="RELIANCE",
        market_timeframe="5m",
        decision_timestamp=pd.Timestamp("2026-10-11T09:30:10+05:30"),
        require_chart=True,
    )
    assert result.status == "MISMATCH"
    assert result.severity == ReconciliationSeverity.MEDIUM
    assert "SCREEN_CHART_NOT_DETECTED" in result.reasons
    assert any(d.code == ReconciliationReasonCode.AMBIGUOUS_CHART for d in result.discrepancies)


def test_reconcile_occluded_layout_discrepancy():
    ctx = _sample_context(layout_status="OCCLUDED")
    result = reconcile(
        ctx,
        market_symbol="RELIANCE",
        market_timeframe="5m",
        decision_timestamp=pd.Timestamp("2026-10-11T09:30:10+05:30"),
    )
    assert result.status == "MISMATCH"
    assert "SCREEN_CHART_OCCLUDED" in result.reasons
    disc = next(d for d in result.discrepancies if d.code == ReconciliationReasonCode.REGION_OCCLUDED)
    assert disc.field_name == "layout"
    assert disc.severity == ReconciliationSeverity.MEDIUM


def test_reconcile_clipped_layout_discrepancy():
    ctx = _sample_context(layout_status="CLIPPED")
    result = reconcile(
        ctx,
        market_symbol="RELIANCE",
        market_timeframe="5m",
        decision_timestamp=pd.Timestamp("2026-10-11T09:30:10+05:30"),
    )
    assert result.status == "MISMATCH"
    assert "SCREEN_CHART_CLIPPED" in result.reasons
    disc = next(d for d in result.discrepancies if d.code == ReconciliationReasonCode.REGION_CLIPPED)
    assert disc.field_name == "layout"
    assert disc.severity == ReconciliationSeverity.MEDIUM


def test_reconcile_multiple_simultaneous_discrepancies_no_short_circuit():
    # Multiple issues: Symbol mismatch (CRITICAL), Timeframe mismatch (HIGH), Price mismatch (HIGH), Stale (HIGH)
    ctx = _sample_context(
        observed_at="2026-10-11T09:28:00+05:30",
        symbol="TCS",
        timeframe="15m",
        ltp=3000.0,
    )
    result = reconcile(
        ctx,
        market_symbol="RELIANCE",
        market_timeframe="5m",
        decision_timestamp=pd.Timestamp("2026-10-11T09:30:00+05:30"),
        max_age_seconds=30.0,
        market_price=2500.0,
    )

    assert result.status == "MISMATCH"
    # Overall severity should resolve deterministically to highest (CRITICAL due to symbol mismatch)
    assert result.severity == ReconciliationSeverity.CRITICAL

    codes = [d.code for d in result.discrepancies]
    assert ReconciliationReasonCode.SYMBOL_MISMATCH in codes
    assert ReconciliationReasonCode.TIMEFRAME_MISMATCH in codes
    assert ReconciliationReasonCode.STALE_OBSERVATION in codes
    assert ReconciliationReasonCode.PRICE_MISMATCH in codes

    # Ensure all corresponding backward-compatible string reasons are present
    assert "SCREEN_SYMBOL_MISMATCH" in result.reasons
    assert "SCREEN_TIMEFRAME_MISMATCH" in result.reasons
    assert "SCREEN_OBSERVATION_STALE" in result.reasons
    assert any("SCREEN_PRICE_DISCREPANCY" in r for r in result.reasons)


def test_reconciliation_result_as_dict():
    ctx = _sample_context(symbol="TCS")
    result = reconcile(
        ctx,
        market_symbol="RELIANCE",
        market_timeframe="5m",
        decision_timestamp=pd.Timestamp("2026-10-11T09:30:10+05:30"),
    )
    d = result.as_dict()
    assert d["status"] == "MISMATCH"
    assert d["usable"] is False
    assert d["severity"] == "CRITICAL"
    assert len(d["discrepancies"]) >= 1
    assert d["discrepancies"][0]["code"] == "SYMBOL_MISMATCH"


# ---------------------------------------------------------------------------
# Task 3: Authority Boundary Enforcement
# ---------------------------------------------------------------------------


def test_matching_context_retains_observation_only_authority():
    ctx = _sample_context()
    result = reconcile(
        ctx,
        market_symbol="RELIANCE",
        market_timeframe="5m",
        decision_timestamp=pd.Timestamp("2026-10-11T09:30:10+05:30"),
        market_price=2500.0,
    )
    assert result.status == "MATCH"
    assert result.severity == ReconciliationSeverity.INFO
    assert result.usable is True
    assert ctx.provenance["authority"] == "OBSERVATION_ONLY"
    assert ctx.trade_fields.provenance == "OBSERVED_SCREEN"


def test_order_form_observation_cannot_be_executed():
    with pytest.raises(ValueError, match="cannot represent an executed trade"):
        OrderFormObservation(detected=True, is_executed_trade=True)


# ---------------------------------------------------------------------------
# Task 4: Confidence Calibration Protocol
# ---------------------------------------------------------------------------


def test_evaluate_confidence_calibration_insufficient_samples():
    # Fewer than 30 samples must yield NOT_ESTABLISHED
    samples = [LabelledSample(confidence=0.8, actual=True) for _ in range(15)]
    report = evaluate_confidence_calibration(samples, min_samples=30)
    assert report.status == "NOT_ESTABLISHED"
    assert report.sample_count == 15
    assert report.brier_score is None
    assert report.ece is None
    assert "Insufficient samples" in report.message


def test_evaluate_confidence_calibration_calibrated_dataset():
    # Create 100 well-calibrated synthetic samples:
    # 50 samples with conf ~0.9 where ~90% are true
    # 50 samples with conf ~0.2 where ~20% are true
    rng = np.random.default_rng(42)
    samples: list[LabelledSample] = []

    # Bin 1: high confidence
    for _ in range(50):
        actual = bool(rng.uniform() < 0.90)
        samples.append(LabelledSample(confidence=0.90, actual=actual))

    # Bin 2: low confidence
    for _ in range(50):
        actual = bool(rng.uniform() < 0.20)
        samples.append(LabelledSample(confidence=0.20, actual=actual))

    report = evaluate_confidence_calibration(samples, min_samples=30, max_acceptable_ece=0.15)
    assert report.sample_count == 100
    assert report.brier_score is not None
    assert report.ece is not None
    assert report.status == "CALIBRATED"
    assert report.ece <= 0.15
    assert len(report.reliability_bins) > 0


def test_evaluate_confidence_calibration_uncalibrated_dataset():
    # 50 samples with 0.95 confidence but 0% accuracy (severely overconfident)
    samples = [LabelledSample(confidence=0.95, actual=False) for _ in range(50)]
    report = evaluate_confidence_calibration(samples, min_samples=30, max_acceptable_ece=0.15)
    assert report.sample_count == 50
    assert report.status == "UNCALIBRATED"
    assert report.ece is not None and report.ece > 0.15
    assert report.brier_score == pytest.approx(0.95 ** 2, abs=1e-3)


# ---------------------------------------------------------------------------
# Task 5: Observer Integration & Cache Reuse
# ---------------------------------------------------------------------------


class _DummyTargetWindow:
    application = "TradingView"
    title = "TradingView — RELIANCE"
    left = 0
    top = 0
    width = 800
    height = 600


class _DummyWindowProvider:
    def get_windows(self):
        return [
            WindowObservation(
                window_id="1",
                title="TradingView — RELIANCE",
                left=0,
                top=0,
                width=800,
                height=600,
                application="TradingView",
                is_target=True,
            )
        ]


class _DummyCaptureBackend:
    def __init__(self, frame: np.ndarray):
        self.frame = frame

    def capture(self, region=None):
        return self.frame.copy()


def test_observer_populates_field_uncertainties():
    frame = np.full((300, 400, 3), 255, dtype=np.uint8)
    target_window = WindowObservation(
        title="TradingView — RELIANCE",
        application="TradingView",
        left=0,
        top=0,
        width=800,
        height=600,
    )
    observer = ScreenObserver(
        capture_backend=_DummyCaptureBackend(frame),
        enable_frame_cache=True,
    )

    obs1 = observer.observe(
        observed_at=pd.Timestamp("2026-10-11T09:30:00+05:30"),
        windows=[target_window],
    )
    assert obs1.status == "OBSERVED"
    assert "symbol" in obs1.field_uncertainties
    assert "timeframe" in obs1.field_uncertainties
    assert "chart" in obs1.field_uncertainties
    assert "candles" in obs1.field_uncertainties
    assert "ltp" in obs1.field_uncertainties

    for name, fu in obs1.field_uncertainties.items():
        assert fu.is_authoritative is False
        assert 0.0 <= fu.confidence <= 1.0

    # Test cache reuse preserves field_uncertainties
    obs2 = observer.observe(
        observed_at=pd.Timestamp("2026-10-11T09:30:01+05:30"),
        windows=[target_window],
    )
    assert obs2.frame_hash == obs1.frame_hash
    assert "symbol" in obs2.field_uncertainties
    assert obs2.field_uncertainties["symbol"] == obs1.field_uncertainties["symbol"]

    # Convert to VisualContext
    vc = observer.to_visual_context(obs1)
    assert "symbol" in vc.field_uncertainties
    vc_dict = vc.as_dict()
    assert "field_uncertainties" in vc_dict
    assert vc_dict["confidence"]["calibration_status"] == "NOT_ESTABLISHED"


# ---------------------------------------------------------------------------
# Task 6: ScreenReviewer Integration & Invariant Verification
# ---------------------------------------------------------------------------


def test_screen_reviewer_backward_compatibility():
    reviewer = ScreenReviewer(max_age_seconds=30.0, min_confidence=0.70)
    ctx = _sample_context(observed_at="2026-10-11T09:30:00+05:30")

    review = reviewer.review(
        ctx,
        market_symbol="RELIANCE",
        market_timeframe="5m",
        decision_timestamp=pd.Timestamp("2026-10-11T09:30:10+05:30"),
    )
    assert review.status == "MATCH"
    assert review.severity == "INFO"
    assert review.usable is True
    assert review.authority == "OBSERVATION_ONLY"
    assert review.reasons == ()
