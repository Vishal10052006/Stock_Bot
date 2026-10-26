"""Unit tests for Jarvis PermissionManager and autonomy enforcement."""

from __future__ import annotations

import pytest

from jarvis.core.audit import AuditEventType, AuditLog
from jarvis.core.permissions import (
    AutonomyLevel,
    PermissionDecision,
    PermissionDeniedError,
    PermissionManager,
    PermissionRequest,
    PermissionStatus,
    PermissionTier,
    SecurityViolationError,
)


def test_permission_request_validation():
    with pytest.raises(ValueError, match="request_id"):
        PermissionRequest(request_id="", tool_name="status", tier=PermissionTier.READ_ONLY_OBSERVATION)

    with pytest.raises(ValueError, match="tool_name"):
        PermissionRequest(request_id="req1", tool_name="", tier=PermissionTier.READ_ONLY_OBSERVATION)


def test_broker_order_patterns_are_strictly_forbidden():
    audit = AuditLog()
    pm = PermissionManager(audit_log=audit)

    prohibited_names = [
        "place_order",
        "submit_order",
        "modify_order",
        "cancel_order",
        "close_position",
        "broker_trade",
        "live_trade",
        "execute_real_trade",
        "override_safety",
        "bypass_risk",
    ]

    for name in prohibited_names:
        req = PermissionRequest(
            request_id=f"test_{name}",
            tool_name=name,
            tier=PermissionTier.FORBIDDEN,
        )
        decision = pm.evaluate(req)
        assert decision.status == PermissionStatus.VIOLATION
        assert not decision.granted
        assert decision.required_tier == PermissionTier.FORBIDDEN

        # Enforce must raise SecurityViolationError
        with pytest.raises(SecurityViolationError):
            pm.enforce(req)

    # Verify violations are audited (evaluate + enforce each record the violation)
    violations = audit.get_entries(event_type=AuditEventType.SECURITY_VIOLATION)
    assert len(violations) == 2 * len(prohibited_names)


def test_prohibited_parameters_are_strictly_blocked():
    audit = AuditLog()
    pm = PermissionManager(audit_log=audit)

    req = PermissionRequest(
        request_id="param_test_1",
        tool_name="harmless_name",
        tier=PermissionTier.READ_ONLY_OBSERVATION,
        parameters={"bypass_risk": True},
    )
    decision = pm.evaluate(req)
    assert decision.status == PermissionStatus.VIOLATION
    assert not decision.granted

    with pytest.raises(SecurityViolationError):
        pm.enforce(req)


def test_autonomy_level_restrictions():
    audit = AuditLog()
    pm = PermissionManager(autonomy_level=AutonomyLevel.READ_ONLY, audit_log=audit)

    # Read-only observation allowed
    req_obs = PermissionRequest(
        request_id="req_obs",
        tool_name="market_status",
        tier=PermissionTier.READ_ONLY_OBSERVATION,
    )
    assert pm.evaluate(req_obs).granted is True

    # Strategy simulation denied under READ_ONLY autonomy
    req_sim = PermissionRequest(
        request_id="req_sim",
        tool_name="run_backtest",
        tier=PermissionTier.STRATEGY_SIMULATION,
    )
    decision_sim = pm.evaluate(req_sim)
    assert decision_sim.status == PermissionStatus.DENIED
    assert decision_sim.granted is False

    with pytest.raises(PermissionDeniedError):
        pm.enforce(req_sim)

    # Upgrade autonomy to ASSISTED
    pm.set_autonomy_level(AutonomyLevel.ASSISTED)
    assert pm.evaluate(req_sim).granted is True


def test_human_confirmation_requirement_and_token_consumption():
    audit = AuditLog()
    pm = PermissionManager(autonomy_level=AutonomyLevel.ASSISTED, audit_log=audit)

    req_privileged = PermissionRequest(
        request_id="req_priv",
        tool_name="update_config",
        tier=PermissionTier.HUMAN_CONFIRMATION_REQUIRED,
    )

    # 1. No token -> NEEDS_CONFIRMATION
    dec1 = pm.evaluate(req_privileged)
    assert dec1.status == PermissionStatus.NEEDS_CONFIRMATION
    assert dec1.granted is False

    # 2. Invalid token -> NEEDS_CONFIRMATION
    req_invalid_tok = PermissionRequest(
        request_id="req_priv_2",
        tool_name="update_config",
        tier=PermissionTier.HUMAN_CONFIRMATION_REQUIRED,
        user_approval_token="bad_token",
    )
    dec2 = pm.evaluate(req_invalid_tok)
    assert dec2.status == PermissionStatus.NEEDS_CONFIRMATION

    # 3. Register valid token -> GRANTED and token is consumed
    token = "CONFIRM-SECRET-7788"
    pm.register_approval_token(token)

    req_valid_tok = PermissionRequest(
        request_id="req_priv_3",
        tool_name="update_config",
        tier=PermissionTier.HUMAN_CONFIRMATION_REQUIRED,
        user_approval_token=token,
    )
    dec3 = pm.evaluate(req_valid_tok)
    assert dec3.status == PermissionStatus.GRANTED
    assert dec3.granted is True

    # 4. Token cannot be reused (one-time consumption)
    dec4 = pm.evaluate(req_valid_tok)
    assert dec4.status == PermissionStatus.NEEDS_CONFIRMATION
