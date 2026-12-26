"""Tests verifying remediation of Trade Decision Builder & M3 News Risk Gate limitations.

Covers:
- FIX 1: Conditional Entry Zone Labelling ('CONDITIONAL REFERENCE — NOT APPROVED' on non-confirmed setups).
- FIX 2: Removal of heuristic ATR-based stop-loss and target generation.
- FIX 3: Removal of artificial synthetic news templates (rel-01, rel-02, {sym}-01) and explicit state distinction.
- FIX 4: Removal of hardcoded RELIANCE news-risk fallback; uniform M3 NewsRiskGate evaluation.
"""

from __future__ import annotations

import pytest
from unittest.mock import patch
from datetime import datetime, timezone

from desktop.read_models import build_market_dashboard


@pytest.fixture
def base_snapshot() -> dict:
    return {
        "symbol": "TCS",
        "timestamp": "2026-11-01T10:00:00+05:30",
        "market_state": {
            "session": "REGULAR_TRADING_HOURS",
            "as_of": "2026-11-01T10:00:00+05:30",
            "is_open": True,
        },
        "prices": {
            "TCS": 3500.0,
            "RELIANCE": 2500.0,
            "UNKNOWN_SYM": 100.0,
        },
        "indicators": {
            "TCS": {"atr_14": 15.0, "rsi_14": 52.0},
            "RELIANCE": {"atr_14": 20.0, "rsi_14": 48.0},
            "UNKNOWN_SYM": {"atr_14": 2.0, "rsi_14": 50.0},
        },
        "regimes": {
            "TCS": "TRENDING_BULLISH",
            "RELIANCE": "CONSOLIDATION",
            "UNKNOWN_SYM": "NEUTRAL",
        },
        "candles": {
            "TCS": [{"open": 3495.0, "high": 3505.0, "low": 3490.0, "close": 3500.0, "volume": 120000, "timestamp": "2026-11-01T10:00:00+05:30"}],
            "RELIANCE": [{"open": 2490.0, "high": 2510.0, "low": 2485.0, "close": 2500.0, "volume": 250000, "timestamp": "2026-11-01T10:00:00+05:30"}],
            "UNKNOWN_SYM": [{"open": 99.0, "high": 101.0, "low": 98.0, "close": 100.0, "volume": 5000, "timestamp": "2026-11-01T10:00:00+05:30"}],
        },
        "views": {
            "final_trade_setup": {
                "signal": "WAIT",
                "direction": "WAIT",
                "setup_status": "WAITING FOR CONFIRMATION",
            }
        },
    }


