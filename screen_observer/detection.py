"""Window and TradingView chart-region detection.

S02/S03 use explicit window metadata first. S05 adds conservative visual
evidence so the target window interior is not automatically treated as a
chart. Detection is observation-only and never creates trading authority.
"""

from __future__ import annotations

from typing import Any, Iterable

from .contracts import ChartObservation, WindowObservation


class WindowDetector:
    """Permission-controlled window detector.
    
    Allows explicit selection and whitelisting of application windows and titles.
    Windows not explicitly permitted are strictly excluded from capture.
    Detects pop-ups, partial/minimized windows, and unsupported layouts.
    """

    def __init__(
        self,
        applications: Iterable[str] | None = None,
        *,
        allowed_titles: Iterable[str] | None = None,
        min_width: int = 400,
        min_height: int = 300,
    ) -> None:
        import os

        if applications is not None:
            self.applications = tuple(item.lower() for item in applications)
        else:
            env_apps = os.getenv("STOCK_BOT_SCREEN_WHITELIST", "").strip()
            if env_apps:
                self.applications = tuple(
                    item.strip().lower() for item in env_apps.split(",") if item.strip()
                )
            else:
                self.applications = ("tradingview", "upstox")

        self.allowed_titles = (
            tuple(item.lower() for item in allowed_titles)
            if allowed_titles is not None
            else None
        )
        self.min_width = min_width
        self.min_height = min_height

    @property
    def whitelist(self) -> tuple[str, ...]:
        return self.applications

    def is_permitted(self, window: WindowObservation) -> bool:
        """Check if a window satisfies permission and layout requirements."""
        # 1. Window dimension and position check (reject tiny popups / minimized / offscreen windows)
        if window.width < self.min_width or window.height < self.min_height:
            return False
        # Windows minimized or placed on off-screen virtual coordinates (e.g. -32000 in X11 / Windows)
        if window.left <= -10000 or window.top <= -10000:
            return False

        haystack_app = window.application.lower()
        haystack_title = window.title.lower()

        # 2. Check application whitelist
        app_matched = any(token in haystack_app or token in haystack_title for token in self.applications)
        if not app_matched:
            return False

        # 3. Check optional title whitelist
        if self.allowed_titles is not None:
            if not any(token in haystack_title for token in self.allowed_titles):
                return False

        # 4. Filter out common desktop popups / dialogs
        title_lower = haystack_title
        popup_indicators = ("notification", "alert", "dialog", "popup", "confirm", "login", "password")
        if any(indicator in title_lower for indicator in popup_indicators) and not any(
            t in title_lower for t in ("tradingview", "upstox", "chart")
        ):
            return False

        return True

    def select(self, windows: Iterable[WindowObservation]) -> WindowObservation | None:
        candidates = tuple(windows)
        for window in candidates:
            if self.is_permitted(window):
                return window
        return None

    # Alias for readability and caller compatibility
    detect_target_window = select


