"""Failure Recovery, Circuit Breakers, and Health Checks for Module G04.

Implements timeouts, backoff retries, circuit breaker protection, crash recovery,
and degraded mode operations for resilient agent runtime execution.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import random
from threading import RLock
import time
from typing import Any, Callable, Mapping, Sequence, TypeVar

from jarvis.core.permissions import PermissionTier
from jarvis.core.tools import ToolDefinition, ToolParameter, ToolRegistry


T = TypeVar("T")


class HealthStatus(str, Enum):
    """Health classification for subsystems."""

    HEALTHY = "HEALTHY"
    DEGRADED = "DEGRADED"
    CRITICAL = "CRITICAL"
    RECOVERING = "RECOVERING"


class CircuitState(str, Enum):
    """State machine states for a CircuitBreaker."""

    CLOSED = "CLOSED"      # Normal operation
    OPEN = "OPEN"          # Tripped, failing fast
    HALF_OPEN = "HALF_OPEN"  # Testing recovery


class CircuitBreakerOpenError(RuntimeError):
    """Raised when an operation is attempted while circuit breaker is OPEN."""


@dataclass(frozen=True, slots=True)
class SubsystemHealth:
    """Health record for an individual sub-system."""

    name: str
    status: HealthStatus
    last_check: datetime
    message: str = ""
    is_critical: bool = True

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status.value,
            "last_check": self.last_check.isoformat(),
            "message": self.message,
            "is_critical": self.is_critical,
        }


@dataclass(frozen=True, slots=True)
class SystemHealthState:
    """Consolidated resilience and operational health report."""

    overall_status: HealthStatus
    degraded_subsystems: tuple[str, ...]
    subsystems: Mapping[str, SubsystemHealth]
    active_circuits: Mapping[str, str]
    checked_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def as_dict(self) -> dict[str, Any]:
        return {
            "overall_status": self.overall_status.value,
            "degraded_subsystems": list(self.degraded_subsystems),
            "subsystems": {k: v.as_dict() for k, v in self.subsystems.items()},
            "active_circuits": dict(self.active_circuits),
            "checked_at": self.checked_at.isoformat(),
        }


class CircuitBreaker:
    """Thread-safe circuit breaker preventing cascading failures."""

    def __init__(
        self,
        name: str,
        failure_threshold: int = 3,
        recovery_timeout_seconds: float = 30.0,
        half_open_success_threshold: int = 2,
    ) -> None:
        self.name = name
        self.failure_threshold = failure_threshold
        self.recovery_timeout_seconds = recovery_timeout_seconds
        self.half_open_success_threshold = half_open_success_threshold

        self._lock = RLock()
        self._state = CircuitState.CLOSED
        self._consecutive_failures = 0
        self._consecutive_successes = 0
        self._last_state_change = time.monotonic()

    @property
    def state(self) -> CircuitState:
        with self._lock:
            if self._state == CircuitState.OPEN:
                elapsed = time.monotonic() - self._last_state_change
                if elapsed >= self.recovery_timeout_seconds:
                    self._state = CircuitState.HALF_OPEN
                    self._consecutive_successes = 0
                    self._last_state_change = time.monotonic()
            return self._state

    def call(self, fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
        """Execute callable protected by the circuit breaker."""
        current_state = self.state

        if current_state == CircuitState.OPEN:
            raise CircuitBreakerOpenError(
                f"Circuit breaker '{self.name}' is OPEN. Fast-failing downstream call."
            )

        try:
            result = fn(*args, **kwargs)
            self._on_success()
            return result
        except Exception:
            self._on_failure()
            raise

    def _on_success(self) -> None:
        with self._lock:
            if self._state == CircuitState.HALF_OPEN:
                self._consecutive_successes += 1
                if self._consecutive_successes >= self.half_open_success_threshold:
                    self._state = CircuitState.CLOSED
                    self._consecutive_failures = 0
                    self._last_state_change = time.monotonic()
            elif self._state == CircuitState.CLOSED:
                self._consecutive_failures = 0

    def _on_failure(self) -> None:
        with self._lock:
            self._consecutive_failures += 1
            if self._consecutive_failures >= self.failure_threshold:
                self._state = CircuitState.OPEN
                self._last_state_change = time.monotonic()


class ResilienceManager:
    """Coordinates subsystem health checks, retries, and graceful degradation."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._subsystems: dict[str, SubsystemHealth] = {}
        self._circuits: dict[str, CircuitBreaker] = {}
        self._init_default_subsystems()

    def _init_default_subsystems(self) -> None:
        now = datetime.now(timezone.utc)
        defaults = [
            ("market_data", True),
            ("risk_engine", True),
            ("paper_engine", True),
            ("memory_store", True),
            ("task_journal", True),
            ("voice_engine", False),
            ("gpu_telemetry", False),
        ]
        for name, is_crit in defaults:
            self._subsystems[name] = SubsystemHealth(
                name=name,
                status=HealthStatus.HEALTHY,
                last_check=now,
                message="Initialized",
                is_critical=is_crit,
            )

    def get_circuit_breaker(self, name: str) -> CircuitBreaker:
        """Get or create named circuit breaker."""
        with self._lock:
            if name not in self._circuits:
                self._circuits[name] = CircuitBreaker(name=name)
            return self._circuits[name]

    def record_subsystem_health(
        self,
        name: str,
        status: HealthStatus,
        message: str = "",
        is_critical: bool | None = None,
    ) -> None:
        """Update health report for a named subsystem."""
        with self._lock:
            crit = is_critical if is_critical is not None else self._subsystems.get(name, SubsystemHealth(name, status, datetime.now(timezone.utc))).is_critical
            self._subsystems[name] = SubsystemHealth(
                name=name,
                status=status,
                last_check=datetime.now(timezone.utc),
                message=message,
                is_critical=crit,
            )

    def evaluate_system_health(self) -> SystemHealthState:
        """Evaluate overall system resilience status."""
        with self._lock:
            degraded: list[str] = []
            overall = HealthStatus.HEALTHY

            for sub in self._subsystems.values():
                if sub.status in (HealthStatus.DEGRADED, HealthStatus.CRITICAL):
                    degraded.append(sub.name)
                    if sub.is_critical:
                        overall = HealthStatus.CRITICAL
                    elif overall != HealthStatus.CRITICAL:
                        overall = HealthStatus.DEGRADED

            circuits_summary = {
                name: cb.state.value for name, cb in self._circuits.items()
            }

            return SystemHealthState(
                overall_status=overall,
                degraded_subsystems=tuple(degraded),
                subsystems=dict(self._subsystems),
                active_circuits=circuits_summary,
            )

    @staticmethod
    def retry_with_backoff(
        fn: Callable[..., T],
        *args: Any,
        max_retries: int = 3,
        base_delay_seconds: float = 0.1,
        max_delay_seconds: float = 2.0,
        **kwargs: Any,
    ) -> T:
        """Execute a function with exponential backoff and jitter."""
        last_exc: Exception | None = None
        for attempt in range(max_retries + 1):
            try:
                return fn(*args, **kwargs)
            except Exception as exc:
                last_exc = exc
                if attempt == max_retries:
                    raise
                jitter = random.uniform(0.8, 1.2)
                delay = min(base_delay_seconds * (2 ** attempt) * jitter, max_delay_seconds)
                time.sleep(delay)
        if last_exc:
            raise last_exc
        raise RuntimeError("Unexpected retry loop termination")

    def register_tools(self, registry: ToolRegistry) -> None:
        """Register Module G04 resilience tools with the Jarvis ToolRegistry."""

        def health_check_handler(params: Mapping[str, Any]) -> dict[str, Any]:
            health = self.evaluate_system_health()
            return health.as_dict()

        registry.register(
            ToolDefinition(
                tool_id="resilience_health_check",
                name="resilience_health_check",
                description="Query consolidated subsystem resilience health, circuit breaker states, and degraded mode status.",
                tier=PermissionTier.READ_ONLY_OBSERVATION,
                parameters=(),
                handler=health_check_handler,
                is_idempotent=True,
            )
        )

