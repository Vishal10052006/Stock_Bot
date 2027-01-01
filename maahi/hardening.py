"""Security, reliability, and runtime hardening for MAAHI (JARVIS Mode).

Phase 9 Implementation:
1. Inviolable broker-execution lock safeguard (broker_orders=0, live_broker_lock=True).
2. Fail-closed decision integrity and risk-control boundary.
3. Secret redaction and sanitization across logs, exceptions, and snapshots (***REDACTED***).
4. Explicit permissions model (microphone, screen capture, filesystem write, external network).
5. Circuit breakers, bounded retries with exponential backoff, and timeouts.
6. Safe restart recovery and deduplication store (idempotency).
7. Filesystem path traversal protection and atomic file operations.
8. Subprocess isolation and command argument hardening.
9. Structured logging with correlation IDs and automated secret redaction.
10. System-wide health monitoring and degraded-state reporting.
"""

from __future__ import annotations

import contextvars
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import re
import subprocess
import threading
import time
from typing import Any, Callable, Mapping, Sequence
from zoneinfo import ZoneInfo

from execution.safety import IndependentSafetyGate, SafetyBlock, SafetyState, validate_live_lock

IST = ZoneInfo("Asia/Kolkata")

# =============================================================================
# 1. Broker Execution Inviolable Guard
# =============================================================================

class BrokerExecutionLockedError(RuntimeError):
    """Raised whenever an operation attempts to bypass live broker locks."""


class BrokerLockGuard:
    """Inviolable broker lock safeguard.
    
    Guarantees:
    - broker_orders is strictly 0.
    - live_broker_lock is strictly True.
    - authority is strictly MANUAL_REAL_MONEY_REVIEW.
    - IndependentSafetyGate validation must pass.
    """

    BROKER_ORDERS_ALLOWED: int = 0
    LIVE_BROKER_LOCK: bool = True
    AUTHORITY: str = "MANUAL_REAL_MONEY_REVIEW"

    @classmethod
    def assert_live_broker_locked(cls) -> None:
        """Verify that live broker execution is securely locked."""
        if not cls.LIVE_BROKER_LOCK:
            raise BrokerExecutionLockedError("LIVE_BROKER_LOCK safeguard was disabled!")
        if cls.BROKER_ORDERS_ALLOWED != 0:
            raise BrokerExecutionLockedError("broker_orders allowed must strictly be 0!")
        if cls.AUTHORITY != "MANUAL_REAL_MONEY_REVIEW":
            raise BrokerExecutionLockedError(
                f"Authority must be MANUAL_REAL_MONEY_REVIEW, found {cls.AUTHORITY}"
            )
        if not validate_live_lock():
            raise BrokerExecutionLockedError("IndependentSafetyGate live execution check failed!")

    @classmethod
    def get_status(cls) -> dict[str, Any]:
        """Return audit snapshot of the broker lock status."""
        is_locked = validate_live_lock()
        return {
            "broker_orders_allowed": cls.BROKER_ORDERS_ALLOWED,
            "live_broker_lock": cls.LIVE_BROKER_LOCK,
            "authority": cls.AUTHORITY,
            "independent_gate_locked": is_locked,
            "status": "SECURE_LOCKED" if is_locked else "BREACHED",
        }


# =============================================================================
# 2. Secret Redaction and Data Sanitization
# =============================================================================

DEFAULT_SENSITIVE_KEY_PATTERNS = (
    re.compile(r"token", re.IGNORECASE),
    re.compile(r"secret", re.IGNORECASE),
    re.compile(r"password", re.IGNORECASE),
    re.compile(r"api[_-]?key", re.IGNORECASE),
    re.compile(r"auth", re.IGNORECASE),
    re.compile(r"credential", re.IGNORECASE),
    re.compile(r"private[_-]?key", re.IGNORECASE),
    re.compile(r"cookie", re.IGNORECASE),
    re.compile(r"bearer", re.IGNORECASE),
)

BEARER_TOKEN_PATTERN = re.compile(r"Bearer\s+([A-Za-z0-9_\-\.]+)", re.IGNORECASE)
JWT_TOKEN_PATTERN = re.compile(r"eyJ[A-Za-z0-9_\-]+\.eyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+")
UPSTOX_TOKEN_PATTERN = re.compile(r"(?:upstox|token|secret)[=:\s]+(['\"]?)([A-Za-z0-9_\-\.]{15,})\1", re.IGNORECASE)