class TradingViewRegionDetector:
    """Conservative S05 chart-region detector.

    With no frame, the detector retains the S03 metadata-only fallback for
    backwards compatibility. With a frame, it validates the candidate using
    the existing visual chart recognizer and estimates a tighter interior
    region from image activity. OCR may provide supporting spatial evidence,
    but it can never manufacture a chart region by itself.
    """

    def detect(
        self,
        window: WindowObservation | None,
        image: Any | None = None,
        ocr_result: Any | None = None,
    ) -> ChartObservation:
        if window is None:
            if image is not None:
                try:
                    from .vision import _as_rgb_array
                    rgb_tmp = _as_rgb_array(image)
                    h_tmp, w_tmp = rgb_tmp.shape[:2]
                    window = WindowObservation(
                        title="Desktop / Display",
                        application="Desktop",
                        left=0,
                        top=0,
                        width=w_tmp,
                        height=h_tmp,
                        is_active=True,
                    )
                except Exception:
                    return ChartObservation(detected=False)
            else:
                return ChartObservation(detected=False)

        # Metadata-only compatibility path used by older callers/tests.
        header = min(120, max(24, window.height // 8))
        norm_fallback = (0.0, round(header / max(1, window.height), 4), 1.0, round((window.height - header) / max(1, window.height), 4))
        fallback = ChartObservation(
            detected=True,
            left=window.left,
            top=window.top + header,
            width=window.width,
            height=window.height - header,
            confidence=0.60,
            status="ok",
            normalized_bbox=norm_fallback,
        )
        if image is None:
            return fallback

        try:
            import cv2
            import numpy as np

            from .layout import detect_chart_layout, to_normalized_bbox
            from .vision import _as_rgb_array, recognize_chart

            rgb = _as_rgb_array(image)
            height, width = rgb.shape[:2]
            if width < 200 or height < 120:
                return ChartObservation(
                    detected=False,
                    confidence=0.0,
                    status="clipped",
                )

            detected, visual_score = recognize_chart(rgb)
            if not detected:
                return ChartObservation(
                    detected=False,
                    confidence=round(min(0.30, visual_score), 4),
                    status="ambiguous",
                )

            layout = detect_chart_layout(rgb, window=window, ocr_result=ocr_result)

            # Analyze only the post-header area. This avoids browser chrome and
            # TradingView's top control band without assuming fixed screen coordinates.
            y0 = min(header, max(0, height - 1))
            roi = rgb[y0:, :]
            gray = cv2.cvtColor(roi, cv2.COLOR_RGB2GRAY)
            edges = cv2.Canny(gray, 50, 150)

            row_activity = np.mean(edges > 0, axis=1)
            col_activity = np.mean(edges > 0, axis=0)

            # Chart/canvas regions tend to occupy a large contiguous area.
            # Use a low percentile threshold so sparse grid/candle structure
            # survives, then require a substantial span before trimming.
            row_threshold = max(0.003, float(np.percentile(row_activity, 35)))
            col_threshold = max(0.003, float(np.percentile(col_activity, 35)))

            active_rows = np.flatnonzero(row_activity >= row_threshold)
            active_cols = np.flatnonzero(col_activity >= col_threshold)

            if len(active_rows) and len(active_cols):
                left_i = int(active_cols.min())
                right_i = int(active_cols.max()) + 1
                top_i = int(active_rows.min()) + y0
                bottom_i = int(active_rows.max()) + y0 + 1

                min_width = max(200, int(width * 0.55))
                min_height = max(120, int(height * 0.45))
                if right_i - left_i >= min_width and bottom_i - top_i >= min_height:
                    left, top = left_i, top_i
                    box_width, box_height = right_i - left_i, bottom_i - top_i
                else:
                    left, top = 0, y0
                    box_width, box_height = width, height - y0
            else:
                left, top = 0, y0
                box_width, box_height = width, height - y0

            # Override with layout's main_chart_bbox if layout detected clean bounds
            if layout.main_chart_bbox is not None and layout.status == "ok":
                lx, ly, lw, lh = layout.main_chart_bbox
                if lw >= max(200, int(width * 0.40)) and lh >= max(100, int(height * 0.30)):
                    left, top = lx, ly
                    box_width, box_height = lw, lh

            # OCR is supporting evidence only. Count tokens whose centers fall
            # inside the candidate; do not lower the score merely because OCR is unavailable.
            ocr_support = 0.0
            tokens = getattr(ocr_result, "tokens", ()) if ocr_result else ()
            if tokens:
                inside = 0
                for token in tokens:
                    cx = token.left + token.width / 2
                    cy = token.top + token.height / 2
                    if left <= cx < left + box_width and top <= cy < top + box_height:
                        inside += 1
                ocr_support = min(0.12, inside / 25.0 * 0.12)

            confidence = min(1.0, round(0.88 * visual_score + ocr_support, 4))
            norm_bbox = to_normalized_bbox((left, top, box_width, box_height), width, height)

            return ChartObservation(
                detected=True,
                left=window.left + left,
                top=window.top + top,
                width=box_width,
                height=box_height,
                confidence=confidence,
                status=layout.status if layout.status != "unavailable" else "ok",
                normalized_bbox=norm_bbox,
                layout=layout,
                panels=layout.panels,
            )
        except (ImportError, ValueError, TypeError, AttributeError):
            # A visual detector must fail closed rather than invent a region.
            return ChartObservation(detected=False, confidence=0.0, status="ambiguous")
