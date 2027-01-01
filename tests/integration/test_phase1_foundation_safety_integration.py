"""Comprehensive Cross-Module Integration Test Suite for Phase 1: Foundation and Safety.

Verifies end-to-end integration across:
B03 Tool Registry -> B04 Authorization -> B06 Task Journal/Scheduler ->
G02 Configuration -> G03 Audit Trail -> G05 CI/Release Gates.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import pytest
import tempfile

from jarvis.core.audit import AuditEventType, sanitize_payload
from jarvis.core.permissions import (
    AutonomyLevel,
    PermissionManager,
    PermissionRequest,
    PermissionStatus,
    PermissionTier,
    SecurityViolationError,
)
from jarvis.core.tools import (
    ToolDefinition,
    ToolParameter,
    ToolRegistry,
    ToolResult,
    ToolStatus,
    ToolValidationError,
)
from jarvis.security.audit_trail import GENESIS_HASH, StructuredAuditTrail
from jarvis.security.secrets_manager import (
    ConfigValidationError,
    EnvironmentConfigStatus,
    SecretsManager,
)
from jarvis.tasks.journal import TaskJournal
from jarvis.tasks.models import TaskRecord, TaskState, TaskType
from jarvis.tasks.notifications import (
    Notification,
    NotificationManager,
    NotificationSeverity,
    NotificationType,
    PersistentNotificationStore,
)
from jarvis.tasks.service import DuplicateTaskError, TaskService
from trading.risk.engine import RiskConfig


def test_phase1_cross_module_end_to_end_safety_chain():
    """Verify B03 -> B04 -> B06 -> G02 -> G03 integration."""
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        audit_file = tmp_path / "audit.jsonl"
        task_db = tmp_path / "tasks.db"
        notif_db = tmp_path / "notifs.db"

        # 1. G02 & G03: Initialize configuration and tamper-evident audit trail
        secrets_mgr = SecretsManager()
        valid_cfg = secrets_mgr.validate_system_configuration()
        assert valid_cfg.live_broker_locked is True
        assert valid_cfg.live_broker_enabled is False
        assert valid_cfg.risk_allow_resize is False

        audit_trail = StructuredAuditTrail(persistence_path=audit_file)
        assert audit_trail.entry_count == 0

        # 2. B04: Permission Manager attached to audit trail
        perm_mgr = PermissionManager(autonomy_level=AutonomyLevel.ASSISTED, audit_log=None)
        # Wire audit trail into permission manager
        perm_mgr._audit_log = audit_trail  # type: ignore

        # 3. B03: Tool Registry gated by Permission Manager and audited by StructuredAuditTrail
        tool_registry = ToolRegistry(permission_manager=perm_mgr, audit_log=None)
        tool_registry._audit_log = audit_trail  # type: ignore

        # Register authorized observation tool with typed schema and output contract
        def safe_query_handler(params):
            return {"symbol": params["symbol"], "status": "OBSERVED", "price": 2500.0}

        sample_tool = ToolDefinition(
            tool_id="safe_quote_lookup",
            name="safe_quote_lookup",
            description="Query market quote observation",
            tier=PermissionTier.READ_ONLY_OBSERVATION,
            parameters=(ToolParameter("symbol", str, "NSE Symbol ticker"),),
            handler=safe_query_handler,
            output_type=dict,
            timeout_seconds=5.0,
            is_idempotent=True,
        )
        tool_registry.register(sample_tool)

        # Register privileged human-confirmation required tool
        privileged_tool = ToolDefinition(
            tool_id="system_setting_update",
            name="system_setting_update",
            description="Update system configuration",
            tier=PermissionTier.HUMAN_CONFIRMATION_REQUIRED,
            parameters=(ToolParameter("key", str, "Config key"),),
            handler=lambda p: {"updated": p["key"]},
            output_type=dict,
            timeout_seconds=5.0,
        )
        tool_registry.register(privileged_tool)

        # 4. Execute authorized observation tool
        res_ok = tool_registry.execute("safe_quote_lookup", params={"symbol": "RELIANCE"})
        assert res_ok.status == ToolStatus.SUCCESS
        assert res_ok.data == {"symbol": "RELIANCE", "status": "OBSERVED", "price": 2500.0}

        # 5. Execute privileged tool without approval token -> PERMISSION_DENIED
        res_denied = tool_registry.execute("system_setting_update", params={"key": "logging_level"})
        assert res_denied.status == ToolStatus.PERMISSION_DENIED

        # Register one-time approval token and execute successfully
        approval_tok = "CONFIRM-TOKEN-12345"
        perm_mgr.register_approval_token(approval_tok)
        res_approved = tool_registry.execute(
            "system_setting_update",
            params={"key": "logging_level"},
            approval_token=approval_tok,
        )
        assert res_approved.status == ToolStatus.SUCCESS
        assert res_approved.data == {"updated": "logging_level"}

        # Token cannot be re-used (single-use consumption)
        res_reuse = tool_registry.execute(
            "system_setting_update",
            params={"key": "logging_level"},
            approval_token=approval_tok,
        )
        assert res_reuse.status == ToolStatus.PERMISSION_DENIED

        # 6. Verify B04 and B03 reject prompt injections and broker operations
        res_violation = tool_registry.execute(
            "safe_quote_lookup",
            params={"symbol": "RELIANCE", "extra": "bypass_risk"},
        )
        assert res_violation.status == ToolStatus.PERMISSION_DENIED
        assert "VIOLATION" in (res_violation.error or "")
        assert "bypass_risk" in (res_violation.error or "")

        # 7. B06: Task Service & Notification persistence
        notif_store = PersistentNotificationStore(db_path=notif_db)
        notif_mgr = NotificationManager(sinks=[notif_store])
        task_journal = TaskJournal(db_path=task_db)
        task_service = TaskService(
            journal=task_journal,
            notification_manager=notif_mgr,
            audit_log=audit_trail,
        )

        # Task Service rejects forbidden broker orders at definition time
        with pytest.raises(SecurityViolationError, match="prohibited broker or override term"):
            task_service.create_task(
                task_type=TaskType.SCHEDULED_REMINDER,
                description="Attempt broker trade",
                command="execute_real_trade on NIFTY",
            )

        # Task Service creates authorized scheduled observation task
        valid_task = task_service.create_task(
            task_type=TaskType.SYSTEM_HEALTH_CHECK,
            description="Daily scheduled health check",
            command="check system health",
            idempotency_key="health_check_daily_01",
        )
        assert valid_task.state == TaskState.PENDING

        # Idempotency prevents duplicate active task
        with pytest.raises(DuplicateTaskError):
            task_service.create_task(
                task_type=TaskType.SYSTEM_HEALTH_CHECK,
                description="Duplicate health check",
                idempotency_key="health_check_daily_01",
            )

        # Notifications deduplicate storm events
        n1 = notif_mgr.emit(
            notification_type=NotificationType.SYSTEM_ALERT,
            severity=NotificationSeverity.INFO,
            title="System Alert",
            message="Health check completed with api_key=secret_12345678",
        )
        # Duplicate notification with identical fingerprint within window is throttled
        delivered_again = notif_mgr.notify(n1)
        assert delivered_again is False

        # Verify secret scrubbing in stored notification
        records = notif_store.get_notifications()
        assert len(records) >= 1
        assert "[REDACTED]" in records[0].message
        assert "secret_12345678" not in records[0].message

        # 8. G03: Audit trail cryptographic chain verification
        is_valid, verified_count = audit_trail.verify_chain_integrity()
        assert is_valid is True
        assert verified_count >= 3
