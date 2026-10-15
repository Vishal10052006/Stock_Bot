"""Centralized, deterministic news risk policy engine.

Maps point-in-time financial events, clusters, freshness, and coverage into
an explainable NewsRiskAssessment. Evaluates hard risk conditions without
allowing sentiment to cancel safety blocks or duplicating syndicated coverage.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Sequence

from research.contracts.models import ResearchEvent
from research.events.clustering import EventCluster
from research.events.taxonomy import EventCategory, EventSubtype
from trading.risk.news_risk_contracts import (
    CoverageStatus,
    DataFreshnessStatus,
    NewsRiskGateStatus,
    NewsRiskLevel,
    NewsRiskReasonCode,
)


@dataclass(frozen=True, slots=True)
class NewsRiskPolicyConfig:
    """Configurable thresholds and policy switches for NewsRiskGate."""

    policy_version: str = "NEWS-RISK-v1.0"
    freshness_max_age_hours: float = 48.0
    fail_safe_on_unknown: bool = True
    block_on_regulatory: bool = True
    block_on_governance: bool = True
    block_on_insolvency: bool = True
    block_on_severe_disruption: bool = True
    block_on_severe_earnings_collapse: bool = True
    warn_on_unconfirmed_rumor: bool = True
    warn_on_conflict: bool = True
    warn_on_moderate_miss: bool = True
    critical_risk_threshold: float = 0.80
    high_risk_threshold: float = 0.60
    medium_risk_threshold: float = 0.35


class NewsRiskPolicyEngine:
    """Evaluates causal research events against strict pre-trade risk policy."""

    def __init__(self, config: NewsRiskPolicyConfig | None = None) -> None:
        self.config = config or NewsRiskPolicyConfig()

    def evaluate(
        self,
        *,
        symbol: str,
        decision_time: datetime,
        events: Sequence[ResearchEvent],
        clusters: Sequence[EventCluster] = (),
        data_freshness: DataFreshnessStatus = DataFreshnessStatus.FRESH,
        coverage_status: CoverageStatus = CoverageStatus.FULL,
        uncertainty_flags: Sequence[str] = (),
    ) -> tuple[NewsRiskGateStatus, NewsRiskLevel, float, tuple[str, ...], tuple[str, ...], str]:
        """Evaluate events and return (gate_status, risk_level, risk_score, reason_codes, combined_flags, explanation)."""
        reasons: list[str] = []
        flags = list(uncertainty_flags)

        # 1. Freshness and Coverage Fail-Safe Check
        if data_freshness is DataFreshnessStatus.MISSING:
            reasons.append(NewsRiskReasonCode.RESEARCH_DATA_MISSING_UNKNOWN.value)
            if self.config.fail_safe_on_unknown:
                return (
                    NewsRiskGateStatus.UNKNOWN,
                    NewsRiskLevel.MEDIUM,
                    0.50,
                    tuple(reasons),
                    tuple(flags),
                    "Research data is missing for candidate symbol at decision timestamp; failing safe.",
                )

        if data_freshness is DataFreshnessStatus.STALE:
            reasons.append(NewsRiskReasonCode.RESEARCH_DATA_STALE_UNKNOWN.value)
            if self.config.fail_safe_on_unknown:
                return (
                    NewsRiskGateStatus.UNKNOWN,
                    NewsRiskLevel.MEDIUM,
                    0.50,
                    tuple(reasons),
                    tuple(flags),
                    "Research data is stale beyond maximum allowable policy window; failing safe.",
                )

        if data_freshness is DataFreshnessStatus.FUTURE_REJECTED:
            reasons.append(NewsRiskReasonCode.RESEARCH_DATA_FUTURE_REJECTED.value)
            return (
                NewsRiskGateStatus.ERROR,
                NewsRiskLevel.HIGH,
                0.75,
                tuple(reasons),
                tuple(flags),
                "Candidate decision time precedes evidence publication; causal check rejected.",
            )

        if coverage_status is CoverageStatus.UNAVAILABLE:
            reasons.append(NewsRiskReasonCode.SYMBOL_COVERAGE_UNAVAILABLE.value)
            if self.config.fail_safe_on_unknown:
                return (
                    NewsRiskGateStatus.UNKNOWN,
                    NewsRiskLevel.MEDIUM,
                    0.50,
                    tuple(reasons),
                    tuple(flags),
                    "No news or exchange filing coverage is configured for candidate symbol.",
                )

        # 2. Clustered Conflict and Syndication Evaluation
        for cluster in clusters:
            if cluster.has_conflict:
                if NewsRiskReasonCode.CONFLICTING_SOURCES_WARN.value not in reasons:
                    reasons.append(NewsRiskReasonCode.CONFLICTING_SOURCES_WARN.value)
                if "CONFLICTING_SOURCES" not in flags:
                    flags.append("CONFLICTING_SOURCES")

        # 3. Deduplicate events by cluster / event identity to prevent syndicated inflation
        # If clusters provided, take primary events; otherwise evaluate all events
        eval_events = [c.primary_event for c in clusters] if clusters else list(events)

        # 4. Evaluate Event Categories and Subtypes
        blocking_reasons: list[str] = []
        warning_reasons: list[str] = []
        max_adverse_importance = 0.0

        for ev in eval_events:
            cat = str(ev.attributes.get("category", ev.event_type.value))
            sub = str(ev.attributes.get("subtype", ""))
            is_rumor = bool(ev.attributes.get("is_rumor", False))
            is_ambiguous = bool(
                ev.attributes.get("is_ambiguous", False)
                or ev.confidence < 0.60
                or "AMBIGUOUS_ENTITY" in ev.attributes.get("uncertainty_flags", ())
            )
            s_score = float(ev.attributes.get("sentiment_score", 0.0))
            importance = float(ev.importance)

            if is_ambiguous:
                if "AMBIGUOUS_ENTITY" not in flags:
                    flags.append("AMBIGUOUS_ENTITY")

            # A. Regulatory & Government Policy
            if cat == EventCategory.REGULATORY_POLICY.value:
                if sub in {
                    EventSubtype.SEBI_ORDER.value,
                    EventSubtype.REGULATORY_BAN.value,
                    EventSubtype.RBI_PENALTY.value,
                    EventSubtype.SHOW_CAUSE.value,
                }:
                    if is_ambiguous:
                        warning_reasons.append(NewsRiskReasonCode.UNCONFIRMED_RUMOR_WARN.value)
                        max_adverse_importance = max(max_adverse_importance, min(0.40, importance * 0.5))
                    elif self.config.block_on_regulatory:
                        blocking_reasons.append(NewsRiskReasonCode.REGULATORY_ENFORCEMENT_BLOCK.value)
                        max_adverse_importance = max(max_adverse_importance, importance)

            # B. Litigation & Insolvency
            elif cat == EventCategory.LITIGATION_DISPUTES.value:
                if sub == EventSubtype.NCLT_INSOLVENCY.value:
                    if is_ambiguous:
                        warning_reasons.append(NewsRiskReasonCode.UNCONFIRMED_RUMOR_WARN.value)
                        max_adverse_importance = max(max_adverse_importance, min(0.40, importance * 0.5))
                    elif self.config.block_on_insolvency:
                        blocking_reasons.append(NewsRiskReasonCode.INSOLVENCY_NCLT_BLOCK.value)
                        max_adverse_importance = max(max_adverse_importance, importance)
                elif sub == EventSubtype.TAX_DEMAND.value:
                    warning_reasons.append(NewsRiskReasonCode.TAX_DEMAND_WARN.value)
                    max_adverse_importance = max(max_adverse_importance, importance * 0.7)
                elif sub in {EventSubtype.COURT_ORDER.value, EventSubtype.DISPUTE.value}:
                    warning_reasons.append(NewsRiskReasonCode.LITIGATION_DISPUTE_WARN.value)
                    max_adverse_importance = max(max_adverse_importance, importance * 0.7)

            # C. Management & Governance
            elif cat == EventCategory.MANAGEMENT_GOVERNANCE.value:
                if sub == EventSubtype.AUDITOR_RESIGNATION.value:
                    if is_ambiguous:
                        warning_reasons.append(NewsRiskReasonCode.UNCONFIRMED_RUMOR_WARN.value)
                        max_adverse_importance = max(max_adverse_importance, min(0.40, importance * 0.5))
                    elif self.config.block_on_governance:
                        blocking_reasons.append(NewsRiskReasonCode.AUDITOR_RESIGNATION_BLOCK.value)
                        max_adverse_importance = max(max_adverse_importance, importance)
                elif sub == EventSubtype.PROMOTER_PLEDGE.value:
                    if s_score < -0.2:
                        if is_ambiguous:
                            warning_reasons.append(NewsRiskReasonCode.UNCONFIRMED_RUMOR_WARN.value)
                            max_adverse_importance = max(max_adverse_importance, min(0.40, importance * 0.5))
                        else:
                            blocking_reasons.append(NewsRiskReasonCode.PROMOTER_CRISIS_BLOCK.value)
                            max_adverse_importance = max(max_adverse_importance, importance)
                    else:
                        warning_reasons.append(NewsRiskReasonCode.MANAGEMENT_CHANGE_WARN.value)
                elif sub in {EventSubtype.MD_CEO_RESIGNATION.value, EventSubtype.BOARD_CHANGE.value}:
                    warning_reasons.append(NewsRiskReasonCode.MANAGEMENT_CHANGE_WARN.value)
                    max_adverse_importance = max(max_adverse_importance, importance * 0.6)

            # D. Operational Disruptions
            elif cat == EventCategory.OPERATIONAL_DISRUPTIONS.value:
                if is_ambiguous:
                    warning_reasons.append(NewsRiskReasonCode.UNCONFIRMED_RUMOR_WARN.value)
                    max_adverse_importance = max(max_adverse_importance, min(0.40, importance * 0.5))
                elif self.config.block_on_severe_disruption:
                    blocking_reasons.append(NewsRiskReasonCode.OPERATIONAL_DISRUPTION_BLOCK.value)
                    max_adverse_importance = max(max_adverse_importance, importance)

            # E. Earnings & Guidance
            elif cat == EventCategory.EARNINGS.value:
                if sub == EventSubtype.EARNINGS_MISS.value:
                    # Check magnitude from quantities
                    raw_qs = ev.attributes.get("quantities", [])
                    severe_drop = False
                    for q in raw_qs:
                        if isinstance(q, dict) and q.get("unit") == "%" and float(q.get("value", 0.0)) >= 30.0 and q.get("direction") == "DOWN":
                            severe_drop = True

                    if severe_drop and self.config.block_on_severe_earnings_collapse:
                        blocking_reasons.append(NewsRiskReasonCode.EARNINGS_COLLAPSE_BLOCK.value)
                        max_adverse_importance = max(max_adverse_importance, importance)
                    elif self.config.warn_on_moderate_miss:
                        warning_reasons.append(NewsRiskReasonCode.EARNINGS_DETERIORATION_WARN.value)
                        max_adverse_importance = max(max_adverse_importance, importance * 0.7)

            # F. Analyst Ratings
            elif cat == EventCategory.ANALYST_RATINGS.value:
                if sub == EventSubtype.ANALYST_DOWNGRADE.value:
                    warning_reasons.append(NewsRiskReasonCode.ANALYST_DOWNGRADE_WARN.value)
                    max_adverse_importance = max(max_adverse_importance, 0.40)

            # G. Rumor / Speculation
            if is_rumor or cat == EventCategory.RUMOR_SPECULATION.value:
                if "UNCONFIRMED_RUMOR" not in flags:
                    flags.append("UNCONFIRMED_RUMOR")
                if self.config.warn_on_unconfirmed_rumor and NewsRiskReasonCode.UNCONFIRMED_RUMOR_WARN.value not in warning_reasons:
                    warning_reasons.append(NewsRiskReasonCode.UNCONFIRMED_RUMOR_WARN.value)
                    max_adverse_importance = max(max_adverse_importance, 0.35)

            # H. Propagated Sector, Macro & Commodity Effects
            prop_channel = ev.attributes.get("transmission_channel")
            if prop_channel:
                if "SECTOR" in prop_channel or "INDUSTRY" in prop_channel:
                    if NewsRiskReasonCode.SECTOR_CONTAGION_WARN.value not in warning_reasons:
                        warning_reasons.append(NewsRiskReasonCode.SECTOR_CONTAGION_WARN.value)
                    max_adverse_importance = max(max_adverse_importance, importance * 0.6)
                elif "RATES" in prop_channel or "POLICY" in prop_channel or "MONETARY" in prop_channel:
                    if NewsRiskReasonCode.MACRO_HEADWIND_WARN.value not in warning_reasons:
                        warning_reasons.append(NewsRiskReasonCode.MACRO_HEADWIND_WARN.value)
                    max_adverse_importance = max(max_adverse_importance, importance * 0.6)
                elif "COMMODITY" in prop_channel or "CRUDE" in prop_channel:
                    if NewsRiskReasonCode.COMMODITY_PRICE_SHOCK_WARN.value not in warning_reasons:
                        warning_reasons.append(NewsRiskReasonCode.COMMODITY_PRICE_SHOCK_WARN.value)
                    max_adverse_importance = max(max_adverse_importance, importance * 0.6)


        # 5. Outcome Resolution
        all_reasons = []
        for r in blocking_reasons:
            if r not in all_reasons:
                all_reasons.append(r)
        for r in warning_reasons:
            if r not in all_reasons:
                all_reasons.append(r)
        for r in reasons:
            if r not in all_reasons:
                all_reasons.append(r)

        # Risk score calculation
        if blocking_reasons:
            risk_score = round(max(0.85, max_adverse_importance), 3)
            risk_level = NewsRiskLevel.CRITICAL if risk_score >= self.config.critical_risk_threshold else NewsRiskLevel.HIGH
            gate_status = NewsRiskGateStatus.BLOCK
            explanation = f"News risk policy BLOCK triggered: {', '.join(blocking_reasons)}."

        elif warning_reasons:
            risk_score = round(min(0.75, max(0.40, max_adverse_importance)), 3)
            risk_level = NewsRiskLevel.MEDIUM if risk_score < self.config.high_risk_threshold else NewsRiskLevel.HIGH
            gate_status = NewsRiskGateStatus.WARN
            prop_notes = [str(ev.attributes.get("propagation_explanation", "")) for ev in eval_events if ev.attributes.get("propagation_explanation")]
            detail = f" Context: {'; '.join(prop_notes)}." if prop_notes else ""
            explanation = f"News risk WARN triggered: {', '.join(warning_reasons)}.{detail} Candidate requires caution."

        else:
            risk_score = 0.05 if eval_events else 0.0
            risk_level = NewsRiskLevel.NONE
            gate_status = NewsRiskGateStatus.CLEAR
            all_reasons.append(NewsRiskReasonCode.NO_ADVERSE_EVENTS_CLEAR.value)
            explanation = "Adequate fresh news coverage evaluated with no qualifying adverse risk conditions."

        return (
            gate_status,
            risk_level,
            risk_score,
            tuple(all_reasons),
            tuple(flags),
            explanation,
        )

