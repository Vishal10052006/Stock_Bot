"""Comprehensive unit tests for Reliability, Security, and Resilience (Module Group G).

Modules tested:
- G01: Authentication and Local Access Control (access_control.py)
- G02: Secrets and Configuration Manager (secrets_manager.py)
- G03: Structured Logs and Audit Trail (audit_trail.py)
- G04: Failure Recovery and Health Checks (resilience.py)
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import pytest
import tempfile
import time

from jarvis.core.audit import AuditEventType
from jarvis.core.permissions import PermissionTier
from jarvis.core.tools import ToolRegistry
from jarvis.security.access_control import (
    AuthDecision,
    AuthStatus,
    LocalAccessControl,
    SessionToken,
    UserRole,
)
from jarvis.security.secrets_manager import (
    ConfigValidationError,
    EnvironmentConfigStatus,
    SecretsManager,
)
from jarvis.security.audit_trail import (
    ChainedAuditEntry,
    GENESIS_HASH,
    StructuredAuditTrail,
)
from jarvis.security.resilience import (
    CircuitBreaker,
    CircuitBreakerOpenError,
    CircuitState,
    HealthStatus,
    ResilienceManager,
    SystemHealthState,
)


# ============================================================================
# G01: Authentication and Local Access Control Tests
# ============================================================================


def test_g01_session_lifecycle_and_validation():
    auth = LocalAccessControl()

    # Create viewer session
    session = auth.create_session(user_id="test_viewer", role=UserRole.VIEWER)
    assert len(session.token_id) == 64  # 32 bytes hex
    assert session.is_expired() is False

    # Validate valid session
    decision = auth.validate_session(session.token_id)
    assert decision.authorized is True
    assert decision.status == AuthStatus.AUTHORIZED
    assert decision.user_id == "test_viewer"
    assert decision.role == UserRole.VIEWER

    # Validate expired session
    expired_session = SessionToken(
        token_id="expired_token",
        user_id="old_user",
        role=UserRole.VIEWER,
        created_at=datetime.now(timezone.utc) - timedelta(hours=25),
        expires_at=datetime.now(timezone.utc) - timedelta(hours=1),
    )
    auth._sessions["expired_token"] = expired_session
    exp_decision = auth.validate_session("expired_token")
    assert exp_decision.authorized is False
    assert exp_decision.status == AuthStatus.EXPIRED

    # Revoke session
    assert auth.revoke_session(session.token_id) is True
    assert auth.validate_session(session.token_id).authorized is False


def test_g01_rbac_tier_authorization():
    auth = LocalAccessControl()
    viewer_sess = auth.create_session(user_id="alice", role=UserRole.VIEWER)
    operator_sess = auth.create_session(user_id="bob", role=UserRole.OPERATOR)

    # Viewer can access read-only
    d1 = auth.authorize_action(viewer_sess.token_id, PermissionTier.READ_ONLY_OBSERVATION)
    assert d1.authorized is True

    # Viewer cannot access sensitive desktop actions
    d2 = auth.authorize_action(viewer_sess.token_id, PermissionTier.DESKTOP_SYSTEM)
    assert d2.authorized is False
    assert d2.status == AuthStatus.DENIED

    # Operator can access sensitive actions
    d3 = auth.authorize_action(operator_sess.token_id, PermissionTier.DESKTOP_SYSTEM)
    assert d3.authorized is True


# ============================================================================
# G02: Secrets and Configuration Manager Tests
# ============================================================================


def test_g02_secret_masking_and_scrubbing():
    mgr = SecretsManager()

    # Masking
    masked = mgr.mask_secret("very_secret_upstox_token_12345")
    assert "very" in masked
    assert "2345" in masked
    assert "secret" not in masked

    # Scrubbing mappings
    payload = {
        "status": "OK",
        "api_key": "my_live_secret_key",
        "nested": {
            "token": "bearer_abc_xyz",
            "safe_field": 100,
        },
    }
    scrubbed = mgr.scrub_mapping(payload)
    assert scrubbed["status"] == "OK"
    assert scrubbed["nested"]["safe_field"] == 100
    assert "secret" not in scrubbed["api_key"]
    assert "bearer" not in scrubbed["nested"]["token"]

    # Unmasked secret detector
    assert mgr.contains_unmasked_secret("export API_KEY='abcdefghijklmn'") is True
    assert mgr.contains_unmasked_secret("normal market status text") is False


def test_g02_environment_configuration_audit(monkeypatch):
    monkeypatch.setenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false")
    monkeypatch.setenv("UPSTOX_API_KEY", "secret_key_12345678")

    mgr = SecretsManager()
    status = mgr.audit_environment_config()

    assert isinstance(status, EnvironmentConfigStatus)
    assert status.live_broker_enabled is False
    assert status.live_broker_locked is True
    # Masked variables do not expose the raw key
    assert "UPSTOX_API_KEY" in status.masked_variables
    assert status.masked_variables["UPSTOX_API_KEY"] != "secret_key_12345678"


def test_g02_validate_system_configuration_and_broker_lock_invariants(monkeypatch):
    mgr = SecretsManager()

    # Default valid locked state
    monkeypatch.setenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false")
    valid_cfg = mgr.validate_system_configuration()
    assert valid_cfg.live_broker_locked is True
    assert valid_cfg.live_broker_enabled is False
    assert valid_cfg.risk_allow_resize is False

    # Attempting to enable live broker must raise ConfigValidationError
    monkeypatch.setenv("STOCK_BOT_LIVE_BROKER_ENABLED", "true")
    with pytest.raises(ConfigValidationError, match="live broker execution is strictly prohibited"):
        mgr.validate_system_configuration()


def test_g03_secret_scrubbing_in_audit_entries():
    from jarvis.core.audit import sanitize_payload
    trail = StructuredAuditTrail()

    # Record event with sensitive token in string and mapping
    entry = trail.record_event(
        event_id="ev_token_test",
        event_type=AuditEventType.TOOL_EXECUTION,
        subject="test_auth",
        outcome="DENIED",
        details={
            "api_key": "raw_secret_key_12345",
            "message": "Authorization failed with Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.xyz",
            "nested": {"broker_token": "secret_broker_token_999"},
        },
    )

    # Serialized entry dictionary has all secrets scrubbed
    serialized = entry.as_dict()
    assert serialized["details"]["api_key"] == "[REDACTED]"
    assert serialized["details"]["nested"]["broker_token"] == "[REDACTED]"
    assert "Bearer [REDACTED]" in serialized["details"]["message"]
    assert "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9" not in serialized["details"]["message"]

    # Raw string sanitization
    raw_str = sanitize_payload("User provided Bearer abcdef123456 and api_key=top_secret_key")
    assert "Bearer [REDACTED]" in raw_str
    assert "top_secret_key" not in raw_str



# ============================================================================
# G03: Structured Logs and Audit Trail Tests
# ============================================================================


def test_g03_hash_chain_integrity_and_tamper_detection():
    trail = StructuredAuditTrail()

    # Append 3 events
    e1 = trail.record_event(
        event_id="evt_1",
        event_type=AuditEventType.TOOL_EXECUTION,
        subject="market_status_lookup",
        outcome="SUCCESS",
        details={"symbol": "RELIANCE"},
    )
    assert e1.previous_hash == GENESIS_HASH
    assert len(e1.entry_hash) == 64

    e2 = trail.record_event(
        event_id="evt_2",
        event_type=AuditEventType.PERMISSION_EVALUATION,
        subject="system_app_launch",
        outcome="GRANTED",
        details={"app": "code"},
    )
    assert e2.previous_hash == e1.entry_hash

    e3 = trail.record_event(
        event_id="evt_3",
        event_type=AuditEventType.TOOL_EXECUTION,
        subject="system_telemetry_query",
        outcome="SUCCESS",
    )
    assert e3.previous_hash == e2.entry_hash

    # Verify chain integrity
    is_valid, count = trail.verify_chain_integrity()
    assert is_valid is True
    assert count == 3

    # Query
    queried = trail.query(subject="market_status_lookup")
    assert len(queried) == 1
    assert queried[0].event_id == "evt_1"

    # Simulate retroactive tampering on e2 details
    tampered_details = dict(e2.details)
    tampered_details["app"] = "malicious_app"
    object.__setattr__(e2, "details", tampered_details)

    # Chain verification must immediately detect tampering
    is_valid_after_tampering, broken_idx = trail.verify_chain_integrity()
    assert is_valid_after_tampering is False
    assert broken_idx == 1


def test_g03_audit_trail_file_persistence_and_restart_continuity(tmp_path):
    log_file = tmp_path / "audit.jsonl"
    trail1 = StructuredAuditTrail(persistence_path=log_file)

    # Record 3 events on instance 1
    e1 = trail1.record_event(
        event_id="e1",
        event_type=AuditEventType.TOOL_EXECUTION,
        subject="market_status_lookup",
        outcome="SUCCESS",
        details={"symbol": "TCS"},
    )
    e2 = trail1.record_event(
        event_id="e2",
        event_type=AuditEventType.PERMISSION_EVALUATION,
        subject="paper_portfolio_summary",
        outcome="GRANTED",
    )
    e3 = trail1.record_event(
        event_id="e3",
        event_type=AuditEventType.TOOL_EXECUTION,
        subject="research_corpus_query",
        outcome="SUCCESS",
    )
    assert trail1.entry_count == 3
    is_valid, count = trail1.verify_chain_integrity()
    assert is_valid is True
    assert count == 3

    # Instantiate trail2 on the same log_file (simulating server process restart)
    trail2 = StructuredAuditTrail(persistence_path=log_file)
    assert trail2.entry_count == 3
    is_valid2, count2 = trail2.verify_chain_integrity()
    assert is_valid2 is True
    assert count2 == 3

    # Record 4th event on resumed trail2
    e4 = trail2.record_event(
        event_id="e4",
        event_type=AuditEventType.TOOL_EXECUTION,
        subject="system_health_check",
        outcome="SUCCESS",
    )
    assert e4.entry_index == 3
    assert e4.previous_hash == e3.entry_hash
    assert trail2.entry_count == 4
    is_valid3, count3 = trail2.verify_chain_integrity()
    assert is_valid3 is True
    assert count3 == 4

    # Direct file inspection: 4 lines present in valid JSON Lines
    lines = log_file.read_text(encoding="utf-8").strip().split("\n")
    assert len(lines) == 4

    # Tamper with line 2 on disk and reload
    lines[1] = lines[1].replace('"GRANTED"', '"FORGED_GRANT"')
    log_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    trail3 = StructuredAuditTrail(persistence_path=log_file)
    is_valid_disk, broken_idx_disk = trail3.verify_chain_integrity()
    assert is_valid_disk is False
    assert broken_idx_disk == 1



# ============================================================================
# G04: Failure Recovery, Retries, and Circuit Breakers Tests
# ============================================================================


def test_g04_circuit_breaker_lifecycle():
    cb = CircuitBreaker("market_feed", failure_threshold=2, recovery_timeout_seconds=0.1)
    assert cb.state == CircuitState.CLOSED

    # Failure 1
    def failing_call():
        raise ConnectionError("Upstream timeout")

    with pytest.raises(ConnectionError):
        cb.call(failing_call)
    assert cb.state == CircuitState.CLOSED

    # Failure 2 trips the breaker
    with pytest.raises(ConnectionError):
        cb.call(failing_call)
    assert cb.state == CircuitState.OPEN

    # While OPEN, call fails fast with CircuitBreakerOpenError without calling fn
    with pytest.raises(CircuitBreakerOpenError):
        cb.call(lambda: "never called")

    # Wait for recovery timeout
    time.sleep(0.12)
    assert cb.state == CircuitState.HALF_OPEN

    # Successful call in HALF_OPEN recovers
    res = cb.call(lambda: "healthy_feed_data")
    assert res == "healthy_feed_data"


def test_g04_resilience_manager_health_evaluation():
    manager = ResilienceManager()
    initial_health = manager.evaluate_system_health()
    assert initial_health.overall_status == HealthStatus.HEALTHY

    # Mark non-critical component degraded (e.g. GPU)
    manager.record_subsystem_health("gpu_telemetry", HealthStatus.DEGRADED, message="NVIDIA SMI timeout")
    degraded_health = manager.evaluate_system_health()
    assert degraded_health.overall_status == HealthStatus.DEGRADED
    assert "gpu_telemetry" in degraded_health.degraded_subsystems

    # Mark critical component critical (e.g. risk_engine)
    manager.record_subsystem_health("risk_engine", HealthStatus.CRITICAL, message="Risk rule panic")
    critical_health = manager.evaluate_system_health()
    assert critical_health.overall_status == HealthStatus.CRITICAL


def test_g04_retry_with_backoff():
    attempts = 0

    def flaky_fn():
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise ValueError("Transient error")
        return "success"

    res = ResilienceManager.retry_with_backoff(
        flaky_fn,
        max_retries=3,
        base_delay_seconds=0.01,
        max_delay_seconds=0.05,
    )
    assert res == "success"
    assert attempts == 3


def test_g02_centralized_validated_configuration(monkeypatch):
    from jarvis.security.secrets_manager import ConfigValidationError

    manager = SecretsManager()
    monkeypatch.setenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false")
    config = manager.validate_system_configuration(enforce_live_locked=True)
    assert config.live_broker_locked is True
    assert config.live_broker_enabled is False
    assert config.runtime_dir.exists()

    # When live broker is enabled, must fail closed
    monkeypatch.setenv("STOCK_BOT_LIVE_BROKER_ENABLED", "true")
    with pytest.raises(ConfigValidationError, match="live broker execution is strictly prohibited"):
        manager.validate_system_configuration(enforce_live_locked=True)


def test_g02_text_and_exception_scrubbing():
    manager = SecretsManager()

    # Bearer token scrubbing
    text1 = "Sending request with Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.token.data to Upstox"
    scrubbed1 = manager.scrub_text(text1)
    assert "Bearer [REDACTED]" in scrubbed1
    assert "eyJhbG" not in scrubbed1

    # Query param token scrubbing
    text2 = "GET https://api.upstox.com/v3/feed?api_key=SECRET_KEY_9999&symbol=ITC"
    scrubbed2 = manager.scrub_text(text2)
    assert "api_key=[REDACTED]" in scrubbed2
    assert "SECRET_KEY_9999" not in scrubbed2

    # Exception traceback scrubbing
    try:
        raise ValueError("Connection failed with token=MY_SECRET_AUTH_TOKEN_XYZ")
    except ValueError as exc:
        scrubbed_exc = manager.scrub_exception(exc)
        assert "ValueError" in scrubbed_exc
        assert "MY_SECRET_AUTH_TOKEN_XYZ" not in scrubbed_exc
        assert "token=******" in scrubbed_exc or "[REDACTED]" in scrubbed_exc


def test_g03_correlation_id_hash_chaining():
    trail = StructuredAuditTrail()

    e1 = trail.record_event(
        event_id="corr_1",
        event_type=AuditEventType.TOOL_EXECUTION,
        subject="market_query",
        outcome="SUCCESS",
        correlation_id="trace_abc_123",
    )
    e2 = trail.record_event(
        event_id="corr_2",
        event_type=AuditEventType.TOOL_EXECUTION,
        subject="paper_order",
        outcome="SUCCESS",
        correlation_id="trace_abc_123",
    )
    assert e1.correlation_id == "trace_abc_123"
    assert e2.correlation_id == "trace_abc_123"
    assert e2.previous_hash == e1.entry_hash

    is_valid, count = trail.verify_chain_integrity()
    assert is_valid is True
    assert count == 2

    # Query by correlation_id
    filtered = trail.query(correlation_id="trace_abc_123")
    assert len(filtered) == 2


def test_g03_log_rotation_and_partial_write_resilience(tmp_path):
    log_file = tmp_path / "audit_rot.jsonl"
    # Small max_bytes to force rotation after ~2 events
    trail = StructuredAuditTrail(persistence_path=log_file, max_bytes=250, backup_count=3)

    for i in range(5):
        trail.record_event(
            event_id=f"rot_{i}",
            event_type=AuditEventType.TOOL_EXECUTION,
            subject="stress_event",
            outcome="SUCCESS",
            details={"index": i, "payload": "x" * 50},
        )

    # Verify that rotation files exist (.jsonl.1, etc.)
    backup1 = tmp_path / "audit_rot.jsonl.1"
    assert backup1.exists()

    # Test partial write resilience: append truncated line to log_file
    with open(log_file, "a", encoding="utf-8") as f:
        f.write('{"entry_index": 99, "event_id": "corrupt_partial')  # Incomplete JSON

    # Reload from disk: must not raise and should recover valid prefix
    recovered_trail = StructuredAuditTrail(persistence_path=log_file)
    assert recovered_trail.entry_count >= 1
    is_valid, _ = recovered_trail.verify_chain_integrity()
    assert is_valid is True