class SecretRedactor:
    """Detects, redacts, and masks sensitive credentials in strings, data, and logs."""

    def __init__(self, exact_secrets: Sequence[str] | None = None) -> None:
        self._exact_secrets: set[str] = set()
        if exact_secrets:
            for s in exact_secrets:
                if s and len(s.strip()) > 3:
                    self._exact_secrets.add(s.strip())

        # Also register known environment secrets
        for env_name in ("UPSTOX_ACCESS_TOKEN", "UPSTOX_API_KEY", "UPSTOX_API_SECRET", "API_SECRET"):
            val = os.getenv(env_name, "").strip()
            if val and len(val) > 3:
                self._exact_secrets.add(val)

    def register_secret(self, secret: str) -> None:
        if secret and len(secret.strip()) > 3:
            self._exact_secrets.add(secret.strip())

    def redact_text(self, text: str) -> str:
        """Redact secrets from a string."""
        if not text:
            return text

        redacted = text
        for s in self._exact_secrets:
            if s in redacted:
                redacted = redacted.replace(s, "***REDACTED***")

        # Redact Bearer tokens
        redacted = BEARER_TOKEN_PATTERN.sub("Bearer ***REDACTED***", redacted)
        # Redact JWT tokens
        redacted = JWT_TOKEN_PATTERN.sub("***REDACTED_JWT***", redacted)

        return redacted

    def redact(self, text: str) -> str:
        """Alias for redact_text."""
        return self.redact_text(text)

    def sanitize(self, data: Any) -> Any:
        """Recursively sanitize nested dictionaries, lists, tuples, and exceptions."""
        if isinstance(data, str):
            return self.redact_text(data)
        if isinstance(data, Mapping):
            sanitized_dict: dict[str, Any] = {}
            for k, v in data.items():
                str_key = str(k)
                is_sensitive = any(pat.search(str_key) for pat in DEFAULT_SENSITIVE_KEY_PATTERNS)
                if is_sensitive and isinstance(v, (str, bytes)):
                    sanitized_dict[str_key] = "***REDACTED***"
                else:
                    sanitized_dict[str_key] = self.sanitize(v)
            return sanitized_dict
        if isinstance(data, (list, tuple, set)):
            sanitized_seq = [self.sanitize(item) for item in data]
            return type(data)(sanitized_seq) if isinstance(data, (list, tuple)) else set(sanitized_seq)
        if isinstance(data, BaseException):
            return self.redact_text(f"{type(data).__name__}: {str(data)}")
        return data


class RedactingLogFilter(logging.Filter):
    """Logging filter that redacts sensitive values from records before formatting."""

    def __init__(self, redactor: SecretRedactor | None = None) -> None:
        super().__init__()
        self.redactor = redactor or SecretRedactor()

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = self.redactor.redact_text(record.msg)
        if record.args:
            if isinstance(record.args, dict):
                record.args = self.redactor.sanitize(record.args)
            elif isinstance(record.args, tuple):
                record.args = tuple(self.redactor.sanitize(a) for a in record.args)
        return True


# =============================================================================
# 3. Explicit Permissions Model
# =============================================================================

class PermissionType(str, Enum):
    """Explicit permission types required for peripheral or external actions."""
    SCREEN_CAPTURE = "SCREEN_CAPTURE"
    MICROPHONE = "MICROPHONE"
    FILESYSTEM_WRITE = "FILESYSTEM_WRITE"
    EXTERNAL_NETWORK = "EXTERNAL_NETWORK"


class PermissionDeniedError(PermissionError):
    """Raised when an operation is attempted without explicit operator permission."""


class PermissionManager:
    """Thread-safe permission authority requiring explicit grants."""

    def __init__(self, default_granted: Sequence[PermissionType] | None = None) -> None:
        self._lock = threading.Lock()
        self._permissions: dict[PermissionType, bool] = {
            perm: False for perm in PermissionType
        }
        self._audit_log: list[dict[str, Any]] = []

        if default_granted:
            for p in default_granted:
                self.grant(p, reason="Default granted at startup")

    def grant(self, permission: PermissionType, reason: str = "") -> None:
        with self._lock:
            self._permissions[permission] = True
            self._audit_log.append({
                "action": "GRANT",
                "permission": permission.value,
                "reason": reason,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            })

    def revoke(self, permission: PermissionType, reason: str = "") -> None:
        with self._lock:
            self._permissions[permission] = False
            self._audit_log.append({
                "action": "REVOKE",
                "permission": permission.value,
                "reason": reason,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            })

    def is_permitted(self, permission: PermissionType) -> bool:
        with self._lock:
            return self._permissions.get(permission, False)

    def require(self, permission: PermissionType) -> None:
        if not self.is_permitted(permission):
            raise PermissionDeniedError(
                f"Permission '{permission.value}' is denied or not granted by operator."
            )

    def snapshot(self) -> dict[str, bool]:
        with self._lock:
            return {p.value: self._permissions[p] for p in PermissionType}

    def audit_trail(self) -> tuple[dict[str, Any], ...]:
        with self._lock:
            return tuple(self._audit_log)


