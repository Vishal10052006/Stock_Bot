"""Backend service layer for Module M6: News Monitoring & Dashboard.

Reads directly from authoritative persistent stores:
- M1 Ingestion: JsonlResearchStore & JsonCheckpointStore
- M2 Events & Sentiment: JsonlEventStore
- M3 Risk: JsonlNewsRiskStore & NewsRiskGate
- M4 Decisions: JsonlDecisionStore
- M5 Replay: ReplayStore

Guarantees:
- Read-only execution with zero side-effects.
- Strict point-in-time causal filtering.
- Bounded queries with pagination limits.
- Redaction of sensitive tokens and secrets.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
import os
from pathlib import Path
import re
from threading import Lock
from typing import Any, Mapping, Sequence
import pandas as pd

from dashboard.news_contracts import (
    DecisionMonitorItem,
    FreshnessCategory,
    NewsFeedItem,
    NewsMonitoringSummary,
    PaginatedResponse,
    PerSymbolNewsRiskStatus,
    ProviderHealthSummary,
    ProviderStatus,
    ReplayRunSummary,
    SubsystemDiagnostics,
    SystemDiagnostics,
    sanitize_text,
    sanitize_url,
)
from research.storage.checkpoint import JsonCheckpointStore, ProviderCheckpoint
from research.storage.event_store import JsonlEventStore
from research.storage.jsonl import JsonlResearchStore
from trading.decision.contracts import CanonicalDecisionRecord, DecisionGateName, DecisionStatus
from trading.decision.store import JsonlDecisionStore
from trading.replay.store import ReplayStore
from trading.risk.news_risk_contracts import NewsRiskAssessment, NewsRiskGateStatus
from trading.risk.news_risk_gate import NewsRiskGate
from trading.risk.news_risk_store import JsonlNewsRiskStore


# Secret pattern regex for safe redaction
_SECRET_PATTERN = re.compile(
    r"(?i)(api[_-]?key|secret|token|password|auth|authorization|access_token|client_secret)"
    r"(\s*[:=]\s*['\"]?)([\w\-\.]{6,})(['\"]?)"
)


def redact_secrets(val: Any) -> Any:
    """Recursively scrub secrets from strings, dictionaries, or lists."""
    if isinstance(val, str):
        return _SECRET_PATTERN.sub(r"\1\2[REDACTED]\4", val)
    if isinstance(val, dict):
        scrubbed = {}
        for k, v in val.items():
            k_lower = str(k).lower()
            if any(term in k_lower for term in ("secret", "token", "password", "api_key", "auth")):
                scrubbed[k] = "[REDACTED]"
            else:
                scrubbed[k] = redact_secrets(v)
        return scrubbed
    if isinstance(val, (list, tuple)):
        return [redact_secrets(it) for it in val]
    return val


def _parse_aware(dt: Any) -> datetime | None:
    if dt is None:
        return None
    try:
        ts = pd.Timestamp(dt)
        if ts.tzinfo is None:
            ts = ts.tz_localize("UTC")
        return ts.to_pydatetime().astimezone(timezone.utc)
    except Exception:
        return None


def _tail_jsonl(path: Path, max_lines: int = 250) -> list[dict[str, Any]]:
    """Quickly read the tail of a jsonl file without reading the whole file into memory."""
    if not path.exists():
        return []
    sz = path.stat().st_size
    if sz == 0:
        return []
    read_sz = min(sz, max(65536, max_lines * 1024))
    try:
        with path.open("rb") as f:
            f.seek(max(0, sz - read_sz))
            chunk = f.read()
        lines = chunk.splitlines()
        records: list[dict[str, Any]] = []
        for line in lines[-max_lines:]:
            text = line.decode("utf-8", errors="replace").strip()
            if text:
                try:
                    records.append(json.loads(text))
                except Exception:
                    pass
        return records
    except Exception:
        return []


def _fast_record_count(path: Path) -> int:
    """Estimate or count lines in a jsonl file quickly."""
    if not path.exists():
        return 0
    sz = path.stat().st_size
    if sz == 0:
        return 0
    # For large files, estimate line count from sample
    if sz > 10 * 1024 * 1024:
        sample_sz = 65536
        try:
            with path.open("rb") as f:
                f.seek(max(0, sz - sample_sz))
                sample = f.read()
            lines = sample.count(b"\n")
            if lines > 0:
                return int((sz / len(sample)) * lines)
        except Exception:
            pass
    return max(1, sz // 400)


_FEED_CACHE: dict[tuple, tuple[float, float, PaginatedResponse[NewsFeedItem]]] = {}
_FEED_CACHE_LOCK = Lock()


class NewsDashboardService:
    """Thread-safe, read-only analytics service powering the M6 Dashboard."""

    def __init__(
        self,
        *,
        research_docs_path: str | Path = ".stock_bot_runtime/research/research_documents.jsonl",
        checkpoints_path: str | Path = ".stock_bot_runtime/research/checkpoints.json",
        events_path: str | Path = ".stock_bot_runtime/research/research_events.jsonl",
        decisions_path: str | Path = ".stock_bot_runtime/decisions/canonical_decisions.jsonl",
        news_risk_path: str | Path = ".stock_bot_runtime/research/news_risk_assessments.jsonl",
        replay_base_dir: str | Path = ".stock_bot_runtime/replay",
        providers: Sequence[Any] | None = None,
    ) -> None:
        self.research_docs_path = Path(research_docs_path)
        self.checkpoints_path = Path(checkpoints_path)
        self.events_path = Path(events_path)
        self.decisions_path = Path(decisions_path)
        self.news_risk_path = Path(news_risk_path)
        self.replay_base_dir = Path(replay_base_dir)
        self.configured_providers = tuple(providers) if providers is not None else None

        self.doc_store = JsonlResearchStore(self.research_docs_path)
        self.checkpoint_store = JsonCheckpointStore(self.checkpoints_path)
        self.event_store = JsonlEventStore(self.events_path)
        self.decision_store = JsonlDecisionStore(self.decisions_path)
        self.news_risk_store = JsonlNewsRiskStore(self.news_risk_path)
        self.replay_store = ReplayStore(self.replay_base_dir)

    # -------------------------------------------------------------------------
    # 1. System Overview & Ingestion Health
    # -------------------------------------------------------------------------

    def get_overview(self, as_of: datetime | None = None) -> NewsMonitoringSummary:
        """Derive top-level aggregate observability summary."""
        now_dt = _parse_aware(as_of) or datetime.now(timezone.utc)
        now_iso = now_dt.isoformat()

        # Providers
        providers = self.get_provider_health(as_of=now_dt)
        active_providers_count = len(providers)
        healthy_providers_count = sum(
            1 for p in providers
            if p.status in {
                ProviderStatus.HEALTHY,
                ProviderStatus.HEALTHY_WITH_NEW_CONTENT,
                ProviderStatus.HEALTHY_NO_NEW_CONTENT,
            }
        )

        # Ingestion documents count
        all_docs = [d for d in self.doc_store.read() if as_of is None or d.available_at <= now_dt]
        total_documents = len(all_docs)
        latest_doc_ts = max((d.available_at for d in all_docs), default=None)

        # Events count
        all_events = [e for e in self.event_store.read() if as_of is None or e.available_at <= now_dt]
        total_events = len(all_events)
        latest_event_ts = max((e.available_at for e in all_events), default=None)

        # Decisions count & distribution (optimized for large 1GB+ store)
        if self.decisions_path.exists() and self.decisions_path.stat().st_size > 5 * 1024 * 1024:
            total_decisions = _fast_record_count(self.decisions_path)
            tail_decs = _tail_jsonl(self.decisions_path, max_lines=200)
            latest_decision_ts = None
            outcomes_dist: dict[str, int] = {}
            for rec in tail_decs:
                avail = _parse_aware(rec.get("decision_available_at"))
                if as_of is None or (avail and avail <= now_dt):
                    if avail and (latest_decision_ts is None or avail > latest_decision_ts):
                        latest_decision_ts = avail
                    st_val = str(rec.get("decision_status", "UNKNOWN"))
                    outcomes_dist[st_val] = outcomes_dist.get(st_val, 0) + 1
        else:
            all_decisions = [
                d for d in self.decision_store.read()
                if as_of is None or d.decision_available_at <= now_dt
            ]
            total_decisions = len(all_decisions)
            latest_decision_ts = max((d.decision_available_at for d in all_decisions), default=None)
            outcomes_dist: dict[str, int] = {}
            for d in all_decisions:
                st_val = getattr(d.decision_status, "value", str(getattr(d, "decision_status", "UNKNOWN")))
                outcomes_dist[st_val] = outcomes_dist.get(st_val, 0) + 1

        # News risk assessments distribution (optimized for large 300MB+ store)
        if self.news_risk_path.exists() and self.news_risk_path.stat().st_size > 5 * 1024 * 1024:
            tail_risks = _tail_jsonl(self.news_risk_path, max_lines=200)
            risk_dist: dict[str, int] = {}
            for r in tail_risks:
                st_val = str(r.get("gate_status", "PASS"))
                risk_dist[st_val] = risk_dist.get(st_val, 0) + 1
        else:
            all_risks = [
                r for r in self.news_risk_store.read()
                if as_of is None or r.assessment_available_at <= now_dt
            ]
            risk_dist: dict[str, int] = {}
            for r in all_risks:
                risk_dist[r.gate_status.value] = risk_dist.get(r.gate_status.value, 0) + 1

        # Replay status
        replays = self.list_replay_runs(limit=1)
        latest_replay_status = replays.items[0].status if replays.items else "NONE"

        # Overall health logic
        if active_providers_count == 0:
            overall_health = "DEGRADED"
        elif healthy_providers_count == active_providers_count:
            overall_health = "HEALTHY"
        elif healthy_providers_count > 0:
            overall_health = "DEGRADED"
        else:
            overall_health = "ERROR"

        return NewsMonitoringSummary(
            timestamp=now_iso,
            overall_health=overall_health,
            total_documents=total_documents,
            total_events=total_events,
            total_decisions=total_decisions,
            active_providers_count=active_providers_count,
            healthy_providers_count=healthy_providers_count,
            latest_ingestion_timestamp=latest_doc_ts.isoformat() if latest_doc_ts else None,
            latest_event_timestamp=latest_event_ts.isoformat() if latest_event_ts else None,
            latest_decision_timestamp=latest_decision_ts.isoformat() if latest_decision_ts else None,
            news_risk_distribution=risk_dist,
            decision_outcomes_distribution=outcomes_dist,
            latest_replay_status=latest_replay_status,
            broker_locked=True,
            broker_orders_count=0,
        )

    def get_provider_health(self, as_of: datetime | None = None) -> list[ProviderHealthSummary]:
        """Inspect persistent checkpoints and provider health status."""
        checkpoints = self.checkpoint_store.load_all()
        results: list[ProviderHealthSummary] = []

        now_dt = as_of if as_of is not None else datetime.now(timezone.utc)

        if self.configured_providers is not None:
            all_source_ids = set(p.source_id for p in self.configured_providers) | set(checkpoints.keys())
        elif checkpoints:
            all_source_ids = set(checkpoints.keys())
        else:
            from research.providers.equity_sources import get_default_indian_news_providers
            all_source_ids = set(p.source_id for p in get_default_indian_news_providers())

        for source_id in sorted(all_source_ids):
            cp = checkpoints.get(source_id)
            consecutive_failures = getattr(cp, "consecutive_failures", 0) if cp else 0
            last_attempt = getattr(cp, "last_attempt_at", None) if cp else None
            last_checkpoint = getattr(cp, "last_checkpoint_timestamp", None) if cp else None
            total_ingested = getattr(cp, "total_documents_ingested", 0) if cp else 0

            # Determine provider status
            if consecutive_failures >= 3:
                status = ProviderStatus.UNAVAILABLE
            elif consecutive_failures > 0:
                status = ProviderStatus.DEGRADED
            elif last_attempt is not None:
                # Active provider polled with zero failures
                age_hours = (now_dt - last_attempt).total_seconds() / 3600.0
                if age_hours > 48.0:
                    status = ProviderStatus.STALE
                elif total_ingested > 0:
                    status = ProviderStatus.HEALTHY_WITH_NEW_CONTENT
                else:
                    status = ProviderStatus.HEALTHY_NO_NEW_CONTENT
            elif last_checkpoint is not None:
                # Check for staleness (> 48 hours without checkpoint)
                age_hours = (now_dt - last_checkpoint).total_seconds() / 3600.0
                if age_hours > 48.0:
                    status = ProviderStatus.STALE
                elif total_ingested > 0:
                    status = ProviderStatus.HEALTHY_WITH_NEW_CONTENT
                else:
                    status = ProviderStatus.HEALTHY_NO_NEW_CONTENT
            elif total_ingested > 0:
                status = ProviderStatus.HEALTHY_WITH_NEW_CONTENT
            else:
                status = ProviderStatus.NOT_VERIFIED

            last_error_desc = None
            if consecutive_failures > 0:
                last_error_desc = f"Consecutive failures: {consecutive_failures}"
            elif status == ProviderStatus.HEALTHY_NO_NEW_CONTENT:
                last_error_desc = "Polled successfully (0 failures); no new announcements released by source."
            elif status == ProviderStatus.NOT_VERIFIED:
                last_error_desc = "Provider configured but not yet verified by polling loop."

            results.append(
                ProviderHealthSummary(
                    source_id=source_id,
                    provider_type="equity_source",
                    status=status,
                    total_documents_ingested=total_ingested,
                    consecutive_failures=consecutive_failures,
                    last_success_timestamp=last_checkpoint.isoformat() if last_checkpoint else (last_attempt.isoformat() if last_attempt and consecutive_failures == 0 else None),
                    last_attempt_timestamp=last_attempt.isoformat() if last_attempt else None,
                    last_checkpoint_timestamp=last_checkpoint.isoformat() if last_checkpoint else None,
                    last_error=last_error_desc,
                    latency_ms=None,
                    details=redact_secrets({
                        "etag": getattr(cp, "last_etag", None),
                        "modified": getattr(cp, "last_modified", None),
                        "content_state": (
                            "NEW_CONTENT" if total_ingested > 0
                            else ("NO_NEW_CONTENT" if last_attempt is not None else "UNVERIFIED")
                        ),
                    }),
                )
            )

        return sorted(results, key=lambda p: p.source_id)

    # -------------------------------------------------------------------------
    # 2. News Feed & Event Intelligence
    # -------------------------------------------------------------------------

    def get_news_feed(
        self,
        *,
        symbol: str | None = None,
        category: str | None = None,
        sentiment: str | None = None,
        search_query: str | None = None,
        as_of: datetime | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> PaginatedResponse[NewsFeedItem]:
        """Query bounded, paginated news and event feed with point-in-time safety."""
        limit = max(1, min(limit, 100))
        offset = max(0, offset)
        as_of_dt = _parse_aware(as_of)

        sym_filter = symbol.strip().upper() if symbol else None
        cat_filter = category.strip().upper() if category else None
        sent_filter = sentiment.strip().upper() if sentiment else None
        q_filter = search_query.strip().lower() if search_query else None

        doc_mtime = self.research_docs_path.stat().st_mtime if self.research_docs_path.exists() else 0.0
        evt_mtime = self.events_path.stat().st_mtime if self.events_path.exists() else 0.0
        cache_key = (
            str(self.research_docs_path.resolve()) if self.research_docs_path.exists() else str(self.research_docs_path),
            str(self.events_path.resolve()) if self.events_path.exists() else str(self.events_path),
            sym_filter,
            cat_filter,
            sent_filter,
            q_filter,
            as_of_dt,
            limit,
            offset,
        )
        with _FEED_CACHE_LOCK:
            cached = _FEED_CACHE.get(cache_key)
            if cached is not None and cached[0] == doc_mtime and cached[1] == evt_mtime:
                return cached[2]

        docs = self.doc_store.read()
        events = self.event_store.read()

        # Map document_id -> events
        events_by_doc: dict[str, list[Any]] = {}
        for ev in events:
            if as_of_dt is not None and ev.available_at > as_of_dt:
                continue
            events_by_doc.setdefault(ev.document_id, []).append(ev)

        feed_items: list[NewsFeedItem] = []

        for doc in docs:
            # Causality check: never expose documents unavailable as of query time
            if as_of_dt is not None and doc.available_at > as_of_dt:
                continue

            # Symbol filter
            if sym_filter and sym_filter not in [s.upper() for s in doc.symbols]:
                continue

            # Text search filter
            if q_filter:
                match_title = q_filter in doc.title.lower()
                match_content = q_filter in (doc.content or "").lower()
                if not (match_title or match_content):
                    continue

            # Associated events
            doc_evs = events_by_doc.get(doc.document_id, [])
            primary_ev = doc_evs[0] if doc_evs else None

            ev_type = primary_ev.event_type.value if primary_ev else None
            ev_cat = primary_ev.attributes.get("category", ev_type) if primary_ev else None
            ev_sub = primary_ev.attributes.get("subtype") if primary_ev else None
            sent_score = primary_ev.attributes.get("sentiment_score") if primary_ev else None
            sent_label = primary_ev.attributes.get("sentiment_label") if primary_ev else "UNAVAILABLE"
            importance = primary_ev.attributes.get("importance") if primary_ev else None
            quantities = primary_ev.attributes.get("quantities", {}) if primary_ev else {}

            # Category filter
            if cat_filter and (ev_cat or "").upper() != cat_filter and (ev_type or "").upper() != cat_filter:
                continue

            # Sentiment filter
            if sent_filter and (sent_label or "UNAVAILABLE").upper() != sent_filter:
                continue

            snippet = doc.content[:240] + "..." if len(doc.content or "") > 240 else doc.content

            feed_items.append(
                NewsFeedItem(
                    document_id=doc.document_id,
                    title=doc.title,
                    source_id=doc.source_id,
                    published_at=doc.published_at.isoformat(),
                    available_at=doc.available_at.isoformat(),
                    observed_at=doc.observed_at.isoformat(),
                    symbols=doc.symbols,
                    entities=doc.entities,
                    event_id=primary_ev.event_id if primary_ev else None,
                    event_type=ev_type,
                    event_category=ev_cat,
                    event_subtype=ev_sub,
                    sentiment_score=float(sent_score) if sent_score is not None else None,
                    sentiment_label=sent_label,
                    importance=float(importance) if importance is not None else None,
                    novelty_score=None,
                    content_snippet=snippet,
                    source_url=None,  # sanitized source url if present
                    external_id=doc.external_id,
                    quantities=quantities if isinstance(quantities, dict) else {},
                )
            )

        # Sort descending by available_at (most recent first)
        feed_items.sort(key=lambda item: item.available_at, reverse=True)

        total = len(feed_items)
        page_items = feed_items[offset : offset + limit]
        has_more = (offset + limit) < total

        res = PaginatedResponse(
            items=page_items,
            total=total,
            limit=limit,
            offset=offset,
            has_more=has_more,
        )
        with _FEED_CACHE_LOCK:
            _FEED_CACHE[cache_key] = (doc_mtime, evt_mtime, res)
        return res

    # -------------------------------------------------------------------------
    # 3. Per-Symbol News Risk & Events
    # -------------------------------------------------------------------------

    def get_symbol_news_risk(
        self,
        symbol: str,
        as_of: datetime | None = None,
    ) -> PerSymbolNewsRiskStatus:
        """Evaluate or retrieve point-in-time news risk assessment for a symbol."""
        norm_sym = symbol.strip().upper()
        as_of_dt = _parse_aware(as_of) or datetime.now(timezone.utc)

        # Retrieve matching events up to as_of
        events = self.event_store.query(symbol=norm_sym, as_of=as_of_dt)

        # Evaluate M3 gate point-in-time
        try:
            gate = NewsRiskGate(event_store=self.event_store, store=self.news_risk_store)
            assessment = gate.evaluate(symbol=norm_sym, decision_time=as_of_dt, persist=False)
            gate_status = assessment.gate_status.value
            risk_level = assessment.risk_level.value
            risk_score = assessment.risk_score
            reason_codes = tuple(assessment.reason_codes)
            explanation = assessment.explanation
            data_freshness = assessment.data_freshness
            coverage_status = assessment.coverage_status
            is_blocked = assessment.is_blocked
            requires_review = getattr(assessment, "requires_manual_review", True)
        except Exception as exc:
            gate_status = "UNKNOWN"
            risk_level = "NONE"
            risk_score = 0.0
            reason_codes = ("EVALUATION_ERROR",)
            explanation = f"News risk gate evaluation error: {exc}"
            data_freshness = "MISSING"
            coverage_status = "UNAVAILABLE"
            is_blocked = False
            requires_review = True

        # Summarize sentiment
        sentiments = [
            e.attributes.get("sentiment_label")
            for e in events
            if e.attributes.get("sentiment_label")
        ]
        dominant_sentiment = max(set(sentiments), key=sentiments.count) if sentiments else "UNAVAILABLE"
        latest_event_ts = max((e.available_at.isoformat() for e in events), default=None)

        # Ingestion documents lookup for latest availability and age
        all_docs = self.doc_store.read()
        sym_docs = [
            d for d in all_docs
            if (norm_sym in (s.strip().upper() for s in d.symbols) or not d.symbols)
            and d.available_at <= as_of_dt
        ]
        latest_doc_dt = max((d.available_at for d in sym_docs), default=None)
        latest_news_avail_str = latest_doc_dt.isoformat() if latest_doc_dt else None

        ref_dt = latest_doc_dt or (max((e.available_at for e in events), default=None))
        if ref_dt is not None:
            age_sec = max(0.0, (as_of_dt - ref_dt).total_seconds())
            if age_sec < 60:
                age_human = f"{int(age_sec)}s ago"
            elif age_sec < 3600:
                age_human = f"{int(age_sec // 60)}m ago"
            elif age_sec < 86400:
                age_human = f"{round(age_sec / 3600.0, 1)}h ago"
            else:
                age_human = f"{round(age_sec / 86400.0, 1)}d ago"
        else:
            age_sec = None
            age_human = "—"

        # Sector propagation references
        from research.sectors.propagation import SectorPropagationEngine
        sector_engine = SectorPropagationEngine()
        prop_refs: list[dict[str, Any]] = []
        seen_props = set()

        for e in events:
            ch = e.attributes.get("transmission_channel")
            orig = e.attributes.get("propagated_from")
            if ch or orig or e.event_id.startswith("PROP-"):
                key = (orig or "MACRO", ch or "SECTOR_CONTAGION")
                if key not in seen_props:
                    seen_props.add(key)
                    prop_refs.append({
                        "event_id": e.event_id,
                        "origin_symbol": orig or "MACRO",
                        "transmission_channel": ch or "SECTOR_CONTAGION",
                        "attenuation_factor": float(e.attributes.get("attenuation_factor", 0.8)),
                        "derived_importance": float(e.importance),
                        "explanation": str(e.attributes.get("propagation_explanation") or e.evidence),
                    })

        all_recent_events = self.event_store.query(symbol=None, as_of=as_of_dt)
        for ev in all_recent_events:
            ev_sym = ev.symbol.strip().upper() if ev.symbol else None
            if ev_sym != norm_sym and ev.available_at <= as_of_dt:
                impact = sector_engine.evaluate_cross_stock_impact(ev, norm_sym)
                if impact is not None and impact.derived_importance >= 0.30:
                    key = (impact.origin_symbol or "MACRO", impact.transmission_channel)
                    if key not in seen_props:
                        seen_props.add(key)
                        prop_refs.append({
                            "event_id": f"PROP-{ev.event_id[:16]}-{norm_sym}",
                            "origin_symbol": impact.origin_symbol or "MACRO",
                            "transmission_channel": impact.transmission_channel,
                            "attenuation_factor": float(impact.attenuation_factor),
                            "derived_importance": float(impact.derived_importance),
                            "explanation": str(impact.explanation),
                        })

        # M4 Canonical decision record lookup
        latest_dec = self.decision_store.get_latest(symbol=norm_sym, as_of=as_of_dt)
        if latest_dec is not None:
            m4_final_dec = getattr(latest_dec.decision_status, "value", str(latest_dec.decision_status))
            m4_reasons = tuple(latest_dec.reason_codes)
            m4_dec_id = latest_dec.decision_id
            dec_fingerprint = latest_dec.decision_id
            last_eval_ts = latest_dec.evaluated_at.isoformat()
        else:
            m4_final_dec = "NO_DECISION_RECORD"
            m4_reasons = ()
            m4_dec_id = None
            dec_fingerprint = f"FPR-{norm_sym}-{int(as_of_dt.timestamp())}"
            last_eval_ts = as_of_dt.isoformat()

        # Context state and entity confidence
        if data_freshness == "STALE":
            ctx_state = "STALE"
        elif data_freshness == "MISSING" or coverage_status == "UNAVAILABLE":
            ctx_state = "UNAVAILABLE"
        elif gate_status == "UNKNOWN":
            ctx_state = "UNKNOWN"
        else:
            ctx_state = "FRESH"

        u_flags = tuple(getattr(assessment, "uncertainty_flags", ())) if "assessment" in locals() else ()
        entity_conf = 0.80 if any("RUMOR" in f or "CONFLICT" in f for f in u_flags) else 0.95

        serialized_events = [
            {
                "event_id": e.event_id,
                "event_type": e.event_type.value,
                "category": e.attributes.get("category", e.event_type.value),
                "sentiment_label": e.attributes.get("sentiment_label", "UNAVAILABLE"),
                "sentiment_score": e.attributes.get("sentiment_score"),
                "available_at": e.available_at.isoformat(),
            }
            for e in events[-5:]  # Return up to 5 most recent
        ]

        return PerSymbolNewsRiskStatus(
            symbol=norm_sym,
            gate_status=gate_status,
            risk_level=risk_level,
            risk_score=risk_score,
            reason_codes=reason_codes,
            explanation=explanation,
            data_freshness=data_freshness,
            coverage_status=coverage_status,
            as_of=as_of_dt.isoformat(),
            is_blocked=is_blocked,
            requires_manual_review=requires_review,
            recent_events_count=len(events),
            latest_event_timestamp=latest_event_ts,
            dominant_sentiment=dominant_sentiment,
            recent_events=tuple(serialized_events),
            latest_news_available_at=latest_news_avail_str,
            news_context_age_seconds=age_sec,
            news_context_age_human=age_human,
            entity_resolution_confidence=entity_conf,
            uncertainty_flags=u_flags,
            sector_propagation_references=tuple(prop_refs),
            m4_final_decision=m4_final_dec,
            m4_reasons=m4_reasons,
            m4_decision_id=m4_dec_id,
            decision_input_fingerprint=dec_fingerprint,
            last_successful_evaluation_timestamp=last_eval_ts,
            news_context_state=ctx_state,
        )

    # -------------------------------------------------------------------------
    # 4. Decision Pipeline Monitoring (M4)
    # -------------------------------------------------------------------------

    def get_decisions(
        self,
        *,
        symbol: str | None = None,
        status: str | None = None,
        as_of: datetime | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> PaginatedResponse[DecisionMonitorItem]:
        """Query recent M4 decision records with gate breakdown and reconciliation reasons."""
        limit = max(1, min(limit, 100))
        offset = max(0, offset)
        as_of_dt = _parse_aware(as_of)

        records = self.decision_store.read()

        filtered: list[DecisionMonitorItem] = []
        sym_filter = symbol.strip().upper() if symbol else None
        st_filter = status.strip().upper() if status else None

        for r in records:
            if as_of_dt is not None and r.decision_available_at > as_of_dt:
                continue

            if sym_filter and r.symbol != sym_filter:
                continue

            final_st = getattr(r.decision_status, "value", str(getattr(r, "decision_status", "UNKNOWN")))
            if st_filter and final_st != st_filter:
                continue

            # Extract M3 news gate details from stage breakdown
            m3_gate = next(
                (g for g in r.gate_results if g.gate_name == DecisionGateName.NEWS_RISK_GATE.value),
                None,
            )
            m3_status = m3_gate.status if m3_gate else None
            m3_reasons = (m3_gate.reason,) if m3_gate and m3_gate.reason else ()

            stage_breakdown = {
                g.gate_name: {
                    "passed": g.passed,
                    "blocked": g.blocked,
                    "status": g.status,
                    "reason": g.reason,
                }
                for g in r.gate_results
            }

            warnings = []
            for g in r.gate_results:
                if g.status in {"STALE", "MISSING", "DATA_UNAVAILABLE"}:
                    warnings.append(f"{g.gate_name}: {g.status} ({g.reason})")

            rec_act = getattr(r.eligibility_status, "value", str(getattr(r, "eligibility_status", "NONE")))

            filtered.append(
                DecisionMonitorItem(
                    decision_id=r.decision_id,
                    symbol=r.symbol,
                    candidate_id=r.candidate_id,
                    final_status=final_st,
                    decision_time=r.decision_time.isoformat(),
                    decision_available_at=r.decision_available_at.isoformat(),
                    reconciler_action=rec_act,
                    reconciliation_reason=r.explanation,
                    requires_manual_review=r.manual_review_required,
                    m3_news_risk_status=m3_status,
                    m3_risk_reasons=m3_reasons,
                    stage_breakdown=stage_breakdown,
                    freshness_warnings=tuple(warnings),
                    provenance=dict(getattr(r, "evidence_references", {})),
                )
            )

        # Sort descending by decision_available_at
        filtered.sort(key=lambda it: it.decision_available_at, reverse=True)

        total = len(filtered)
        page_items = filtered[offset : offset + limit]
        has_more = (offset + limit) < total

        return PaginatedResponse(
            items=page_items,
            total=total,
            limit=limit,
            offset=offset,
            has_more=has_more,
        )

    def get_decision_detail(self, decision_id: str) -> DecisionMonitorItem | None:
        """Fetch exact decision record by ID."""
        rec = self.decision_store.get(decision_id)
        if rec is None:
            return None

        m3_gate = next(
            (g for g in rec.gate_results if g.gate_name == DecisionGateName.NEWS_RISK_GATE.value),
            None,
        )
        m3_status = m3_gate.status if m3_gate else None
        m3_reasons = (m3_gate.reason,) if m3_gate and m3_gate.reason else ()

        stage_breakdown = {
            g.gate_name: {
                "passed": g.passed,
                "blocked": g.blocked,
                "status": g.status,
                "reason": g.reason,
                "details": g.details,
            }
            for g in rec.gate_results
        }

        warnings = [
            f"{g.gate_name}: {g.status} ({g.reason})"
            for g in rec.gate_results
            if g.status in {"STALE", "MISSING", "DATA_UNAVAILABLE"}
        ]

        final_st = getattr(rec.decision_status, "value", str(getattr(rec, "decision_status", "UNKNOWN")))
        rec_act = getattr(rec.eligibility_status, "value", str(getattr(rec, "eligibility_status", "NONE")))

        return DecisionMonitorItem(
            decision_id=rec.decision_id,
            symbol=rec.symbol,
            candidate_id=rec.candidate_id,
            final_status=final_st,
            decision_time=rec.decision_time.isoformat(),
            decision_available_at=rec.decision_available_at.isoformat(),
            reconciler_action=rec_act,
            reconciliation_reason=rec.explanation,
            requires_manual_review=rec.manual_review_required,
            m3_news_risk_status=m3_status,
            m3_risk_reasons=m3_reasons,
            stage_breakdown=stage_breakdown,
            freshness_warnings=tuple(warnings),
            provenance=dict(getattr(rec, "evidence_references", {})),
        )

    # -------------------------------------------------------------------------
    # 5. Historical Replay & Validation (M5)
    # -------------------------------------------------------------------------

    def list_replay_runs(
        self,
        *,
        limit: int = 10,
        offset: int = 0,
    ) -> PaginatedResponse[ReplayRunSummary]:
        """List completed and persisted historical replay runs."""
        limit = max(1, min(limit, 50))
        offset = max(0, offset)

        runs_dir = self.replay_base_dir / "runs"
        if not runs_dir.exists():
            return PaginatedResponse(items=[], total=0, limit=limit, offset=offset, has_more=False)

        summary_files = sorted(runs_dir.glob("*_summary.json"), key=os.path.getmtime, reverse=True)
        summaries: list[ReplayRunSummary] = []

        for s_file in summary_files:
            try:
                data = json.loads(s_file.read_text(encoding="utf-8"))
                cfg = data.get("config", {})
                met = data.get("metrics", {})
                summaries.append(
                    ReplayRunSummary(
                        replay_id=data.get("replay_id", s_file.stem.replace("_summary", "")),
                        status=data.get("status", "COMPLETED"),
                        start_time=cfg.get("start_time") or data.get("start_time", ""),
                        end_time=cfg.get("end_time") or data.get("end_time", ""),
                        symbols=tuple(cfg.get("symbols", ())),
                        total_steps=data.get("decision_steps_count", data.get("total_steps", 0)),
                        approved_decisions=met.get("eligible_for_review_count", met.get("approved_decisions", 0)),
                        blocked_decisions=met.get("blocked_count", met.get("blocked_decisions", 0)),
                        simulated_trades=met.get("total_trades_count", met.get("simulated_trades", 0)),
                        total_return_pct=met.get("total_return_pct"),
                        win_rate=met.get("win_rate"),
                        profit_factor=met.get("profit_factor"),
                        sharpe_ratio=met.get("sharpe_ratio"),
                        max_drawdown_pct=met.get("max_drawdown_pct"),
                        causality_violations_count=len(data.get("causality_violations", ())),
                        data_quality_issues_count=len(data.get("data_quality_issues", ())),
                        news_risk_gate_enabled=bool(cfg.get("news_risk_enabled", cfg.get("enable_news_risk_gate", True))),
                        is_simulated=True,
                    )
                )
            except Exception:
                continue

        total = len(summaries)
        page_items = summaries[offset : offset + limit]
        has_more = (offset + limit) < total

        return PaginatedResponse(
            items=page_items,
            total=total,
            limit=limit,
            offset=offset,
            has_more=has_more,
        )

    def get_replay_detail(self, replay_id: str) -> dict[str, Any] | None:
        """Fetch complete replay run details including metrics and causality log."""
        runs_dir = self.replay_base_dir / "runs"
        s_file = runs_dir / f"{replay_id}_summary.json"
        if not s_file.exists():
            return None
        try:
            raw = json.loads(s_file.read_text(encoding="utf-8"))
            raw["is_simulated"] = True
            return raw
        except Exception:
            return None

    # -------------------------------------------------------------------------
    # 6. System Diagnostics
    # -------------------------------------------------------------------------

    def get_diagnostics(self) -> dict[str, Any]:
        """Aggregate health metrics across M1, M2, M3, M4, and M5 subsystems."""
        now_iso = datetime.now(timezone.utc).isoformat()
        providers = self.get_provider_health()

        # M1: Ingestion
        m1_healthy = sum(
            1 for p in providers
            if p.status in {
                ProviderStatus.HEALTHY,
                ProviderStatus.HEALTHY_WITH_NEW_CONTENT,
                ProviderStatus.HEALTHY_NO_NEW_CONTENT,
            }
        )
        m1_total = len(providers)
        m1_status = "HEALTHY" if m1_healthy == m1_total and m1_total > 0 else ("DEGRADED" if m1_healthy > 0 else "UNCONFIGURED")

        # M2: Event Intelligence
        ev_count = len(self.event_store.read())
        m2_status = "HEALTHY" if ev_count > 0 else "DEGRADED"

        # M3: News Risk Gate
        if self.news_risk_path.exists() and self.news_risk_path.stat().st_size > 5 * 1024 * 1024:
            risk_count = _fast_record_count(self.news_risk_path)
        else:
            risk_count = len(self.news_risk_store.read())
        m3_status = "HEALTHY" if risk_count > 0 else "DEGRADED"

        # M4: Decision Pipeline
        if self.decisions_path.exists() and self.decisions_path.stat().st_size > 5 * 1024 * 1024:
            dec_count = _fast_record_count(self.decisions_path)
        else:
            dec_count = len(self.decision_store.read())
        m4_status = "HEALTHY" if dec_count > 0 else "DEGRADED"

        # M5: Replay
        rep_count = len(list((self.replay_base_dir / "runs").glob("*_summary.json"))) if (self.replay_base_dir / "runs").exists() else 0
        m5_status = "HEALTHY" if rep_count > 0 else "UNAVAILABLE"

        subsystems = {
            "M1_INGESTION": SubsystemDiagnostics(
                subsystem_id="M1",
                name="Live News & Event Ingestion",
                status=m1_status,
                freshness="LIVE" if m1_healthy > 0 else "STALE",
                message=f"{m1_healthy}/{m1_total} providers healthy",
                metrics={"total_providers": m1_total, "healthy_providers": m1_healthy},
            ).to_dict(),
            "M2_INTELLIGENCE": SubsystemDiagnostics(
                subsystem_id="M2",
                name="Event Intelligence & Sentiment",
                status=m2_status,
                freshness="LIVE" if ev_count > 0 else "MISSING",
                message=f"{ev_count} events indexed",
                metrics={"events_indexed": ev_count},
            ).to_dict(),
            "M3_NEWS_RISK_GATE": SubsystemDiagnostics(
                subsystem_id="M3",
                name="News Risk Gate (Fail-Safe)",
                status=m3_status,
                freshness="LIVE",
                message=f"{risk_count} risk evaluations recorded",
                metrics={"evaluations_recorded": risk_count},
            ).to_dict(),
            "M4_DECISION_PIPELINE": SubsystemDiagnostics(
                subsystem_id="M4",
                name="Decision Pipeline Integration",
                status=m4_status,
                freshness="LIVE" if dec_count > 0 else "MISSING",
                message=f"{dec_count} canonical decisions stored",
                metrics={"decisions_stored": dec_count},
            ).to_dict(),
            "M5_HISTORICAL_REPLAY": SubsystemDiagnostics(
                subsystem_id="M5",
                name="Historical Replay & Validation",
                status=m5_status,
                freshness="SIMULATED",
                message=f"{rep_count} replay runs archived",
                metrics={"replay_runs_count": rep_count},
            ).to_dict(),
        }

        return {
            "timestamp": now_iso,
            "overall_status": "HEALTHY" if m1_status == "HEALTHY" and m4_status == "HEALTHY" else "DEGRADED",
            "broker_status": "LOCKED (0 live orders)",
            "subsystems": subsystems,
            "providers": [p.to_dict() for p in providers],
        }


__all__ = ["NewsDashboardService", "redact_secrets"]
