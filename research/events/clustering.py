"""Syndicated event clustering, cross-provider deduplication, and conflict detection.

Groups related reports of the same corporate action/event across different news sources,
identifies conflicting claims, and tracks complete multi-source provenance.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from hashlib import sha256
from typing import Mapping, Sequence

from research.contracts.models import ResearchEvent


@dataclass(frozen=True, slots=True)
class EventCluster:
    """A cluster of syndicated or corroborating events referring to the same underlying event."""

    cluster_id: str
    symbol: str | None
    category: str
    subtype: str
    first_event_time: datetime
    latest_available_at: datetime
    events: tuple[ResearchEvent, ...]
    source_ids: tuple[str, ...]
    has_conflict: bool
    conflict_reasons: tuple[str, ...]
    consensus_sentiment_score: float
    primary_event: ResearchEvent

    @property
    def event_count(self) -> int:
        return len(self.events)


class EventClusterer:
    """Deterministic clustering and conflict detection across incoming financial events."""

    def __init__(self, time_window: timedelta = timedelta(hours=48)) -> None:
        self.time_window = time_window

    def cluster_events(self, events: Sequence[ResearchEvent]) -> tuple[EventCluster, ...]:
        """Group events into deterministic syndicated clusters and detect conflicts."""
        if not events:
            return ()

        # Group by (symbol, category, subtype)
        buckets: dict[tuple[str | None, str, str], list[ResearchEvent]] = {}
        for event in events:
            cat = str(event.attributes.get("category", event.event_type.value))
            sub = str(event.attributes.get("subtype", "DEFAULT"))
            key = (event.symbol, cat, sub)
            buckets.setdefault(key, []).append(event)

        clusters: list[EventCluster] = []

        for (sym, cat, sub), bucket_events in buckets.items():
            # Sort chronologically by event_time then available_at
            sorted_events = sorted(
                bucket_events,
                key=lambda e: (e.event_time, e.available_at, e.event_id),
            )

            # Segment by time proximity
            current_group: list[ResearchEvent] = []
            for ev in sorted_events:
                if not current_group:
                    current_group.append(ev)
                    continue

                ref_time = current_group[0].event_time
                if abs(ev.event_time - ref_time) <= self.time_window:
                    current_group.append(ev)
                else:
                    # Flush current group
                    clusters.append(self._build_cluster(sym, cat, sub, current_group))
                    current_group = [ev]

            if current_group:
                clusters.append(self._build_cluster(sym, cat, sub, current_group))

        return tuple(clusters)

    def _build_cluster(
        self,
        symbol: str | None,
        category: str,
        subtype: str,
        events: list[ResearchEvent],
    ) -> EventCluster:
        first_event = events[0]
        first_event_time = min(e.event_time for e in events)
        latest_available = max(e.available_at for e in events)

        # Unique sources
        sources = tuple(
            sorted({str(e.attributes.get("source_id", "unknown")) for e in events})
        )

        # Conflict analysis
        conflicts: list[str] = []
        sentiment_scores = [
            float(e.attributes.get("sentiment_score", 0.0)) for e in events
        ]
        has_pos = any(s > 0.2 for s in sentiment_scores)
        has_neg = any(s < -0.2 for s in sentiment_scores)

        if has_pos and has_neg:
            conflicts.append("Contradictory sentiment across syndicated sources (both positive and negative reported)")

        # Metric quantity conflict check
        quantities_by_metric: dict[str, set[float]] = {}
        for e in events:
            raw_qs = e.attributes.get("quantities", [])
            for q in raw_qs:
                if isinstance(q, Mapping):
                    m = str(q.get("metric"))
                    v = float(q.get("value", 0.0))
                    quantities_by_metric.setdefault(m, set()).add(v)

        for m, vals in quantities_by_metric.items():
            if len(vals) > 1 and max(vals) >= 2.0 * min(vals) and min(vals) > 0:
                conflicts.append(f"Divergent values reported for metric '{m}': {sorted(vals)}")

        # Deterministic cluster ID
        hash_input = f"{symbol}:{category}:{subtype}:{first_event_time.isoformat()}:{first_event.evidence[:30]}"
        cluster_id = f"CLUST-{sha256(hash_input.encode('utf-8')).hexdigest()[:16]}"

        consensus_sentiment = round(sum(sentiment_scores) / len(sentiment_scores), 4)

        # Primary event is the highest importance/confidence event (or earliest if tie)
        primary = max(events, key=lambda e: (e.importance, e.confidence, -e.event_time.timestamp()))

        return EventCluster(
            cluster_id=cluster_id,
            symbol=symbol,
            category=category,
            subtype=subtype,
            first_event_time=first_event_time,
            latest_available_at=latest_available,
            events=tuple(events),
            source_ids=sources,
            has_conflict=bool(conflicts),
            conflict_reasons=tuple(conflicts),
            consensus_sentiment_score=consensus_sentiment,
            primary_event=primary,
        )

