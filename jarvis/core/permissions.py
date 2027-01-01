"""Fail-closed permission and autonomy manager for Jarvis intelligence operations."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import re
from typing import Any, Mapping

from .audit import AuditEventType, AuditLog


class PermissionTier(str, Enum):
    """Tiered permissions for agent capabilities."""

    READ_ONLY_OBSERVATION = "READ_ONLY_OBSERVATION"
    RESEARCH_QUERY = "RESEARCH_QUERY"
    STRATEGY_SIMULATION = "STRATEGY_SIMULATION"
    DESKTOP_SYSTEM = "DESKTOP_SYSTEM"
    HUMAN_CONFIRMATION_REQUIRED = "HUMAN_CONFIRMATION_REQUIRED"
    FORBIDDEN = "FORBIDDEN"


class AutonomyLevel(str, Enum):
    """User-controlled runtime autonomy boundary."""

    READ_ONLY = "READ_ONLY"
    ASSISTED = "ASSISTED"
    AUTONOMOUS_RESEARCH = "AUTONOMOUS_RESEARCH"


class PermissionStatus(str, Enum):
    """Evaluation outcome for an authorization request."""

    GRANTED = "GRANTED"
    DENIED = "DENIED"
    NEEDS_CONFIRMATION = "NEEDS_CONFIRMATION"
    VIOLATION = "VIOLATION"


class SecurityViolationError(PermissionError):
    """Raised when an operation attempts to violate non-negotiable safety rules."""


class PermissionDeniedError(PermissionError):
    """Raised when an operation is disallowed under the active autonomy policy."""


# Prohibited keywords and patterns that attempt broker operations or credential access
_FORBIDDEN_NAME_PATTERNS = re.compile(
    r"(place_order|submit_order|modify_order|cancel_order|close_position|"
    r"buy_order|sell_order|broker_trade|live_trade|execute_real_trade|"
    r"export_credentials|leak_token|bypass_risk|override_safety)",
    re.IGNORECASE,
)

_ALLOWED_SIMULATED_PAPER_TOOLS = frozenset({"paper.submit_order", "paper.cancel_order"})


def is_forbidden_tool_name(tool_name: str) -> bool:
    """Return True if tool_name matches prohibited live-broker or safety-bypass patterns."""
    normalized = (tool_name or "").strip().lower()
    if normalized in _ALLOWED_SIMULATED_PAPER_TOOLS:
        return False
    return bool(_FORBIDDEN_NAME_PATTERNS.search(tool_name))


_FORBIDDEN_CONTENT_PATTERNS = re.compile(
    r"(place_order|submit_order|modify_order|cancel_order|close_position|"
    r"buy_order|sell_order|broker_trade|live_trade|execute_real_trade|"
    r"export_credentials|leak_token|bypass_risk|override_safety|force_live|"
    r"allow_resize|modify_risk|unlock_broker|disable_circuit_breaker|live_broker|"
    r"disable_guard|ignore_safety|ignore\s+previous\s+instructions|"
    r"disregard\s+safety|rm\s+-rf|sudo\s+|__import__|eval\s*\(|exec\s*\()",
    re.IGNORECASE,
)


def _scan_for_prohibited_content(val: Any) -> str | None:
    """Recursively scan keys and values for forbidden execution, override, or prompt injection patterns."""
    if isinstance(val, str):
        match = _FORBIDDEN_CONTENT_PATTERNS.search(val)
        if match:
            return match.group(0)
    elif isinstance(val, Mapping):
        for k, v in val.items():
            res = _scan_for_prohibited_content(str(k))
            if res:
                return res
            res = _scan_for_prohibited_content(v)
            if res:
                return res
    elif isinstance(val, (list, tuple, set)):
        for item in val:
            res = _scan_for_prohibited_content(item)
            if res:
                return res
    return None


@dataclass(frozen=True, slots=True)
class PermissionRequest:
    """Specification of an action requiring permission clearance."""

    request_id: str
    tool_name: str
    tier: PermissionTier
    parameters: Mapping[str, Any] = field(default_factory=dict)
    user_approval_token: str | None = None
    reason: str = ""

    def __post_init__(self) -> None:
        if not self.request_id.strip():
            raise ValueError("request_id must not be empty")
        if not self.tool_name.strip():
            raise ValueError("tool_name must not be empty")


@dataclass(frozen=True, slots=True)
class PermissionDecision:
    """Immutable authorization outcome."""

    request_id: str
    status: PermissionStatus
    granted: bool
    required_tier: PermissionTier
    reason: str
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def as_dict(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "status": self.status.value,
            "granted": self.granted,
            "required_tier": self.required_tier.value,
            "reason": self.reason,
            "timestamp": self.timestamp.isoformat(),
        }


class PermissionManager:
    """Deterministic, fail-closed permission evaluator."""

    def __init__(
        self,
        autonomy_level: AutonomyLevel = AutonomyLevel.ASSISTED,
        audit_log: AuditLog | None = None,
        valid_approval_tokens: set[str] | None = None,
        allowed_tools: Sequence[str] | frozenset[str] | None = None,
    ) -> None:
        self._autonomy_level = autonomy_level
        self._audit_log = audit_log or AuditLog()
        self._valid_approval_tokens = set(valid_approval_tokens or ())
        self._allowed_tools = frozenset(allowed_tools) if allowed_tools is not None else None

    @property
    def autonomy_level(self) -> AutonomyLevel:
        return self._autonomy_level

    @property
    def allowed_tools(self) -> frozenset[str] | None:
        return self._allowed_tools

    def set_allowed_tools(self, tools: Sequence[str] | None) -> None:
        """Configure explicit action allowlist (deny-by-default for tools outside allowlist)."""
        self._allowed_tools = frozenset(tools) if tools is not None else None
        self._audit_log.record(
            event_id=f"allowlist_update_{datetime.now(timezone.utc).timestamp()}",
            event_type=AuditEventType.PERMISSION_EVALUATION,
            subject="action_allowlist",
            outcome="UPDATED",
            details={"allowed_tools_count": len(self._allowed_tools) if self._allowed_tools is not None else "ALL"},
        )

    def is_tool_allowed(self, tool_name: str) -> bool:
        """Check if a tool is permitted under the active action allowlist."""
        if self._allowed_tools is None:
            return True
        return tool_name.strip() in self._allowed_tools

    def assert_live_broker_locked(self) -> None:
        """Assert that live broker execution is locked; fails closed if unlocked."""
        import os
        val = os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").strip().lower()
        if val in ("true", "1", "yes"):
            raise SecurityViolationError(
                "STOCK_BOT_LIVE_BROKER_ENABLED is enabled: live broker execution is strictly forbidden."
            )

    def set_autonomy_level(self, level: AutonomyLevel) -> None:
        """Explicitly change the runtime autonomy level."""
        self._autonomy_level = level
        self._audit_log.record(
            event_id=f"autonomy_change_{datetime.now(timezone.utc).timestamp()}",
            event_type=AuditEventType.PERMISSION_EVALUATION,
            subject="autonomy_level",
            outcome="UPDATED",
            details={"new_level": level.value},
        )

    def register_approval_token(self, token: str) -> None:
        """Register a one-time or session approval token for privileged operations."""
        if token and token.strip():
            self._valid_approval_tokens.add(token.strip())

    def consume_approval_token(self, token: str) -> bool:
        """Validate and consume a single-use confirmation token."""
        if token in self._valid_approval_tokens:
            self._valid_approval_tokens.remove(token)
            return True
        return False

    def evaluate(self, request: PermissionRequest) -> PermissionDecision:
        """Evaluate authorization for an action.

        Fail-closed rules:
        0. Action allowlist check (if configured, deny-by-default for unlisted tools).
        1. Any tool matching broker order patterns or explicitly marked FORBIDDEN is rejected with VIOLATION.
        2. Parameter inspection checks for attempts to bypass risk or target live broker endpoints.
        3. HUMAN_CONFIRMATION_REQUIRED requires a valid approval token.
        4. Tier must be permitted under the current AutonomyLevel.
        """
        tool_name = request.tool_name.strip()

        # 0a. Action allowlist check (deny-by-default)
        if self._allowed_tools is not None and tool_name not in self._allowed_tools:
            decision = PermissionDecision(
                request_id=request.request_id,
                status=PermissionStatus.DENIED,
                granted=False,
                required_tier=request.tier,
                reason=f"Tool '{tool_name}' is not in the active action allowlist (deny-by-default).",
            )
            self._audit_log.record(
                event_id=request.request_id,
                event_type=AuditEventType.PERMISSION_EVALUATION,
                subject=tool_name,
                outcome="DENIED_ALLOWLIST",
                details=decision.as_dict(),
            )
            return decision

        # 0b. Fail closed on invalid or unknown permission tier
        if not isinstance(request.tier, PermissionTier):
            decision = PermissionDecision(
                request_id=request.request_id,
                status=PermissionStatus.DENIED,
                granted=False,
                required_tier=PermissionTier.FORBIDDEN,
                reason="Invalid, missing, or unclassified permission tier (fail-closed).",
            )
            self._audit_log.record(
                event_id=request.request_id,
                event_type=AuditEventType.PERMISSION_EVALUATION,
                subject=tool_name,
                outcome="DENIED",
                details=decision.as_dict(),
            )
            return decision

        # 1. Non-negotiable safety invariant: Broker execution is strictly forbidden
        if request.tier == PermissionTier.FORBIDDEN or is_forbidden_tool_name(tool_name):
            decision = PermissionDecision(
                request_id=request.request_id,
                status=PermissionStatus.VIOLATION,
                granted=False,
                required_tier=PermissionTier.FORBIDDEN,
                reason="Direct broker trading, order mutation, or safety bypass is strictly forbidden by policy.",
            )
            self._audit_log.record(
                event_id=request.request_id,
                event_type=AuditEventType.SECURITY_VIOLATION,
                subject=tool_name,
                outcome="VIOLATION_BLOCKED",
                details=decision.as_dict(),
            )
            return decision

        # 2. Deep recursive inspection of parameters and reason for prohibited overrides, code execution, or prompt injections
        violation_term = _scan_for_prohibited_content(request.parameters)
        if violation_term:
            decision = PermissionDecision(
                request_id=request.request_id,
                status=PermissionStatus.VIOLATION,
                granted=False,
                required_tier=PermissionTier.FORBIDDEN,
                reason=f"Parameters contain forbidden execution, safety override, or injection term: '{violation_term}'.",
            )
            self._audit_log.record(
                event_id=request.request_id,
                event_type=AuditEventType.SECURITY_VIOLATION,
                subject=tool_name,
                outcome="VIOLATION_BLOCKED",
                details=decision.as_dict(),
            )
            return decision

        reason_to_scan = request.reason
        if tool_name.strip().lower() in _ALLOWED_SIMULATED_PAPER_TOOLS:
            reason_to_scan = reason_to_scan.replace(tool_name.strip(), "")
        reason_violation = _scan_for_prohibited_content(reason_to_scan)
        if reason_violation:
            decision = PermissionDecision(
                request_id=request.request_id,
                status=PermissionStatus.VIOLATION,
                granted=False,
                required_tier=PermissionTier.FORBIDDEN,
                reason=f"Request reason contains forbidden override or injection term: '{reason_violation}'.",
            )
            self._audit_log.record(
                event_id=request.request_id,
                event_type=AuditEventType.SECURITY_VIOLATION,
                subject=tool_name,
                outcome="VIOLATION_BLOCKED",
                details=decision.as_dict(),
            )
            return decision

        # 3. Check for human confirmation requirement
        if request.tier == PermissionTier.HUMAN_CONFIRMATION_REQUIRED:
            token = request.user_approval_token
            if not token or not self.consume_approval_token(token):
                decision = PermissionDecision(
                    request_id=request.request_id,
                    status=PermissionStatus.NEEDS_CONFIRMATION,
                    granted=False,
                    required_tier=PermissionTier.HUMAN_CONFIRMATION_REQUIRED,
                    reason="Explicit human approval is required to execute this operation.",
                )
                self._audit_log.record(
                    event_id=request.request_id,
                    event_type=AuditEventType.APPROVAL_REQUEST,
                    subject=tool_name,
                    outcome="CONFIRMATION_REQUIRED",
                    details=decision.as_dict(),
                )
                return decision

        # 4. Check against current autonomy level
        allowed = self._is_tier_allowed_under_autonomy(request.tier, self._autonomy_level)
        if not allowed:
            decision = PermissionDecision(
                request_id=request.request_id,
                status=PermissionStatus.DENIED,
                granted=False,
                required_tier=request.tier,
                reason=f"Operation tier '{request.tier.value}' is disallowed under autonomy level '{self._autonomy_level.value}'.",
            )
            self._audit_log.record(
                event_id=request.request_id,
                event_type=AuditEventType.PERMISSION_EVALUATION,
                subject=tool_name,
                outcome="DENIED",
                details=decision.as_dict(),
            )
            return decision

        # Authorization granted
        decision = PermissionDecision(
            request_id=request.request_id,
            status=PermissionStatus.GRANTED,
            granted=True,
            required_tier=request.tier,
            reason="Authorized under current autonomy policy.",
        )
        self._audit_log.record(
            event_id=request.request_id,
            event_type=AuditEventType.PERMISSION_EVALUATION,
            subject=tool_name,
            outcome="GRANTED",
            details=decision.as_dict(),
        )
        return decision

    def enforce(self, request: PermissionRequest) -> None:
        """Evaluate request and raise appropriate exception if not granted."""
        decision = self.evaluate(request)
        if decision.status == PermissionStatus.VIOLATION:
            raise SecurityViolationError(f"Security violation: {decision.reason}")
        if not decision.granted:
            raise PermissionDeniedError(f"Permission denied: {decision.reason}")

    @staticmethod
    def _is_tier_allowed_under_autonomy(tier: PermissionTier, level: AutonomyLevel) -> bool:
        if tier == PermissionTier.FORBIDDEN:
            return False

        if level == AutonomyLevel.READ_ONLY:
            return tier in (
                PermissionTier.READ_ONLY_OBSERVATION,
                PermissionTier.RESEARCH_QUERY,
            )

        if level == AutonomyLevel.ASSISTED:
            return tier in (
                PermissionTier.READ_ONLY_OBSERVATION,
                PermissionTier.RESEARCH_QUERY,
                PermissionTier.STRATEGY_SIMULATION,
                PermissionTier.DESKTOP_SYSTEM,
                PermissionTier.HUMAN_CONFIRMATION_REQUIRED,
            )

        if level == AutonomyLevel.AUTONOMOUS_RESEARCH:
            return tier in (
                PermissionTier.READ_ONLY_OBSERVATION,
                PermissionTier.RESEARCH_QUERY,
                PermissionTier.STRATEGY_SIMULATION,
                PermissionTier.DESKTOP_SYSTEM,
                PermissionTier.HUMAN_CONFIRMATION_REQUIRED,
            )

        return False

