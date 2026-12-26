"""Comprehensive End-to-End Integration Tests for Module M1 (Live News & Event Ingestion)."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import pytest

from research.contracts import ResearchDocument
from research.live.runtime import (
    LiveResearchCache,
    LiveResearchRuntime,
    create_live_research_runtime,
)
from research.normalization.normalizer import DocumentNormalizer
from research.providers.base import ResearchProvider
from research.storage.checkpoint import JsonCheckpointStore
from research.storage.deduplication import DocumentDeduplicator
from research.storage.jsonl import JsonlResearchStore
from workers.research_worker import ResearchWorker
from workers.sentiment_worker import SentimentWorker


class MockEquityNewsProvider(ResearchProvider):
    def __init__(self, source_id: str, documents: list[ResearchDocument] | None = None) -> None:
        self.source_id = source_id
        self.documents = list(documents or [])
        self.fetch_calls: list[dict] = []
        self.fail_on_fetch = False

    def fetch(self, *, symbols, start, end) -> tuple[ResearchDocument, ...]:
        self.fetch_calls.append({"symbols": tuple(symbols), "start": start, "end": end})
        if self.fail_on_fetch:
            raise RuntimeError(f"Connection timed out for provider {self.source_id}")

        results: list[ResearchDocument] = []
        for doc in self.documents:
            # Match symbol intersection and time window
            if any(s in symbols for s in doc.symbols) and start <= doc.published_at <= end:
                results.append(doc)
        return tuple(results)


def test_m1_end_to_end_pipeline_with_point_in_time_and_restart(tmp_path: Path):
    """Proves the full M1 data flow end to end with persistence, rehydration, and point-in-time causality."""
    storage_path = tmp_path / "research_documents.jsonl"
    checkpoint_path = tmp_path / "checkpoints.json"

    t_early = datetime(2026, 10, 12, 8, 0, tzinfo=timezone.utc)
    t_decision = datetime(2026, 10, 12, 9, 30, tzinfo=timezone.utc)
    t_late = datetime(2026, 10, 12, 10, 0, tzinfo=timezone.utc)
    t_future = datetime(2026, 10, 12, 11, 0, tzinfo=timezone.utc)

    norm = DocumentNormalizer()

    # 1. Early ITC document (available before decision)
    doc_itc = norm.normalize_record(
        source_id="news-itc",
        external_id="itc-101",
        title="<b>ITC announces quarterly dividend</b>",
        raw_content="<p>ITC Limited declared Rs 5 interim dividend per share.</p>",
        published_at=t_early,
        observed_at=t_early,
        symbols=("ITC",),
    )

    # 2. TCS document (published before decision, but observed/available after decision)
    doc_tcs_late = norm.normalize_record(
        source_id="news-tcs",
        external_id="tcs-202",
        title="TCS signs enterprise banking deal",
        raw_content="Tata Consultancy Services signs European banking expansion.",
        published_at=datetime(2026, 10, 12, 9, 0, tzinfo=timezone.utc),
        observed_at=t_late,
        available_at=t_late,
        symbols=("TCS",),
    )

    # 3. Future-dated document (causality guard must reject publication after observation)
    with pytest.raises(ValueError, match="causality violation"):
        norm.normalize_record(
            source_id="news-future",
            external_id="future-303",
            title="Future leak",
            raw_content="Future leak",
            published_at=t_future,
            observed_at=t_decision,
            symbols=("RELIANCE",),
        )

    # Setup 2 mock providers
    provider_itc = MockEquityNewsProvider("news-itc", [doc_itc])
    provider_tcs = MockEquityNewsProvider("news-tcs", [doc_tcs_late])

    # Construct LiveResearchRuntime using persistent storage
    runtime = create_live_research_runtime(
        symbols=("ITC", "TCS"),
        storage_path=storage_path,
        checkpoint_path=checkpoint_path,
        providers=(provider_itc, provider_tcs),
        clock=lambda: t_late,
    )

    # Refresh runtime once
    count = runtime.refresh_once()
    assert count == 2
    assert runtime.refresh_count == 1
    assert runtime.total_ingested == 2

    # Verify persistent storage wrote both documents
    store = JsonlResearchStore(storage_path)
    stored_docs = store.read()
    assert len(stored_docs) == 2

    # Verify checkpoints were updated for both providers
    cp_store = JsonCheckpointStore(checkpoint_path)
    cp_itc = cp_store.load("news-itc")
    cp_tcs = cp_store.load("news-tcs")
    assert cp_itc is not None and cp_itc.last_checkpoint_timestamp == t_early
    assert cp_tcs is not None and cp_tcs.last_checkpoint_timestamp == datetime(2026, 10, 12, 9, 0, tzinfo=timezone.utc)

    # --- Point-in-Time Causality Check at t_decision (09:30) ---
    # ITC doc was available at 08:00 (<= 09:30) -> MUST appear in snapshot
    itc_snapshot = runtime.cache.snapshot(symbol="ITC", as_of=t_decision)
    assert len(itc_snapshot) == 1
    assert itc_snapshot[0].external_id == "itc-101"

    # TCS doc was available at 10:00 (> 09:30) -> MUST BE EXCLUDED from 09:30 snapshot
    tcs_snapshot_at_decision = runtime.cache.snapshot(symbol="TCS", as_of=t_decision)
    assert len(tcs_snapshot_at_decision) == 0

    # TCS doc at 10:00 (>= 10:00) -> NOW becomes visible
    tcs_snapshot_at_10 = runtime.cache.snapshot(symbol="TCS", as_of=t_late)
    assert len(tcs_snapshot_at_10) == 1
    assert tcs_snapshot_at_10[0].external_id == "tcs-202"

    # --- Simulated Restart and Rehydration ---
    # Construct a completely new runtime pointing to the same storage paths
    restarted_runtime = create_live_research_runtime(
        symbols=("ITC", "TCS"),
        storage_path=storage_path,
        checkpoint_path=checkpoint_path,
        providers=(provider_itc, provider_tcs),
        clock=lambda: t_late,
    )
    # The cache rehydrates the 2 stored documents on init
    restarted_itc = restarted_runtime.cache.snapshot(symbol="ITC", as_of=t_late)
    assert len(restarted_itc) == 1
    assert restarted_itc[0].external_id == "itc-101"

    # --- Polling again: Checkpoint lookback avoids duplicate growth ---
    restarted_runtime.refresh_once()
    # Check that storage deduplication collapses any re-fetched duplicates
    deduped = store.deduplicated()
    assert len(deduped) == 2


def test_fault_isolation_across_multiple_providers(tmp_path: Path):
    """Proves that a single failing provider does not crash or block healthy providers."""
    storage_path = tmp_path / "research_documents.jsonl"
    checkpoint_path = tmp_path / "checkpoints.json"

    now = datetime(2026, 10, 12, 10, 0, tzinfo=timezone.utc)
    norm = DocumentNormalizer()

    valid_doc = norm.normalize_record(
        source_id="healthy-feed",
        external_id="h-1",
        title="HDFC Bank deposit growth",
        raw_content="HDFC Bank reports quarterly growth.",
        published_at=now - timedelta(minutes=10),
        observed_at=now,
        symbols=("HDFCBANK",),
    )

    healthy_p = MockEquityNewsProvider("healthy-feed", [valid_doc])
    failing_p = MockEquityNewsProvider("failing-feed")
    failing_p.fail_on_fetch = True

    runtime = create_live_research_runtime(
        symbols=("HDFCBANK",),
        storage_path=storage_path,
        checkpoint_path=checkpoint_path,
        providers=(healthy_p, failing_p),
        clock=lambda: now,
    )

    # Refresh should succeed for the healthy provider despite failure in failing_p
    count = runtime.refresh_once()
    assert count == 1

    # Healthy document was persisted
    store = JsonlResearchStore(storage_path)
    assert len(store.read()) == 1

    # Checkpoint store has healthy checkpoint and failed attempt
    cp_store = JsonCheckpointStore(checkpoint_path)
    assert cp_store.load("healthy-feed") is not None
    assert cp_store.load("failing-feed") is not None
    assert cp_store.load("failing-feed").consecutive_failures >= 1


def test_worker_contracts_with_normalized_documents():
    """Validates integration with ResearchWorker and SentimentWorker."""
    t0 = datetime(2026, 10, 12, 9, 0, tzinfo=timezone.utc)
    norm = DocumentNormalizer()

    doc = norm.normalize_record(
        source_id="test-wire",
        external_id="wire-1",
        title="Reliance announces solar manufacturing",
        raw_content="Reliance Industries expands green energy capacity.",
        published_at=t0,
        observed_at=t0,
        symbols=("RELIANCE",),
    )

    # 1. ResearchWorker integration
    r_worker = ResearchWorker()
    r_result = r_worker.execute({
        "symbol": "RELIANCE",
        "as_of": t0,
        "documents": (doc,),
    })
    assert r_result["success"] is True
    assert r_result["signal"] == "NO_SIGNAL"
    assert r_result["context"].symbol == "RELIANCE"
    assert len(r_result["context"].documents) == 1

    # 2. SentimentWorker integration with normalized documents
    s_worker = SentimentWorker()
    s_result = s_worker.execute({
        "documents": (doc,),
    })
    assert s_result["success"] is True
    assert s_result["signal"] == "NO_SIGNAL"
    assert s_result["sentiment"] == "UNAVAILABLE"
    assert s_result["document_count"] == 1
    assert s_result["ingestion_status"] == "NORMALIZED_INGESTED"
    assert "M1 ingestion layer" in s_result["reason"]


def test_publisher_integration_reflects_live_ingested_documents(tmp_path: Path):
    """Verifies that publish_live_review_snapshot helpers consume stored research point-in-time."""
    from scripts.publish_live_review_snapshot import (
        _get_live_research_evidence,
        _get_research_subsystem_health,
    )

    # Create dummy storage file with real document
    store_dir = Path(".stock_bot_runtime/research")
    store_dir.mkdir(parents=True, exist_ok=True)
    store_file = store_dir / "research_documents.jsonl"
    cp_file = store_dir / "checkpoints.json"

    now = datetime(2026, 10, 12, 11, 0, tzinfo=timezone.utc)
    norm = DocumentNormalizer()
    doc = norm.normalize_record(
        source_id="exchange-announcements",
        external_id="itc-bonus-1",
        title="ITC declares bonus debenture issue",
        raw_content="ITC details special corporate action.",
        published_at=now - timedelta(minutes=30),
        observed_at=now - timedelta(minutes=20),
        available_at=now - timedelta(minutes=20),
        symbols=("ITC",),
    )

    store = JsonlResearchStore(store_file)
    store.append(doc)

    # Point-in-time check at `now`: doc is available
    evidence = _get_live_research_evidence("ITC", now, "Fallback reason")
    assert len(evidence) >= 1
    assert any(e.get("external_id") == "itc-bonus-1" for e in evidence)
    assert any(e.get("is_live_evidence") is True for e in evidence)

    # Point-in-time check BEFORE availability: doc MUST NOT appear
    before_avail = now - timedelta(minutes=25)
    evidence_before = _get_live_research_evidence("ITC", before_avail, "Fallback reason")
    assert not any(e.get("external_id") == "itc-bonus-1" for e in evidence_before)

    # Subsystem health telemetry
    health_msg = _get_research_subsystem_health(now.isoformat())
    assert health_msg["subsystem"] == "RESEARCH"
    assert "level" in health_msg

