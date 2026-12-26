"""Screen Observer orchestration for S00-S12."""

from __future__ import annotations

from collections import OrderedDict
import hashlib
import threading
import time
from typing import Any, Iterable

import pandas as pd

from .capture import CaptureBackend, MSSCaptureBackend
from .candles import parse_candle_evidence
from .confidence import calculate_screen_confidence
from .contracts import (
    CandleObservation,
    ChartObservation,
    FieldUncertainty,
    OrderFormObservation,
    ScreenConfidence,
    ScreenObservation,
    VisibleTradeFields,
    VisualContext,
    WindowObservation,
)
from .context import build_visual_context
from .detection import TradingViewRegionDetector, WindowDetector
from .indicators import detect_indicator_evidence
from .ocr import OCRResult, ocr_image
from .parsers import (
    parse_indicator_evidence_robust,
    parse_symbol_robust,
    parse_trade_fields_robust,
)
from .reconciliation import ReconciliationResult
from .timeframe import detect_timeframe_evidence
from .vision import (
    detect_indicators,
    detect_order_form,
    detect_symbol,
    detect_timeframe,
    detect_trade_fields,
)


def _compute_frame_hash(image: Any) -> str | None:
    """Compute lightweight hash of image pixels for frame deduplication."""
    if image is None:
        return None
    try:
        if hasattr(image, "tobytes"):
            raw = image.tobytes()
            step = max(1, len(raw) // 10000)
            return hashlib.sha256(raw[::step]).hexdigest()[:16]
        if hasattr(image, "raw"):
            raw = bytes(image.raw)
            step = max(1, len(raw) // 10000)
            return hashlib.sha256(raw[::step]).hexdigest()[:16]
        import numpy as np
        arr = np.asarray(image)
        raw = arr.tobytes()
        step = max(1, len(raw) // 10000)
        return hashlib.sha256(raw[::step]).hexdigest()[:16]
    except Exception:
        return None


class ScreenObserver:
    """Produce immutable visual context; never issue trading actions."""

    def __init__(
        self,
        *,
        capture_backend: CaptureBackend | None = None,
        window_detector: WindowDetector | None = None,
        region_detector: TradingViewRegionDetector | None = None,
        permission_manager: Any | None = None,
        allow_fallback_desktop: bool = False,
        enable_frame_cache: bool = True,
        ocr_config: Any | None = None,
        max_cache_entries: int = 16,
        max_cache_age_seconds: float | None = None,
    ) -> None:
        self.capture_backend = capture_backend or MSSCaptureBackend()
        self.window_detector = window_detector or WindowDetector()
        self.region_detector = region_detector or TradingViewRegionDetector()
        self.permission_manager = permission_manager
        self.allow_fallback_desktop = allow_fallback_desktop
        self.enable_frame_cache = enable_frame_cache
        self.ocr_config = ocr_config
        self.max_cache_entries = max(1, int(max_cache_entries))
        self.max_cache_age_seconds = (
            float(max_cache_age_seconds) if max_cache_age_seconds is not None else None
        )
        self._cache_lock = threading.Lock()
        self._observation_cache: OrderedDict[tuple[object, ...], ScreenObservation] = OrderedDict()
        self._last_stage_timings: dict[str, float] = {}
        self._last_cache_key: tuple[object, ...] | None = None
        self._last_frame_hash: str | None = None
        self._last_observation: ScreenObservation | None = None

    def clear_cache(self) -> None:
        """Explicitly clear the LRU observation cache and stage timings."""
        with self._cache_lock:
            self._observation_cache.clear()
            self._last_stage_timings.clear()
            self._last_cache_key = None
            self._last_frame_hash = None
            self._last_observation = None

    @property
    def last_stage_timings(self) -> dict[str, float]:
        """Monotonic elapsed stage durations in milliseconds for the latest observation."""
        with self._cache_lock:
            return dict(self._last_stage_timings)

    @property
    def cache_size(self) -> int:
        """Current number of cached entries in the LRU observation cache."""
        with self._cache_lock:
            return len(self._observation_cache)

    def observe(
        self,
        *,
        observed_at: pd.Timestamp,
        windows: Iterable[WindowObservation] = (),
        image: Any | None = None,
    ) -> ScreenObservation:
        t_start = time.monotonic()
        timings: dict[str, float] = {}

        if self.permission_manager is not None:
            from maahi.hardening import PermissionType
            self.permission_manager.require(PermissionType.SCREEN_CAPTURE)

        ts = pd.Timestamp(observed_at)
        if ts.tzinfo is None:
            raise ValueError("observed_at must be timezone-aware")

        windows_tuple = tuple(windows)
        target = self.window_detector.select(windows_tuple)

        # Fail closed on window selection failure without polluting cache (only if image not provided)
        if target is None and not self.allow_fallback_desktop and image is None:
            with self._cache_lock:
                self._last_stage_timings = {"total": round((time.monotonic() - t_start) * 1000.0, 2)}
            ocr_result = OCRResult(
                observed_at=ts,
                status="unavailable",
                error="No whitelisted application window found",
            )
            return ScreenObservation(
                observed_at=ts,
                image=None,
                windows=windows_tuple,
                target_window=None,
                chart=ChartObservation(detected=False),
                ocr_text=(),
                symbol=None,
                timeframe=None,
                indicators=(),
                candles=CandleObservation(bullish=0, bearish=0, confidence=0.0),
                confidence=ScreenConfidence(overall=0.0),
                ocr_result=ocr_result,
                status="NO_TARGET_WINDOW",
                error="No whitelisted application window found",
            )

        if image is None:
            capture_region = (
                (target.left, target.top, target.width, target.height)
                if target is not None else None
            )
            t_cap0 = time.monotonic()
            try:
                image = self.capture_backend.capture(capture_region)
            except Exception as exc:
                with self._cache_lock:
                    self._last_stage_timings = {
                        "capture": round((time.monotonic() - t_cap0) * 1000.0, 2),
                        "total": round((time.monotonic() - t_start) * 1000.0, 2),
                    }
                ocr_result = OCRResult(
                    observed_at=ts,
                    status="failed",
                    error=f"Capture failed: {exc}",
                )
                return ScreenObservation(
                    observed_at=ts,
                    image=None,
                    windows=windows_tuple,
                    target_window=target,
                    chart=ChartObservation(detected=False),
                    ocr_text=(),
                    symbol=None,
                    timeframe=None,
                    indicators=(),
                    candles=CandleObservation(bullish=0, bearish=0, confidence=0.0),
                    confidence=ScreenConfidence(overall=0.0),
                    ocr_result=ocr_result,
                    status="CAPTURE_FAILED",
                    error=f"Screen capture failed: {exc}",
                )
            timings["capture"] = round((time.monotonic() - t_cap0) * 1000.0, 2)
        else:
            timings["capture"] = 0.0

        if target is None and image is not None:
            try:
                from .vision import _as_rgb_array
                rgb_probe = _as_rgb_array(image)
                h_p, w_p = rgb_probe.shape[:2]
                target = WindowObservation(
                    title="Desktop Display",
                    application="Desktop Screen",
                    left=0,
                    top=0,
                    width=w_p,
                    height=h_p,
                    is_active=True,
                )
            except Exception:
                pass

        # Frame deduplication: if identical frame, geometry, and OCR config, reuse cached results
        t_hash0 = time.monotonic()
        frame_hash = _compute_frame_hash(image)
        timings["frame_hash"] = round((time.monotonic() - t_hash0) * 1000.0, 2)

        target_sig = (
            (target.left, target.top, target.width, target.height, target.application, target.title)
            if target is not None
            else None
        )
        ocr_cfg = getattr(self, "ocr_config", None)
        ocr_cfg_sig = (
            (ocr_cfg.psm, ocr_cfg.scale, ocr_cfg.min_token_confidence, ocr_cfg.language)
            if ocr_cfg is not None
            else None
        )
        cache_key = (frame_hash, target_sig, ocr_cfg_sig)

        if self.enable_frame_cache and frame_hash is not None:
            with self._cache_lock:
                if cache_key in self._observation_cache:
                    prev = self._observation_cache[cache_key]
                    age_seconds = (ts - prev.observed_at).total_seconds()
                    if (
                        self.max_cache_age_seconds is not None
                        and age_seconds > self.max_cache_age_seconds
                    ):
                        # Evict stale cache entry so full observation is performed
                        del self._observation_cache[cache_key]
                    else:
                        # Move to end for LRU recency
                        self._observation_cache.move_to_end(cache_key)
                        timings["cache_lookup"] = 0.05
                        timings["fast_path_reused"] = 1.0
                        timings["total"] = round((time.monotonic() - t_start) * 1000.0, 2)
                        self._last_stage_timings = timings
                        return ScreenObservation(
                            observed_at=ts,
                            image=image,
                            windows=windows_tuple,
                            target_window=target,
                            chart=prev.chart,
                            ocr_text=prev.ocr_text,
                            symbol=prev.symbol,
                            timeframe=prev.timeframe,
                            indicators=prev.indicators,
                            candles=prev.candles,
                            confidence=prev.confidence,
                            ocr_result=prev.ocr_result,
                            candle_evidence=prev.candle_evidence,
                            indicator_evidence=prev.indicator_evidence,
                            timeframe_evidence=prev.timeframe_evidence,
                            trade_fields=prev.trade_fields,
                            order_form=prev.order_form,
                            field_uncertainties=prev.field_uncertainties,
                            status="OBSERVED",
                            frame_hash=frame_hash,
                        )

        t_ocr0 = time.monotonic()
        ocr_result = ocr_image(image, observed_at=ts, config=ocr_cfg)
        timings["ocr"] = round((time.monotonic() - t_ocr0) * 1000.0, 2)
        text_lines = ocr_result.lines

        t_chart0 = time.monotonic()
        chart = self.region_detector.detect(
            target,
            image=image,
            ocr_result=ocr_result,
        )
        timings["chart_detection"] = round((time.monotonic() - t_chart0) * 1000.0, 2)

        t_parse0 = time.monotonic()
        symbol, symbol_conf, symbol_fu = parse_symbol_robust(text_lines, ocr_result.tokens)
        timeframe, timeframe_conf = detect_timeframe(text_lines)
        indicators, indicator_conf = detect_indicators(text_lines)

        img_shape = getattr(image, "shape", None)
        frame_dims = (int(img_shape[1]), int(img_shape[0])) if img_shape and len(img_shape) >= 2 else None
        timeframe_evidence = detect_timeframe_evidence(ocr_result.tokens, frame_dimensions=frame_dims)
        if timeframe_evidence is not None:
            timeframe = timeframe_evidence.value
            timeframe_conf = timeframe_evidence.confidence

        indicator_evidence, indicator_uncertainties = parse_indicator_evidence_robust(
            ocr_result.tokens, panels=chart.panels
        )
        if indicator_evidence:
            indicators = tuple(item.name for item in indicator_evidence)
            indicator_conf = max(item.confidence for item in indicator_evidence)

        chart_region_local = None
        if chart.detected and target is not None:
            chart_region_local = (
                max(0, int(chart.left) - target.left),
                max(0, int(chart.top) - target.top),
                int(chart.width),
                int(chart.height),
            )

        candle_evidence = parse_candle_evidence(
            image,
            chart_region=chart_region_local,
        )
        candles = CandleObservation(
            bullish=candle_evidence.bullish,
            bearish=candle_evidence.bearish,
            confidence=candle_evidence.confidence,
        )

        ocr_conf = ocr_result.confidence / 100.0 if ocr_result.available else 0.0
        chart_conf = chart.confidence

        trade_fields, trade_uncertainties = parse_trade_fields_robust(text_lines, ocr_result.tokens)

        form_detected, btn_label, has_inputs, form_conf = detect_order_form(text_lines)
        order_form = OrderFormObservation(
            detected=form_detected,
            button_label=btn_label,
            has_input_fields=has_inputs,
            confidence=form_conf,
            is_executed_trade=False,  # Enforced: UI controls never imply execution
        )

        field_uncertainties = {
            "symbol": symbol_fu,
            "timeframe": FieldUncertainty(
                field_name="timeframe",
                value=timeframe,
                confidence=timeframe_conf,
                status="OK" if timeframe else "UNAVAILABLE",
                source="ocr",
                is_authoritative=False,
                diagnostics={
                    "raw_text": timeframe_evidence.raw_text if timeframe_evidence else "",
                    "unit": timeframe_evidence.unit if timeframe_evidence else "",
                },
            ),
            "chart": FieldUncertainty(
                field_name="chart",
                value=chart.detected,
                confidence=chart_conf,
                status="OK" if chart.detected else "UNAVAILABLE",
                source="visual_detector",
                is_authoritative=False,
                diagnostics={"layout_type": chart.layout.layout_type if chart.layout else "unknown"},
            ),
            "indicators": FieldUncertainty(
                field_name="indicators",
                value=indicators,
                confidence=indicator_conf,
                status="OK" if indicators else "UNAVAILABLE",
                source="ocr",
                is_authoritative=False,
            ),
            "candles": FieldUncertainty(
                field_name="candles",
                value={"bullish": candles.bullish, "bearish": candles.bearish},
                confidence=candles.confidence,
                status="OK" if candles.confidence > 0 else "UNAVAILABLE",
                source="visual_detector",
                is_authoritative=False,
            ),
            **trade_uncertainties,
            **indicator_uncertainties,
        }

        confidence = calculate_screen_confidence(
            chart=chart_conf,
            ocr=ocr_conf,
            symbol=symbol_conf,
            timeframe=timeframe_conf,
            indicators=indicator_conf,
            candles=candles.confidence,
            fields=field_uncertainties,
        )
        timings["parsing_and_evaluation"] = round((time.monotonic() - t_parse0) * 1000.0, 2)

        observation = ScreenObservation(
            observed_at=ts,
            image=image,
            windows=windows_tuple,
            target_window=target,
            chart=chart,
            ocr_text=text_lines,
            symbol=symbol,
            timeframe=timeframe,
            indicators=indicators,
            candles=candles,
            confidence=confidence,
            ocr_result=ocr_result,
            candle_evidence=candle_evidence,
            indicator_evidence=indicator_evidence,
            timeframe_evidence=timeframe_evidence,
            trade_fields=trade_fields,
            order_form=order_form,
            field_uncertainties=field_uncertainties,
            status="OBSERVED",
            frame_hash=frame_hash,
        )

        timings["total"] = round((time.monotonic() - t_start) * 1000.0, 2)

        with self._cache_lock:
            self._last_stage_timings = timings
            self._last_cache_key = cache_key
            self._last_frame_hash = frame_hash
            self._last_observation = observation
            if self.enable_frame_cache and frame_hash is not None:
                self._observation_cache[cache_key] = observation
                # Enforce bounded LRU cache limit
                while len(self._observation_cache) > self.max_cache_entries:
                    self._observation_cache.popitem(last=False)

        return observation

    @staticmethod
    def to_visual_context(observation: ScreenObservation) -> VisualContext:
        return build_visual_context(observation)
