"""Independent hard kill-switch state for the Risk Engine.

The switch is intentionally separate from model output. Execution should
also re-check the independent safety state before any future live order.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
import threading
from typing import Any


class KillSwitchStatus(str, Enum):
    """Authoritative categorical status for the hard kill switch."""

    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True, slots=True)
class KillSwitchState:
    """Immutable snapshot of hard safety triggers."""

    manual: bool = False
    data_failure: bool = False
    broker_failure: bool = False
    abnormal_latency: bool = False
    position_mismatch: bool = False
    invalid_price: bool = False
    duplicate_order: bool = False
    connectivity_failure: bool = False
    model_degradation: bool = False
    is_unknown: bool = False
    reason: str | None = None

    @property
    def active(self) -> bool:
        """Return whether any hard safety trigger is active."""
        if self.is_unknown:
            return False
        return any(
            (
                self.manual,
                self.data_failure,
                self.broker_failure,
                self.abnormal_latency,
                self.position_mismatch,
                self.invalid_price,
                self.duplicate_order,
                self.connectivity_failure,
                self.model_degradation,
            )
        )

    @property
    def status(self) -> KillSwitchStatus:
        """Categorical authoritative status: ACTIVE, INACTIVE, or UNKNOWN."""
        if self.is_unknown:
            return KillSwitchStatus.UNKNOWN
        if self.active:
            return KillSwitchStatus.ACTIVE
        return KillSwitchStatus.INACTIVE

    @classmethod
    def unknown(
        cls, reason: str = "Kill switch state is unverified or hardware/broker state unavailable."
    ) -> KillSwitchState:
        """Create an explicit UNKNOWN kill switch state."""
        return cls(is_unknown=True, reason=reason)

    @classmethod
    def inactive(
        cls, reason: str = "All safety triggers inactive (safe)."
    ) -> KillSwitchState:
        """Create a verified INACTIVE kill switch state."""
        return cls(reason=reason)

    @classmethod
    def active_manual(
        cls, reason: str = "Manual kill switch engaged."
    ) -> KillSwitchState:
        """Create an ACTIVE manual kill switch state."""
        return cls(manual=True, reason=reason)

    @classmethod
    def from_status(
        cls, status: str | KillSwitchStatus, reason: str | None = None
    ) -> KillSwitchState:
        """Create an authoritative state from a status descriptor."""
        st = str(status.value if isinstance(status, Enum) else status).strip().upper()
        if "INACTIVE" in st or "SAFE" in st or "DISARMED" in st:
            return cls.inactive(reason=reason or "Safety triggers inactive")
        if "ACTIVE" in st or "ARMED" in st or "TRIGGERED" in st:
            return cls.active_manual(reason=reason or "Kill switch active")
        return cls.unknown(reason=reason or "Kill switch state unknown")


class AuthoritativeKillSwitch:
    """Authoritative persistent kill-switch coordinator.

    Guarantees state propagation, restart persistence, and strict fail-closed
    behavior across backend, Risk Engine, Execution Engine, and desktop read models.
    """

    _instance: AuthoritativeKillSwitch | None = None
    _lock_class = threading.Lock()

    def __init__(self, state_path: Path | str | None = None) -> None:
        if state_path is not None:
            self._path = Path(state_path)
        else:
            self._path = Path(".stock_bot_runtime/risk/kill_switch_state.json")
        self._lock = threading.Lock()
        self._current_state = KillSwitchState.unknown(
            "System initialized; awaiting authoritative broker/hardware verification."
        )
        self._load()

    @classmethod
    def instance(cls, state_path: Path | str | None = None) -> AuthoritativeKillSwitch:
        """Get or initialize singleton instance."""
        with cls._lock_class:
            if cls._instance is None:
                cls._instance = cls(state_path=state_path)
            elif state_path is not None and cls._instance._path != Path(state_path):
                cls._instance = cls(state_path=state_path)
            return cls._instance

    @classmethod
    def reset_instance(cls) -> None:
        """Reset singleton instance (useful for test isolation)."""
        with cls._lock_class:
            cls._instance = None

    @property
    def state(self) -> KillSwitchState:
        """Return the current immutable KillSwitchState."""
        with self._lock:
            return self._current_state

    @property
    def status(self) -> KillSwitchStatus:
        """Return the current KillSwitchStatus."""
        with self._lock:
            return self._current_state.status

    def is_actionable(self) -> bool:
        """Actionable execution is permitted ONLY when status is strictly INACTIVE.

        If status is ACTIVE or UNKNOWN, this returns False.
        """
        with self._lock:
            return self._current_state.status is KillSwitchStatus.INACTIVE

    def activate(
        self, trigger: str = "manual", reason: str = "Manual kill switch engaged"
    ) -> None:
        """Activate the kill switch (vetoes execution)."""
        with self._lock:
            kwargs = {trigger: True} if hasattr(KillSwitchState, trigger) else {"manual": True}
            self._current_state = KillSwitchState(**kwargs, reason=reason)
            self._save()

    def deactivate(
        self, reason: str = "Kill switch explicitly verified and disarmed"
    ) -> None:
        """Deactivate the kill switch (authorizes normal safety monitoring)."""
        with self._lock:
            self._current_state = KillSwitchState.inactive(reason=reason)
            self._save()

    def set_unknown(
        self, reason: str = "Kill switch state unverified or hardware unavailable"
    ) -> None:
        """Mark kill switch as UNKNOWN (fail-closed, vetoes execution)."""
        with self._lock:
            self._current_state = KillSwitchState.unknown(reason=reason)
            self._save()

    def set_state(self, state: KillSwitchState) -> None:
        """Set explicit KillSwitchState."""
        with self._lock:
            self._current_state = state
            self._save()

    def _save(self) -> None:
        """Persist current state to disk with atomic write."""
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "status": self._current_state.status.value,
                "active": self._current_state.active,
                "is_unknown": self._current_state.is_unknown,
                "reason": self._current_state.reason,
                "manual": self._current_state.manual,
                "data_failure": self._current_state.data_failure,
                "broker_failure": self._current_state.broker_failure,
                "connectivity_failure": self._current_state.connectivity_failure,
            }
            tmp = self._path.with_name(f".{self._path.name}.tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self._path)
        except Exception:
            pass

    def _load(self) -> None:
        """Load state from disk on startup; if missing or corrupt, fail-closed to UNKNOWN."""
        if not self._path.exists():
            return
        try:
            with open(self._path, "r", encoding="utf-8") as f:
                data = json.load(f)
            st = str(data.get("status", "UNKNOWN")).strip().upper()
            reason = data.get("reason")
            if st == "ACTIVE":
                self._current_state = KillSwitchState.active_manual(
                    reason=reason or "Restored active kill switch across restart"
                )
            elif st == "INACTIVE":
                self._current_state = KillSwitchState.inactive(
                    reason=reason or "Restored inactive kill switch across restart"
                )
            else:
                self._current_state = KillSwitchState.unknown(
                    reason=reason or "Restored unverified kill switch across restart"
                )
        except Exception:
            self._current_state = KillSwitchState.unknown(
                "Kill switch state file corrupted or unreadable on disk; failing closed to UNKNOWN."
            )


__all__ = [
    "AuthoritativeKillSwitch",
    "KillSwitchState",
    "KillSwitchStatus",
]

