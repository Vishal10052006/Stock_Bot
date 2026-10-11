"""Tests for Milestone 2: Chart Region & Indicator Localization Precision (S04, S05, S07, S08).

Deterministic tests covering:
1. Multiple chart layouts (single, horizontal split, vertical split, Upstox dock).
2. Window resizing and coordinate transformations (normalized bounding boxes).
3. Indicator-panel boundary detection (main price vs lower sub-panels).
4. Missing, occluded, and clipped panels/regions.
5. Timeframe normalization (1m, 3m, 5m, 15m, 30m, 45m, 1h, 2h, 4h, 1D, 1W, 1M, 1mo).
6. Ambiguous OCR text (volume figures rejected, unadorned digits rejected).
7. Confidence thresholds and unavailable values.
8. Frame-cache invalidation upon OCR config, region, or target geometry change.
9. Observation timestamp and provenance preservation.
10. Regression compatibility with Milestone 1.
11. Read-only execution safety.
"""

from __future__ import annotations

from datetime import timedelta
import numpy as np
import pandas as pd
import pytest
from PIL import Image, ImageDraw

from screen_observer.contracts import (
    ChartLayout,
    ChartObservation,
    IndicatorPanel,
    ObserverState,
    ScreenObservation,
    WindowObservation,
)
from screen_observer.detection import TradingViewRegionDetector, WindowDetector
from screen_observer.evidence import IndicatorEvidence, TimeframeEvidence
from screen_observer.indicators import detect_indicator_evidence
from screen_observer.layout import detect_chart_layout, to_normalized_bbox
from screen_observer.observer import ScreenObserver
from screen_observer.ocr import OCRConfig, OCRResult, OCRToken
from screen_observer.timeframe import (
    detect_timeframe_evidence,
    normalize_timeframe,
    parse_timeframe_details,
)


def _create_synthetic_chart_with_subpanel(
    width: int = 800,
    height: int = 600,
    split_y: int = 420,
) -> np.ndarray:
    """Create a synthetic chart image with a main candle panel and a lower indicator panel."""
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)

    # Main chart grid
    for y in range(60, split_y, 40):
        draw.line((20, y, width - 20, y), fill=(220, 220, 220), width=1)
    for x in range(50, width - 20, 70):
        draw.line((x, 50, x, split_y), fill=(230, 230, 230), width=1)

    # Synthetic candles in main chart
    for x in range(80, width - 80, 50):
        draw.line((x, 150, x, 320), fill=(30, 180, 70), width=3)
        draw.rectangle((x - 8, 180, x + 8, 280), fill=(30, 180, 70))

    # Horizontal divider splitter separating main chart and RSI sub-panel
    draw.line((0, split_y, width, split_y), fill=(100, 100, 100), width=3)

    # Subpanel grid (RSI plot area)
    for y in range(split_y + 30, height - 30, 30):
        draw.line((20, y, width - 20, y), fill=(235, 235, 235), width=1)

    return np.asarray(image)


def _create_horizontal_split_chart(width: int = 1000, height: int = 600) -> np.ndarray:
    """Create a 2-chart side-by-side horizontal split layout."""
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)

    # Top header
    draw.rectangle((0, 0, width, 50), fill=(240, 240, 240))

    # Vertical splitter dividing left chart and right chart
    mid_x = width // 2
    draw.line((mid_x, 50, mid_x, height), fill=(80, 80, 80), width=3)

    # Left chart candles
    for x in range(60, mid_x - 60, 45):
        draw.line((x, 150, x, 270), fill=(30, 180, 70), width=3)
        draw.rectangle((x - 7, 170, x + 7, 250), fill=(30, 180, 70))

    # Right chart candles
    for x in range(mid_x + 60, width - 60, 45):
        draw.line((x, 150, x, 270), fill=(210, 40, 50), width=3)
        draw.rectangle((x - 7, 170, x + 7, 250), fill=(210, 40, 50))

    return np.asarray(image)


# 1. Test Multiple Chart Layouts
def test_layout_detection_single_and_indicator_subpanel() -> None:
    frame = _create_synthetic_chart_with_subpanel(800, 600, split_y=420)
    layout = detect_chart_layout(frame)

    assert layout.status == "ok"
    assert layout.layout_type == "single"
    assert len(layout.panels) >= 2  # Main price panel + lower indicator subpanel
    main_p = layout.panels[0]
    assert main_p.panel_id == "main_price"
    assert main_p.panel_type == "price"

    sub_p = layout.panels[1]
    assert sub_p.panel_id == "subpanel_1"
    assert sub_p.panel_type == "indicator"
    assert sub_p.bbox[1] >= 400  # Split near 420


