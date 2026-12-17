"""Deterministic deduplication and syndication clustering for research documents."""
from __future__ import annotations

from collections import defaultdict
from typing import Sequence

from research.contracts import ResearchDocument


class DocumentDeduplicator:
    """Deterministic deduplication preserving causality, provenance, and latest updates."""

    @staticmethod
    def deduplicate_by_id(documents: Sequence[ResearchDocument]) -> tuple[ResearchDocument, ...]:
        """Deduplicate by document_id, resolving content updates to the latest available record."""
        latest_by_id: dict[str, ResearchDocument] = {}
        for doc in documents:
            doc_id = doc.document_id
            existing = latest_by_id.get(doc_id)
            if existing is None:
                latest_by_id[doc_id] = doc
            else:
                # If document was updated, select the record with latest available_at/processed_at
                if (doc.available_at, doc.processed_at) >= (existing.available_at, existing.processed_at):
                    latest_by_id[doc_id] = doc

        return tuple(
            sorted(
                latest_by_id.values(),
                key=lambda d: (d.available_at, d.document_id),
            )
        )

    @staticmethod
    def deduplicate_syndicated(documents: Sequence[ResearchDocument]) -> tuple[ResearchDocument, ...]:
        """Cluster syndicated stories sharing identical content_hash across different sources.

        Selects the earliest published source record to preserve primary provenance,
        while breaking ties deterministically by document_id.
        """
        # First ensure unique by ID
        unique_docs = DocumentDeduplicator.deduplicate_by_id(documents)

        # Group by content_hash
        groups: dict[str, list[ResearchDocument]] = defaultdict(list)
        for doc in unique_docs:
            h = doc.content_hash or doc.document_id
            groups[h].append(doc)

        canonical_records: list[ResearchDocument] = []
        for content_hash, cluster in groups.items():
            if len(cluster) == 1:
                canonical_records.append(cluster[0])
            else:
                # Pick the earliest published record (primary source); tie-break by document_id
                primary = min(cluster, key=lambda d: (d.published_at, d.available_at, d.document_id))
                canonical_records.append(primary)

        return tuple(
            sorted(
                canonical_records,
                key=lambda d: (d.available_at, d.document_id),
            )
        )

    @staticmethod
    def detect_conflicts(
        documents: Sequence[ResearchDocument],
    ) -> tuple[tuple[ResearchDocument, ResearchDocument], ...]:
        """Identify documents sharing the same (source_id, external_id) with conflicting content hashes."""
        by_key: dict[tuple[str, str], ResearchDocument] = {}
        conflicts: list[tuple[ResearchDocument, ResearchDocument]] = []
        for doc in documents:
            key = (doc.source_id, doc.external_id)
            existing = by_key.get(key)
            if existing is None:
                by_key[key] = doc
            elif existing.content_hash != doc.content_hash:
                conflicts.append((existing, doc))
        return tuple(conflicts)

