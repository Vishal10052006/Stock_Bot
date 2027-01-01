"""Deterministic pre-trade News Risk Gate.

Evaluates point-in-time financial events, syndicated clusters, freshness, and coverage
to produce an auditable NewsRiskAssessment. Downstream Strategy and Risk components
consume this assessment to veto or warn on candidate stocks without placing broker orders.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

import pandas as pd

from research.contracts.models import ResearchDocument, ResearchEvent
from research.events.clustering import EventCluster, EventClusterer
from research.events.extractor import FinancialEventExtractor
from research.storage.event_store import JsonlEventStore
from trading.risk.news_risk_contracts import (
    CoverageStatus,
    DataFreshnessStatus,
    NewsRiskAssessment,
    NewsRiskGateStatus,
    NewsRiskLevel,
    NewsRiskReasonCode,
    compute_assessment_id,
)
from trading.risk.news_risk_policy import (
    NewsRiskPolicyConfig,
    NewsRiskPolicyEngine,
)
from trading.risk.news_risk_store import JsonlNewsRiskStore


def _require_aware(dt: datetime | pd.Timestamp, name: str) -> datetime:
    if isinstance(dt, pd.Timestamp):
        if dt.tzinfo is None:
            raise ValueError(f"{name} must be timezone-aware")
        return dt.to_pydatetime().astimezone(timezone.utc)
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return dt.astimezone(timezone.utc)


from research.sectors.propagation import SectorPropagationEngine


class NewsRiskGate:
    """Pre-trade risk gate evaluating factual event intelligence against risk policies."""

    def __init__(
        self,
        policy_engine: NewsRiskPolicyEngine | None = None,
        store: JsonlNewsRiskStore | None = None,
        event_store: JsonlEventStore | None = None,
        clusterer: EventClusterer | None = None,
        event_extractor: FinancialEventExtractor | None = None,
        sector_engine: SectorPropagationEngine | None = None,
    ) -> None:
        self.policy_engine = policy_engine or NewsRiskPolicyEngine()
        self.store = store
        self.event_store = event_store
        self.clusterer = clusterer or EventClusterer()
        self.event_extractor = event_extractor or FinancialEventExtractor()
        self.sector_engine = sector_engine or SectorPropagationEngine()


    def evaluate(
        self,
        *,
        symbol: str,
        decision_time: datetime | pd.Timestamp,
        events: Sequence[ResearchEvent] | None = None,
        documents: Sequence[ResearchDocument] | None = None,
        research_context: Any | None = None,
        checkpoint_telemetry: Mapping[str, Any] | None = None,
        persist: bool = True,
    ) -> NewsRiskAssessment:
        """Run point-in-time news risk assessment for a proposed candidate."""
        norm_sym = symbol.strip().upper()
        if not norm_sym:
            raise ValueError("symbol must not be empty")

        dec_utc = _require_aware(decision_time, "decision_time")
        uncertainty_flags: list[str] = []

        # 1. Resolve eligible events with strict point-in-time causality
        eligible_events: list[ResearchEvent] = []

        if events is not None:
            for ev in events:
                ev_sym = ev.symbol.strip().upper() if ev.symbol else None
                ev_avail = _require_aware(ev.available_at, "available_at")
                if ev_avail <= dec_utc:
                    if ev_sym == norm_sym:
                        eligible_events.append(ev)
                    else:
                        prop = self.sector_engine.evaluate_cross_stock_impact(ev, norm_sym)
                        if prop is not None and prop.derived_importance >= 0.30:
                            # Create an explainable propagated event
                            prop_ev = ResearchEvent(
                                event_id=f"PROP-{ev.event_id[:16]}-{norm_sym}",
                                document_id=ev.document_id,
                                event_type=ev.event_type,
                                symbol=norm_sym,
                                event_time=ev.event_time,
                                available_at=ev.available_at,
                                importance=prop.derived_importance,
                                confidence=ev.confidence * 0.9,
                                evidence=f"[Propagated from {ev.symbol or 'MACRO'}] {ev.evidence}",
                                attributes={
                                    **dict(ev.attributes),
                                    "transmission_channel": prop.transmission_channel,
                                    "propagated_from": ev.symbol or "MACRO",
                                    "attenuation_factor": prop.attenuation_factor,
                                    "propagation_explanation": prop.explanation,
                                },
                            )
                            eligible_events.append(prop_ev)

        elif research_context is not None:
            # Extract from ResearchContext or ResearchAnalysisContext
            ctx_events = getattr(research_context, "events", ())
            for ev in ctx_events:
                if isinstance(ev, ResearchEvent):
                    ev_sym = ev.symbol.strip().upper() if ev.symbol else None
                    ev_avail = _require_aware(ev.available_at, "available_at")
                    if ev_avail <= dec_utc:
                        if ev_sym == norm_sym:
                            eligible_events.append(ev)
                        else:
                            prop = self.sector_engine.evaluate_cross_stock_impact(ev, norm_sym)
                            if prop is not None and prop.derived_importance >= 0.30:
                                prop_ev = ResearchEvent(
                                    event_id=f"PROP-{ev.event_id[:16]}-{norm_sym}",
                                    document_id=ev.document_id,
                                    event_type=ev.event_type,
                                    symbol=norm_sym,
                                    event_time=ev.event_time,
                                    available_at=ev.available_at,
                                    importance=prop.derived_importance,
                                    confidence=ev.confidence * 0.9,
                                    evidence=f"[Propagated from {ev.symbol or 'MACRO'}] {ev.evidence}",
                                    attributes={
                                        **dict(ev.attributes),
                                        "transmission_channel": prop.transmission_channel,
                                        "propagated_from": ev.symbol or "MACRO",
                                        "attenuation_factor": prop.attenuation_factor,
                                        "propagation_explanation": prop.explanation,
                                    },
                                )
                                eligible_events.append(prop_ev)

        elif self.event_store is not None:
            # Query point-in-time from persistent event store
            eligible_events = list(self.event_store.query(symbol=norm_sym, as_of=dec_utc))
            # Also check macro and peer events from event store
            all_recent = list(self.event_store.query(symbol=None, as_of=dec_utc))
            for ev in all_recent:
                ev_sym = ev.symbol.strip().upper() if ev.symbol else None
                if ev_sym != norm_sym and _require_aware(ev.available_at, "available_at") <= dec_utc:
                    prop = self.sector_engine.evaluate_cross_stock_impact(ev, norm_sym)
                    if prop is not None and prop.derived_importance >= 0.30:
                        prop_ev = ResearchEvent(
                            event_id=f"PROP-{ev.event_id[:16]}-{norm_sym}",
                            document_id=ev.document_id,
                            event_type=ev.event_type,
                            symbol=norm_sym,
                            event_time=ev.event_time,
                            available_at=ev.available_at,
                            importance=prop.derived_importance,
                            confidence=ev.confidence * 0.9,
                            evidence=f"[Propagated from {ev.symbol or 'MACRO'}] {ev.evidence}",
                            attributes={
                                **dict(ev.attributes),
                                "transmission_channel": prop.transmission_channel,
                                "propagated_from": ev.symbol or "MACRO",
                                "attenuation_factor": prop.attenuation_factor,
                                "propagation_explanation": prop.explanation,
                            },
                        )
                        eligible_events.append(prop_ev)

        elif documents is not None:
            # Extract from provided causal documents
            for doc in documents:
                doc_avail = _require_aware(doc.available_at, "available_at")
                if doc_avail <= dec_utc:
                    doc_events = self.event_extractor.extract(doc)
                    for ev in doc_events:
                        if _require_aware(ev.available_at, "available_at") <= dec_utc:
                            ev_sym = ev.symbol.strip().upper() if ev.symbol else None
                            if ev_sym == norm_sym:
                                eligible_events.append(ev)
                            else:
                                prop = self.sector_engine.evaluate_cross_stock_impact(ev, norm_sym)
                                if prop is not None and prop.derived_importance >= 0.30:
                                    prop_ev = ResearchEvent(
                                        event_id=f"PROP-{ev.event_id[:16]}-{norm_sym}",
                                        document_id=ev.document_id,
                                        event_type=ev.event_type,
                                        symbol=norm_sym,
                                        event_time=ev.event_time,
                                        available_at=ev.available_at,
                                        importance=prop.derived_importance,
                                        confidence=ev.confidence * 0.9,
                                        evidence=f"[Propagated from {ev.symbol or 'MACRO'}] {ev.evidence}",
                                        attributes={
                                            **dict(ev.attributes),
                                            "transmission_channel": prop.transmission_channel,
                                            "propagated_from": ev.symbol or "MACRO",
                                            "attenuation_factor": prop.attenuation_factor,
                                            "propagation_explanation": prop.explanation,
                                        },
                                    )
                                    eligible_events.append(prop_ev)


        # 2. Evaluate Freshness and Coverage Status
        data_freshness = DataFreshnessStatus.FRESH
        coverage_status = CoverageStatus.FULL

        # Inspect checkpoint telemetry if supplied
        if checkpoint_telemetry is not None:
            healthy = checkpoint_telemetry.get("healthy", True)
            last_refresh = checkpoint_telemetry.get("last_refresh")
            if not healthy:
                data_freshness = DataFreshnessStatus.MISSING
                coverage_status = CoverageStatus.UNAVAILABLE
                uncertainty_flags.append("PROVIDER_FAILURE")
            elif last_refresh is not None:
                ref_dt = _require_aware(last_refresh, "last_refresh")
                if (dec_utc - ref_dt) > timedelta(hours=self.policy_engine.config.freshness_max_age_hours):
                    data_freshness = DataFreshnessStatus.STALE
                    uncertainty_flags.append("STALE_REFRESH")

        # Check evidence age
        if eligible_events:
            latest_avail = max(_require_aware(e.available_at, "available_at") for e in eligible_events)
            if (dec_utc - latest_avail) > timedelta(hours=self.policy_engine.config.freshness_max_age_hours * 2):
                uncertainty_flags.append("DATED_EVIDENCE")

        # 3. Cluster events for syndicated deduplication and conflict detection
        clusters = self.clusterer.cluster_events(eligible_events)

        # 4. Evaluate Policy
        (
            gate_status,
            risk_level,
            risk_score,
            reason_codes,
            combined_flags,
            explanation,
        ) = self.policy_engine.evaluate(
            symbol=norm_sym,
            decision_time=dec_utc,
            events=tuple(eligible_events),
            clusters=clusters,
            data_freshness=data_freshness,
            coverage_status=coverage_status,
            uncertainty_flags=tuple(uncertainty_flags),
        )

        # 5. Build Canonical Assessment
        event_ids = tuple(sorted({e.event_id for e in eligible_events}))
        doc_ids = tuple(sorted({e.document_id for e in eligible_events if e.document_id}))

        assessment_id = compute_assessment_id(
            symbol=norm_sym,
            decision_time=dec_utc,
            policy_version=self.policy_engine.config.policy_version,
            event_ids=event_ids,
        )

        now_utc = datetime.now(timezone.utc)
        avail_utc = max(dec_utc, now_utc)

        assessment = NewsRiskAssessment(
            assessment_id=assessment_id,
            symbol=norm_sym,
            decision_time=dec_utc,
            assessment_available_at=avail_utc,
            gate_status=gate_status,
            risk_level=risk_level,
            risk_score=risk_score,
            reason_codes=reason_codes,
            event_ids=event_ids,
            source_document_ids=doc_ids,
            data_freshness=data_freshness.value,
            coverage_status=coverage_status.value,
            uncertainty_flags=combined_flags,
            evaluated_at=now_utc,
            policy_version=self.policy_engine.config.policy_version,
            explanation=explanation,
            attributes={
                "cluster_count": len(clusters),
                "event_count": len(eligible_events),
            },
        )

        # 6. Persistent Audit Record
        if persist and self.store is not None:
            self.store.append_unique_batch((assessment,))

        return assessment

