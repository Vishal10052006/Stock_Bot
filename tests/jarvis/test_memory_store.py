"""Unit tests for Jarvis durable MemoryStore (SQLite persistence and transactions)."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import tempfile
import pytest

from jarvis.memory.models import MemoryCategory, MemoryRecord
from jarvis.memory.store import MemoryStore


def create_test_record(memory_id: str, summary: str = "Test") -> MemoryRecord:
    now = datetime.now(timezone.utc)
    return MemoryRecord(
        memory_id=memory_id,
        category=MemoryCategory.PROJECT_CONTEXT,
        summary=summary,
        content={"key": "value"},
        created_at=now,
        updated_at=now,
        source="unit_test",
        user_approved=True,
    )


def test_in_memory_store_crud():
    store = MemoryStore(":memory:")
    assert store.count() == 0

    # Save
    rec = create_test_record("mem_1", "Architecture decision")
    store.save(rec)
    assert store.count() == 1

    # Get
    fetched = store.get("mem_1")
    assert fetched is not None
    assert fetched.summary == "Architecture decision"

    # Soft delete (tombstone)
    store.delete("mem_1", hard=False)
    assert store.count(include_tombstoned=False) == 0
    assert store.count(include_tombstoned=True) == 1
    tombstoned = store.get("mem_1")
    assert tombstoned is not None
    assert tombstoned.is_tombstoned is True

    # Hard delete
    store.delete("mem_1", hard=True)
    assert store.count(include_tombstoned=True) == 0
    assert store.get("mem_1") is None


def test_persistence_across_store_reinitialization():
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "jarvis_memory.db"

        # 1. Initialize store and save record
        store1 = MemoryStore(db_path)
        rec = create_test_record("persist_1", "Survives restart")
        store1.save(rec)

        # 2. Reinitialize store from the same SQLite file
        store2 = MemoryStore(db_path)
        assert store2.count() == 1
        fetched = store2.get("persist_1")
        assert fetched is not None
        assert fetched.summary == "Survives restart"


def test_store_health_check():
    store = MemoryStore(":memory:")
    health = store.health_check()
    assert health["status"] == "HEALTHY"
    assert health["backend"] == "SQLITE"
    assert health["active_records"] == 0


def test_store_get_category_counts():
    store = MemoryStore(":memory:")
    assert store.get_category_counts() == {}

    rec1 = create_test_record("m1", "Proj 1")
    store.save(rec1)
    now = datetime.now(timezone.utc)
    rec2 = MemoryRecord(
        memory_id="m2",
        category=MemoryCategory.USER_PREFERENCE,
        summary="Risk pref",
        content={"limit": 1.0},
        created_at=now,
        updated_at=now,
        source="unit_test",
        user_approved=True,
    )
    store.save(rec2)

    counts = store.get_category_counts()
    assert counts.get("PROJECT_CONTEXT") == 1
    assert counts.get("USER_PREFERENCE") == 1

    # After tombstone, non-tombstoned count excludes it
    store.delete("m1", hard=False)
    counts_active = store.get_category_counts(include_tombstoned=False)
    assert "PROJECT_CONTEXT" not in counts_active or counts_active["PROJECT_CONTEXT"] == 0
    assert counts_active.get("USER_PREFERENCE") == 1

    counts_all = store.get_category_counts(include_tombstoned=True)
    assert counts_all.get("PROJECT_CONTEXT") == 1

