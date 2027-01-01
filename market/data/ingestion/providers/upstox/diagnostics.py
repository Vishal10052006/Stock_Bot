"""Upstox Market Data Provider connectivity diagnostics and error classification.

Distinguishes:
1. DNS resolution failures (OS [Errno -3], socket.gaierror, NameResolutionError)
2. Connection timeouts (requests.exceptions.Timeout, connect/read timeout)
3. Connection refused / reset (ConnectionRefusedError, ConnectionResetError)
4. Authentication failures (HTTP 401/403, invalid token)
5. Rate limits (HTTP 429)
6. Upstream server errors (HTTP 5xx)
7. Client request errors (HTTP 4xx)
8. Invalid / non-JSON responses
9. Circuit-breaker fast-fail states

Security & boundary guarantees:
- Secrets, tokens, and credentials are redacted and never leaked in diagnostic messages.
- Clear operational guidance differentiates external DNS/network infrastructure from application code defects.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import re
from typing import Any


class ConnectivityErrorCategory(str, Enum):
    """Normalized categories for market-data and provider errors."""

    DNS_RESOLUTION_FAILURE = "DNS_RESOLUTION_FAILURE"
    CONNECTION_TIMEOUT = "CONNECTION_TIMEOUT"
    CONNECTION_REFUSED = "CONNECTION_REFUSED"
    CONNECTION_FAILURE = "CONNECTION_FAILURE"
    AUTHENTICATION_FAILURE = "AUTHENTICATION_FAILURE"
    RATE_LIMIT = "RATE_LIMIT"
    SERVER_ERROR = "SERVER_ERROR"
    CLIENT_ERROR = "CLIENT_ERROR"
    INVALID_RESPONSE = "INVALID_RESPONSE"
    CIRCUIT_OPEN = "CIRCUIT_OPEN"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True, slots=True)
class ConnectivityDiagnostic:
    """Structured diagnostic evaluation of a provider connection attempt."""

    category: ConnectivityErrorCategory
    is_transient: bool
    is_external_infrastructure: bool
    summary: str
    actionable_guidance: str
    status_code: int | None = None
    original_error: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "category": self.category.value,
            "is_transient": self.is_transient,
            "is_external_infrastructure": self.is_external_infrastructure,
            "summary": self.summary,
            "actionable_guidance": self.actionable_guidance,
            "status_code": self.status_code,
            "original_error": self.original_error,
        }


_BEARER_PATTERN = re.compile(r"Bearer\s+([A-Za-z0-9_\-\.]+)", re.IGNORECASE)
_JWT_PATTERN = re.compile(r"eyJ[A-Za-z0-9_\-]+\.eyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+")
_TOKEN_PARAM_PATTERN = re.compile(r"(?:token|secret|key)[=:\s]+(['\"]?)([A-Za-z0-9_\-\.]{15,})\1", re.IGNORECASE)


def redact_secrets(text: str) -> str:
    """Sanitize secrets, tokens, and credentials from an error or message."""
    if not text:
        return text
    sanitized = _BEARER_PATTERN.sub("Bearer ***REDACTED***", text)
    sanitized = _JWT_PATTERN.sub("***REDACTED_JWT***", sanitized)
    sanitized = _TOKEN_PARAM_PATTERN.sub("token=***REDACTED***", sanitized)
    return sanitized


def classify_connectivity_error(
    error: Any,
    *,
    status_code: int | None = None,
    host: str = "api.upstox.com",
) -> ConnectivityDiagnostic:
    """Classify an exception, status code, or error message into structured diagnostics."""
    # 1. HTTP status code evaluation if provided
    if status_code is not None:
        if status_code in (401, 403):
            return ConnectivityDiagnostic(
                category=ConnectivityErrorCategory.AUTHENTICATION_FAILURE,
                is_transient=False,
                is_external_infrastructure=False,
                summary=f"Upstox authentication failed with HTTP {status_code}",
                actionable_guidance=(
                    "Authentication rejected by Upstox. Access token is expired, invalid, or missing required permissions. "
                    "Automatic retries are halted to prevent account lockouts. Update UPSTOX_ACCESS_TOKEN in environment."
                ),
                status_code=status_code,
                original_error=redact_secrets(str(error) if error else f"HTTP {status_code}"),
            )
        if status_code == 429:
            return ConnectivityDiagnostic(
                category=ConnectivityErrorCategory.RATE_LIMIT,
                is_transient=True,
                is_external_infrastructure=True,
                summary=f"Upstox rate limit exceeded (HTTP 429) on {host}",
                actionable_guidance=(
                    "Upstox API rate limit reached. Bounded exponential backoff delay is active to respect provider limits."
                ),
                status_code=429,
                original_error=redact_secrets(str(error) if error else "HTTP 429"),
            )
        if 500 <= status_code < 600:
            return ConnectivityDiagnostic(
                category=ConnectivityErrorCategory.SERVER_ERROR,
                is_transient=True,
                is_external_infrastructure=True,
                summary=f"Upstox upstream server error (HTTP {status_code}) on {host}",
                actionable_guidance=(
                    f"Upstox server returned HTTP {status_code}. Remote provider service is degraded or undergoing maintenance. "
                    "Transient retries and circuit breaker protection active."
                ),
                status_code=status_code,
                original_error=redact_secrets(str(error) if error else f"HTTP {status_code}"),
            )
        if 400 <= status_code < 500:
            return ConnectivityDiagnostic(
                category=ConnectivityErrorCategory.CLIENT_ERROR,
                is_transient=False,
                is_external_infrastructure=False,
                summary=f"Upstox client request error (HTTP {status_code}) on {host}",
                actionable_guidance=(
                    f"Request rejected by Upstox with HTTP {status_code}. Check instrument symbols, parameters, and timeframe intervals."
                ),
                status_code=status_code,
                original_error=redact_secrets(str(error) if error else f"HTTP {status_code}"),
            )

    err_str = redact_secrets(str(error) if error is not None else "")
    err_lower = err_str.lower()
    err_type = type(error).__name__ if isinstance(error, BaseException) else ""

    has_root_cause = any(
        k in err_lower
        for k in (
            "dns_resolution_failure",
            "nameresolutionerror",
            "gaierror",
            "failed to resolve",
            "temporary failure in name resolution",
            "name or service not known",
            "errno -3",
            "errno -2",
            "timed out",
            "timeout",
            "connection refused",
            "connection reset",
            "unauthorized",
            "forbidden",
            "invalid token",
            "token expired",
        )
    )

    # 2. Circuit Breaker Fast-Fail (when no specific nested root-cause is present)
    if not has_root_cause and "circuit" in err_lower and ("open" in err_lower or "fast-failing" in err_lower):
        return ConnectivityDiagnostic(
            category=ConnectivityErrorCategory.CIRCUIT_OPEN,
            is_transient=True,
            is_external_infrastructure=False,
            summary=f"Circuit breaker is OPEN for {host} (fast-failing)",
            actionable_guidance=(
                "Circuit breaker tripped due to consecutive failures. Fast-failing requests to protect upstream provider. "
                "Canary recovery probe will execute automatically once cooldown period expires."
            ),
            original_error=err_str,
        )

    # 3. DNS Resolution Failures
    if (
        "dns_resolution_failure" in err_lower
        or "dns resolution failure" in err_lower
        or "dns resolution" in err_lower
        or "dns error" in err_lower
        or "temporary failure in name resolution" in err_lower
        or "nameresolutionerror" in err_lower
        or "gaierror" in err_lower
        or "failed to resolve" in err_lower
        or "name or service not known" in err_lower
        or "errno -3" in err_lower
        or "errno -2" in err_lower
        or "nodename nor servname provided" in err_lower
        or err_type in ("gaierror", "NameResolutionError")
    ):
        return ConnectivityDiagnostic(
            category=ConnectivityErrorCategory.DNS_RESOLUTION_FAILURE,
            is_transient=True,
            is_external_infrastructure=True,
            summary=f"DNS resolution failure: unable to resolve '{host}'",
            actionable_guidance=(
                f"External DNS resolution failed for '{host}'. The operating system or network environment cannot "
                f"resolve the domain name. Check host network connectivity, /etc/resolv.conf, default gateway, or sandbox "
                f"restrictions. This is an external DNS/network infrastructure failure, not an application code defect."
            ),
            original_error=err_str,
        )

    # 4. Connection Timeouts
    if (
        "timed out" in err_lower
        or "timeout" in err_lower
        or err_type in ("Timeout", "ConnectTimeout", "ReadTimeout", "TimeoutError")
    ):
        return ConnectivityDiagnostic(
            category=ConnectivityErrorCategory.CONNECTION_TIMEOUT,
            is_transient=True,
            is_external_infrastructure=True,
            summary=f"Connection timeout: request to '{host}' timed out",
            actionable_guidance=(
                f"Network request to '{host}' timed out. Verify network latency, proxy configuration, or Upstox service responsiveness."
            ),
            original_error=err_str,
        )

    # 5. Connection Refused / Reset
    if (
        "connection refused" in err_lower
        or "connection reset" in err_lower
        or "remotedisconnected" in err_lower
        or err_type in ("ConnectionRefusedError", "ConnectionResetError")
    ):
        return ConnectivityDiagnostic(
            category=ConnectivityErrorCategory.CONNECTION_REFUSED,
            is_transient=True,
            is_external_infrastructure=True,
            summary=f"Connection refused or reset by '{host}'",
            actionable_guidance=(
                f"Connection was refused or reset by '{host}'. Verify port access, firewall policies, or corporate proxy settings."
            ),
            original_error=err_str,
        )

    # 6. Other Connection Errors
    if "connectionerror" in err_lower or err_type == "ConnectionError":
        return ConnectivityDiagnostic(
            category=ConnectivityErrorCategory.CONNECTION_FAILURE,
            is_transient=True,
            is_external_infrastructure=True,
            summary=f"Network connection failed when contacting '{host}'",
            actionable_guidance=(
                f"Network connection error contacting '{host}'. Check physical network interface, routing, or proxy settings."
            ),
            original_error=err_str,
        )

    # 7. Authentication Errors in text
    if any(k in err_lower for k in ("401", "403", "unauthorized", "forbidden", "invalid token", "token expired")):
        return ConnectivityDiagnostic(
            category=ConnectivityErrorCategory.AUTHENTICATION_FAILURE,
            is_transient=False,
            is_external_infrastructure=False,
            summary=f"Upstox authentication error for '{host}'",
            actionable_guidance=(
                "Authentication rejected by Upstox. Verify UPSTOX_ACCESS_TOKEN is valid, active, and not expired."
            ),
            original_error=err_str,
        )

    # 8. Invalid or Non-JSON Responses
    if (
        "jsondecodeerror" in err_lower
        or "not valid json" in err_lower
        or "unsuccessful" in err_lower
        or ("json" in err_lower and "decode" in err_lower)
    ):
        return ConnectivityDiagnostic(
            category=ConnectivityErrorCategory.INVALID_RESPONSE,
            is_transient=False,
            is_external_infrastructure=True,
            summary=f"Invalid or unparseable response from '{host}'",
            actionable_guidance=(
                f"Received malformed or non-JSON response from '{host}'. Check API documentation for schema changes."
            ),
            original_error=err_str,
        )

    # 9. Generic Unknown
    summary_text = err_str[:120] if err_str else "Unknown provider connectivity error"
    return ConnectivityDiagnostic(
        category=ConnectivityErrorCategory.UNKNOWN,
        is_transient=True,
        is_external_infrastructure=False,
        summary=f"Provider connectivity error: {summary_text}",
        actionable_guidance="Inspect application and network logs for root cause details.",
        original_error=err_str,
    )


__all__ = [
    "ConnectivityErrorCategory",
    "ConnectivityDiagnostic",
    "classify_connectivity_error",
    "redact_secrets",
]