from market.data.ingestion.providers.upstox.diagnostics import (
    ConnectivityDiagnostic,
    ConnectivityErrorCategory,
    classify_connectivity_error,
)

class CircuitState(str, Enum):
    CLOSED = "CLOSED"      # Normal operation
    OPEN = "OPEN"          # Failing, calls rejected immediately
    HALF_OPEN = "HALF_OPEN"  # Testing recovery


class CircuitOpenError(RuntimeError):
    """Raised when an operation is attempted on an open circuit breaker."""


class CircuitBreaker:
    """Fail-closed circuit breaker preventing cascade failures."""

    def __init__(
        self,
        name: str,
        *,
        failure_threshold: int = 3,
        recovery_timeout_seconds: float = 15.0,
        half_open_success_threshold: int = 1,
    ) -> None:
        self.name = name
        self.failure_threshold = max(1, failure_threshold)
        self.recovery_timeout_seconds = max(0.1, recovery_timeout_seconds)
        self.half_open_success_threshold = max(1, half_open_success_threshold)

        self._lock = threading.Lock()
        self._state: CircuitState = CircuitState.CLOSED
        self._consecutive_failures: int = 0
        self._consecutive_successes: int = 0
        self._last_state_change: float = time.monotonic()
        self._last_failure_reason: str | None = None
        self._total_calls: int = 0
        self._total_failures: int = 0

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

    @property
    def last_failure_reason(self) -> str | None:
        with self._lock:
            return self._last_failure_reason

    def call(self, func: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        """Execute a function under circuit breaker protection."""
        curr_state = self.state
        if curr_state == CircuitState.OPEN:
            raise CircuitOpenError(
                f"Circuit '{self.name}' is OPEN. Fast-failing to protect provider. "
                f"Last error: {self._last_failure_reason}"
            )

        with self._lock:
            self._total_calls += 1

        try:
            result = func(*args, **kwargs)
            self._on_success()
            return result
        except Exception as exc:
            self._on_failure(exc)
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

    def _on_failure(self, exc: Exception) -> None:
        with self._lock:
            self._total_failures += 1
            try:
                from market.data.ingestion.providers.upstox.diagnostics import classify_connectivity_error, redact_secrets
                diag = classify_connectivity_error(exc)
                if diag.category.value != "UNKNOWN":
                    self._last_failure_reason = redact_secrets(f"{diag.category.value}: {diag.summary}")
                else:
                    self._last_failure_reason = redact_secrets(f"{type(exc).__name__}: {str(exc)}")
            except Exception:
                self._last_failure_reason = f"{type(exc).__name__}: {str(exc)}"
            self._consecutive_failures += 1

            if self._state == CircuitState.HALF_OPEN or self._consecutive_failures >= self.failure_threshold:
                self._state = CircuitState.OPEN
                self._last_state_change = time.monotonic()

    def reset(self) -> None:
        """Manually reset the circuit breaker to CLOSED."""
        with self._lock:
            self._state = CircuitState.CLOSED
            self._consecutive_failures = 0
            self._consecutive_successes = 0
            self._last_state_change = time.monotonic()
            self._last_failure_reason = None

    def trip(self, reason: str = "Manual trip") -> None:
        """Manually trip circuit to OPEN."""
        with self._lock:
            self._state = CircuitState.OPEN
            self._last_state_change = time.monotonic()
            self._last_failure_reason = reason

    def telemetry(self) -> dict[str, Any]:
        """Observability telemetry snapshot."""
        # Query state property to allow cooldown transition from OPEN to HALF_OPEN
        current_state = self.state.value
        with self._lock:
            cooldown_rem = (
                max(0.0, self.recovery_timeout_seconds - (time.monotonic() - self._last_state_change))
                if self._state == CircuitState.OPEN
                else 0.0
            )
            return {
                "name": self.name,
                "state": current_state,
                "consecutive_failures": self._consecutive_failures,
                "consecutive_successes": self._consecutive_successes,
                "total_calls": self._total_calls,
                "total_failures": self._total_failures,
                "last_failure_reason": self._last_failure_reason,
                "recovery_timeout_seconds": self.recovery_timeout_seconds,
                "cooldown_remaining_seconds": round(cooldown_rem, 1),
            }


def retry_with_backoff(
    func: Callable[..., Any],
    *args: Any,
    max_retries: int = 3,
    base_delay: float = 0.05,
    max_delay: float = 1.0,
    backoff_factor: float = 2.0,
    retry_exceptions: tuple[type[Exception], ...] = (Exception,),
    on_retry: Callable[[int, Exception, float], None] | None = None,
    **kwargs: Any,
) -> Any:
    """Execute callable with bounded retries and exponential backoff."""
    attempt = 0
    while True:
        try:
            return func(*args, **kwargs)
        except retry_exceptions as exc:
            attempt += 1
            if attempt > max_retries:
                raise
            delay = min(max_delay, base_delay * (backoff_factor ** (attempt - 1)))
            if on_retry:
                on_retry(attempt, exc, delay)
            time.sleep(delay)


# =============================================================================
# 5. Idempotency & Safe Restart Deduplication
# =============================================================================

class IdempotencyStore:
    """Ensures deterministic, single-execution guarantee across system restarts."""

    def __init__(self, store_path: Path | None = None) -> None:
        self.store_path = store_path
        self._lock = threading.Lock()
        self._seen_keys: set[str] = set()
        self._records: dict[str, dict[str, Any]] = {}

        if self.store_path and self.store_path.exists():
            self._load()

    def _load(self) -> None:
        try:
            with open(self.store_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    item = json.loads(line)
                    key = item.get("key")
                    if key:
                        self._seen_keys.add(key)
                        self._records[key] = item
        except Exception:
            pass

    def is_processed(self, key: str) -> bool:
        with self._lock:
            return key in self._seen_keys

    def record_if_not_processed(
        self,
        key: str,
        payload: Mapping[str, Any] | None = None,
    ) -> bool:
        """Atomically record key. Returns True if recorded, False if already processed."""
        with self._lock:
            if key in self._seen_keys:
                return False

            record = {
                "key": key,
                "recorded_at": datetime.now(timezone.utc).isoformat(),
                "payload": payload or {},
            }
            self._seen_keys.add(key)
            self._records[key] = record

            if self.store_path:
                self.store_path.parent.mkdir(parents=True, exist_ok=True)
                with open(self.store_path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(record, separators=(",", ":")) + "\n")

            return True

    def count(self) -> int:
        with self._lock:
            return len(self._seen_keys)


# =============================================================================
# 6. Filesystem Path Safety & Atomic File Operations
# =============================================================================

class PathTraversalError(ValueError):
    """Raised when a path attempt traverses outside allowed root boundaries."""


def validate_safe_path(
    target_path: Path | str,
    allowed_roots: Sequence[Path | str],
) -> Path:
    """Validate that target_path strictly resolves within one of allowed_roots."""
    resolved_target = Path(target_path).resolve()
    resolved_roots = [Path(r).resolve() for r in allowed_roots]

    for root in resolved_roots:
        try:
            resolved_target.relative_to(root)
            return resolved_target
        except ValueError:
            continue

    raise PathTraversalError(
        f"Path '{resolved_target}' traverses outside allowed roots: {resolved_roots}"
    )


def atomic_write_file(
    target_path: Path | str,
    content: str | bytes,
    *,
    encoding: str = "utf-8",
    allowed_roots: Sequence[Path | str] | None = None,
) -> Path:
    """Safely write file using atomic temp-file rename to prevent corrupted partial writes."""
    path = Path(target_path)
    if allowed_roots:
        path = validate_safe_path(path, allowed_roots)

    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_suffix(f"{path.suffix}.tmp_{os.getpid()}_{threading.get_ident()}")

    try:
        if isinstance(content, str):
            temp_path.write_text(content, encoding=encoding)
        else:
            temp_path.write_bytes(content)

        # Atomic replace
        temp_path.replace(path)
        return path
    finally:
        if temp_path.exists():
            try:
                temp_path.unlink()
            except OSError:
                pass


# =============================================================================
# 7. Subprocess Hardening
# =============================================================================

def safe_subprocess_run(
    cmd: Sequence[str],
    *,
    timeout: float = 10.0,
    cwd: Path | None = None,
    redactor: SecretRedactor | None = None,
    **kwargs: Any,
) -> subprocess.CompletedProcess[str]:
    """Execute subprocess safely:
    - Never uses shell=True.
    - Requires sequence of string arguments.
    - Bounded timeout.
    - Redacts output if secrets present.
    """
    if isinstance(cmd, (str, bytes)):
        raise TypeError("cmd must be a sequence of strings, not a raw shell string")
    if kwargs.get("shell", False):
        raise ValueError("shell=True is forbidden for hardened subprocess execution")

    redactor_inst = redactor or SecretRedactor()

    try:
        proc = subprocess.run(
            list(cmd),
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=str(cwd) if cwd else None,
            shell=False,
            check=False,
            **kwargs,
        )
        # Redact stdout and stderr
        return subprocess.CompletedProcess(
            args=cmd,
            returncode=proc.returncode,
            stdout=redactor_inst.redact_text(proc.stdout),
            stderr=redactor_inst.redact_text(proc.stderr),
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            f"Command {cmd[0] if cmd else ''} exceeded safe timeout of {timeout}s"
        ) from exc


# =============================================================================
# 8. Structured Logging & Correlation IDs
# =============================================================================

_correlation_id_ctx: contextvars.ContextVar[str] = contextvars.ContextVar("correlation_id", default="SYSTEM")


def get_correlation_id() -> str:
    return _correlation_id_ctx.get()


def set_correlation_id(correlation_id: str) -> None:
    _correlation_id_ctx.set(correlation_id)


class CorrelationContext:
    """Context manager to scope a correlation ID."""

    def __init__(self, correlation_id: str | None = None) -> None:
        self.cid = correlation_id or hashlib.sha256(f"{time.time()}_{os.urandom(8)}".encode()).hexdigest()[:16]
        self._token: contextvars.Token | None = None

    def __enter__(self) -> str:
        self._token = _correlation_id_ctx.set(self.cid)
        return self.cid

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        if self._token:
            _correlation_id_ctx.reset(self._token)


class StructuredLogger:
    """Structured JSON logger with automatic secret redaction and correlation IDs."""

    def __init__(self, name: str, redactor: SecretRedactor | None = None) -> None:
        self.name = name
        self.redactor = redactor or SecretRedactor()
        self._logger = logging.getLogger(f"maahi.{name}")
        self._logger.addFilter(RedactingLogFilter(self.redactor))

    def log(self, level: int, message: str, **kwargs: Any) -> dict[str, Any]:
        cid = get_correlation_id()
        payload = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": logging.getLevelName(level),
            "correlation_id": cid,
            "subsystem": self.name,
            "message": self.redactor.redact_text(message),
            "details": self.redactor.sanitize(kwargs),
        }
        self._logger.log(level, json.dumps(payload, separators=(",", ":")))
        return payload

    def info(self, message: str, **kwargs: Any) -> dict[str, Any]:
        return self.log(logging.INFO, message, **kwargs)

    def warning(self, message: str, **kwargs: Any) -> dict[str, Any]:
        return self.log(logging.WARNING, message, **kwargs)

    def error(self, message: str, **kwargs: Any) -> dict[str, Any]:
        return self.log(logging.ERROR, message, **kwargs)


# =============================================================================
# 9. External Payload Validation (Fail-Closed)
# =============================================================================

class PayloadValidationError(ValueError):
    """Raised when external data payload is malformed or invalid."""


def validate_market_payload(
    payload: Mapping[str, Any],
    *,
    max_future_skew_seconds: float = 5.0,
) -> bool:
    """Strictly validate market quote or candle payload. Fail closed on anomaly."""
    if not isinstance(payload, Mapping):
        raise PayloadValidationError("Payload must be a dictionary")

    # Check for NaN or Inf in numeric fields
    for key, val in payload.items():
        if isinstance(val, (int, float)):
            if math.isnan(val) or math.isinf(val):
                raise PayloadValidationError(f"Field '{key}' has non-finite value: {val}")
            if key in ("last_price", "ltp", "open", "high", "low", "close", "entry", "stop_loss", "target") and val <= 0:
                raise PayloadValidationError(f"Price field '{key}' must be positive, found: {val}")

    # Validate timestamp if present
    timestamp_val = payload.get("timestamp") or payload.get("time") or payload.get("candle_time")
    if timestamp_val is not None:
        try:
            if isinstance(timestamp_val, (int, float)):
                ts_dt = datetime.fromtimestamp(timestamp_val, tz=timezone.utc)
            elif isinstance(timestamp_val, str):
                ts_dt = datetime.fromisoformat(timestamp_val.replace("Z", "+00:00"))
            else:
                raise PayloadValidationError("Unsupported timestamp format")

            # Check future skew
            now = datetime.now(timezone.utc)
            if (ts_dt - now).total_seconds() > max_future_skew_seconds:
                raise PayloadValidationError(
                    f"Timestamp is in the future beyond {max_future_skew_seconds}s limit: {ts_dt}"
                )
        except Exception as exc:
            if isinstance(exc, PayloadValidationError):
                raise
            raise PayloadValidationError(f"Malformed timestamp: {timestamp_val}") from exc

    return True


# =============================================================================
# 10. System-Wide Health Monitoring & Degraded State Reporting
# =============================================================================

class SystemHealthState(str, Enum):
    HEALTHY = "HEALTHY"
    DEGRADED = "DEGRADED"
    UNAVAILABLE = "UNAVAILABLE"


@dataclass(frozen=True, slots=True)
class SubsystemHealth:
    name: str
    status: SystemHealthState
    healthy: bool
    diagnostic: str
    updated_at: str


class HealthMonitor:
    """Coordinates component health checks and reports unified system state."""

    def __init__(self) -> None:
        self._checks: dict[str, Callable[[], SubsystemHealth]] = {}
        self._lock = threading.Lock()

        # Register default inviolable broker lock check
        self.register_check("broker_lock", self._check_broker_lock)

    def _check_broker_lock(self) -> SubsystemHealth:
        try:
            BrokerLockGuard.assert_live_broker_locked()
            return SubsystemHealth(
                name="broker_lock",
                status=SystemHealthState.HEALTHY,
                healthy=True,
                diagnostic="Live broker execution locked (broker_orders=0, manual review authority)",
                updated_at=datetime.now(timezone.utc).isoformat(),
            )
        except Exception as exc:
            return SubsystemHealth(
                name="broker_lock",
                status=SystemHealthState.UNAVAILABLE,
                healthy=False,
                diagnostic=f"CRITICAL: Broker lock safeguard breached: {exc}",
                updated_at=datetime.now(timezone.utc).isoformat(),
            )

    def register_check(self, name: str, check_fn: Callable[[], SubsystemHealth]) -> None:
        with self._lock:
            self._checks[name] = check_fn

    def check_all(self) -> dict[str, Any]:
        """Execute all health checks and aggregate state."""
        with self._lock:
            checks = dict(self._checks)

        results: dict[str, SubsystemHealth] = {}
        overall_status = SystemHealthState.HEALTHY

        for name, fn in checks.items():
            try:
                sub = fn()
            except Exception as exc:
                sub = SubsystemHealth(
                    name=name,
                    status=SystemHealthState.DEGRADED,
                    healthy=False,
                    diagnostic=f"Health check execution raised: {exc}",
                    updated_at=datetime.now(timezone.utc).isoformat(),
                )
            results[name] = sub

            # Aggregation logic
            if sub.status == SystemHealthState.UNAVAILABLE:
                overall_status = SystemHealthState.UNAVAILABLE
            elif sub.status == SystemHealthState.DEGRADED and overall_status != SystemHealthState.UNAVAILABLE:
                overall_status = SystemHealthState.DEGRADED

        return {
            "overall_status": overall_status.value,
            "subsystems": {k: asdict(v) for k, v in results.items()},
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }


__all__ = [
    "BrokerExecutionLockedError",
    "BrokerLockGuard",
    "CircuitBreaker",
    "CircuitOpenError",
    "CircuitState",
    "ConnectivityDiagnostic",
    "ConnectivityErrorCategory",
    "CorrelationContext",
    "HealthMonitor",
    "IdempotencyStore",
    "PathTraversalError",
    "PayloadValidationError",
    "PermissionDeniedError",
    "PermissionManager",
    "PermissionType",
    "RedactingLogFilter",
    "SecretRedactor",
    "StructuredLogger",
    "SubsystemHealth",
    "SystemHealthState",
    "atomic_write_file",
    "classify_connectivity_error",
    "get_correlation_id",
    "retry_with_backoff",
    "safe_subprocess_run",
    "set_correlation_id",
    "validate_market_payload",
    "validate_safe_path",
]

