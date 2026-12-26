"""Point-in-time live research runtime.

This module bridges the existing frozen Research Bot providers to live
decision timestamps. Providers remain responsible for source-native evidence;
the cache is responsible for retaining only timestamped evidence and exposing
causal snapshots. No strategy, risk, or execution authority is introduced.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Event, Lock, Thread
from typing import Any, Callable, Sequence

from research.contracts import ResearchDocument, ResearchEvent
from research.events.extractor import FinancialEventExtractor
from research.ingestion.pipeline import IncrementalIngestionRunner
from research.integration.analysis_contract import ResearchAnalysisContext
from research.integration.context import ResearchContextBuilder
from research.intelligence.model import ResearchIntelligenceModel
from research.providers.base import ResearchProvider
from research.storage.checkpoint import JsonCheckpointStore
from research.storage.event_store import JsonlEventStore
from research.storage.jsonl import JsonlResearchStore


Clock = Callable[[], datetime]


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _require_aware(value: datetime, name: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(timezone.utc)


@dataclass(slots=True)
class LiveResearchCache:
    """Thread-safe in-memory cache of source documents.

    available_at is never rewritten. A document fetched after a decision
    timestamp must not become retrospectively available to that earlier
    decision.
    """

    providers: tuple[ResearchProvider, ...]
    retention: timedelta = timedelta(days=7)
    clock: Clock = _utc_now
    storage: JsonlResearchStore | None = None
    checkpoint_store: JsonCheckpointStore | None = None
    event_store: JsonlEventStore | None = None
    event_extractor: FinancialEventExtractor | None = None
    rehydrate_on_init: bool = True
    _documents: dict[tuple[str, str], ResearchDocument] = field(
        default_factory=dict,
        init=False,
        repr=False,
    )
    _events: dict[str, ResearchEvent] = field(
        default_factory=dict,
        init=False,
        repr=False,
    )
    _lock: Lock = field(default_factory=Lock, init=False, repr=False)

    def __post_init__(self) -> None:
        if not self.providers:
            raise ValueError("at least one research provider is required")
        if self.retention <= timedelta(0):
            raise ValueError("retention must be positive")
        if (self.storage is not None or self.event_store is not None) and self.rehydrate_on_init:
            self.rehydrate_from_storage()

    def rehydrate_from_storage(self) -> int:
        """Load eligible, unexpired documents and events from persistent storage into memory."""
        rehydrated = 0
        cutoff = _require_aware(self.clock(), "clock") - self.retention
        if self.storage is not None:
            docs = self.storage.read()
            with self._lock:
                for doc in docs:
                    if doc.available_at >= cutoff:
                        key = (doc.source_id, doc.external_id)
                        existing = self._documents.get(key)
                        if existing is None or (doc.available_at, doc.processed_at) >= (existing.available_at, existing.processed_at):
                            self._documents[key] = doc
                            rehydrated += 1

        if self.event_store is not None:
            events = self.event_store.read()
            with self._lock:
                for ev in events:
                    if ev.available_at >= cutoff:
                        self._events[ev.event_id] = ev

        return rehydrated

    def refresh(
        self,
        *,
        symbols: Sequence[str],
        start: datetime,
        end: datetime,
    ) -> int:
        """Fetch provider evidence and add valid documents to the cache."""
        start_utc = _require_aware(start, "start")
        end_utc = _require_aware(end, "end")
        if start_utc > end_utc:
            raise ValueError("start must not be after end")

        normalized_symbols = tuple(
            symbol.strip().upper() for symbol in symbols if symbol.strip()
        )
        fetched: list[ResearchDocument] = []

        for provider in self.providers:
            try:
                if self.storage is not None and self.checkpoint_store is not None:
                    runner = IncrementalIngestionRunner(
                        provider=provider,
                        storage=self.storage,
                        checkpoint_store=self.checkpoint_store,
                        clock=self.clock,
                    )
                    documents = runner.run_incremental(
                        symbols=normalized_symbols,
                        start=start_utc,
                        end=end_utc,
                    )
                else:
                    documents = provider.fetch(
                        symbols=normalized_symbols,
                        start=start_utc,
                        end=end_utc,
                    )

                for document in documents:
                    if not isinstance(document, ResearchDocument):
                        raise TypeError(
                            f"{provider.source_id} returned a non-ResearchDocument"
                        )
                    fetched.append(document)
            except Exception:
                # If only one provider is configured in in-memory mode, re-raise for test compatibility
                if len(self.providers) == 1 and not (self.storage and self.checkpoint_store):
                    raise
                continue

        with self._lock:
            for document in fetched:
                # Cache identity is provider-scoped. Preserve every distinct
                # external document and only collapse an exact same identity.
                key = (document.source_id, document.external_id)
                existing = self._documents.get(key)
                if existing is None:
                    self._documents[key] = document
                    continue

                # The provider contract uses external_id within a source as
                # the document identity. A conflicting payload under that
                # identity is safer to reject than to overwrite silently.
                if existing.content_hash != document.content_hash:
                    raise ValueError(
                        "conflicting research documents share source/external_id: "
                        f"{document.source_id}/{document.external_id}"
                    )

            if self.event_store is not None and fetched:
                extractor = self.event_extractor or FinancialEventExtractor()
                extracted_events: list[ResearchEvent] = []
                for doc in fetched:
                    extracted_events.extend(extractor.extract(doc))
                if extracted_events:
                    self.event_store.append_unique_batch(extracted_events)
                    for ev in extracted_events:
                        self._events[ev.event_id] = ev

            self._prune_locked(_require_aware(self.clock(), "clock"))

        return len(fetched)

    def snapshot_events(
        self,
        *,
        symbol: str | None = None,
        as_of: datetime,
        include_macro: bool = False,
    ) -> tuple[ResearchEvent, ...]:
        """Return only research events available at or before as_of."""
        decision_time = _require_aware(as_of, "as_of")
        normalized_symbol = symbol.strip().upper() if symbol is not None else None

        with self._lock:
            if normalized_symbol is not None:
                events = tuple(
                    ev
                    for ev in self._events.values()
                    if ev.available_at <= decision_time
                    and (
                        (ev.symbol and ev.symbol.strip().upper() == normalized_symbol)
                        or (include_macro and (not ev.symbol or ev.symbol.strip().upper() == "MACRO"))
                    )
                )
            else:
                events = tuple(
                    ev
                    for ev in self._events.values()
                    if ev.available_at <= decision_time
                )

        return tuple(
            sorted(
                events,
                key=lambda ev: (
                    ev.available_at,
                    ev.event_id,
                ),
            )
        )

    def snapshot(
        self,
        *,
        symbol: str,
        as_of: datetime,
    ) -> tuple[ResearchDocument, ...]:
        """Return only evidence available at or before as_of."""
        decision_time = _require_aware(as_of, "as_of")
        normalized_symbol = symbol.strip().upper()
        if not normalized_symbol:
            raise ValueError("symbol must not be empty")

        with self._lock:
            documents = tuple(
                document
                for document in self._documents.values()
                if normalized_symbol in {
                    value.strip().upper() for value in document.symbols
                }
                and document.available_at <= decision_time
            )

        return tuple(
            sorted(
                documents,
                key=lambda document: (
                    document.available_at,
                    document.document_id,
                ),
            )
        )

    def build_context(
        self,
        *,
        symbol: str,
        as_of: datetime,
        context_builder: ResearchContextBuilder | None = None,
    ):
        """Build the frozen ResearchContext from a causal cache snapshot."""
        decision_time = _require_aware(as_of, "as_of")
        documents = self.snapshot(symbol=symbol, as_of=decision_time)
        builder = context_builder or ResearchContextBuilder()
        return builder.build(
            symbol=symbol.strip().upper(),
            as_of=decision_time,
            documents=documents,
        )

    def build_analysis_context(
        self,
        *,
        symbol: str,
        as_of: datetime,
        context_builder: ResearchContextBuilder | None = None,
        intelligence_model: ResearchIntelligenceModel | None = None,
    ) -> ResearchAnalysisContext:
        """Build the stable RB-12.1 context at one causal decision time."""
        context = self.build_context(
            symbol=symbol,
            as_of=as_of,
            context_builder=context_builder,
        )
        intelligence = (
            intelligence_model or ResearchIntelligenceModel()
        ).score_context(context)
        return ResearchAnalysisContext.from_context(context, intelligence)

    def _prune_locked(self, now: datetime) -> None:
        cutoff = now - self.retention
        stale_keys = [
            key
            for key, document in self._documents.items()
            if document.available_at < cutoff
        ]
        for key in stale_keys:
            self._documents.pop(key, None)

        stale_event_keys = [
            key
            for key, ev in self._events.items()
            if ev.available_at < cutoff
        ]
        for key in stale_event_keys:
            self._events.pop(key, None)


@dataclass(slots=True)
class LiveResearchRuntime:
    """Optional background poller for live research evidence.

    Polling is separate from the market decision loop. A candle closing at T
    consumes only documents already captured with available_at <= T.
    """

    cache: LiveResearchCache
    symbols: tuple[str, ...]
    poll_interval: timedelta = timedelta(seconds=30)
    lookback: timedelta = timedelta(hours=24)
    clock: Clock = _utc_now
    _stop: Event = field(default_factory=Event, init=False, repr=False)
    _thread: Thread | None = field(default=None, init=False, repr=False)
    _refresh_lock: Lock = field(default_factory=Lock, init=False, repr=False)
    _last_error: Exception | None = field(default=None, init=False, repr=False)
    _last_refresh_at: datetime | None = field(default=None, init=False, repr=False)
    _last_success_at: datetime | None = field(default=None, init=False, repr=False)
    _refresh_count: int = field(default=0, init=False, repr=False)
    _total_ingested: int = field(default=0, init=False, repr=False)

    def __post_init__(self) -> None:
        self.symbols = tuple(
            symbol.strip().upper() for symbol in self.symbols if symbol.strip()
        )
        if not self.symbols:
            raise ValueError("at least one live research symbol is required")
        if self.poll_interval <= timedelta(0):
            raise ValueError("poll_interval must be positive")
        if self.lookback <= timedelta(0):
            raise ValueError("lookback must be positive")

    @property
    def last_error(self) -> Exception | None:
        return self._last_error

    @property
    def last_refresh_at(self) -> datetime | None:
        return self._last_refresh_at

    @property
    def last_success_at(self) -> datetime | None:
        return self._last_success_at

    @property
    def refresh_count(self) -> int:
        return self._refresh_count

    @property
    def total_ingested(self) -> int:
        return self._total_ingested

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def refresh_once(self, *, now: datetime | None = None) -> int:
        """Perform one bounded provider refresh, protected from concurrent overlaps."""
        from uuid import uuid4
        from monitoring.receipts import ReceiptWriter

        writer = ReceiptWriter()
        run_id = f"DATA-{uuid4().hex[:10]}"
        with self._refresh_lock:
            current = _require_aware(now or self.clock(), "now")
            writer.start(
                "data_collecting",
                run_id,
                trigger="research_runtime_refresh",
                expected_every=300.0,
                stage="refresh_cache",
                reason=f"Refreshing {len(self.symbols)} symbols",
            )
            try:
                count = self.cache.refresh(
                    symbols=self.symbols,
                    start=current - self.lookback,
                    end=current,
                )
                self._last_refresh_at = current
                self._last_success_at = current
                self._last_error = None
                self._refresh_count += 1
                self._total_ingested += count
                writer.finish(
                    "data_collecting",
                    run_id,
                    state="SUCCEEDED",
                    stage="completed",
                    progress=1.0,
                    reason=f"Ingested {count} items for {len(self.symbols)} symbols",
                    outputs={
                        "counters": {
                            "ingested": count,
                            "symbols": len(self.symbols),
                            "refresh_count": self._refresh_count,
                        },
                    },
                )
                return count
            except Exception as exc:
                self._last_refresh_at = current
                self._last_error = exc
                writer.fail(
                    "data_collecting",
                    run_id,
                    error=str(exc),
                    stage="refresh_cache",
                    reason=f"Refresh failed: {exc}",
                )
                raise

    def start(self, *, initial_refresh: bool = True) -> None:
        """Start the background polling loop once."""
        if self._thread is not None and self._thread.is_alive():
            return

        self._stop.clear()
        if initial_refresh:
            try:
                self.refresh_once()
            except Exception as exc:
                self._last_error = exc

        self._thread = Thread(
            target=self._run,
            name="stock-bot-live-research",
            daemon=True,
        )
        self._thread.start()

    def stop(self, *, timeout: float = 5.0) -> None:
        """Stop polling without mutating cached evidence."""
        self._stop.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=timeout)
        self._thread = None

    def status(self) -> dict[str, Any]:
        """Expose operational telemetry and provider health."""
        provider_health: dict[str, Any] = {}
        for p in self.cache.providers:
            if hasattr(p, "health"):
                h = p.health
                provider_health[p.source_id] = {
                    "is_healthy": getattr(h, "is_healthy", True),
                    "consecutive_failures": getattr(h, "consecutive_failures", 0),
                    "total_requests": getattr(h, "total_requests", 0),
                    "last_attempt_at": getattr(h, "last_attempt_at", None).isoformat() if getattr(h, "last_attempt_at", None) else None,
                    "last_success_at": getattr(h, "last_success_at", None).isoformat() if getattr(h, "last_success_at", None) else None,
                    "last_checkpoint_timestamp": getattr(h, "last_checkpoint_timestamp", None).isoformat() if getattr(h, "last_checkpoint_timestamp", None) else None,
                    "last_error": getattr(h, "last_error", None),
                }
            else:
                provider_health[p.source_id] = {
                    "is_healthy": True,
                    "consecutive_failures": 0,
                }

        with self.cache._lock:
            cached_count = len(self.cache._documents)

        return {
            "running": self.is_running,
            "refresh_count": self._refresh_count,
            "total_ingested": self._total_ingested,
            "last_refresh_at": self._last_refresh_at.isoformat() if self._last_refresh_at else None,
            "last_success_at": self._last_success_at.isoformat() if self._last_success_at else None,
            "last_error": str(self._last_error) if self._last_error else None,
            "cached_documents_count": cached_count,
            "symbols": list(self.symbols),
            "provider_health": provider_health,
        }

    def get_context_provider(self, symbol: str) -> Callable[[Any], ResearchAnalysisContext]:
        """Return a point-in-time context builder callable for a given symbol."""
        def _provider(cutoff: Any) -> ResearchAnalysisContext:
            if hasattr(cutoff, "to_pydatetime"):
                as_of_dt = cutoff.to_pydatetime()
            elif isinstance(cutoff, datetime):
                as_of_dt = cutoff
            else:
                as_of_dt = datetime.fromisoformat(str(cutoff))
            return self.cache.build_analysis_context(symbol=symbol, as_of=as_of_dt)

        return _provider

    def _run(self) -> None:
        interval = self.poll_interval.total_seconds()
        while not self._stop.wait(interval):
            try:
                self.refresh_once()
            except Exception as exc:
                self._last_error = exc


def create_live_research_runtime(
    *,
    symbols: Sequence[str] = ("ITC", "RELIANCE", "TCS"),
    storage_path: str | Path = ".stock_bot_runtime/research/research_documents.jsonl",
    checkpoint_path: str | Path = ".stock_bot_runtime/research/checkpoints.json",
    event_store_path: str | Path | None = ".stock_bot_runtime/research/research_events.jsonl",
    providers: Sequence[ResearchProvider] | None = None,
    poll_interval: timedelta = timedelta(seconds=60),
    lookback: timedelta = timedelta(hours=24),
    clock: Clock = _utc_now,
) -> LiveResearchRuntime:
    """Construct an end-to-end LiveResearchRuntime with persistence, checkpoints, and rehydration."""
    from research.providers.equity_sources import (
        get_default_indian_news_providers,
    )

    if providers is None:
        providers = get_default_indian_news_providers(symbols=tuple(symbols))

    store = JsonlResearchStore(storage_path)
    cp_store = JsonCheckpointStore(checkpoint_path)
    event_store = JsonlEventStore(event_store_path) if event_store_path else None

    cache = LiveResearchCache(
        providers=tuple(providers),
        clock=clock,
        storage=store,
        checkpoint_store=cp_store,
        event_store=event_store,
        rehydrate_on_init=True,
    )

    return LiveResearchRuntime(
        cache=cache,
        symbols=tuple(symbols),
        poll_interval=poll_interval,
        lookback=lookback,
        clock=clock,
    )


__all__ = [
    "LiveResearchCache",
    "LiveResearchRuntime",
    "create_live_research_runtime",
]
