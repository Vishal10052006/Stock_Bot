"""Secrets and Configuration Manager for Module G02.

Protects credentials, masks API keys, audits environment configuration,
and verifies fail-closed live execution safety boundaries.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import os
from pathlib import Path
import re
from typing import Any, Mapping

from jarvis.core.permissions import PermissionTier
from jarvis.core.tools import ToolDefinition, ToolParameter, ToolRegistry


# Regex pattern to identify potential plain-text keys/tokens in serialized data
_SECRET_PATTERN = re.compile(
    r"(?i)(api[_-]?key|secret|token|password|auth|bearer|private[_-]?key)\s*[:=]\s*['\"]?([a-zA-Z0-9_\-\.]{8,})['\"]?"
)

_SENSITIVE_KEY_NAMES = frozenset({
    "api_key",
    "secret",
    "secret_key",
    "token",
    "access_token",
    "auth_token",
    "broker_token",
    "password",
    "private_key",
    "upstox_api_key",
    "upstox_api_secret",
})


@dataclass(frozen=True, slots=True)
class EnvironmentConfigStatus:
    """Security audit status of the local environment configuration."""

    live_broker_enabled: bool
    live_broker_locked: bool
    env_file_present: bool
    env_file_secure_permissions: bool
    configured_keys_count: int
    masked_variables: Mapping[str, str]
    audited_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def as_dict(self) -> dict[str, Any]:
        return {
            "live_broker_enabled": self.live_broker_enabled,
            "live_broker_locked": self.live_broker_locked,
            "env_file_present": self.env_file_present,
            "env_file_secure_permissions": self.env_file_secure_permissions,
            "configured_keys_count": self.configured_keys_count,
            "masked_variables": dict(self.masked_variables),
            "audited_at": self.audited_at.isoformat(),
        }


class SecretsManager:
    """Manages secure environment inspection and guarantees zero secret leakage."""

    def __init__(self, env_path: Path | str | None = None) -> None:
        self._env_path = Path(env_path) if env_path else Path(".env")

    @staticmethod
    def mask_secret(value: str, keep_chars: int = 4) -> str:
        """Mask a sensitive token string while preserving first/last few characters for debug."""
        val = value.strip()
        if len(val) <= keep_chars * 2:
            return "******"
        return f"{val[:keep_chars]}...{val[-keep_chars:]}"

    def scrub_mapping(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Recursively scrub any sensitive key names or patterns from mapping."""
        scrubbed: dict[str, Any] = {}
        for k, v in payload.items():
            k_lower = str(k).lower()
            if any(s in k_lower for s in _SENSITIVE_KEY_NAMES):
                scrubbed[k] = self.mask_secret(str(v)) if isinstance(v, str) else "******"
            elif isinstance(v, Mapping):
                scrubbed[k] = self.scrub_mapping(v)
            elif isinstance(v, (list, tuple)):
                scrubbed[k] = [
                    self.scrub_mapping(item) if isinstance(item, Mapping) else item
                    for item in v
                ]
            else:
                scrubbed[k] = v
        return scrubbed

    def contains_unmasked_secret(self, text: str) -> bool:
        """Scan a raw string for unmasked credentials or token patterns."""
        return bool(_SECRET_PATTERN.search(text))

    def audit_environment_config(self) -> EnvironmentConfigStatus:
        """Inspect environment configuration and verify non-negotiable safety locks."""
        live_val = os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").strip().lower()
        live_enabled = live_val in ("true", "1", "yes")

        env_exists = self._env_path.exists()
        secure_perms = True
        if env_exists:
            try:
                mode = self._env_path.stat().st_mode
                # Check if group or others have read permission
                if mode & 0o044:
                    secure_perms = False
            except OSError:
                secure_perms = False

        # Build masked view of environment keys
        masked_vars: dict[str, str] = {}
        relevant_prefixes = ("STOCK_BOT_", "UPSTOX_", "NSE_", "JARVIS_")
        for k, v in os.environ.items():
            if any(k.startswith(p) for p in relevant_prefixes) or any(s in k.lower() for s in _SENSITIVE_KEY_NAMES):
                masked_vars[k] = self.mask_secret(v)

        return EnvironmentConfigStatus(
            live_broker_enabled=live_enabled,
            live_broker_locked=not live_enabled,
            env_file_present=env_exists,
            env_file_secure_permissions=secure_perms,
            configured_keys_count=len(masked_vars),
            masked_variables=masked_vars,
        )

    def register_tools(self, registry: ToolRegistry) -> None:
        """Register Module G02 tools with the Jarvis ToolRegistry."""

        def config_audit_handler(params: Mapping[str, Any]) -> dict[str, Any]:
            status = self.audit_environment_config()
            return status.as_dict()

        registry.register(
            ToolDefinition(
                tool_id="system_config_security_audit",
                name="system_config_security_audit",
                description="Audit environment configuration, credential masking, and live broker safety locks.",
                tier=PermissionTier.READ_ONLY_OBSERVATION,
                parameters=(),
                handler=config_audit_handler,
                is_idempotent=True,
            )
        )
