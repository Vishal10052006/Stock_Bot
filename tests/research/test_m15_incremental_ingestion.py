"""Tests for M1.5 Incremental Ingestion, Provider Checkpointing, and Deduplication."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import pytest

from research.contracts import ResearchDocument
from research.ingestion.pipeline import IncrementalIngestionRunner, ResearchIngestionPipeline
from research.normalization.normalizer import DocumentNormalizer
from research.providers.base import ResearchProvider
from research.providers.equity_news import EquityNewsRssProvider
from research.providers.http_client import HttpFetchClient, HttpResponse, Request
from research.storage.checkpoint import JsonCheckpointStore, ProviderCheckpoint
from research.storage.deduplication import DocumentDeduplicator
from research.storage.jsonl import JsonlResearchStore


class MockProvider(ResearchProvider):
    def __init__(self, source_id: str, batches: list[list[ResearchDocument]] | None = None) -> None:
        self.source_id = source_id
        self.batches = batches or []
        self.calls: list[dict] = []
        self.fail_on_call = False

    def fetch(self, *, symbols, start, end) -> tuple[ResearchDocument, ...]:
        self.calls.append({"symbols": symbols, "start": start, "end": end})
        if self.fail_on_call:
            raise RuntimeError("Provider connection lost")
        if self.batches:
            return tuple(self.batches.pop(0))
        return ()


def test_incremental_polling_and_overlapping_time_windows(tmp_path: Path):
    store_file = tmp_path / "feed.jsonl"
    cp_file = tmp_path / "checkpoints.json"

    store = JsonlResearchStore(store_file)
    cp_store = JsonCheckpointStore(cp_file)

    t0 = datetime(2026, 10, 12, 8, 0, tzinfo=timezone.utc)
    t1 = datetime(2026, 10, 12, 8, 30, tzinfo=timezone.utc)
    t2 = datetime(2026, 10, 12, 9, 0, tzinfo=timezone.utc)

    norm = DocumentNormalizer()
    doc1 = norm.normalize_record(
        source_id="news-feed",
        external_id="item-1",
        title="ITC dividend announcement",
        raw_content="ITC dividend declared.",
        published_at=t0,
        observed_at=t1,
        symbols=("ITC",),
    )
    doc2 = norm.normalize_record(
        source_id="news-feed",
        external_id="item-2",
        title="ITC earnings update",
        raw_content="ITC quarterly earnings surge.",
        published_at=t1,
        observed_at=t2,
        symbols=("ITC",),
    )

    provider = MockProvider("news-feed", batches=[[doc1], [doc2]])
    runner = IncrementalIngestionRunner(
        provider=provider,
        storage=store,
        checkpoint_store=cp_store,
        lookback_window=timedelta(minutes=15),
        clock=lambda: t2,
    )

    # 1. First run: fetches batch 1
    docs_run1 = runner.run_incremental(symbols=["ITC"], start=datetime(2026, 10, 12, 0, 0, tzinfo=timezone.utc))
    assert len(docs_run1) == 1
    cp1 = cp_store.load("news-feed")
    assert cp1 is not None
    assert cp1.last_checkpoint_timestamp == t0
    assert cp1.total_documents_ingested == 1

    # 2. Second run: incremental fetch overlaps by 15 mins (t0 - 15m)
    docs_run2 = runner.run_incremental(symbols=["ITC"])
    assert len(docs_run2) == 1
    # Check that provider fetch start used checkpoint - 15 mins lookback
    assert provider.calls[1]["start"] == t0 - timedelta(minutes=15)
    cp2 = cp_store.load("news-feed")
    assert cp2 is not None
    assert cp2.last_checkpoint_timestamp == t1
    assert cp2.total_documents_ingested == 2


def test_late_arriving_and_out_of_order_articles(tmp_path: Path):
    store_file = tmp_path / "feed.jsonl"
    cp_file = tmp_path / "checkpoints.json"

    store = JsonlResearchStore(store_file)
    cp_store = JsonCheckpointStore(cp_file)

    t0 = datetime(2026, 10, 12, 7, 0, tzinfo=timezone.utc)
    t1 = datetime(2026, 10, 12, 8, 0, tzinfo=timezone.utc)
    t_late = datetime(2026, 10, 12, 7, 30, tzinfo=timezone.utc)
    now = datetime(2026, 10, 12, 9, 0, tzinfo=timezone.utc)

    norm = DocumentNormalizer()
    doc_newer = norm.normalize_record(
        source_id="wire",
        external_id="item-new",
        title="Newer story",
        raw_content="Published at 8:00.",
        published_at=t1,
        observed_at=now,
        symbols=("TCS",),
    )
    doc_late = norm.normalize_record(
        source_id="wire",
        external_id="item-late",
        title="Late arriving story",
        raw_content="Published earlier at 7:30 but indexed late.",
        published_at=t_late,
        observed_at=now,
        symbols=("TCS",),
    )

    # First batch has the newer item
    provider = MockProvider("wire", batches=[[doc_newer], [doc_late]])
    runner = IncrementalIngestionRunner(
        provider=provider,
        storage=store,
        checkpoint_store=cp_store,
        lookback_window=timedelta(hours=1),
        clock=lambda: now,
    )

    runner.run_incremental(symbols=["TCS"], start=t0)
    # Checkpoint is advanced to t1 (8:00)
    assert cp_store.load("wire").last_checkpoint_timestamp == t1

    # Second poll with 1 hour lookback covers 7:00 to 9:00, successfully picking up late item (7:30)
    runner.run_incremental(symbols=["TCS"])
    # Both documents are saved in storage
    all_docs = store.read()
    assert len(all_docs) == 2
    # Checkpoint doesn't regress: remains at t1 (max between t1 and t_late)
    assert cp_store.load("wire").last_checkpoint_timestamp == t1


def test_failed_writes_prevent_checkpoint_advancement(tmp_path: Path):
    store_file = tmp_path / "feed.jsonl"
    cp_file = tmp_path / "checkpoints.json"

    store = JsonlResearchStore(store_file)
    cp_store = JsonCheckpointStore(cp_file)

    now = datetime(2026, 10, 12, 9, 0, tzinfo=timezone.utc)
    norm = DocumentNormalizer()
    doc = norm.normalize_record(
        source_id="flaky-source",
        external_id="doc-1",
        title="Test item",
        raw_content="Content",
        published_at=now,
        observed_at=now,
        symbols=("ITC",),
    )

    provider = MockProvider("flaky-source", batches=[[doc]])
    runner = IncrementalIngestionRunner(
        provider=provider,
        storage=store,
        checkpoint_store=cp_store,
    )

    # Simulate disk failure on append_batch
    def broken_append(docs):
        raise OSError("Disk write failed: No space left on device")

    store.append_batch = broken_append

    with pytest.raises(OSError, match="Disk write failed"):
        runner.run_incremental(symbols=["ITC"], start=now)

    # The checkpoint MUST NOT have advanced
    cp = cp_store.load("flaky-source")
    assert cp is None or cp.last_checkpoint_timestamp is None


def test_corrupted_or_missing_checkpoint_file_recovery(tmp_path: Path):
    cp_file = tmp_path / "checkpoints.json"
    cp_store = JsonCheckpointStore(cp_file)

    # 1. Missing file returns empty dict/None
    assert cp_store.load("missing-src") is None
    assert cp_store.load_all() == {}

    # 2. Corrupted file (invalid JSON syntax) recovers safely with warning and empty state
    cp_file.write_text("{invalid json string...", encoding="utf-8")
    assert cp_store.load_all() == {}
    assert cp_store.load("corrupt-src") is None

    # 3. Saving after corruption cleanly rewrites valid checkpoint
    now = datetime(2026, 10, 12, 9, 0, tzinfo=timezone.utc)
    new_cp = ProviderCheckpoint(source_id="clean-src", last_checkpoint_timestamp=now)
    cp_store.save(new_cp)
    loaded = cp_store.load("clean-src")
    assert loaded is not None
    assert loaded.last_checkpoint_timestamp == now


def test_duplicate_documents_across_repeated_polls_and_restarts(tmp_path: Path):
    store_file = tmp_path / "feed.jsonl"
    store = JsonlResearchStore(store_file)

    now = datetime(2026, 10, 12, 10, 0, tzinfo=timezone.utc)
    norm = DocumentNormalizer()
    doc = norm.normalize_record(
        source_id="rss-source",
        external_id="item-abc",
        title="ITC dividend",
        raw_content="ITC announces Rs 5 dividend.",
        published_at=now,
        observed_at=now,
        symbols=("ITC",),
    )

    # Append 3 times across overlapping polling cycles
    store.append(doc)
    store.append(doc)
    store.append(doc)

    assert len(store.read()) == 3
    # Deduplication collapses to exactly 1 record
    deduped = store.deduplicated()
    assert len(deduped) == 1
    assert deduped[0].external_id == "item-abc"


def test_syndicated_content_across_multiple_sources():
    now1 = datetime(2026, 10, 12, 8, 0, tzinfo=timezone.utc)
    now2 = datetime(2026, 10, 12, 8, 15, tzinfo=timezone.utc)
    norm = DocumentNormalizer()

    # Identical content syndicated across Source A and Source B
    content = "Reserve Bank of India keeps repo rate unchanged at 6.5 percent."
    doc_a = norm.normalize_record(
        source_id="source-ani",
        external_id="ani-100",
        title="RBI keeps repo rate unchanged",
        raw_content=content,
        published_at=now1,
        observed_at=now1,
    )
    doc_b = norm.normalize_record(
        source_id="source-reuters",
        external_id="reuters-200",
        title="RBI keeps repo rate unchanged",
        raw_content=content,
        published_at=now2,
        observed_at=now2,
    )

    assert doc_a.content_hash == doc_b.content_hash
    assert doc_a.document_id != doc_b.document_id

    # Syndicated deduplication retains primary (earliest published) source
    clustered = DocumentDeduplicator.deduplicate_syndicated([doc_b, doc_a])
    assert len(clustered) == 1
    assert clustered[0].source_id == "source-ani"
    assert clustered[0].published_at == now1


def test_updated_articles_and_changed_content_hashes():
    t0 = datetime(2026, 10, 12, 8, 0, tzinfo=timezone.utc)
    t1 = datetime(2026, 10, 12, 8, 30, tzinfo=timezone.utc)
    norm = DocumentNormalizer()

    # Initial draft
    v1 = norm.normalize_record(
        source_id="live-feed",
        external_id="article-99",
        title="ITC board meets today",
        raw_content="ITC board meeting in progress.",
        published_at=t0,
        observed_at=t0,
        available_at=t0,
        symbols=("ITC",),
    )
    # Updated version with results
    v2 = norm.normalize_record(
        source_id="live-feed",
        external_id="article-99",
        title="ITC board meets today",
        raw_content="ITC board declares Rs 5 dividend after meeting concludes.",
        published_at=t0,
        observed_at=t1,
        available_at=t1,
        symbols=("ITC",),
    )

    assert v1.document_id == v2.document_id
    assert v1.content_hash != v2.content_hash

    # Deduplication selects v2 (latest available_at)
    deduped = DocumentDeduplicator.deduplicate_by_id([v1, v2])
    assert len(deduped) == 1
    assert "Rs 5 dividend" in deduped[0].content


def test_provider_failure_telemetry_and_checkpoint_preservation(tmp_path: Path):
    store = JsonlResearchStore(tmp_path / "feed.jsonl")
    cp_store = JsonCheckpointStore(tmp_path / "checkpoints.json")

    now = datetime(2026, 10, 12, 10, 0, tzinfo=timezone.utc)
    provider = MockProvider("failing-feed")
    provider.fail_on_call = True

    runner = IncrementalIngestionRunner(
        provider=provider,
        storage=store,
        checkpoint_store=cp_store,
        clock=lambda: now,
    )

    with pytest.raises(RuntimeError, match="Provider connection lost"):
        runner.run_incremental(symbols=["ITC"])

    # Failure telemetry is recorded without advancing checkpoint timestamp
    cp = cp_store.load("failing-feed")
    assert cp is not None
    assert cp.consecutive_failures == 1
    assert cp.last_checkpoint_timestamp is None
    assert cp.last_attempt_at == now


def test_deterministic_behavior_across_provider_ordering():
    norm = DocumentNormalizer()
    t = datetime(2026, 10, 12, 9, 0, tzinfo=timezone.utc)

    d1 = norm.normalize_record(source_id="s1", external_id="x1", title="A", raw_content="A", published_at=t, observed_at=t)
    d2 = norm.normalize_record(source_id="s2", external_id="x2", title="B", raw_content="B", published_at=t, observed_at=t)
    d3 = norm.normalize_record(source_id="s3", external_id="x3", title="C", raw_content="C", published_at=t, observed_at=t)

    order1 = DocumentDeduplicator.deduplicate_by_id([d1, d2, d3])
    order2 = DocumentDeduplicator.deduplicate_by_id([d3, d1, d2])
    order3 = DocumentDeduplicator.deduplicate_by_id([d2, d3, d1])

    assert order1 == order2 == order3

