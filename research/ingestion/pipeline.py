"""RB-1/RB-2 and M1.5 incremental ingestion orchestration with restart-safe checkpointing."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Callable, Sequence

from research.contracts import ResearchDocument
from research.providers.base import ResearchProvider
from research.storage.checkpoint import JsonCheckpointStore, ProviderCheckpoint
from research.storage.jsonl import JsonlResearchStore
from research.validation.documents import validate_documents


class ResearchIngestionPipeline:
    """Basic ingestion pipeline preserving original RB-1/RB-2 contracts."""

    def __init__(self, provider: ResearchProvider) -> None:
        self.provider = provider

    def run(self, *, symbols: Sequence[str], start: datetime, end: datetime) -> tuple[ResearchDocument, ...]:
        documents = tuple(self.provider.fetch(symbols=symbols, start=start, end=end))
        validate_documents(documents)
        return documents


class IncrementalIngestionRunner:
    """M1.5 restart-safe, incremental polling runner with lookback overlap and write protection."""

    def __init__(
        self,
        *,
        provider: ResearchProvider,
        storage: JsonlResearchStore,
        checkpoint_store: JsonCheckpointStore,
        lookback_window: timedelta = timedelta(minutes=30),
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.provider = provider
        self.storage = storage
        self.checkpoint_store = checkpoint_store
        self.lookback_window = lookback_window
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def run_incremental(
        self,
        *,
        symbols: Sequence[str],
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> tuple[ResearchDocument, ...]:
        """Execute incremental fetch, persist to storage, and advance checkpoint only after write succeeds."""
        now = self.clock()
        source_id = self.provider.source_id

        # 1. Load existing checkpoint state
        checkpoint = self.checkpoint_store.load(source_id)

        # 2. Determine incremental time window
        if checkpoint and checkpoint.last_checkpoint_timestamp:
            effective_start = checkpoint.last_checkpoint_timestamp - self.lookback_window
            if start is not None and start > effective_start:
                effective_start = start
        else:
            effective_start = start or (now - timedelta(days=1))

        effective_end = end or now

        # Sync caching headers to provider if supported
        if checkpoint and hasattr(self.provider, "health"):
            if checkpoint.last_etag and not self.provider.health.last_etag:
                self.provider.health.last_etag = checkpoint.last_etag
            if checkpoint.last_modified and not self.provider.health.last_modified:
                self.provider.health.last_modified = checkpoint.last_modified

        # 3. Fetch from provider
        try:
            documents = tuple(
                self.provider.fetch(
                    symbols=symbols,
                    start=effective_start,
                    end=effective_end,
                )
            )
        except Exception:
            # On fetch failure, record failure in checkpoint without advancing timestamp
            if checkpoint is None:
                checkpoint = ProviderCheckpoint(source_id=source_id)
            checkpoint.consecutive_failures += 1
            checkpoint.last_attempt_at = now
            checkpoint.updated_at = now
            self.checkpoint_store.save(checkpoint)
            raise

        # 4. Validate documents
        validate_documents(documents)

        # 5. Persist to storage FIRST before advancing checkpoint
        if documents:
            self.storage.append_batch(documents)

        # 6. Advance checkpoint ONLY AFTER successful persistence
        new_max_ts = checkpoint.last_checkpoint_timestamp if checkpoint else None
        if documents:
            batch_max_ts = max(d.published_at for d in documents)
            if new_max_ts is None or batch_max_ts > new_max_ts:
                new_max_ts = batch_max_ts

        # Sync headers from provider telemetry
        last_etag = checkpoint.last_etag if checkpoint else None
        last_modified = checkpoint.last_modified if checkpoint else None
        if hasattr(self.provider, "health"):
            last_etag = self.provider.health.last_etag or last_etag
            last_modified = self.provider.health.last_modified or last_modified

        updated_checkpoint = ProviderCheckpoint(
            source_id=source_id,
            last_checkpoint_timestamp=new_max_ts,
            last_etag=last_etag,
            last_modified=last_modified,
            last_success_at=now,
            last_attempt_at=now,
            consecutive_failures=0,
            total_documents_ingested=(checkpoint.total_documents_ingested if checkpoint else 0) + len(documents),
            updated_at=now,
        )

        self.checkpoint_store.save(updated_checkpoint)
        return documents