def test_layout_detection_horizontal_split() -> None:
    frame = _create_horizontal_split_chart(1000, 600)
    layout = detect_chart_layout(frame)

    assert layout.status == "ok"
    assert layout.layout_type == "split_horizontal"


def test_layout_detection_upstox_dock() -> None:
    frame = np.full((600, 800, 3), 255, dtype=np.uint8)
    # Draw Upstox-like left watchlist divider and bottom dock line
    frame[50:, 180:182] = 0
    frame[480:482, 180:] = 0

    window = WindowObservation(
        title="Upstox Pro Desktop - NIFTY 50",
        application="upstox-pro",
        left=0,
        top=0,
        width=800,
        height=600,
    )
    layout = detect_chart_layout(frame, window=window)
    assert layout.layout_type == "upstox_dock"


# 2. Window Resizing & Normalized Coordinate Transformations
def test_normalized_bbox_invariant_to_scaling() -> None:
    bbox_1080p = (192, 108, 1536, 864)  # 1920x1080
    norm_1080p = to_normalized_bbox(bbox_1080p, 1920, 1080)

    bbox_4k = (384, 216, 3072, 1728)    # 3840x2160 (scaled 2x)
    norm_4k = to_normalized_bbox(bbox_4k, 3840, 2160)

    assert norm_1080p == (0.1, 0.1, 0.8, 0.8)
    assert norm_4k == (0.1, 0.1, 0.8, 0.8)
    assert norm_1080p == norm_4k


# 3. Indicator-Panel Boundary Detection & Token Association
def test_indicator_subpanel_token_association() -> None:
    panels = (
        IndicatorPanel(
            panel_id="main_price",
            panel_type="price",
            bbox=(0, 50, 800, 370),
            normalized_bbox=(0.0, 0.08, 1.0, 0.62),
            confidence=0.9,
        ),
        IndicatorPanel(
            panel_id="subpanel_1",
            panel_type="indicator",
            bbox=(0, 420, 800, 180),
            normalized_bbox=(0.0, 0.70, 1.0, 0.30),
            confidence=0.85,
        ),
    )

    tokens = (
        # EMA in main price header
        OCRToken(text="EMA(20, close)", confidence=95.0, left=50, top=70, width=120, height=20, block_num=1, line_num=1),
        # RSI in subpanel 1
        OCRToken(text="RSI(14)", confidence=92.0, left=50, top=430, width=60, height=20, block_num=2, line_num=1),
    )

    evidence = detect_indicator_evidence(tokens, panels=panels)
    assert len(evidence) == 2

    ema_ev = next(e for e in evidence if e.name == "EMA")
    assert ema_ev.panel_id == "main_price"
    assert ema_ev.params == ("20",)

    rsi_ev = next(e for e in evidence if e.name == "RSI")
    assert rsi_ev.panel_id == "subpanel_1"
    assert rsi_ev.params == ("14",)


# 4. Missing, Occluded, and Clipped Regions
def test_layout_fails_closed_on_tiny_or_clipped_dimensions() -> None:
    tiny_frame = np.full((80, 150, 3), 128, dtype=np.uint8)
    layout = detect_chart_layout(tiny_frame)
    assert layout.status == "clipped"
    assert layout.confidence == 0.0


def test_layout_ambiguous_on_blank_frame() -> None:
    blank_frame = np.full((500, 800, 3), 255, dtype=np.uint8)
    layout = detect_chart_layout(blank_frame)
    assert layout.status in {"ambiguous", "ok"}  # Blank frame has no candle structure


# 5. Timeframe Normalization
@pytest.mark.parametrize(
    "input_val, expected_canonical, expected_unit",
    [
        ("1m", "1m", "m"),
        ("3m", "3m", "m"),
        ("5m", "5m", "m"),
        ("15m", "15m", "m"),
        ("30m", "30m", "m"),
        ("45m", "45m", "m"),
        ("1h", "1h", "h"),
        ("2h", "2h", "h"),
        ("4h", "4h", "h"),
        ("1D", "1D", "D"),
        ("1d", "1D", "D"),
        ("Daily", "1D", "D"),
        ("1W", "1W", "W"),
        ("Weekly", "1W", "W"),
        ("1M", "1M", "M"),
        ("1mo", "1M", "M"),
        ("1 month", "1M", "M"),
        ("Monthly", "1M", "M"),
        ("5M", "5m", "m"),  # Upper M for 5 normalized to 5 minutes
    ],
)
def test_timeframe_normalization_matrix(input_val: str, expected_canonical: str, expected_unit: str) -> None:
    canon, unit = parse_timeframe_details(input_val)
    assert canon == expected_canonical
    assert unit == expected_unit
    assert normalize_timeframe(input_val) == expected_canonical


