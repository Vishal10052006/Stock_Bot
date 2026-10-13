"""Tests for Sector Taxonomy, Cross-Stock Propagation, and News Intelligence Integration.

Verifies:
1. Sector classification and peer resolution.
2. Macro transmission (RBI rate policy, Crude oil shocks, FX/INR).
3. Intra-sector peer contagion (IT guidance warnings, Banking governance).
4. Materiality scoring and explainability.
5. Point-in-time causality and lookahead prevention.
6. NewsRiskGate evaluation of propagated warnings and reason codes.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import pytest

from research.contracts import ResearchDocument, ResearchEvent
from research.events.taxonomy import EventType
from research.events.scoring import MaterialityScorer
from research.sectors.propagation import (
    SectorCategory,
    SectorPropagationEngine,
    SYMBOL_SECTOR_MAP,
)
from trading.risk.news_risk_contracts import (
    DataFreshnessStatus,
    NewsRiskGateStatus,
    NewsRiskLevel,
)
from trading.risk.news_risk_gate import NewsRiskGate
from trading.risk.news_risk_policy import NewsRiskPolicyConfig, NewsRiskPolicyEngine


def test_sector_classification_and_peers():
    engine = SectorPropagationEngine()

    assert engine.get_sector("TCS") == SectorCategory.IT
    assert engine.get_sector("INFY") == SectorCategory.IT
    assert engine.get_sector("HDFCBANK") == SectorCategory.BANKING
    assert engine.get_sector("ASIANPAINT") == SectorCategory.PAINTS
    assert engine.get_sector("RELIANCE") == SectorCategory.ENERGY

    it_peers = engine.get_peers("TCS")
    assert "INFY" in it_peers
    assert "WIPRO" in it_peers
    assert "TCS" not in it_peers

    bank_peers = engine.get_peers("HDFCBANK")
    assert "ICICIBANK" in bank_peers
    assert "SBIN" in bank_peers


def test_macro_transmission_crude_oil_to_paints():
    engine = SectorPropagationEngine()
    now_utc = datetime(2026, 10, 12, 10, 0, tzinfo=timezone.utc)

    # Crude oil price shock event
    crude_event = ResearchEvent(
        event_id="CRUDE-SPIKE-001",
        document_id="DOC-CRUDE-001",
        event_type=EventType.MACRO,
        symbol="MACRO",
        event_time=now_utc,
        available_at=now_utc,
        importance=0.85,
        confidence=0.90,
        evidence="Brent crude surges 8% to $92 following geopolitical supply disruption.",
        attributes={"commodity": "crude_oil", "movement": "surge"},
    )

    # Asian Paints is heavily affected by crude oil prices (monomer inputs)
    prop = engine.evaluate_cross_stock_impact(crude_event, "ASIANPAINT")
    assert prop is not None
    assert prop.target_symbol == "ASIANPAINT"
    assert prop.transmission_channel == "COMMODITY_INPUT_COST"
    assert prop.derived_importance > 0.50
    assert "Asian Paints" in prop.explanation or "PAINTS" in prop.explanation
    assert prop.attenuation_factor == 0.80

    # IT stocks have neutral transmission from crude
    prop_it = engine.evaluate_cross_stock_impact(crude_event, "TCS")
    assert prop_it is None


def test_macro_transmission_rbi_rate_hike():
    engine = SectorPropagationEngine()
    now_utc = datetime(2026, 10, 12, 10, 0, tzinfo=timezone.utc)

    rbi_event = ResearchEvent(
        event_id="RBI-MPC-HIKE-001",
        document_id="DOC-RBI-001",
        event_type=EventType.MACRO,
        symbol="MACRO",
        event_time=now_utc,
        available_at=now_utc,
        importance=0.90,
        confidence=0.95,
        evidence="RBI MPC unexpected 25 bps repo rate hike citing inflation trajectory.",
        attributes={"regulator": "RBI", "policy": "rate_hike"},
    )

    # Banking sector affected
    prop_bank = engine.evaluate_cross_stock_impact(rbi_event, "HDFCBANK")
    assert prop_bank is not None
    assert prop_bank.transmission_channel == "MACRO_RATE_CYCLE"
    assert prop_bank.derived_importance >= 0.70

    # Auto sector affected (interest rate sensitivity for auto loans)
    prop_auto = engine.evaluate_cross_stock_impact(rbi_event, "TATAMOTORS")
    assert prop_auto is not None
    assert prop_auto.transmission_channel == "MACRO_RATE_CYCLE"


def test_intra_sector_peer_contagion_it_guidance():
    engine = SectorPropagationEngine()
    now_utc = datetime(2026, 10, 12, 10, 0, tzinfo=timezone.utc)

    # INFY cuts revenue guidance
    infy_event = ResearchEvent(
        event_id="INFY-WARN-001",
        document_id="DOC-INFY-001",
        event_type=EventType.GUIDANCE,
        symbol="INFY",
        event_time=now_utc,
        available_at=now_utc,
        importance=0.80,
        confidence=0.92,
        evidence="Infosys slashes annual revenue guidance to 1-2.5% amid client decision deferrals.",
        attributes={"guidance_direction": "downward"},
    )

    # Contagion to TCS
    prop_tcs = engine.evaluate_cross_stock_impact(infy_event, "TCS")
    assert prop_tcs is not None
    assert prop_tcs.transmission_channel == "INTRA_SECTOR_PEER_CONTAGION"
    assert prop_tcs.source_symbol == "INFY"
    assert prop_tcs.target_symbol == "TCS"
    assert prop_tcs.attenuation_factor == 0.70
    assert pytest.approx(prop_tcs.derived_importance, 0.01) == 0.80 * 0.70

    # Contagion should not propagate to unrelated sector (e.g. HDFCBANK)
    prop_hdfc = engine.evaluate_cross_stock_impact(infy_event, "HDFCBANK")
    assert prop_hdfc is None


def test_materiality_scoring_factors():
    scorer = MaterialityScorer()

    # Highly material: Regulatory sanction from official exchange filing
    high_score = scorer.compute_materiality(
        event_type=EventType.REGULATORY,
        source_id="nse-corporate-announcements",
        base_importance=0.90,
        confidence=0.95,
        is_novel=True,
    )
    assert high_score > 0.80

    # Lower materiality: General commentary from secondary news with lower confidence
    low_score = scorer.compute_materiality(
        event_type=EventType.ANALYST_RATING,
        source_id="secondary-news-commentary",
        base_importance=0.40,
        confidence=0.60,
        is_novel=False,
    )
    assert low_score < 0.60
    assert low_score < high_score


def test_news_risk_gate_evaluates_propagated_macro_warning():
    policy = NewsRiskPolicyEngine()
    gate = NewsRiskGate(policy_engine=policy)

    t_pub = datetime(2026, 10, 12, 8, 30, tzinfo=timezone.utc)
    t_decision = datetime(2026, 10, 12, 9, 15, tzinfo=timezone.utc)

    # Crude oil shock event
    crude_event = ResearchEvent(
        event_id="CRUDE-OIL-SURGE-101",
        document_id="DOC-CRUDE-101",
        event_type=EventType.MACRO,
        symbol="MACRO",
        event_time=t_pub,
        available_at=t_pub,
        importance=0.85,
        confidence=0.90,
        evidence="Crude oil spikes above 90 dollars per barrel amid supply disruptions.",
        attributes={"commodity": "crude_oil"},
    )

    assessment = gate.evaluate(
        symbol="ASIANPAINT",
        decision_time=t_decision,
        events=(crude_event,),
        persist=False,
    )

    # Gate must produce WARN and COMMODITY_PRICE_SHOCK_WARN
    assert assessment.gate_status == NewsRiskGateStatus.WARN
    assert assessment.risk_level in {NewsRiskLevel.MEDIUM, NewsRiskLevel.HIGH}
    assert "COMMODITY_PRICE_SHOCK_WARN" in assessment.reason_codes
    assert "Asian Paints" in assessment.explanation or "crude" in assessment.explanation.lower()
    assert assessment.data_freshness == DataFreshnessStatus.FRESH


def test_news_risk_gate_evaluates_propagated_peer_contagion():
    policy = NewsRiskPolicyEngine()
    gate = NewsRiskGate(policy_engine=policy)

    t_pub = datetime(2026, 10, 12, 9, 0, tzinfo=timezone.utc)
    t_decision = datetime(2026, 10, 12, 9, 30, tzinfo=timezone.utc)

    # Infosys downward guidance
    infy_event = ResearchEvent(
        event_id="INFY-DOWN-102",
        document_id="DOC-INFY-102",
        event_type=EventType.GUIDANCE,
        symbol="INFY",
        event_time=t_pub,
        available_at=t_pub,
        importance=0.82,
        confidence=0.90,
        evidence="Infosys cuts annual revenue guidance sharply.",
        attributes={"guidance_direction": "downward"},
    )

    assessment = gate.evaluate(
        symbol="TCS",
        decision_time=t_decision,
        events=(infy_event,),
        persist=False,
    )

    assert assessment.gate_status == NewsRiskGateStatus.WARN
    assert "SECTOR_CONTAGION_WARN" in assessment.reason_codes
    assert "INFY" in assessment.explanation


def test_strict_point_in_time_causality_prevents_leakage():
    gate = NewsRiskGate()

    t_pub = datetime(2026, 10, 12, 10, 0, tzinfo=timezone.utc)
    t_early_decision = datetime(2026, 10, 12, 9, 15, tzinfo=timezone.utc)

    # Future event that occurs or becomes available at 10:00 UTC
    future_event = ResearchEvent(
        event_id="FUTURE-EVENT-103",
        document_id="DOC-FUTURE-103",
        event_type=EventType.REGULATORY,
        symbol="RELIANCE",
        event_time=t_pub,
        available_at=t_pub,
        importance=0.95,
        confidence=0.95,
        evidence="Future regulatory order published at 10:00.",
    )

    # Evaluating at 09:15 UTC MUST NOT see this future event
    assessment = gate.evaluate(
        symbol="RELIANCE",
        decision_time=t_early_decision,
        events=(future_event,),
        persist=False,
    )

    assert assessment.gate_status == NewsRiskGateStatus.CLEAR
    assert assessment.risk_level == NewsRiskLevel.NONE
    assert len(assessment.event_ids) == 0
    assert "FUTURE-EVENT-103" not in assessment.reason_codes
