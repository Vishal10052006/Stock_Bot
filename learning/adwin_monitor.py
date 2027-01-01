"""Online ADWIN Concept-Drift Monitor for Live/Paper Trade Streams (Phase 7).

Uses ``river.drift.ADWIN(delta=0.002)`` (Bifet & Gavalda 2007) strictly behind:
1. ``enabled_by_default = False`` hard safety lock (never auto-retrains without
   explicit governance opt-in).
2. ``min_trades_for_activation = 200`` dormancy floor: returns
   ``DORMANT_INSUFFICIENT_TRADES`` below 200 observed closed trades so early
   noise cannot trigger premature drift alarms or parameter churn.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
import math
from pathlib import Path
from typing import Any, Sequence

from river.drift import ADWIN


DEFAULT_DRIFT_LOG_PATH = Path(".stock_bot_runtime/learning/adwin_drift_events.jsonl")


@dataclass(frozen=True, slots=True)
class AdwinDriftConfig:
    """Configuration for the ADWIN concept-drift monitor."""

    delta: float = 0.002
    min_trades_for_activation: int = 200
    enabled_by_default: bool = False
    auto_retrain_enabled: bool = False

    def __post_init__(self) -> None:
        if not math.isfinite(self.delta) or not (0.0 < self.delta < 1.0):
            raise ValueError(f"delta must be in (0, 1), got {self.delta!r}")
        if int(self.min_trades_for_activation) < 1:
            raise ValueError("min_trades_for_activation must be >= 1")


@dataclass(frozen=True, slots=True)
class AdwinObservation:
    """Single step observation from AdwinDriftMonitor."""

    trade_index: int
    value: float
    trades_observed: int
    status: str
    drift_detected: bool
    drift_count: int
    auto_retrain_triggered: bool
    enabled_by_default: bool
    estimation: float
    width: float
    variance: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class AdwinDriftMonitor:
    """Streaming ADWIN monitor locked dormant below 200 closed trades."""

    def __init__(
        self,
        *,
        delta: float = 0.002,
        min_trades_for_activation: int = 200,
        enabled_by_default: bool = False,
        auto_retrain_enabled: bool = False,
        log_path: str | Path | None = None,
    ) -> None:
        self.config = AdwinDriftConfig(
            delta=float(delta),
            min_trades_for_activation=int(min_trades_for_activation),
            enabled_by_default=bool(enabled_by_default),
            auto_retrain_enabled=bool(auto_retrain_enabled and enabled_by_default),
        )
        self.enabled_by_default: bool = self.config.enabled_by_default
        self.auto_retrain_enabled: bool = self.config.auto_retrain_enabled
        self.min_trades_for_activation: int = self.config.min_trades_for_activation
        self._log_path = Path(log_path) if log_path is not None else None
        self._adwin = ADWIN(delta=self.config.delta)
        self.trades_observed: int = 0
        self.drift_events: list[dict[str, Any]] = []
        self.last_drift_detected: bool = False
        self.last_status: str = "DORMANT_INSUFFICIENT_TRADES"

    def update(
        self,
        value: float,
        *,
        trade_id: str | None = None,
        timestamp_utc: str | None = None,
    ) -> AdwinObservation:
        """Feed one closed-trade net return (bps) or prediction residual into ADWIN."""
        if value is None or isinstance(value, bool) or not math.isfinite(float(value)):
            raise ValueError(f"ADWIN observation must be finite float, got {value!r}")

        val = float(value)
        self.trades_observed += 1
        self._adwin.update(val)
        raw_drift = bool(self._adwin.drift_detected)

        if self.trades_observed < self.min_trades_for_activation:
            status = "DORMANT_INSUFFICIENT_TRADES"
            drift_detected = False
            retrain_triggered = False
        else:
            drift_detected = raw_drift
            if drift_detected:
                evt = {
                    "trade_index": self.trades_observed,
                    "trade_id": trade_id or f"TRADE-{self.trades_observed}",
                    "timestamp_utc": timestamp_utc or datetime.now(timezone.utc).isoformat(),
                    "value": val,
                    "estimation": float(self._adwin.estimation),
                    "width": float(self._adwin.width),
                    "delta": self.config.delta,
                    "auto_retrain_triggered": self.auto_retrain_enabled,
                }
                self.drift_events.append(evt)
                if self._log_path is not None:
                    self._log_path.parent.mkdir(parents=True, exist_ok=True)
                    with self._log_path.open("a", encoding="utf-8") as f:
                        f.write(json.dumps(evt, sort_keys=True) + "\n")
                status = (
                    "DRIFT_DETECTED_AUTO_RETRAIN_ARMED"
                    if self.auto_retrain_enabled
                    else "DRIFT_DETECTED_ADVISORY"
                )
            else:
                status = "MONITORING_ACTIVE"
            retrain_triggered = bool(drift_detected and self.auto_retrain_enabled)

        self.last_drift_detected = drift_detected
        self.last_status = status

        return AdwinObservation(
            trade_index=self.trades_observed,
            value=val,
            trades_observed=self.trades_observed,
            status=status,
            drift_detected=drift_detected,
            drift_count=len(self.drift_events),
            auto_retrain_triggered=retrain_triggered,
            enabled_by_default=self.enabled_by_default,
            estimation=float(self._adwin.estimation),
            width=float(self._adwin.width),
            variance=float(self._adwin.variance),
        )

    def update_batch(self, values: Sequence[float]) -> AdwinObservation:
        """Update ADWIN sequentially across a sequence of closed-trade values."""
        obs: AdwinObservation | None = None
        for v in values:
            obs = self.update(v)
        if obs is None:
            raise ValueError("values must not be empty")
        return obs

    def status_snapshot(self) -> dict[str, Any]:
        """Return lightweight monitoring snapshot for Phase 7 UI."""
        return {
            "enabled_by_default": self.enabled_by_default,
            "auto_retrain_enabled": self.auto_retrain_enabled,
            "delta": self.config.delta,
            "min_trades_for_activation": self.min_trades_for_activation,
            "trades_observed": self.trades_observed,
            "remaining_trades_to_activate": max(0, self.min_trades_for_activation - self.trades_observed),
            "status": self.last_status,
            "drift_detected": self.last_drift_detected,
            "drift_count": len(self.drift_events),
            "estimation": round(float(self._adwin.estimation), 6) if self.trades_observed > 0 else 0.0,
            "recent_drift_events": list(self.drift_events[-10:]),
        }
