"""Unit tests for Jarvis memory data models and serialization."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import pytest

from jarvis.memory.models import MemoryCategory, MemoryRecord


def test_memory_record_validation():
    now = datetime.now(timezone.utc)

    # Valid creation
    record = MemoryRecord(
        memory_id="mem_1",
        category=MemoryCategory.USER_PREFERENCE,
        summary="User prefers 15m default timeframe",
        content={"default_timeframe": "15m"},
        created_at=now,
        updated_at=now,
        source="user_settings",
        user_approved=True,
    )
    assert record.memory_id == "mem_1"
    assert record.category == MemoryCategory.USER_PREFERENCE
    assert record.confidence == 1.0
    assert record.is_tombstoned is False

    # Empty memory_id fails
    with pytest.raises(ValueError, match="memory_id"):
        MemoryRecord(
            memory_id="",
            category=MemoryCategory.PROJECT_CONTEXT,
            summary="test",
            content={},
            created_at=now,
            updated_at=now,
            source="user",
        )

    # Naive timestamp fails
    with pytest.raises(ValueError, match="timezone-aware"):
        MemoryRecord(
            memory_id="mem_2",
            category=MemoryCategory.PROJECT_CONTEXT,
            summary="test",
            content={},
            created_at=datetime.now(),  # naive
            updated_at=now,
            source="user",
        )


def test_memory_record_expiration():
    now = datetime.now(timezone.utc)
    future = now + timedelta(hours=2)
    past = now - timedelta(hours=1)

    rec_no_exp = MemoryRecord(
        memory_id="m1",
        category=MemoryCategory.PROJECT_CONTEXT,
        summary="Test",
        content={},
        created_at=now,
        updated_at=now,
        source="user",
    )
    assert rec_no_exp.is_expired(now) is False

    rec_expired = MemoryRecord(
        memory_id="m2",
        category=MemoryCategory.SESSION_CONTEXT,
        summary="Expired session",
        content={},
        created_at=past - timedelta(hours=1),
        updated_at=past - timedelta(hours=1),
        source="user",
        expires_at=past,
    )
    assert rec_expired.is_expired(now) is True

    rec_valid = MemoryRecord(
        memory_id="m3",
        category=MemoryCategory.SESSION_CONTEXT,
        summary="Active session",
        content={},
        created_at=now,
        updated_at=now,
        source="user",
        expires_at=future,
    )
    assert rec_valid.is_expired(now) is False


def test_memory_record_serialization_roundtrip():
    now = datetime.now(timezone.utc)
    record = MemoryRecord(
        memory_id="mem_roundtrip",
        category=MemoryCategory.KNOWLEDGE_REFERENCE,
        summary="NIFTY constituent rule",
        content={"rule": "Top 50 companies by free-float market cap"},
        created_at=now,
        updated_at=now,
        source="nse_rulebook",
        provenance={"url": "https://nseindia.com/methodology"},
        tags=("nifty", "index", "rules"),
        user_approved=True,
        confidence=0.95,
    )

    data = record.as_dict()
    reconstructed = MemoryRecord.from_dict(data)

    assert reconstructed == record