class TestTradeDecisionAndNewsRiskRemediation:
    """Verifies all four defects are eliminated."""

    def test_fix_1_conditional_entry_zone_labelling_on_unconfirmed_setups(self, base_snapshot: dict) -> None:
        """Fix 1: Non-confirmed setups must explicitly label entry zone as CONDITIONAL REFERENCE — NOT APPROVED."""
        for status in ["WAITING FOR CONFIRMATION", "WAIT", "NO_TRADE", "RISK REJECTED / NO_TRADE"]:
            base_snapshot["views"]["final_trade_setup"] = {
                "signal": "WAIT",
                "direction": "STAND_ASIDE",
                "setup_status": status,
                "entry": 3500.0,
            }
            state = build_market_dashboard(market=base_snapshot, symbol="TCS")
            d = state.as_dict()
            setup = d["trade_setup"]

            assert setup["setup_status"] == status
            assert setup["entry_zone"] == "CONDITIONAL REFERENCE — NOT APPROVED"

    def test_fix_1_confirmed_setup_preserves_genuine_entry_zone(self, base_snapshot: dict) -> None:
        """Fix 1: Confirmed setups preserve genuine entry zone calculations."""
        base_snapshot["views"]["final_trade_setup"] = {
            "signal": "BUY",
            "direction": "LONG",
            "setup_status": "CONFIRMED SETUP",
            "entry": 3500.0,
            "stop_loss": 3480.0,
            "target": 3540.0,
        }
        state = build_market_dashboard(market=base_snapshot, symbol="TCS")
        d = state.as_dict()
        setup = d["trade_setup"]

        assert setup["setup_status"] == "CONFIRMED SETUP"
        assert setup["entry_zone"] == "₹3498.50 – ₹3501.50"
        assert setup["stop_loss"] == 3480.0
        assert setup["target_1"] == 3525.0
        assert setup["target_2"] == 3540.0
        assert setup["target_3"] == 3560.0
        assert setup["risk_reward"] == 2.0

    def test_fix_2_no_heuristic_stop_loss_or_targets_when_unconfirmed(self, base_snapshot: dict) -> None:
        """Fix 2: Unconfirmed setups without upstream stop loss must never fabricate ATR stops or targets."""
        base_snapshot["views"]["final_trade_setup"] = {
            "signal": "WAIT",
            "direction": "WAIT",
            "setup_status": "WAITING FOR CONFIRMATION",
            "entry": 3500.0,
            # No stop_loss provided upstream
        }
        state = build_market_dashboard(market=base_snapshot, symbol="TCS")
        d = state.as_dict()
        setup = d["trade_setup"]

        assert setup["stop_loss"] is None
        assert setup["target_1"] is None
        assert setup["target_2"] is None
        assert setup["target_3"] is None
        assert setup["risk_reward"] is None
        assert setup["invalidation_conditions"] == "No stop-loss defined — setup unconfirmed"

    def test_fix_3_no_synthetic_news_fallback_and_clean_empty_state(self, base_snapshot: dict) -> None:
        """Fix 3: When store has no news for a symbol, return empty list and explicit reason without synthetic templates."""
        state = build_market_dashboard(market=base_snapshot, symbol="UNKNOWN_SYM")
        d = state.as_dict()

        # Must not contain rel-01, rel-02 or unknown_sym-01
        doc_ids = [item.get("document_id") for item in d["news_items"]]
        assert "rel-01" not in doc_ids
        assert "rel-02" not in doc_ids
        assert "unknown_sym-01" not in doc_ids
        assert len(d["news_items"]) == 0
        assert d["news_feed_status"] == "EMPTY"
        assert d["news_empty_reason"] == "No historical news items in runtime store for UNKNOWN_SYM"

    def test_fix_3_distinguishes_provider_unavailable(self, base_snapshot: dict) -> None:
        """Fix 3: When news provider errors out, feed status is PROVIDER_UNAVAILABLE with error reason."""
        with patch("dashboard.news_service.NewsDashboardService.get_news_feed", side_effect=RuntimeError("Connection timeout")):
            state = build_market_dashboard(market=base_snapshot, symbol="TCS")
            d = state.as_dict()

            assert len(d["news_items"]) == 0
            assert d["news_feed_status"] == "PROVIDER_UNAVAILABLE"
            assert "News provider unavailable: Connection timeout" in d["news_empty_reason"]

    def test_fix_4_uniform_m3_news_risk_gate_evaluation_without_hardcoded_symbol(self, base_snapshot: dict) -> None:
        """Fix 4: NewsRiskGate evaluates all symbols authoritatively from store rather than hardcoded RELIANCE dict."""
        # 1. RELIANCE should dynamically trigger WARN due to genuine commodity shock events in store
        base_snapshot["views"]["final_trade_setup"] = {}
        state_rel = build_market_dashboard(market=base_snapshot, symbol="RELIANCE")
        d_rel = state_rel.as_dict()

        assert d_rel["news_risk"]["risk_gate_status"] in ("WARN", "BLOCK")
        assert "COMMODITY_PRICE_SHOCK_WARN" in d_rel["news_risk"]["reason_codes"]
        assert "assessment_id" in d_rel["news_risk"]
        assert d_rel["news_risk"]["data_freshness"] == "FRESH"

        # 2. TCS evaluated through the same gate is CLEAR
        state_tcs = build_market_dashboard(market=base_snapshot, symbol="TCS")
        d_tcs = state_tcs.as_dict()

        assert d_tcs["news_risk"]["risk_gate_status"] == "CLEAR"
        assert "assessment_id" in d_tcs["news_risk"]

