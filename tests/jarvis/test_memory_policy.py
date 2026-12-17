"""Unit tests for Jarvis MemoryPolicy privacy, credential scrub, and consent rules."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import pytest

from jarvis.memory.models import MemoryCategory, MemoryRecord
from jarvis.memory.policy import MemoryPolicy, MemoryPolicyViolationError


def test_user_preference_requires_explicit_user_approval():
    now = datetime.now(timezone.utc)

    # Unapproved preference fails
    unapproved = MemoryRecord(
        memory_id="pref_unapproved",
        category=MemoryCategory.USER_PREFERENCE,
        summary="User preferred layout",
        content={"dark_mode": True},
        created_at=now,
        updated_at=now,
        source="inference",
        user_approved=False,
    )
    with pytest.raises(MemoryPolicyViolationError, match="require explicit user approval"):
        MemoryPolicy.validate_for_storage(unapproved)

    # Approved preference passes
    approved = MemoryRecord(
        memory_id="pref_approved",
        category=MemoryCategory.USER_PREFERENCE,
        summary="User preferred layout",
        content={"dark_mode": True},
        created_at=now,
        updated_at=now,
        source="user_settings",
        user_approved=True,
    )
    MemoryPolicy.validate_for_storage(approved)


def test_secret_and_credential_detection_in_summary_and_payload():
    now = datetime.now(timezone.utc)

    # 1. Secret in summary
    with pytest.raises(MemoryPolicyViolationError, match="credential or secret keywords"):
        MemoryPolicy.validate_for_storage(
            MemoryRecord(
                memory_id="m_secret_sum",
                category=MemoryCategory.PROJECT_CONTEXT,
                summary="The api_key for the broker is XYZ",
                content={},
                created_at=now,
                updated_at=now,
                source="user",
            )
        )

    # 2. Secret in content keys
    with pytest.raises(MemoryPolicyViolationError, match="secret or credential pattern"):
        MemoryPolicy.validate_for_storage(
            MemoryRecord(
                memory_id="m_secret_key",
                category=MemoryCategory.PROJECT_CONTEXT,
                summary="Configuration",
                content={"auth_token": "secret123"},
                created_at=now,
                updated_at=now,
                source="user",
            )
        )


def test_session_context_ttl_constraints():
    now = datetime.now(timezone.utc)

    # Session context without expiry fails
    with pytest.raises(MemoryPolicyViolationError, match="must define an explicit expires_at"):
        MemoryPolicy.validate_for_storage(
            MemoryRecord(
                memory_id="sess_no_exp",
                category=MemoryCategory.SESSION_CONTEXT,
                summary="Current conversation intent",
                content={"last_query": "NIFTY"},
                created_at=now,
                updated_at=now,
                source="chat",
                expires_at=None,
            )
        )

    # Session context exceeding max TTL (24h) fails
    with pytest.raises(MemoryPolicyViolationError, match="exceeds maximum TTL"):
        MemoryPolicy.validate_for_storage(
            MemoryRecord(
                memory_id="sess_excessive_ttl",
                category=MemoryCategory.SESSION_CONTEXT,
                summary="Current conversation intent",
                content={"last_query": "NIFTY"},
                created_at=now,
                updated_at=now,
                source="chat",
                expires_at=now + timedelta(days=5),
            )
        )


def test_content_sanitizer_redacts_credentials():
    dirty_content = {
        "user_name": "Vishal",
        "api_key": "live_secret_key_12345",
        "nested": {
            "password": "super_secret_pw",
            "normal_value": 42,
        },
    }

    clean = MemoryPolicy.sanitize_content(dirty_content)
    assert clean["user_name"] == "Vishal"
    assert clean["api_key"] == "[REDACTED]"
    assert clean["nested"]["password"] == "[REDACTED]"
    assert clean["nested"]["normal_value"] == 42

