"""Comprehensive unit and regression tests for live snapshot consistency and reconciliation.

Covers:
1. Publisher display formatting for LTP, entry, target, and RR (handles None, strings,
   finite numbers, NaN, inf, negative numbers, never raises TypeError).
2. News-risk decisions reconciliation:
   - Clear news with ambiguous entity (news_risk_approved=True, research_valid=True).
   - Adverse news hard-block (news_risk_approved=False, research_valid=False, setup_status=BLOCKED).
   - Ambiguous entity with adverse news (downgraded to WARN / REVIEW_REQUIRED, not hard-blocked).
   - Stale news and missing coverage (fail-safe to UNKNOWN/BLOCK with explicit reason codes).
   - Canonical decision consistency between news-risk gate and publisher output.
3. Canonical signal evidence reconciliation:
   - WAIT signals have null actionable trade levels (entry=None, stop_loss=None, target=None, risk_reward=None).
   - No contradictory claims of 'All 11 V1 hard gates passed' when gates failed.
   - Strategy-cutoff WAIT with all other gates passing (strategy_approved=False, research_valid=True).
   - News-risk-blocked WAIT with strategy ready (strategy_approved=True, research_valid=False).
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import pytest

from scripts.publish_live_review_snapshot import (
    format_display_price,
    format_display_ratio,
    _apply_news_risk_gate_to_candidate,
    _get_live_canonical_decision,
)
from trading.decision.contracts import DecisionGateName, DecisionStatus
from trading.risk.news_risk_contracts import (
    CoverageStatus,
    DataFreshnessStatus,
    NewsRiskGateStatus,
    NewsRiskLevel,
    NewsRiskReasonCode,
)
from trading.risk.news_risk_policy import NewsRiskPolicyConfig, NewsRiskPolicyEngine
from research.contracts.models import EventType, ResearchEvent
from research.events.taxonomy import EventCategory, EventSubtype
from v1_signal.contracts import ConfirmedSetup, V1SetupStatus, V1Signal
from v1_signal.store import SetupStore


UTC = timezone.utc


# ==============================================================================
# 1. PUBLISHER DISPLAY FORMATTING TESTS
# ==============================================================================


class TestPublisherDisplayFormatting:
    """Verifies that format_display_price and format_display_ratio safely handle all inputs."""

    def test_format_display_price_valid_floats(self):
        assert format_display_price(260.5) == "₹260.50"
        assert format_display_price(1000.0) == "₹1000.00"
        assert format_display_price(0.0) == "₹0.00"
        assert format_display_price(0.1234) == "₹0.12"
        assert format_display_price(499.999) == "₹500.00"

    def test_format_display_price_negative(self):
        assert format_display_price(-15.5) == "-₹15.50"

    def test_format_display_price_numeric_strings(self):
        assert format_display_price("262.07") == "₹262.07"
        assert format_display_price("100") == "₹100.00"

    def test_format_display_price_none_and_invalids(self):
        # Never raises TypeError
        assert format_display_price(None) == "None"
        assert format_display_price(None, default="None (WAIT)") == "None (WAIT)"
        assert format_display_price("invalid_price") == "None"
        assert format_display_price("") == "None"
        assert format_display_price(float("nan")) == "None"
        assert format_display_price(float("inf")) == "None"
        assert format_display_price(float("-inf")) == "None"
        assert format_display_price([], default="N/A") == "N/A"
        assert format_display_price({}, default="N/A") == "N/A"

    def test_format_display_ratio_valid_and_invalids(self):
        assert format_display_ratio(2.0) == "2.00R"
        assert format_display_ratio(2.44) == "2.44R"
        assert format_display_ratio("1.5") == "1.50R"
        assert format_display_ratio(None) == "None"
        assert format_display_ratio("bad") == "None"
        assert format_display_ratio(float("nan")) == "None"
        assert format_display_ratio(float("inf")) == "None"

    def test_continuous_terminal_line_formatting_safety(self):
        """Simulate terminal output formatting with None and strange types — must never raise TypeError."""
        for test_ltp in (None, 260.50, "N/A", float("nan")):
            for test_entry in (None, 262.00, "invalid"):
                for test_target in (None, 265.00, float("inf")):
                    for test_rr in (None, 2.0, "bad"):
                        ltp_s = format_display_price(test_ltp, prefix="₹", default="None")
                        entry_s = format_display_price(test_entry, prefix="₹", default="None")
                        target_s = format_display_price(test_target, prefix="₹", default="None")
                        rr_s = format_display_ratio(test_rr, suffix="R", default="None")
                        line = f"[10:00:00] [LIVE_OPEN] ITC: {ltp_s} | Entry: {entry_s} | Target: {target_s} | R:R: {rr_s}"
                        assert isinstance(line, str)
                        assert "TypeError" not in line


# ==============================================================================
# 2. NEWS RISK DECISION RECONCILIATION TESTS
# ==============================================================================


class TestNewsRiskReconciliation:
    """Verifies authoritative news-risk gate and canonical decision agreement."""

    def test_clear_news_with_ambiguous_entity_preserves_approval(self):
        """When news is CLEAR and uncertainty_flags has AMBIGUOUS_ENTITY, news_risk_approved=True

        and research_valid must not be invalidated by news risk.
        """
        gates = {
            "approved": True,
            "states": {
                "tradable": True,
                "data_fresh": True,
                "causal": True,
                "research_valid": True,
                "analysis_valid": True,
                "prediction_valid": True,
                "strategy_approved": True,
                "risk_approved": True,
                "portfolio_approved": True,
                "entry_sl_target_valid": True,
                "rr_valid": True,
            },
            "failed": [],
            "failure_reasons": {},
        }
        signal = {
            "symbol": "ITC",
            "signal": "BUY",
            "confidence": 0.84,
            "setup_status": "PENDING_CONFIRMATION",
            "entry": 262.07,
            "stop_loss": 260.50,
            "target": 265.90,
            "risk_reward": 2.44,
            "supporting_factors": ["RSI healthy."],
            "contradicting_factors": [],
        }
        news_risk = {
            "gate_status": "CLEAR",
            "risk_level": "NONE",
            "risk_score": 0.05,
            "reason_codes": [NewsRiskReasonCode.NO_ADVERSE_EVENTS_CLEAR.value],
            "uncertainty_flags": ["AMBIGUOUS_ENTITY"],
            "explanation": "Adequate fresh news coverage evaluated with no qualifying adverse risk conditions.",
        }
        canonical_decision = {
            "decision_status": "ELIGIBLE_FOR_REVIEW",
            "status": "ELIGIBLE_FOR_REVIEW",
            "reason_codes": ["ALL_GATES_PASSED"],
            "explanation": "All mandatory gates passed.",
        }

        _apply_news_risk_gate_to_candidate(gates, signal, news_risk, canonical_decision)

        assert gates["news_risk_approved"] is True
        assert gates["states"]["research_valid"] is True
        assert gates["states"]["risk_approved"] is True
        assert "news_risk" not in gates["failed"]
        assert gates["approved"] is True
        assert signal["signal"] == "BUY"
        assert signal["entry"] == 262.07

    def test_adverse_news_hard_block_enforces_wait_and_null_levels(self):
        """When news risk is BLOCK, candidate must be WAIT with null trade levels and research_valid=False."""
        gates = {
            "approved": True,
            "states": {
                "tradable": True,
                "data_fresh": True,
                "causal": True,
                "research_valid": True,
                "analysis_valid": True,
                "prediction_valid": True,
                "strategy_approved": True,
                "risk_approved": True,
                "portfolio_approved": True,
                "entry_sl_target_valid": True,
                "rr_valid": True,
            },
            "failed": [],
            "failure_reasons": {},
        }
        signal = {
            "symbol": "ITC",
            "signal": "BUY",
            "confidence": 0.84,
            "setup_status": "CONFIRMED",
            "entry": 262.07,
            "stop_loss": 260.50,
            "target": 265.90,
            "risk_reward": 2.44,
            "supporting_factors": [
                "RSI healthy.",
                "All 11 V1 hard gates passed (Tradable, Causal, Strategy, Risk, Portfolio).",
            ],
            "contradicting_factors": [],
        }
        news_risk = {
            "gate_status": "BLOCK",
            "risk_level": "CRITICAL",
            "risk_score": 0.95,
            "reason_codes": [NewsRiskReasonCode.REGULATORY_ENFORCEMENT_BLOCK.value],
            "explanation": "Regulatory ban active against symbol.",
        }
        canonical_decision = {
            "decision_status": "BLOCKED",
            "status": "BLOCKED",
            "reason_codes": [NewsRiskReasonCode.REGULATORY_ENFORCEMENT_BLOCK.value],
            "explanation": "Candidate blocked by: NEWS_RISK_GATE, RISK_LIMITS",
        }

        _apply_news_risk_gate_to_candidate(gates, signal, news_risk, canonical_decision)

        assert gates["approved"] is False
        assert gates["news_risk_approved"] is False
        assert gates["states"]["research_valid"] is False
        assert gates["states"]["risk_approved"] is False
        assert "news_risk" in gates["failed"]
        assert "M3 News Risk Gate BLOCKED" in gates["failure_reasons"]["news_risk"]

        # Signal level invariants for WAIT
        assert signal["signal"] == "WAIT"
        assert signal["confidence"] == 0.0
        assert signal["setup_status"] == "BLOCKED"
        assert signal["entry"] is None
        assert signal["stop_loss"] is None
        assert signal["target"] is None
        assert signal["risk_reward"] is None

        # Contradictory claim removed
        assert "All 11 V1 hard gates passed (Tradable, Causal, Strategy, Risk, Portfolio)." not in signal["supporting_factors"]
        assert any("Hard gates failed" in str(f) for f in signal["contradicting_factors"])

    def test_ambiguous_entity_with_adverse_news_downgrades_to_warn(self):
        """When an adverse event is paired with AMBIGUOUS_ENTITY, policy downgrades from BLOCK to WARN."""
        engine = NewsRiskPolicyEngine(NewsRiskPolicyConfig(block_on_regulatory=True))
        dec_time = datetime(2026, 10, 14, 10, 0, tzinfo=UTC)

        event = ResearchEvent(
            event_id="ev-sebi-ambig-1",
            document_id="doc-1",
            event_type=EventType.REGULATORY,
            symbol="ITC",
            event_time=dec_time - timedelta(minutes=10),
            available_at=dec_time - timedelta(minutes=5),
            importance=0.90,
            confidence=0.45,  # Low confidence / ambiguous
            evidence="SEBI inquiry into unverified entity with possible FMCG ties.",
            attributes={
                "category": EventCategory.REGULATORY_POLICY.value,
                "subtype": EventSubtype.SEBI_ORDER.value,
                "is_ambiguous": True,
                "sentiment_label": "BEARISH",
                "sentiment_score": -0.80,
            },
        )

        gate_st, risk_lvl, score, reasons, flags, expl = engine.evaluate(
            symbol="ITC",
            decision_time=dec_time,
            events=[event],
            data_freshness=DataFreshnessStatus.FRESH,
            coverage_status=CoverageStatus.FULL,
        )

        assert gate_st == NewsRiskGateStatus.WARN
        assert "AMBIGUOUS_ENTITY" in flags
        assert NewsRiskReasonCode.UNCONFIRMED_RUMOR_WARN.value in reasons

        # Now verify publisher handles WARN as non-blocking
        gates = {
            "approved": True,
            "states": {"research_valid": True, "risk_approved": True},
            "failed": [],
            "failure_reasons": {},
        }
        signal = {
            "symbol": "ITC",
            "signal": "BUY",
            "confidence": 0.80,
            "setup_status": "PENDING_CONFIRMATION",
            "entry": 262.0,
            "stop_loss": 260.0,
            "target": 266.0,
            "risk_reward": 2.0,
            "supporting_factors": [],
            "contradicting_factors": [],
        }
        news_payload = {
            "gate_status": "WARN",
            "explanation": expl,
            "reason_codes": list(reasons),
        }
        can_decision = {
            "decision_status": "REVIEW_REQUIRED",
            "status": "REVIEW_REQUIRED",
            "reason_codes": ["REVIEW_REQUIRED"],
        }
        _apply_news_risk_gate_to_candidate(gates, signal, news_payload, can_decision)

        assert gates["news_risk_approved"] is True
        assert gates["states"]["research_valid"] is True
        assert signal["setup_status"] == "REVIEW_REQUIRED"
        assert "news_risk" not in gates["failed"]

    def test_stale_news_and_missing_coverage_fails_safe_with_explicit_codes(self):
        """Stale or unavailable news context fails safe to UNKNOWN with explicit reason codes."""
        engine = NewsRiskPolicyEngine(NewsRiskPolicyConfig(fail_safe_on_unknown=True))
        dec_time = datetime(2026, 10, 14, 10, 0, tzinfo=UTC)

        # 1. Stale news
        st_gate, _, _, st_reasons, _, st_expl = engine.evaluate(
            symbol="ITC",
            decision_time=dec_time,
            events=[],
            data_freshness=DataFreshnessStatus.STALE,
        )
        assert st_gate == NewsRiskGateStatus.UNKNOWN
        assert NewsRiskReasonCode.RESEARCH_DATA_STALE_UNKNOWN.value in st_reasons

        # 2. Missing coverage
        cov_gate, _, _, cov_reasons, _, cov_expl = engine.evaluate(
            symbol="ITC",
            decision_time=dec_time,
            events=[],
            coverage_status=CoverageStatus.UNAVAILABLE,
        )
        assert cov_gate == NewsRiskGateStatus.UNKNOWN
        assert NewsRiskReasonCode.SYMBOL_COVERAGE_UNAVAILABLE.value in cov_reasons

        # Canonical decision helper propagates these explicit reason codes
        news_stale = {
            "gate_status": "UNKNOWN",
            "reason_codes": [NewsRiskReasonCode.RESEARCH_DATA_STALE_UNKNOWN.value],
            "explanation": st_expl,
        }
        can_rec = _get_live_canonical_decision("ITC", dec_time, news_stale, "BUY", 262.0, 260.0, 266.0)
        assert can_rec["decision_status"] == "BLOCKED"
        assert NewsRiskReasonCode.RESEARCH_DATA_STALE_UNKNOWN.value in can_rec["reason_codes"]


# ==============================================================================
# 3. CANONICAL SIGNAL EVIDENCE RECONCILIATION TESTS
# ==============================================================================


class TestCanonicalSignalEvidenceReconciliation:
    """Verifies that WAIT signals, strategy cutoffs, and gate states agree without contradiction."""

    def test_strategy_cutoff_wait_with_all_other_gates_passing(self):
        """When strategy cut-off triggers WAIT but all other gates pass:

        - strategy_approved=False
        - news_risk_approved=True (news was CLEAR)
        - research_valid=True
        - signal=WAIT, levels are None
        - No claim of 'All 11 V1 hard gates passed'
        - Explanation derived from canonical decision
        """
        now_dt = datetime(2026, 10, 14, 15, 0, tzinfo=UTC)
        gates = {
            "approved": False,
            "states": {
                "tradable": True,
                "data_fresh": True,
                "causal": True,
                "research_valid": True,
                "analysis_valid": True,
                "prediction_valid": True,
                "strategy_approved": False,
                "risk_approved": True,
                "portfolio_approved": True,
                "entry_sl_target_valid": True,
                "rr_valid": True,
            },
            "failed": ["strategy_approved"],
            "failure_reasons": {
                "strategy_approved": "Intraday cutoff reached (past 14:45 IST); fresh execution blocked."
            },
        }
        signal = {
            "symbol": "ITC",
            "signal": "WAIT",
            "confidence": 0.0,
            "setup_status": "NO_TRADE",
            "entry": 262.07,  # Will be cleared to None
            "stop_loss": 260.50,
            "target": 265.90,
            "risk_reward": 2.44,
            "supporting_factors": [
                "5-minute consolidation breakout above morning VWAP.",
                "All 11 V1 hard gates passed (Tradable, Causal, Strategy, Risk, Portfolio).",
            ],
            "contradicting_factors": [],
        }
        news_risk = {
            "gate_status": "CLEAR",
            "explanation": "Adequate fresh news coverage evaluated with no qualifying adverse risk conditions.",
            "reason_codes": [NewsRiskReasonCode.NO_ADVERSE_EVENTS_CLEAR.value],
        }
        canonical_decision = _get_live_canonical_decision(
            "ITC",
            now_dt,
            news_risk,
            signal_type="WAIT",
            strategy_approved=False,
        )

        assert canonical_decision["decision_status"] == "BLOCKED"
        assert "STRATEGY_WAIT" in canonical_decision["reason_codes"]
        assert "NEWS_RISK_BLOCKED" not in canonical_decision["reason_codes"]

        _apply_news_risk_gate_to_candidate(gates, signal, news_risk, canonical_decision)

        # Invariants:
        assert gates["news_risk_approved"] is True
        assert gates["states"]["research_valid"] is True
        assert gates["states"]["strategy_approved"] is False
        assert "news_risk" not in gates["failed"]
        assert gates["failed"] == ["strategy_approved"]

        # Signal levels strictly None
        assert signal["signal"] == "WAIT"
        assert signal["entry"] is None
        assert signal["stop_loss"] is None
        assert signal["target"] is None
        assert signal["risk_reward"] is None
        assert signal["confidence"] == 0.0

        # No contradictory text
        assert "All 11 V1 hard gates passed (Tradable, Causal, Strategy, Risk, Portfolio)." not in signal["supporting_factors"]
        assert any("strategy_approved" in str(f) for f in signal["contradicting_factors"])

    def test_news_risk_blocked_wait_with_strategy_ready(self):
        """When strategy generates BUY but news risk blocks candidate:

        - strategy_approved remains True in states (strategy was ready)
        - news_risk_approved=False, research_valid=False
        - candidate signal=WAIT, levels=None
        - overall candidate rejected
        """
        now_dt = datetime(2026, 10, 14, 10, 30, tzinfo=UTC)
        gates = {
            "approved": True,
            "states": {
                "tradable": True,
                "data_fresh": True,
                "causal": True,
                "research_valid": True,
                "analysis_valid": True,
                "prediction_valid": True,
                "strategy_approved": True,
                "risk_approved": True,
                "portfolio_approved": True,
                "entry_sl_target_valid": True,
                "rr_valid": True,
            },
            "failed": [],
            "failure_reasons": {},
        }
        signal = {
            "symbol": "RELIANCE",
            "signal": "BUY",
            "confidence": 0.88,
            "setup_status": "PENDING_CONFIRMATION",
            "entry": 2850.0,
            "stop_loss": 2820.0,
            "target": 2910.0,
            "risk_reward": 2.0,
            "supporting_factors": [
                "Breakout above morning VWAP.",
                "All 11 V1 hard gates passed (Tradable, Causal, Strategy, Risk, Portfolio).",
            ],
            "contradicting_factors": [],
        }
        news_risk = {
            "gate_status": "BLOCK",
            "explanation": "NCLT insolvency proceeding admitted against key subsidiary.",
            "reason_codes": [NewsRiskReasonCode.INSOLVENCY_NCLT_BLOCK.value],
        }
        canonical_decision = _get_live_canonical_decision(
            "RELIANCE",
            now_dt,
            news_risk,
            signal_type="BUY",
            entry=2850.0,
            sl=2820.0,
            target=2910.0,
            strategy_approved=True,
        )

        assert canonical_decision["decision_status"] == "BLOCKED"
        assert NewsRiskReasonCode.INSOLVENCY_NCLT_BLOCK.value in canonical_decision["reason_codes"]

        _apply_news_risk_gate_to_candidate(gates, signal, news_risk, canonical_decision)

        # Strategy was ready, but overall gates failed due to news risk
        assert gates["approved"] is False
        assert gates["states"]["strategy_approved"] is True
        assert gates["news_risk_approved"] is False
        assert gates["states"]["research_valid"] is False
        assert gates["states"]["risk_approved"] is False
        assert "news_risk" in gates["failed"]

        # Signal nullified
        assert signal["signal"] == "WAIT"
        assert signal["entry"] is None
        assert signal["stop_loss"] is None
        assert signal["target"] is None
        assert signal["risk_reward"] is None
        assert signal["setup_status"] == "BLOCKED"
        assert "All 11 V1 hard gates passed (Tradable, Causal, Strategy, Risk, Portfolio)." not in signal["supporting_factors"]