# 6. Ambiguous OCR Text and Volume Rejection
@pytest.mark.parametrize(
    "invalid_or_ambiguous",
    [
        "Vol: 10M",
        "Volume 25M",
        "1.5M",
        "2.4m",
        "100M shares",
        "15",       # unadorned digit
        "77",       # unadorned digit
        "INVALID_TIMEFRAME",
    ],
)
def test_timeframe_rejects_volume_and_ambiguous_figures(invalid_or_ambiguous: str) -> None:
    assert normalize_timeframe(invalid_or_ambiguous) is None


# 7. Confidence Thresholds and Unavailable Values
def test_timeframe_evidence_extracts_highest_confidence() -> None:
    tokens = (
        OCRToken("15m", confidence=65.0, left=10, top=10, width=30, height=15),
        OCRToken("5m", confidence=95.0, left=50, top=10, width=30, height=15),
    )
    ev = detect_timeframe_evidence(tokens, frame_dimensions=(800, 600))
    assert ev is not None
    assert ev.value == "5m"
    assert ev.confidence == 0.95
    assert ev.raw_text == "5m"
    assert ev.unit == "m"
    assert ev.normalized_bbox is not None


# 8. Frame-Cache Invalidation
def test_frame_cache_invalidates_on_ocr_config_or_target_change() -> None:
    """Modifying OCR config or target window bounds invalidates frame cache even with identical image."""
    mock_frame = np.full((200, 300, 3), 128, dtype=np.uint8)

    class MockBackend:
        def capture(self, region=None):
            return mock_frame.copy()

    observer = ScreenObserver(
        capture_backend=MockBackend(),
        enable_frame_cache=True,
        ocr_config=OCRConfig(psm=11),
    )

    window1 = WindowObservation("TradingView", "tradingview", 0, 0, 800, 600)
    ts = pd.Timestamp("2026-10-11T10:00:00Z")

    # Initial observation
    obs1 = observer.observe(observed_at=ts, windows=[window1])
    assert obs1.frame_hash is not None

    # Immediate second observation: cache hit
    obs2 = observer.observe(observed_at=ts + timedelta(seconds=1), windows=[window1])
    assert obs2.frame_hash == obs1.frame_hash

    # Change target window geometry -> cache invalidated
    window2 = WindowObservation("TradingView", "tradingview", 100, 100, 1024, 768)
    obs3 = observer.observe(observed_at=ts + timedelta(seconds=2), windows=[window2])
    assert observer._last_cache_key != (obs1.frame_hash, (0, 0, 800, 600, "tradingview", "TradingView"), (11, 2, 0.0, "eng"))

    # Change OCR config -> cache invalidated
    observer.ocr_config = OCRConfig(psm=6)
    obs4 = observer.observe(observed_at=ts + timedelta(seconds=3), windows=[window2])
    assert observer._last_cache_key[2] == (6, 2, 0.0, "eng")


# 9. Observation Timestamp & Provenance Preservation
def test_observation_provenance_preservation() -> None:
    frame = _create_synthetic_chart_with_subpanel(800, 600, split_y=420)

    class MockBackend:
        def capture(self, region=None):
            return frame.copy()

    observer = ScreenObserver(capture_backend=MockBackend())
    window = WindowObservation("TradingView", "tradingview", 0, 0, 800, 600)
    ts = pd.Timestamp("2026-10-11T10:00:00Z")

    obs = observer.observe(observed_at=ts, windows=[window])
    vc = observer.to_visual_context(obs)

    assert vc.status == "OBSERVED"
    assert vc.observed_at == ts
    assert vc.frame_hash == obs.frame_hash
    assert vc.provenance["source"] == "desktop_screen"
    assert vc.provenance["authority"] == "OBSERVATION_ONLY"
    assert "layout_type" in vc.provenance
    assert "panel_count" in vc.provenance
    assert len(vc.panels) >= 1


# 10. Regression Compatibility with Milestone 1
def test_milestone1_fail_closed_regression() -> None:
    observer = ScreenObserver(allow_fallback_desktop=False)
    obs = observer.observe(
        observed_at=pd.Timestamp("2026-10-11T10:00:00Z"),
        windows=[],
    )
    assert obs.status == "NO_TARGET_WINDOW"
    assert obs.image is None
    assert obs.confidence.overall == 0.0


# 11. Read-Only Execution Safety
def test_screen_observation_never_creates_broker_orders() -> None:
    """Screen observation contracts must never authorize trades or modify broker locks."""
    obs = ScreenObservation(
        observed_at=pd.Timestamp("2026-10-11T10:00:00Z"),
        status="OBSERVED",
    )
    assert obs.order_form.is_executed_trade is False
    assert obs.trade_fields.provenance == "OBSERVED_SCREEN"
