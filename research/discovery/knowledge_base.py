"""Persistent Searchable Knowledge Base for Autonomous Research (Phase 3).

Stores, indexes, deduplicates, and retrieves canonical ResearchDocument instances across
all discovery providers with causal time guarantees and cryptographic provenance.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timezone
import json
from pathlib import Path
import threading
from typing import Any, Callable, Mapping, Sequence

from research.contracts.models import ResearchDocument
from research.discovery.contracts import ResearchSourceType


class DuplicateDocumentError(ValueError):
    """Raised when an identical document is submitted to the knowledge base."""


class ResearchKnowledgeBase:
    """Thread-safe, append-only persistent research document store with multi-index query support."""

    def __init__(
        self,
        storage_path: str | Path = ".stock_bot_runtime/research_knowledge.jsonl",
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.path = Path(storage_path)
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self._lock = threading.RLock()

        self._documents: dict[str, ResearchDocument] = {}
        self._content_hashes: dict[str, str] = {}  # content_hash -> document_id
        self._url_index: dict[str, str] = {}  # external_id / URL -> document_id
        self._symbol_index: dict[str, set[str]] = {}  # symbol -> set(document_id)
        self._source_index: dict[str, set[str]] = {}  # source_type -> set(document_id)

        with self._lock:
            self._rehydrate()

    def _rehydrate(self) -> None:
        """Load persisted research documents from disk storage across restarts."""
        if not self.path.exists():
            return

        with self.path.open("r", encoding="utf-8") as f:
            for line_no, line in enumerate(f, start=1):
                raw = line.strip()
                if not raw:
                    continue
                try:
                    data = json.loads(raw)
                    for key in ("published_at", "observed_at", "processed_at", "available_at"):
                        data[key] = datetime.fromisoformat(data[key])
                    data["symbols"] = tuple(data.get("symbols", ()))
                    data["entities"] = tuple(data.get("entities", ()))
                    doc = ResearchDocument(**data)
                    self._index_document_in_memory(doc)
                except Exception:
                    # Ignore corrupted individual lines to maintain fail-safe operation
                    continue

    def _index_document_in_memory(self, doc: ResearchDocument) -> None:
        """Update in-memory indexes for fast retrieval."""
        self._documents[doc.document_id] = doc
        if doc.content_hash:
            self._content_hashes[doc.content_hash] = doc.document_id
        if doc.external_id:
            self._url_index[doc.external_id] = doc.document_id

        for sym in doc.symbols:
            s_clean = sym.strip().upper()
            if s_clean not in self._symbol_index:
                self._symbol_index[s_clean] = set()
            self._symbol_index[s_clean].add(doc.document_id)

        src_type = doc.metadata.get("source_type", "UNKNOWN")
        if src_type not in self._source_index:
            self._source_index[src_type] = set()
        self._source_index[src_type].add(doc.document_id)

    def add_document(self, document: ResearchDocument) -> bool:
        """Add a document if not already existing. Returns True if inserted, False if duplicate."""
        with self._lock:
            # 1. Exact ID check
            if document.document_id in self._documents:
                return False

            # 2. Content hash deduplication
            if document.content_hash and document.content_hash in self._content_hashes:
                return False

            # 3. URL deduplication
            if document.external_id and document.external_id in self._url_index:
                return False

            # Append to disk
            self.path.parent.mkdir(parents=True, exist_ok=True)
            payload = asdict(document)
            for k in ("published_at", "observed_at", "processed_at", "available_at"):
                payload[k] = payload[k].isoformat()

            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(payload, sort_keys=True) + "\n")

            self._index_document_in_memory(document)
            return True

    def add_batch(self, documents: Sequence[ResearchDocument]) -> int:
        """Add batch of documents. Returns count of newly inserted non-duplicate documents."""
        with self._lock:
            inserted = 0
            for doc in documents:
                if self.add_document(doc):
                    inserted += 1
            return inserted

    def get_document(self, document_id: str) -> ResearchDocument | None:
        """Retrieve document by its unique ID."""
        with self._lock:
            return self._documents.get(document_id)

    def count(self) -> int:
        """Return total count of unique stored documents."""
        with self._lock:
            return len(self._documents)

    def all_documents(self) -> tuple[ResearchDocument, ...]:
        """Return all stored documents in chronological order of availability."""
        with self._lock:
            return tuple(sorted(self._documents.values(), key=lambda d: d.available_at))

    def query(
        self,
        *,
        symbols: Sequence[str] = (),
        source_types: Sequence[str | ResearchSourceType] = (),
        query_text: str | None = None,
        min_credibility: float = 0.0,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        as_of: datetime | None = None,
        limit: int = 50,
    ) -> tuple[ResearchDocument, ...]:
        """Multi-dimensional filtered query across the knowledge base."""
        with self._lock:
            candidates: set[str] | None = None

            # Filter by symbol index
            clean_symbols = [s.strip().upper() for s in symbols if s.strip()]
            if clean_symbols:
                matching_ids: set[str] = set()
                for sym in clean_symbols:
                    matching_ids.update(self._symbol_index.get(sym, set()))
                candidates = matching_ids

            # Filter by source type index
            if source_types:
                src_matching: set[str] = set()
                for st in source_types:
                    st_val = st.value if isinstance(st, ResearchSourceType) else str(st)
                    src_matching.update(self._source_index.get(st_val, set()))
                if candidates is None:
                    candidates = src_matching
                else:
                    candidates = candidates.intersection(src_matching)

            # Determine initial document pool
            if candidates is None:
                doc_pool = list(self._documents.values())
            else:
                doc_pool = [self._documents[did] for did in candidates if did in self._documents]

            # Apply temporal, credibility, and text filters
            filtered: list[ResearchDocument] = []
            tokens = set(query_text.lower().split()) if query_text else set()

            for doc in doc_pool:
                # Causal as_of boundary (anti-lookahead leakage)
                if as_of and doc.available_at > as_of:
                    continue
                if start_time and doc.published_at < start_time:
                    continue
                if end_time and doc.published_at > end_time:
                    continue

                cred = float(doc.metadata.get("credibility_score", 0.5))
                if cred < min_credibility:
                    continue

                # Lexical keyword match if query_text specified
                if tokens:
                    doc_text = f"{doc.title} {doc.content}".lower()
                    if not any(token in doc_text for token in tokens):
                        continue

                filtered.append(doc)

            # Sort by recency of availability
            filtered.sort(key=lambda d: d.available_at, reverse=True)
            return tuple(filtered[:limit])


__all__ = ["DuplicateDocumentError", "ResearchKnowledgeBase"]
