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
    ) -> None:
        self._autonomy_level = autonomy_level
        self._audit_log = audit_log or AuditLog()
        self._valid_approval_tokens = set(valid_approval_tokens or ())

    @property
    def autonomy_level(self) -> AutonomyLevel:
        return self._autonomy_level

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
        1. Any tool matching broker order patterns or explicitly marked FORBIDDEN is rejected with VIOLATION.
        2. Parameter inspection checks for attempts to bypass risk or target live broker endpoints.
        3. HUMAN_CONFIRMATION_REQUIRED requires a valid approval token.
        4. Tier must be permitted under the current AutonomyLevel.
        """
        tool_name = request.tool_name.strip()

        # 1. Non-negotiable safety invariant: Broker execution is strictly forbidden
        if request.tier == PermissionTier.FORBIDDEN or _FORBIDDEN_NAME_PATTERNS.search(tool_name):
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

        # 2. Check parameter safety for prohibited overrides
        param_keys = " ".join(str(k).lower() for k in request.parameters.keys())
        if any(term in param_keys for term in ("broker_order", "bypass_risk", "override_safety", "force_live")):
            decision = PermissionDecision(
                request_id=request.request_id,
                status=PermissionStatus.VIOLATION,
                granted=False,
                required_tier=PermissionTier.FORBIDDEN,
                reason="Parameters contain forbidden execution or safety override flags.",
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

