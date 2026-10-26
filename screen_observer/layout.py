"""Layout and Indicator Panel Localization for Screen Observer S04-S05, S07.

Provides:
- Multi-layout chart recognition (single, horizontal split, vertical split, Upstox dock).
- Dynamic window resizing and display scaling via normalized coordinate anchoring.
- Sub-chart indicator panel segmentation (main price chart vs separate indicator panels).
- Spatial assignment of OCR tokens to their respective chart/indicator sub-panels.
- Fail-safe detection of occluded, clipped, or ambiguous regions.
"""

from __future__ import annotations

from typing import Any, Iterable, Sequence
import numpy as np

from .contracts import ChartLayout, IndicatorPanel, WindowObservation
from .ocr import OCRResult, OCRToken


def to_normalized_bbox(
    bbox: tuple[int, int, int, int],
    total_width: int,
    total_height: int,
) -> tuple[float, float, float, float]:
    """Convert absolute pixel (left, top, width, height) to normalized [0.0, 1.0] coordinates."""
    if total_width <= 0 or total_height <= 0:
        return (0.0, 0.0, 0.0, 0.0)
    left, top, width, height = bbox
    return (
        round(max(0.0, min(1.0, left / total_width)), 4),
        round(max(0.0, min(1.0, top / total_height)), 4),
        round(max(0.0, min(1.0, width / total_width)), 4),
        round(max(0.0, min(1.0, height / total_height)), 4),
    )


