"""Desktop Automation Guard for Module F05.

Enforces least-privilege execution, strict shell command sanitization,
blocks unapproved clicks/downloads/writes, and mandates human confirmation for sensitive operations.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import re
from typing import Any, Mapping, Sequence

from jarvis.core.audit import AuditEventType, AuditLog
from jarvis.core.permissions import PermissionTier
from jarvis.core.tools import ToolDefinition, ToolParameter, ToolRegistry


class GuardActionType(str, Enum):
    """Categories of desktop operations evaluated by Automation Guard."""

    SHELL_COMMAND = "SHELL_COMMAND"
    MOUSE_CLICK = "MOUSE_CLICK"
    KEYSTROKE = "KEYSTROKE"
    FILE_WRITE = "FILE_WRITE"
    NETWORK_DOWNLOAD = "NETWORK_DOWNLOAD"


class GuardDecisionStatus(str, Enum):
    """Outcome of safety evaluation."""

    PERMITTED = "PERMITTED"
    BLOCKED = "BLOCKED"
    NEEDS_HUMAN_CONFIRMATION = "NEEDS_HUMAN_CONFIRMATION"


# Allowed safe inspection binaries for non-interactive execution
SAFE_READ_COMMANDS: frozenset[str] = frozenset({
    "git",
    "python3",
    "pytest",
    "ls",
    "df",
    "ps",
    "free",
    "uptime",
    "head",
    "tail",
    "grep",
})

# Forbidden dangerous commands and patterns
_DANGEROUS_BINARIES = frozenset({
    "rm",
    "rmdir",
    "dd",
    "mkfs",
    "fdisk",
    "parted",
    "sudo",
    "su",
    "chmod",
    "chown",
    "chgrp",
    "kill",
    "pkill",
    "killall",
    "reboot",
    "shutdown",
    "poweroff",
    "curl",
    "wget",
    "nc",
    "netcat",
})

# Forbidden shell metacharacters preventing subshell evaluation or command injection
_SHELL_METACHARS = re.compile(r"[;&|`$<>\n\r\x00]")


@dataclass(frozen=True, slots=True)
class GuardEvaluation:
    """Outcome of desktop automation safety evaluation."""

    action_type: GuardActionType
    target: str
    status: GuardDecisionStatus
    reason: str
    requires_confirmation: bool
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def as_dict(self) -> dict[str, Any]:
        return {
            "action_type": self.action_type.value,
            "target": self.target,
            "status": self.status.value,
            "reason": self.reason,
            "requires_confirmation": self.requires_confirmation,
            "timestamp": self.timestamp.isoformat(),
        }


class DesktopAutomationGuard:
    """Restricts clicks, shell execution, downloads, and writes to approved boundaries."""

    def __init__(self, audit_log: AuditLog | None = None) -> None:
        self._audit_log = audit_log or AuditLog()

    def evaluate_shell_command(self, cmd_string: str) -> GuardEvaluation:
        """Evaluate whether a shell command is safe to execute."""
        raw = cmd_string.strip()
        if not raw:
            return GuardEvaluation(
                action_type=GuardActionType.SHELL_COMMAND,
                target="",
                status=GuardDecisionStatus.BLOCKED,
                reason="Command string cannot be empty",
                requires_confirmation=False,
            )

        # 1. Reject shell chaining or metacharacters
        if _SHELL_METACHARS.search(raw):
            decision = GuardEvaluation(
                action_type=GuardActionType.SHELL_COMMAND,
                target=raw,
                status=GuardDecisionStatus.BLOCKED,
                reason="Command contains forbidden shell metacharacters or subshell expressions",
                requires_confirmation=False,
            )
            self._audit_log.record(
                event_id=f"guard_violation_{datetime.now(timezone.utc).timestamp()}",
                event_type=AuditEventType.SECURITY_VIOLATION,
                subject="shell_command",
                outcome="BLOCKED",
                details=decision.as_dict(),
            )
            return decision

        # 2. Extract leading binary
        tokens = raw.split()
        binary = tokens[0].lower()

        # 3. Check dangerous binaries
        if binary in _DANGEROUS_BINARIES:
            decision = GuardEvaluation(
                action_type=GuardActionType.SHELL_COMMAND,
                target=raw,
                status=GuardDecisionStatus.BLOCKED,
                reason=f"Execution of dangerous binary '{binary}' is strictly forbidden by policy",
                requires_confirmation=False,
            )
            self._audit_log.record(
                event_id=f"guard_violation_{datetime.now(timezone.utc).timestamp()}",
                event_type=AuditEventType.SECURITY_VIOLATION,
                subject="dangerous_binary",
                outcome="BLOCKED",
                details=decision.as_dict(),
            )
            return decision

        # 4. Check safe inspection commands
        if binary in SAFE_READ_COMMANDS:
            return GuardEvaluation(
                action_type=GuardActionType.SHELL_COMMAND,
                target=raw,
                status=GuardDecisionStatus.PERMITTED,
                reason=f"Binary '{binary}' is pre-approved for read-only inspection",
                requires_confirmation=False,
            )

        # 5. Default: requires explicit human confirmation for any unlisted command
        return GuardEvaluation(
            action_type=GuardActionType.SHELL_COMMAND,
            target=raw,
            status=GuardDecisionStatus.NEEDS_HUMAN_CONFIRMATION,
            reason=f"Command '{binary}' is not on safe allowlist; requires explicit operator approval",
            requires_confirmation=True,
        )

    def evaluate_gui_action(
        self,
        action_type: GuardActionType,
        target_description: str,
    ) -> GuardEvaluation:
        """Evaluate automated mouse clicks, keystrokes, downloads, or writes."""
        if action_type in (GuardActionType.MOUSE_CLICK, GuardActionType.KEYSTROKE):
            # Arbitrary desktop UI automation is strictly gated to require operator confirmation
            return GuardEvaluation(
                action_type=action_type,
                target=target_description,
                status=GuardDecisionStatus.NEEDS_HUMAN_CONFIRMATION,
                reason="Automated desktop clicks and keystrokes require explicit operator confirmation",
                requires_confirmation=True,
            )

        if action_type == GuardActionType.NETWORK_DOWNLOAD:
            return GuardEvaluation(
                action_type=action_type,
                target=target_description,
                status=GuardDecisionStatus.BLOCKED,
                reason="Unrestricted network downloads are disabled by policy",
                requires_confirmation=False,
            )

        if action_type == GuardActionType.FILE_WRITE:
            # Writes outside approved scratch/output directories require human confirmation
            return GuardEvaluation(
                action_type=action_type,
                target=target_description,
                status=GuardDecisionStatus.NEEDS_HUMAN_CONFIRMATION,
                reason="Mutating file writes require explicit operator confirmation",
                requires_confirmation=True,
            )

        return GuardEvaluation(
            action_type=action_type,
            target=target_description,
            status=GuardDecisionStatus.BLOCKED,
            reason="Unrecognized automation action type",
            requires_confirmation=False,
        )

    def register_tools(self, registry: ToolRegistry) -> None:
        """Register Module F05 tools with the Jarvis ToolRegistry."""

        def guard_check_handler(params: Mapping[str, Any]) -> dict[str, Any]:
            cmd = str(params.get("command", "")).strip()
            eval_res = self.evaluate_shell_command(cmd)
            return eval_res.as_dict()

        registry.register(
            ToolDefinition(
                tool_id="automation_guard_check",
                name="automation_guard_check",
                description="Evaluate a shell command or desktop action against least-privilege safety policy.",
                tier=PermissionTier.READ_ONLY_OBSERVATION,
                parameters=(
                    ToolParameter("command", str, "Command string to evaluate", required=True),
                ),
                handler=guard_check_handler,
                is_idempotent=True,
            )
        )

