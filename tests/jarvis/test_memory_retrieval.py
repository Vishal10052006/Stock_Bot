"""Unit tests for Jarvis bounded, deterministic memory retrieval."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import pytest

from jarvis.memory.models import MemoryCategory, MemoryRecord
from jarvis.memory.retrieval import MemoryQuery, MemoryRetriever
from jarvis.memory.store import MemoryStore


@pytest.fixture
def populated_retriever():
    store = MemoryStore(":memory:")
    now = datetime.now(timezone.utc)

    # 1. Active preference
    store.save(
        MemoryRecord(
            memory_id="pref_1",
            category=MemoryCategory.USER_PREFERENCE,
            summary="Default stock watchlist",
            content={"symbols": ["RELIANCE", "TCS", "INFY"]},
            created_at=now - timedelta(hours=2),
            updated_at=now - timedelta(hours=2),
            source="user",
            tags=("watchlist", "nifty"),
            user_approved=True,
        )
    )

    # 2. Project context
    store.save(
        MemoryRecord(
            memory_id="proj_1",
            category=MemoryCategory.PROJECT_CONTEXT,
            summary="Architecture: Risk Engine has veto authority",
            content={"gate": "deterministic_risk_veto"},
            created_at=now - timedelta(hours=1),
            updated_at=now - timedelta(hours=1),
            source="architecture_docs",
            tags=("architecture", "risk"),
            user_approved=True,
        )
    )

    # 3. Expired session context
    store.save(
        MemoryRecord(
            memory_id="sess_expired",
            category=MemoryCategory.SESSION_CONTEXT,
            summary="Temporary session query",
            content={"last_seen": "INFY"},
            created_at=now - timedelta(hours=5),
            updated_at=now - timedelta(hours=5),
            source="session",
            expires_at=now - timedelta(hours=1),
        )
    )

    # 4. Tombstoned record
    store.save(
        MemoryRecord(
            memory_id="tomb_1",
            category=MemoryCategory.TASK_HISTORY,
            summary="Deleted task history",
            content={},
            created_at=now,
            updated_at=now,
            source="task_runner",
            is_tombstoned=True,
        )
    )

    return MemoryRetriever(store)


def test_retrieval_excludes_expired_and_tombstoned_by_default(populated_retriever):
    retriever = populated_retriever
    query = MemoryQuery()

    results = retriever.retrieve(query)
    ids = [r.memory_id for r in results]

    assert "pref_1" in ids
    assert "proj_1" in ids
    assert "sess_expired" not in ids
    assert "tomb_1" not in ids


def test_retrieval_filters_by_category_and_tags(populated_retriever):
    retriever = populated_retriever

    # Filter by category
    query_cat = MemoryQuery(categories=(MemoryCategory.USER_PREFERENCE,))
    res_cat = retriever.retrieve(query_cat)
    assert len(res_cat) == 1
    assert res_cat[0].memory_id == "pref_1"

    # Filter by tags
    query_tags = MemoryQuery(tags=("risk",))
    res_tags = retriever.retrieve(query_tags)
    assert len(res_tags) == 1
    assert res_tags[0].memory_id == "proj_1"


def test_retrieval_keyword_filtering(populated_retriever):
    retriever = populated_retriever

    # Keyword in summary
    res_kw1 = retriever.retrieve(MemoryQuery(keyword="veto"))
    assert len(res_kw1) == 1
    assert res_kw1[0].memory_id == "proj_1"

    # Keyword in JSON content
    res_kw2 = retriever.retrieve(MemoryQuery(keyword="RELIANCE"))
    assert len(res_kw2) == 1
    assert res_kw2[0].memory_id == "pref_1"

    # Non-existent keyword
    res_none = retriever.retrieve(MemoryQuery(keyword="non_existent_text"))
    assert len(res_none) == 0


def test_retrieval_enforces_limit_bounds(populated_retriever):
    retriever = populated_retriever

    with pytest.raises(ValueError, match="limit cannot exceed 100"):
        MemoryQuery(limit=101)

    with pytest.raises(ValueError, match="limit must be positive"):
        MemoryQuery(limit=0)

