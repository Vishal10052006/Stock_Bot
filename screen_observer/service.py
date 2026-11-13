"""High-level lifecycle management and integration service for Screen Observer.

Invariants:
1. Authority is strictly OBSERVATION_ONLY. Broker execution is never authorized or initiated.
2. Explicit permission required: screen captures fail closed if permission is not granted.
3. Privacy: Captured pixel frames are processed ephemerally in-memory and never written to disk or database.
4. Causal timestamps and schema integrity are enforced.
5. Clean lifecycle management: START, STOP, PAUSE, RESUME, CAPTURE_ONCE.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import threading
import time
from typing import Any, Mapping, Sequence

import pandas as pd

from .capture import CaptureBackend, MSSCaptureBackend
from .contracts import (
    ObserverState,
    ScreenConfidence,
    ScreenObservation,
    VisualContext,
    WindowObservation,
)
from .detection import TradingViewRegionDetector, WindowDetector
from .observer import ScreenObserver
from .reconciliation import ReconciliationResult, reconcile
from .runtime import ScreenEvent, ScreenObserverRuntime
from .validation import ScreenValidationResult, validate_screen_observation
from desktop.read_models import ScreenObserverPanelState

DEFAULT_SCREEN_PERMISSION_PATH = Path(".stock_bot_runtime/screen_observer/permission_state.json")


def load_screen_permission(path: Path | str | None = None) -> bool:
    """Load persisted screen capture permission state, failing closed to False."""
    p = Path(path) if path is not None else DEFAULT_SCREEN_PERMISSION_PATH
    if not p.exists():
        return False
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return bool(data.get("permission_granted", False))
    except Exception:
        return False


def save_screen_permission(granted: bool, reason: str = "", path: Path | str | None = None) -> None:
    """Atomically save screen capture permission state to disk."""
    p = Path(path) if path is not None else DEFAULT_SCREEN_PERMISSION_PATH
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        temp_p = p.with_suffix(".tmp")
        data = {
            "permission_granted": bool(granted),
            "reason": str(reason),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        temp_p.write_text(json.dumps(data, indent=2), encoding="utf-8")
        temp_p.replace(p)
    except Exception:
        pass


class ScreenObserverService:
    """Service facade providing permission management, capture lifecycle, reconciliation, and validation."""

    def __init__(
        self,
        *,
        observer: ScreenObserver | None = None,
        runtime: ScreenObserverRuntime | None = None,
        permission_manager: Any | None = None,
        default_permission: bool | None = None,
        capture_backend: CaptureBackend | None = None,
        window_detector: WindowDetector | None = None,
        region_detector: TradingViewRegionDetector | None = None,
        allow_fallback_desktop: bool = True,
        permission_state_path: Path | str | None = None,
    ) -> None:
        self._lock = threading.Lock()
        self._permission_state_path = (
            Path(permission_state_path)
            if permission_state_path is not None
            else DEFAULT_SCREEN_PERMISSION_PATH
        )

        # Check persisted permission if not explicitly overridden
        if default_permission is not None:
            eff_permission = bool(default_permission)
        else:
            eff_permission = load_screen_permission(self._permission_state_path)

        # Initialize or adapt permission manager
        if permission_manager is not None:
            self._permission_manager = permission_manager
        else:
            try:
                from maahi.hardening import PermissionManager, PermissionType
                default_granted = [PermissionType.SCREEN_CAPTURE] if eff_permission else []
                self._permission_manager = PermissionManager(default_granted=default_granted)
            except ImportError:
                # Lightweight fallback permission manager
                class _SimplePermissionManager:
                    def __init__(self, granted: bool = False) -> None:
                        self._granted = granted
                    def grant(self, perm: Any, reason: str = "") -> None:
                        self._granted = True
                    def revoke(self, perm: Any, reason: str = "") -> None:
                        self._granted = False
                    def is_permitted(self, perm: Any) -> bool:
                        return self._granted
                    def require(self, perm: Any) -> None:
                        if not self._granted:
                            raise PermissionError("Screen capture permission not granted.")
                self._permission_manager = _SimplePermissionManager(granted=eff_permission)

        # Initialize underlying observer
        self._observer = observer or ScreenObserver(
            capture_backend=capture_backend,
            window_detector=window_detector,
            region_detector=region_detector,
            permission_manager=self._permission_manager,
            allow_fallback_desktop=allow_fallback_desktop,
        )

        # Initialize runtime
        self._runtime = runtime or ScreenObserverRuntime(
            observer=self._observer,
            on_event=self._on_runtime_event,
        )

        # Cached latest state
        self._latest_observation: ScreenObservation | None = None
        self._latest_reconciliation: ReconciliationResult | None = None
        self._latest_validation: ScreenValidationResult | None = None
        self._last_error: str | None = None
        self._last_update_timestamp: str | None = None
        self._cached_market_symbol: str | None = None
        self._cached_market_timeframe: str | None = None
        self._cached_market_price: float | None = None

    def _on_runtime_event(self, event: ScreenEvent) -> None:
        """Process background observation events from runtime."""
        with self._lock:
            self._latest_observation = self._runtime.latest_observation
            self._last_update_timestamp = datetime.now(timezone.utc).isoformat()
            if self._latest_observation is not None:
                self._validate_and_reconcile_locked(
                    self._latest_observation,
                    market_symbol=self._cached_market_symbol,
                    market_timeframe=self._cached_market_timeframe,
                    market_price=self._cached_market_price,
                )

    # -------------------------------------------------------------------------
    # Permissions
    # -------------------------------------------------------------------------

    def is_permission_granted(self) -> bool:
        """Check if explicit screen capture permission is active."""
        try:
            from maahi.hardening import PermissionType
            return bool(self._permission_manager.is_permitted(PermissionType.SCREEN_CAPTURE))
        except (AttributeError, ImportError):
            if hasattr(self._permission_manager, "is_permitted"):
                return bool(self._permission_manager.is_permitted("SCREEN_CAPTURE"))
            return False

    def grant_permission(self, reason: str = "Operator grant via desktop shell") -> None:
        """Explicitly grant screen capture permission."""
        with self._lock:
            try:
                from maahi.hardening import PermissionType
                self._permission_manager.grant(PermissionType.SCREEN_CAPTURE, reason=reason)
            except (AttributeError, ImportError):
                if hasattr(self._permission_manager, "grant"):
                    self._permission_manager.grant("SCREEN_CAPTURE", reason=reason)
            save_screen_permission(True, reason=reason, path=self._permission_state_path)

    def revoke_permission(self, reason: str = "Operator revoke via desktop shell") -> None:
        """Explicitly revoke screen capture permission and pause/stop any active background runtime."""
        with self._lock:
            try:
                from maahi.hardening import PermissionType
                self._permission_manager.revoke(PermissionType.SCREEN_CAPTURE, reason=reason)
            except (AttributeError, ImportError):
                if hasattr(self._permission_manager, "revoke"):
                    self._permission_manager.revoke("SCREEN_CAPTURE", reason=reason)
            save_screen_permission(False, reason=reason, path=self._permission_state_path)

            # Fail closed: pause running capture loop immediately
            if self._runtime.running and not self._runtime.paused:
                self._runtime.pause()

    # -------------------------------------------------------------------------
    # Lifecycle Controls
    # -------------------------------------------------------------------------

    @property
    def lifecycle_state(self) -> str:
        """Get current observable lifecycle state."""
        if not self.is_permission_granted():
            return "PERMISSION_DENIED"
        state = self._runtime.state
        return state.value if hasattr(state, "value") else str(state)

    def start_continuous(self) -> None:
        """Start continuous screen observation in background."""
        if not self.is_permission_granted():
            raise PermissionError("Cannot start screen observation: Permission denied.")
        with self._lock:
            self._stopped_explicitly = False
        self._runtime.start()

    def stop_continuous(self, timeout: float = 5.0) -> None:
        """Stop background observation."""
        with self._lock:
            self._stopped_explicitly = True
        self._runtime.stop(timeout=timeout)

    def pause_continuous(self) -> None:
        """Pause background observation."""
        self._runtime.pause()

    def resume_continuous(self) -> None:
        """Resume paused background observation."""
        if not self.is_permission_granted():
            raise PermissionError("Cannot resume screen observation: Permission denied.")
        self._runtime.resume()

    def capture_once(
        self,
        *,
        market_symbol: str | None = None,
        market_timeframe: str | None = None,
        market_price: float | None = None,
        windows: Sequence[WindowObservation] | None = None,
    ) -> ScreenObserverPanelState:
        """Execute a single ephemeral observation, reconcile, validate, and update panel state."""
        if not self.is_permission_granted():
            with self._lock:
                self._last_error = "Screen capture permission not granted."
                return self._build_panel_state_locked(lifecycle="PERMISSION_DENIED")

        with self._lock:
            self._cached_market_symbol = market_symbol or self._cached_market_symbol
            self._cached_market_timeframe = market_timeframe or self._cached_market_timeframe
            self._cached_market_price = market_price if market_price is not None else self._cached_market_price

        try:
            ts = pd.Timestamp.now(tz="UTC")
            if windows is None:
                # Use runtime's window provider
                windows = tuple(self._runtime.window_provider())

            observation = self._observer.observe(observed_at=ts, windows=windows)
            with self._lock:
                self._latest_observation = observation
                self._last_error = observation.error
                self._last_update_timestamp = datetime.now(timezone.utc).isoformat()
                self._validate_and_reconcile_locked(
                    observation,
                    market_symbol=self._cached_market_symbol,
                    market_timeframe=self._cached_market_timeframe,
                    market_price=self._cached_market_price,
                )
                return self._build_panel_state_locked()
        except Exception as exc:
            with self._lock:
                self._last_error = str(exc)
                return self._build_panel_state_locked(lifecycle="ERROR")

    def reconcile(
        self,
        market_symbol: str,
        market_timeframe: str,
        market_price: float | None = None,
    ) -> ScreenObserverPanelState:
        """Explicitly re-run reconciliation against specified canonical market parameters."""
        with self._lock:
            self._cached_market_symbol = market_symbol
            self._cached_market_timeframe = market_timeframe
            self._cached_market_price = market_price

            if self._latest_observation is not None:
                self._validate_and_reconcile_locked(
                    self._latest_observation,
                    market_symbol=market_symbol,
                    market_timeframe=market_timeframe,
                    market_price=market_price,
                )
            return self._build_panel_state_locked()

    def _validate_and_reconcile_locked(
        self,
        observation: ScreenObservation,
        *,
        market_symbol: str | None = None,
        market_timeframe: str | None = None,
        market_price: float | None = None,
    ) -> None:
        """Run validation and reconciliation on observation while holding lock."""
        # 1. Validation
        self._latest_validation = validate_screen_observation(
            observation,
            minimum_chart_confidence=0.45,
            minimum_overall_confidence=0.40,
            require_chart=False,
        )

        # 2. Reconciliation (if market symbol / timeframe provided or extracted)
        target_sym = market_symbol or observation.symbol
        target_tf = market_timeframe or observation.timeframe

        if target_sym and target_tf:
            ctx = self._observer.to_visual_context(observation)
            now_ts = pd.Timestamp.now(tz="UTC")
            self._latest_reconciliation = reconcile(
                ctx,
                market_symbol=target_sym,
                market_timeframe=target_tf,
                decision_timestamp=now_ts,
                market_price=market_price,
            )
        else:
            self._latest_reconciliation = None

    def observe_image(
        self,
        image_data: bytes | Any,
        *,
        market_symbol: str | None = None,
        market_timeframe: str | None = None,
        market_price: float | None = None,
    ) -> ScreenObserverPanelState:
        """Process an uploaded or supplied screenshot directly through the observation pipeline."""
        if not self.is_permission_granted():
            with self._lock:
                self._last_error = "Screen capture permission not granted."
                return self._build_panel_state_locked(lifecycle="PERMISSION_DENIED")

        with self._lock:
            self._cached_market_symbol = market_symbol or self._cached_market_symbol
            self._cached_market_timeframe = market_timeframe or self._cached_market_timeframe
            self._cached_market_price = market_price if market_price is not None else self._cached_market_price

        try:
            import io
            from PIL import Image
            import numpy as np

            if isinstance(image_data, (bytes, bytearray)):
                pil_img = Image.open(io.BytesIO(image_data)).convert("RGB")
                img_arr = np.array(pil_img)
            else:
                img_arr = image_data

            ts = pd.Timestamp.now(tz="UTC")
            observation = self._observer.observe(observed_at=ts, image=img_arr)
            with self._lock:
                self._latest_observation = observation
                self._last_error = observation.error
                self._last_update_timestamp = datetime.now(timezone.utc).isoformat()
                self._validate_and_reconcile_locked(
                    observation,
                    market_symbol=self._cached_market_symbol,
                    market_timeframe=self._cached_market_timeframe,
                    market_price=self._cached_market_price,
                )
                return self._build_panel_state_locked()
        except Exception as exc:
            with self._lock:
                self._last_error = str(exc)
                return self._build_panel_state_locked(lifecycle="ERROR")

    def get_panel_state(self, lifecycle: str | None = None) -> ScreenObserverPanelState:
        """Return the current strongly-typed ScreenObserverPanelState for the desktop interface."""
        with self._lock:
            return self._build_panel_state_locked(lifecycle=lifecycle)

    def _build_panel_state_locked(
        self,
        lifecycle: str | None = None,
    ) -> ScreenObserverPanelState:
        """Construct ScreenObserverPanelState from current internal service state."""
        perm_granted = self.is_permission_granted()
        if lifecycle in ("RUNNING", "PAUSED", "READY", "STOPPED", "PERMISSION_DENIED", "ERROR"):
            effective_lifecycle = lifecycle
        elif not perm_granted:
            effective_lifecycle = "STOPPED"
        elif self._runtime.running and not self._runtime.paused:
            effective_lifecycle = "RUNNING"
        elif self._runtime.paused:
            effective_lifecycle = "PAUSED"
        elif getattr(self, "_stopped_explicitly", False):
            effective_lifecycle = "STOPPED"
        else:
            effective_lifecycle = "READY"
        perm_state = "GRANTED" if perm_granted else ("DENIED" if (self._last_error and "denied" in str(self._last_error).lower()) else "REVOKED")

        obs = self._latest_observation
        val = self._latest_validation
        rec = self._latest_reconciliation

        if obs is None:
            eff_cap = "PERMISSION_DENIED" if not perm_granted else "IDLE"
            return ScreenObserverPanelState(
                observed_at=None,
                capture_status=eff_cap,
                target_window={},
                chart_detected=False,
                chart_confidence=None,
                ocr_status="UNAVAILABLE",
                symbol=None,
                timeframe=None,
                indicators=(),
                bullish_candles=0,
                bearish_candles=0,
                confidence={},
                reconciliation_status="INVALID",
                validation_status="INVALID",
                authority="OBSERVATION_ONLY",
                lifecycle_state=effective_lifecycle,
                permission_granted=perm_granted,
                permission_state=perm_state,
                error=self._last_error,
                discrepancies=(),
                validation_reasons=(),
                validation_warnings=(),
                market_price=self._cached_market_price,
                screen_ltp=None,
                last_update_timestamp=self._last_update_timestamp,
                field_uncertainties={},
                preview_image=None,
            )

        # Extract target window
        tgt = obs.target_window
        target_dict = {
            "title": tgt.title,
            "application": tgt.application,
            "left": tgt.left,
            "top": tgt.top,
            "width": tgt.width,
            "height": tgt.height,
        } if tgt is not None else {}

        # Capture status and lifecycle
        if not perm_granted:
            capture_status = "PERMISSION_DENIED"
            effective_lifecycle = "STOPPED"
            chart_detected = False
        elif obs.status == "CAPTURE_FAILED":
            capture_status = "CAPTURE_FAILED"
            effective_lifecycle = "STOPPED"
            chart_detected = False
        elif obs.status == "NO_TARGET_WINDOW":
            capture_status = "NO_TARGET_WINDOW"
            effective_lifecycle = "STOPPED"
            chart_detected = False
        elif obs.image is not None or obs.chart.detected:
            capture_status = "CAPTURED"
            chart_detected = obs.chart.detected
        else:
            capture_status = "READY"
            chart_detected = obs.chart.detected

        ocr_st = obs.ocr_result.status if obs.ocr_result else ("READY" if obs.ocr_text else "UNAVAILABLE")

        # Discrepancies and reconciliation
        recon_status = rec.status if rec is not None else "UNKNOWN"
        discrepancies = tuple(d.as_dict() for d in rec.discrepancies) if rec is not None else ()
        screen_ltp = rec.screen_ltp if rec is not None else (obs.trade_fields.ltp if obs.trade_fields else None)

        # Validation
        val_status = "VALID" if (val is not None and val.valid) else "INVALID"
        val_reasons = val.reasons if val is not None else ()
        val_warnings = val.warnings if val is not None else ()

        # Confidence & field uncertainties
        conf_dict = obs.confidence.as_dict() if hasattr(obs.confidence, "as_dict") else {}
        field_uncs = {
            k: v.as_dict() if hasattr(v, "as_dict") else dict(v)
            for k, v in obs.field_uncertainties.items()
        }

        # Ephemeral preview thumbnail (processed purely in-memory)
        preview_b64 = None
        if obs.image is not None:
            try:
                import io
                import base64
                from PIL import Image
                from .vision import _as_rgb_array
                rgb = _as_rgb_array(obs.image)
                pil_img = Image.fromarray(rgb)
                if pil_img.width > 720:
                    ratio = 720.0 / pil_img.width
                    pil_img = pil_img.resize((720, int(pil_img.height * ratio)), Image.Resampling.BILINEAR)
                buf = io.BytesIO()
                pil_img.save(buf, format="JPEG", quality=65, optimize=True)
                preview_b64 = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
            except Exception:
                preview_b64 = None

        return ScreenObserverPanelState(
            observed_at=obs.observed_at.isoformat() if hasattr(obs.observed_at, "isoformat") else str(obs.observed_at),
            capture_status=capture_status,
            target_window=target_dict,
            chart_detected=chart_detected,
            chart_confidence=obs.chart.confidence if perm_granted else None,
            ocr_status=ocr_st if perm_granted else "UNAVAILABLE",
            symbol=obs.symbol,
            timeframe=obs.timeframe,
            indicators=obs.indicators,
            bullish_candles=obs.candles.bullish,
            bearish_candles=obs.candles.bearish,
            confidence=conf_dict,
            reconciliation_status=recon_status,
            validation_status=val_status,
            authority="OBSERVATION_ONLY",
            lifecycle_state=effective_lifecycle,
            permission_granted=perm_granted,
            permission_state=perm_state,
            error=self._last_error or obs.error,
            discrepancies=discrepancies,
            validation_reasons=val_reasons,
            validation_warnings=val_warnings,
            market_price=self._cached_market_price,
            screen_ltp=screen_ltp,
            last_update_timestamp=self._last_update_timestamp,
            field_uncertainties=field_uncs,
            preview_image=preview_b64,
        )