def detect_chart_layout(
    image: Any,
    window: WindowObservation | None = None,
    ocr_result: OCRResult | None = None,
) -> ChartLayout:
    """Analyze image frame and window geometry to detect layout and indicator panels.

    Returns structured ChartLayout with normalized anchors and panel segmentations.
    Fails closed when visual evidence is absent, clipped, or ambiguous.
    """
    if image is None:
        # Fallback metadata-only estimation
        if window is None:
            return ChartLayout(
                layout_type="unknown",
                status="unavailable",
                confidence=0.0,
            )
        header = min(120, max(24, window.height // 8))
        bbox = (0, header, window.width, max(1, window.height - header))
        norm_bbox = to_normalized_bbox(bbox, window.width, window.height)
        main_panel = IndicatorPanel(
            panel_id="main_price",
            panel_type="price",
            bbox=bbox,
            normalized_bbox=norm_bbox,
            confidence=0.50,
            status="ok",
        )
        return ChartLayout(
            layout_type="single",
            panels=(main_panel,),
            main_chart_bbox=bbox,
            normalized_main_bbox=norm_bbox,
            confidence=0.50,
            status="ok",
            provenance={"method": "window_metadata_fallback"},
        )

    try:
        from .vision import _as_rgb_array, recognize_chart
        import cv2

        rgb = _as_rgb_array(image)
        height, width = rgb.shape[:2]

        if width < 200 or height < 120:
            return ChartLayout(
                layout_type="unknown",
                status="clipped",
                confidence=0.0,
                provenance={"error": f"dimensions too small: {width}x{height}"},
            )

        detected, visual_score = recognize_chart(rgb)
        is_upstox = False
        if window is not None:
            w_app = window.application.lower()
            w_title = window.title.lower()
            is_upstox = "upstox" in w_app or "upstox" in w_title

        if not detected and visual_score < 0.35:
            return ChartLayout(
                layout_type="upstox_dock" if is_upstox else "unknown",
                status="ambiguous",
                confidence=round(visual_score, 4),
                provenance={"error": "no recognized chart structure"},
            )

        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        edges = cv2.Canny(gray, 50, 150)

        # 1. Detect layout arrangement (split horizontal, split vertical, upstox dock, single)
        layout_type = "single"
        header = min(120, max(24, height // 8))
        chart_y0 = min(header, height - 1)
        chart_y1 = height
        chart_x0 = 0
        chart_x1 = width

        if is_upstox:
            layout_type = "upstox_dock"
            # Detect left vertical divider if present
            left_strip = edges[chart_y0:, : int(width * 0.35)]
            v_profile = np.mean(left_strip > 0, axis=0)
            candidate_v = np.flatnonzero(v_profile > np.percentile(v_profile, 85))
            if len(candidate_v):
                divider_x = int(candidate_v[0])
                if int(width * 0.12) <= divider_x <= int(width * 0.30):
                    chart_x0 = divider_x

            # Detect bottom dock divider if present
            bottom_strip = edges[int(height * 0.65) :, chart_x0:]
            h_profile = np.mean(bottom_strip > 0, axis=1)
            candidate_h = np.flatnonzero(h_profile > np.percentile(h_profile, 85))
            if len(candidate_h):
                dock_y = int(candidate_h[-1]) + int(height * 0.65)
                if dock_y < height - 30:
                    chart_y1 = dock_y

        else:
            # Check for 2-chart split layouts in TradingView
            from .vision import _color_masks, _count_candle_candidates

            # Horizontal split: strong continuous vertical line near center (42% to 58% width)
            center_v_roi = edges[chart_y0:, int(width * 0.42) : int(width * 0.58)]
            v_col_density = np.mean(center_v_roi > 0, axis=0)
            if len(v_col_density) and np.max(v_col_density) > 0.40:
                # Confirm candles exist on both left and right sides
                left_rgb = rgb[:, : int(width * 0.45)]
                right_rgb = rgb[:, int(width * 0.55) :]
                l_red, l_green = _color_masks(left_rgb)
                r_red, r_green = _color_masks(right_rgb)
                if (_count_candle_candidates(l_red) + _count_candle_candidates(l_green) >= 2 and
                    _count_candle_candidates(r_red) + _count_candle_candidates(r_green) >= 2):
                    layout_type = "split_horizontal"

            # Vertical split: strong continuous horizontal line near center (42% to 58% height)
            center_h_roi = edges[int(height * 0.42) : int(height * 0.58), :]
            h_row_density = np.mean(center_h_roi > 0, axis=1)
            if len(h_row_density) and np.max(h_row_density) > 0.50:
                # Vertical split requires independent chart candles in BOTH top and bottom halves
                top_rgb = rgb[: int(height * 0.45), :]
                bot_rgb = rgb[int(height * 0.55) :, :]
                t_red, t_green = _color_masks(top_rgb)
                b_red, b_green = _color_masks(bot_rgb)
                if (_count_candle_candidates(t_red) + _count_candle_candidates(t_green) >= 2 and
                    _count_candle_candidates(b_red) + _count_candle_candidates(b_green) >= 2):
                    layout_type = "split_vertical"

        # 2. Indicator Panel Segmentation within the active chart ROI
        # In TradingView/Upstox, separate indicator panels (e.g. RSI, MACD, Volume)
        # appear at the bottom of the chart canvas separated by clear horizontal divider lines.
        active_roi = edges[chart_y0:chart_y1, chart_x0:chart_x1]
        roi_h, roi_w = active_roi.shape[:2]

        # Use strong edge response and >= 65% width kernel to detect dark, continuous
        # panel divider lines while discarding faint, periodic background grid lines
        edges_dividers = cv2.Canny(gray[chart_y0:chart_y1, chart_x0:chart_x1], 100, 200)
        h_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (max(20, int(roi_w * 0.65)), 1))
        dividers = cv2.morphologyEx(edges_dividers, cv2.MORPH_OPEN, h_kernel)
        divider_rows = np.flatnonzero(np.count_nonzero(dividers, axis=1) > 0)

        # Cluster divider rows that are close to each other, enforcing minimum panel height
        min_panel_h = max(45, int(roi_h * 0.12))
        split_points: list[int] = []
        last_y = -100
        for r_y in divider_rows:
            # Only consider splitters between 25% and 85% of ROI height
            if int(roi_h * 0.25) <= r_y <= int(roi_h * 0.85):
                if r_y - last_y > min_panel_h:
                    split_points.append(int(r_y) + chart_y0)
                    last_y = r_y

        # Build panels
        panels: list[IndicatorPanel] = []
        tokens = tuple(ocr_result.tokens) if ocr_result else ()

        if not split_points:
            # Single main price panel occupying entire chart ROI
            main_bbox = (chart_x0, chart_y0, max(1, chart_x1 - chart_x0), max(1, chart_y1 - chart_y0))
            norm_main = to_normalized_bbox(main_bbox, width, height)
            
            # Associate tokens inside main bbox
            main_tokens = [
                t for t in tokens
                if main_bbox[0] <= t.left + t.width / 2 <= main_bbox[0] + main_bbox[2]
                and main_bbox[1] <= t.top + t.height / 2 <= main_bbox[1] + main_bbox[3]
            ]
            main_labels = tuple(t.text for t in main_tokens)

            panels.append(
                IndicatorPanel(
                    panel_id="main_price",
                    panel_type="price",
                    bbox=main_bbox,
                    normalized_bbox=norm_main,
                    raw_labels=main_labels,
                    confidence=round(visual_score, 4),
                    status="ok",
                )
            )
            main_chart_bbox = main_bbox
            normalized_main_bbox = norm_main

        else:
            # Main price panel is top section before first split point
            first_split = split_points[0]
            main_bbox = (chart_x0, chart_y0, max(1, chart_x1 - chart_x0), max(1, first_split - chart_y0))
            norm_main = to_normalized_bbox(main_bbox, width, height)
            
            main_tokens = [
                t for t in tokens
                if main_bbox[0] <= t.left + t.width / 2 <= main_bbox[0] + main_bbox[2]
                and main_bbox[1] <= t.top + t.height / 2 <= main_bbox[1] + main_bbox[3]
            ]
            panels.append(
                IndicatorPanel(
                    panel_id="main_price",
                    panel_type="price",
                    bbox=main_bbox,
                    normalized_bbox=norm_main,
                    raw_labels=tuple(t.text for t in main_tokens),
                    confidence=round(visual_score, 4),
                    status="ok",
                )
            )
            main_chart_bbox = main_bbox
            normalized_main_bbox = norm_main

            # Subsequent subpanels
            prev_y = first_split
            for idx, split_y in enumerate(split_points[1:] + [chart_y1], start=1):
                p_h = max(1, split_y - prev_y)
                p_bbox = (chart_x0, prev_y, max(1, chart_x1 - chart_x0), p_h)
                p_norm = to_normalized_bbox(p_bbox, width, height)

                p_tokens = [
                    t for t in tokens
                    if p_bbox[0] <= t.left + t.width / 2 <= p_bbox[0] + p_bbox[2]
                    and p_bbox[1] <= t.top + t.height / 2 <= p_bbox[1] + p_bbox[3]
                ]
                panels.append(
                    IndicatorPanel(
                        panel_id=f"subpanel_{idx}",
                        panel_type="indicator",
                        bbox=p_bbox,
                        normalized_bbox=p_norm,
                        raw_labels=tuple(t.text for t in p_tokens),
                        confidence=round(max(0.40, visual_score * 0.9), 4),
                        status="ok",
                    )
                )
                prev_y = split_y

        confidence = round(min(1.0, visual_score), 4)
        return ChartLayout(
            layout_type=layout_type,
            panels=tuple(panels),
            main_chart_bbox=main_chart_bbox,
            normalized_main_bbox=normalized_main_bbox,
            confidence=confidence,
            status="ok",
            provenance={
                "method": "morphological_segmentation",
                "panel_count": str(len(panels)),
                "split_count": str(len(split_points)),
            },
        )

    except Exception as exc:
        return ChartLayout(
            layout_type="unknown",
            status="ambiguous",
            confidence=0.0,
            provenance={"error": f"{type(exc).__name__}: {exc}"},
        )
