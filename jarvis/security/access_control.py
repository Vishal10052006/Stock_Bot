"""Authentication and Local Access Control for Module G01.

Protects local interfaces, sessions, and sensitive operations via RBAC
and cryptographically random session tokens.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
import secrets
from threading import RLock
from typing import Any, Mapping

from jarvis.core.permissions import PermissionTier
from jarvis.core.tools import ToolDefinition, ToolParameter, ToolRegistry


class UserRole(str, Enum):
    """Role-based access tiers for local operator and governance control."""

    OPERATOR = "OPERATOR"
    VIEWER = "VIEWER"
    SYSTEM = "SYSTEM"
    LEAD_RESEARCHER = "LEAD_RESEARCHER"
    RISK_OFFICER = "RISK_OFFICER"
    SYSTEM_OPERATOR = "SYSTEM_OPERATOR"


class AuthStatus(str, Enum):
    """Authentication evaluation result."""

    AUTHORIZED = "AUTHORIZED"
    DENIED = "DENIED"
    EXPIRED = "EXPIRED"
    INVALID_TOKEN = "INVALID_TOKEN"


@dataclass(frozen=True, slots=True)
class SessionToken:
    """Active authenticated session container."""

    token_id: str
    user_id: str
    role: UserRole
    created_at: datetime
    expires_at: datetime

    def is_expired(self, now: datetime | None = None) -> bool:
        current = now or datetime.now(timezone.utc)
        return current >= self.expires_at

    def as_dict(self) -> dict[str, Any]:
        return {
            "token_id": self.token_id,
            "user_id": self.user_id,
            "role": self.role.value,
            "created_at": self.created_at.isoformat(),
            "expires_at": self.expires_at.isoformat(),
        }


@dataclass(frozen=True, slots=True)
class AuthDecision:
    """Outcome of access control evaluation."""

    status: AuthStatus
    authorized: bool
    user_id: str | None
    role: UserRole | None
    reason: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status.value,
            "authorized": self.authorized,
            "user_id": self.user_id,
            "role": self.role.value if self.role else None,
            "reason": self.reason,
        }


class LocalAccessControl:
    """Thread-safe local session authenticator and role-based access controller."""

    DEFAULT_SESSION_TTL_HOURS = 24

    def __init__(self, default_operator_id: str = "operator") -> None:
        self._lock = RLock()
        self._sessions: dict[str, SessionToken] = {}
        self._default_operator_id = default_operator_id
        # Seed an initial default operator session for seamless local desktop access
        self.create_session(user_id=default_operator_id, role=UserRole.OPERATOR)

    def create_session(
        self,
        user_id: str,
        role: UserRole | str = UserRole.VIEWER,
        ttl_hours: int = DEFAULT_SESSION_TTL_HOURS,
    ) -> SessionToken:
        """Issue a cryptographically secure session token."""
        token_id = secrets.token_hex(32)
        now = datetime.now(timezone.utc)
        expires_at = now + timedelta(hours=ttl_hours)

        if isinstance(role, str) and not isinstance(role, UserRole):
            try:
                resolved_role = UserRole(role.strip())
            except ValueError:
                resolved_role = UserRole(role.strip().upper())
        else:
            resolved_role = role

        session = SessionToken(
            token_id=token_id,
            user_id=user_id.strip(),
            role=resolved_role,
            created_at=now,
            expires_at=expires_at,
        )

        with self._lock:
            self._sessions[token_id] = session

        return session

    def validate_session(self, token_id: str | None) -> AuthDecision:
        """Verify session validity and expiration."""
        if not token_id or not token_id.strip():
            return AuthDecision(
                status=AuthStatus.INVALID_TOKEN,
                authorized=False,
                user_id=None,
                role=None,
                reason="Missing or empty session token",
            )

        with self._lock:
            session = self._sessions.get(token_id.strip())

        if session is None:
            return AuthDecision(
                status=AuthStatus.INVALID_TOKEN,
                authorized=False,
                user_id=None,
                role=None,
                reason="Session token not found",
            )

        if session.is_expired():
            return AuthDecision(
                status=AuthStatus.EXPIRED,
                authorized=False,
                user_id=session.user_id,
                role=session.role,
                reason="Session token has expired",
            )

        return AuthDecision(
            status=AuthStatus.AUTHORIZED,
            authorized=True,
            user_id=session.user_id,
            role=session.role,
            reason="Session token is valid and active",
        )

    def authorize_action(
        self,
        token_id: str | None,
        required_tier: PermissionTier,
    ) -> AuthDecision:
        """Check whether session has sufficient privilege for an action tier."""
        decision = self.validate_session(token_id)
        if not decision.authorized:
            return decision

        # Tier privilege checks
        if required_tier in (PermissionTier.DESKTOP_SYSTEM, PermissionTier.HUMAN_CONFIRMATION_REQUIRED):
            if decision.role != UserRole.OPERATOR and decision.role != UserRole.SYSTEM:
                return AuthDecision(
                    status=AuthStatus.DENIED,
                    authorized=False,
                    user_id=decision.user_id,
                    role=decision.role,
                    reason=f"Role '{decision.role.value}' lacks required OPERATOR privileges for {required_tier.value}",
                )

        return decision

    def revoke_session(self, token_id: str) -> bool:
        """Revoke an active session."""
        with self._lock:
            return self._sessions.pop(token_id.strip(), None) is not None

    def register_tools(self, registry: ToolRegistry) -> None:
        """Register Module G01 tools with the Jarvis ToolRegistry."""

        def session_check_handler(params: Mapping[str, Any]) -> dict[str, Any]:
            token = params.get("token")
            decision = self.validate_session(str(token) if token else None)
            return decision.as_dict()

        registry.register(
            ToolDefinition(
                tool_id="auth_session_check",
                name="auth_session_check",
                description="Validate an active local session token and role permissions.",
                tier=PermissionTier.READ_ONLY_OBSERVATION,
                parameters=(
                    ToolParameter("token", str, "Session token string to validate", required=True),
                ),
                handler=session_check_handler,
                is_idempotent=True,
            )
        )

