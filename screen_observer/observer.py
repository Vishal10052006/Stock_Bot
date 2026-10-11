"""Screen Observer orchestration for S00-S12."""

from __future__ import annotations

import hashlib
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
    ) -> None:
        self.capture_backend = capture_backend or MSSCaptureBackend()
        self.window_detector = window_detector or WindowDetector()
        self.region_detector = region_detector or TradingViewRegionDetector()
        self.permission_manager = permission_manager
        self.allow_fallback_desktop = allow_fallback_desktop
        self.enable_frame_cache = enable_frame_cache
        self.ocr_config = ocr_config
        self._last_cache_key: tuple[object, ...] | None = None
        self._last_frame_hash: str | None = None
        self._last_observation: ScreenObservation | None = None

    def observe(
        self,
        *,
        observed_at: pd.Timestamp,
        windows: Iterable[WindowObservation] = (),
    ) -> ScreenObservation:
        if self.permission_manager is not None:
            from maahi.hardening import PermissionType
            self.permission_manager.require(PermissionType.SCREEN_CAPTURE)

        ts = pd.Timestamp(observed_at)
        if ts.tzinfo is None:
            raise ValueError("observed_at must be timezone-aware")

        windows_tuple = tuple(windows)
        target = self.window_detector.select(windows_tuple)

        # Strictly fail-closed: Never capture arbitrary desktop content outside the approved window
        if target is None and not self.allow_fallback_desktop:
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

        capture_region = (
            (target.left, target.top, target.width, target.height)
            if target is not None else None
        )
        try:
            image = self.capture_backend.capture(capture_region)
        except Exception as exc:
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

        # Frame deduplication: if identical frame, geometry, and OCR config, reuse cached results
        frame_hash = _compute_frame_hash(image)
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

        if (
            self.enable_frame_cache
            and frame_hash is not None
            and cache_key == self._last_cache_key
            and self._last_observation is not None
        ):
            prev = self._last_observation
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

        ocr_result = ocr_image(image, observed_at=ts, config=ocr_cfg)
        text_lines = ocr_result.lines

        chart = self.region_detector.detect(
            target,
            image=image,
            ocr_result=ocr_result,
        )

        symbol, symbol_conf = detect_symbol(text_lines)
        timeframe, timeframe_conf = detect_timeframe(text_lines)
        indicators, indicator_conf = detect_indicators(text_lines)

        img_shape = getattr(image, "shape", None)
        frame_dims = (int(img_shape[1]), int(img_shape[0])) if img_shape and len(img_shape) >= 2 else None
        timeframe_evidence = detect_timeframe_evidence(ocr_result.tokens, frame_dimensions=frame_dims)
        if timeframe_evidence is not None:
            timeframe = timeframe_evidence.value
            timeframe_conf = timeframe_evidence.confidence

        indicator_evidence = detect_indicator_evidence(ocr_result.tokens, panels=chart.panels)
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

        ltp, order_status, quantity, order_type, trade_conf = detect_trade_fields(text_lines)
        trade_fields = VisibleTradeFields(
            ltp=ltp,
            order_status=order_status,
            quantity=quantity,
            order_type=order_type,
            confidence=trade_conf,
            provenance="OBSERVED_SCREEN",
        )

        form_detected, btn_label, has_inputs, form_conf = detect_order_form(text_lines)
        order_form = OrderFormObservation(
            detected=form_detected,
            button_label=btn_label,
            has_input_fields=has_inputs,
            confidence=form_conf,
            is_executed_trade=False,  # Enforced: UI controls never imply execution
        )

        field_uncertainties = {
            "symbol": FieldUncertainty(
                field_name="symbol",
                value=symbol,
                confidence=symbol_conf,
                status="OK" if symbol else "UNAVAILABLE",
                source="ocr",
                is_authoritative=False,
            ),
            "timeframe": FieldUncertainty(
                field_name="timeframe",
                value=timeframe,
                confidence=timeframe_conf,
                status="OK" if timeframe else "UNAVAILABLE",
                source="ocr",
                is_authoritative=False,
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
            "ltp": FieldUncertainty(
                field_name="ltp",
                value=ltp,
                confidence=trade_conf,
                status="OK" if ltp is not None else "UNAVAILABLE",
                source="ocr",
                is_authoritative=False,
            ),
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

        self._last_cache_key = cache_key
        self._last_frame_hash = frame_hash
        self._last_observation = observation
        return observation

    @staticmethod
    def to_visual_context(observation: ScreenObservation) -> VisualContext:
        return build_visual_context(observation)
