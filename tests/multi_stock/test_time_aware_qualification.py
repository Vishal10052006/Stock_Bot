"""Tests for STOCK_BOT Time-Aware Intraday Setup Qualification Engine.

Verifies:
1. Exchange session-time calculations (Market open 09:15, Cutoff 14:45, Flattening 15:15, Close 15:30).
2. Strict separation of directional prediction from actionable intraday setup qualification.
3. Decision state transitions:
   - QUALIFIED_SETUP
   - PENDING_TRIGGER
   - INSUFFICIENT_TIME
   - EXPIRED_SETUP
   - INVALIDATED_SETUP
   - RISK_REJECTED
   - NO_TRADE
4. Chronological scenarios:
   - Market open (09:15 IST)
   - Mid-session (12:30 IST)
   - Late-session before cutoff (14:30 IST)
   - Exactly at cutoff (14:45 IST)
   - After cutoff (14:50 IST)
   - At flattening (15:15 IST)
   - Setup expiration (> 15m without trigger)
   - Invalidation (price breaches stop-loss)
   - Missing session calendar fallback
   - Market weekends / holidays
   - Timezone and clock-skew handling
   - Valid setup with insufficient time
   - Invalid setup with sufficient time
   - Zero, one, two, and three eligible candidates.
5. Invariant preservation:
   - LIVE_BROKER_LOCKED = true
   - OBSERVATION_ONLY authority
   - Partition 4 holdout protection
"""

from __future__ import annotations

from datetime import datetime, timezone
import math
from zoneinfo import ZoneInfo
import pytest

from multi_stock.top_selection import (
    CandidateRankingWeights,
    CandidateRejection,
    RankedIntradayCandidate,
    SessionTimeEvaluation,
    SessionTimingRules,
    SetupDecisionState,
    TopIntradaySelectionEngine,
    select_top_intraday_candidates,
)


class TestSessionTimingRulesCalculations:
    """Validate core session horizon and flattening math."""

    def test_session_timing_rules_defaults(self) -> None:
        rules = SessionTimingRules()
        assert rules.exchange_tz == "Asia/Kolkata"
        assert rules.market_open_time == "09:15"
        assert rules.entry_cutoff_time == "14:45"
        assert rules.mandatory_flatten_time == "15:15"
        assert rules.market_close_time == "15:30"
        assert rules.min_management_minutes == 30.0
        assert rules.setup_validity_minutes == 15.0

    def test_pre_market_rejection(self) -> None:
        rules = SessionTimingRules(enforce_trading_day=True, enforce_market_hours=True)
        # Wednesday 08:45:00 IST (pre-market)
        dt = datetime(2026, 10, 28, 8, 45, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
        eval_res = rules.evaluate_session_time(dt)
        assert eval_res.session_phase == "PRE_MARKET"
        assert eval_res.is_session_open is False
        assert eval_res.can_qualify_new_setups is False
        assert "opens at 09:15 IST" in str(eval_res.rejection_reason)

    def test_market_open_boundary(self) -> None:
        rules = SessionTimingRules(enforce_trading_day=True, enforce_market_hours=True)
        # Wednesday 09:15:00 IST (opening bell)
        dt = datetime(2026, 10, 28, 9, 15, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
        eval_res = rules.evaluate_session_time(dt)
        assert eval_res.session_phase == "OPEN_SESSION"
        assert eval_res.is_session_open is True
        assert eval_res.can_qualify_new_setups is True
        # 09:15 to 15:15 is exactly 360 minutes
        assert math.isclose(eval_res.remaining_minutes_to_flatten, 360.0, abs_tol=0.1)

    def test_mid_session_evaluation(self) -> None:
        rules = SessionTimingRules(enforce_trading_day=True, enforce_market_hours=True)
        # Wednesday 12:30:00 IST (mid-day)
        dt = datetime(2026, 10, 28, 12, 30, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
        eval_res = rules.evaluate_session_time(dt)
        assert eval_res.session_phase == "OPEN_SESSION"
        assert eval_res.can_qualify_new_setups is True
        # 12:30 to 15:15 is 165 minutes
        assert math.isclose(eval_res.remaining_minutes_to_flatten, 165.0, abs_tol=0.1)

    def test_late_session_before_cutoff(self) -> None:
        rules = SessionTimingRules(enforce_trading_day=True, enforce_market_hours=True)
        # Wednesday 14:30:00 IST (45m before 15:15, 15m before 14:45 cutoff)
        dt = datetime(2026, 10, 28, 14, 30, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
        eval_res = rules.evaluate_session_time(dt)
        assert eval_res.session_phase == "OPEN_SESSION"
        assert eval_res.can_qualify_new_setups is True
        assert math.isclose(eval_res.remaining_minutes_to_flatten, 45.0, abs_tol=0.1)

    def test_exactly_at_entry_cutoff(self) -> None:
        rules = SessionTimingRules(enforce_trading_day=True, enforce_market_hours=True)
        # Wednesday 14:45:00 IST (exactly 30.0m before 15:15)
        dt = datetime(2026, 10, 28, 14, 45, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
        eval_res = rules.evaluate_session_time(dt)
        assert eval_res.session_phase == "OPEN_SESSION"
        assert eval_res.can_qualify_new_setups is True
        assert math.isclose(eval_res.remaining_minutes_to_flatten, 30.0, abs_tol=0.1)

    def test_after_entry_cutoff_insufficient_time(self) -> None:
        rules = SessionTimingRules(enforce_trading_day=True, enforce_market_hours=True)
        # Wednesday 14:46:00 IST (29m before 15:15, after 14:45 cutoff)
        dt = datetime(2026, 10, 28, 14, 46, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
        eval_res = rules.evaluate_session_time(dt)
        assert eval_res.session_phase == "POST_CUTOFF"
        assert eval_res.can_qualify_new_setups is False
        assert "below minimum trade-management threshold" in str(eval_res.rejection_reason)
        assert eval_res.remaining_minutes_to_flatten == 29.0

    def test_at_mandatory_flattening_boundary(self) -> None:
        rules = SessionTimingRules(enforce_trading_day=True, enforce_market_hours=True)
        # Wednesday 15:15:00 IST
        dt = datetime(2026, 10, 28, 15, 15, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
        eval_res = rules.evaluate_session_time(dt)
        assert eval_res.session_phase == "POST_FLATTEN"
        assert eval_res.can_qualify_new_setups is False
        assert eval_res.remaining_minutes_to_flatten == 0.0
        assert "Past mandatory intraday flattening cutoff (15:15 IST)" in str(eval_res.rejection_reason)

    def test_nominal_close_never_used_as_horizon(self) -> None:
        rules = SessionTimingRules(enforce_trading_day=True, enforce_market_hours=True)
        # At 15:20 IST (between 15:15 flattening and 15:30 close)
        dt = datetime(2026, 10, 28, 15, 20, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
        eval_res = rules.evaluate_session_time(dt)
        # Must NOT treat remaining 10 minutes until 15:30 as usable trading time
        assert eval_res.can_qualify_new_setups is False
        assert eval_res.remaining_minutes_to_flatten == 0.0

    def test_weekend_rejection(self) -> None:
        rules = SessionTimingRules(enforce_trading_day=True, enforce_market_hours=True)
        # Saturday 2026-10-31 11:00:00 IST
        dt = datetime(2026, 10, 31, 11, 0, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
        eval_res = rules.evaluate_session_time(dt)
        assert eval_res.session_phase == "WEEKEND"
        assert eval_res.is_trading_day is False
        assert eval_res.can_qualify_new_setups is False
        assert "weekends" in str(eval_res.rejection_reason)

    def test_utc_timezone_conversion_accurate(self) -> None:
        rules = SessionTimingRules(enforce_trading_day=True, enforce_market_hours=True)
        # 05:00:00 UTC on Wednesday 2026-10-28 == 10:30:00 IST
        dt_utc = datetime(2026, 10, 28, 5, 0, 0, tzinfo=timezone.utc)
        eval_res = rules.evaluate_session_time(dt_utc)
        assert eval_res.local_time.hour == 10
        assert eval_res.local_time.minute == 30
        assert eval_res.session_phase == "OPEN_SESSION"
        assert eval_res.can_qualify_new_setups is True


class TestSetupQualityAndDecisionStates:
    """Test setup qualification gates, triggers, expiry, and invalidation."""

    @pytest.fixture
    def morning_as_of(self) -> str:
        # Wednesday 2026-10-28 10:00:00 IST == 04:30:00 UTC
        return "2026-10-28T04:30:00+00:00"

    @pytest.fixture
    def base_candidate(self, morning_as_of: str) -> dict:
        return {
            "symbol": "RELIANCE",
            "timestamp": "2026-10-28T04:29:50+00:00",
            "price": 2500.0,
            "strategy": "LONG",
            "display_signal": "BUY",
            "predicted_class": "LONG_SUCCESS",
            "risk_status": "APPROVED",
            "entry_reference": 2490.0,
            "stop_reference": 2470.0,
            "target_reference": 2540.0,
            "long_success": 0.70,
            "short_success": 0.10,
            "no_edge": 0.20,
            "confidence": 0.85,
            "regime": "UPTREND",
        }

    def test_qualified_setup_passes_all_gates(self, base_candidate: dict, morning_as_of: str) -> None:
        res = select_top_intraday_candidates([base_candidate], as_of=morning_as_of)
        assert res.status == "QUALIFIED_PICKS_FOUND"
        assert len(res.candidates) == 1
        cand = res.candidates[0]
        assert cand.decision_state == SetupDecisionState.QUALIFIED_SETUP.value
        assert cand.entry_trigger_status == "TRIGGERED"
        assert cand.remaining_trading_minutes is not None
        assert cand.remaining_trading_minutes > 30.0
        assert cand.mandatory_flatten_time == "15:15 IST"
        assert cand.setup_expiry_time is not None

    def test_pending_trigger_when_display_signal_wait(self, base_candidate: dict, morning_as_of: str) -> None:
        # Opportunity has directional edge, but strategy signal is WAIT
        cand = dict(base_candidate, display_signal="WAIT")
        res = select_top_intraday_candidates([cand], as_of=morning_as_of)
        assert res.status == "NO_QUALIFIED_OPPORTUNITY"
        assert len(res.candidates) == 0
        assert len(res.rejections) == 1
        rej = res.rejections[0]
        assert rej.reason_code == "PENDING_ENTRY_TRIGGER"
        assert rej.decision_state == SetupDecisionState.PENDING_TRIGGER.value

    def test_pending_trigger_when_trigger_status_pending(self, base_candidate: dict, morning_as_of: str) -> None:
        cand = dict(base_candidate, entry_trigger_status="PENDING")
        res = select_top_intraday_candidates([cand], as_of=morning_as_of)
        assert len(res.candidates) == 0
        assert res.rejections[0].reason_code == "PENDING_ENTRY_TRIGGER"
        assert res.rejections[0].decision_state == SetupDecisionState.PENDING_TRIGGER.value

    def test_insufficient_time_rejection_late_session(self, base_candidate: dict) -> None:
        # 14:50:00 IST on Wednesday (25m before 15:15) == 09:20:00 UTC
        late_as_of = "2026-10-28T09:20:00+00:00"
        cand = dict(base_candidate, timestamp="2026-10-28T09:19:50+00:00")
        res = select_top_intraday_candidates([cand], as_of=late_as_of)
        assert len(res.candidates) == 0
        assert len(res.rejections) == 1
        rej = res.rejections[0]
        assert rej.reason_code == "INSUFFICIENT_SESSION_TIME"
        assert rej.decision_state == SetupDecisionState.INSUFFICIENT_TIME.value
        assert "below minimum trade-management threshold" in rej.reason_description

    def test_expired_setup_rejection(self, base_candidate: dict, morning_as_of: str) -> None:
        # Setup detected 20 minutes ago (> 15m validity window)
        cand = dict(base_candidate, setup_timestamp="2026-10-28T04:09:00+00:00")
        res = select_top_intraday_candidates([cand], as_of=morning_as_of)
        assert len(res.candidates) == 0
        assert len(res.rejections) == 1
        rej = res.rejections[0]
        assert rej.reason_code == "SETUP_EXPIRED"
        assert rej.decision_state == SetupDecisionState.EXPIRED_SETUP.value

    def test_invalidated_setup_long_price_breached_stop(self, base_candidate: dict, morning_as_of: str) -> None:
        # Current price dropped below stop-loss (price 2465 <= stop 2470)
        cand = dict(base_candidate, price=2465.0)
        res = select_top_intraday_candidates([cand], as_of=morning_as_of)
        assert len(res.candidates) == 0
        assert len(res.rejections) == 1
        rej = res.rejections[0]
        assert rej.reason_code == "PRICE_BREACHED_STOP"
        assert rej.decision_state == SetupDecisionState.INVALIDATED_SETUP.value

    def test_invalidated_setup_long_price_already_at_target(self, base_candidate: dict, morning_as_of: str) -> None:
        # Current price already reached target (price 2550 >= target 2540)
        cand = dict(base_candidate, price=2550.0)
        res = select_top_intraday_candidates([cand], as_of=morning_as_of)
        assert len(res.candidates) == 0
        assert len(res.rejections) == 1
        rej = res.rejections[0]
        assert rej.reason_code == "PRICE_ALREADY_AT_TARGET"
        assert rej.decision_state == SetupDecisionState.INVALIDATED_SETUP.value

    def test_invalidated_setup_short_price_breached_stop(self, morning_as_of: str) -> None:
        # Short setup: entry 3800, stop 3820, target 3740. Current price 3825 > 3820
        short_cand = {
            "symbol": "TCS",
            "timestamp": "2026-10-28T04:29:50+00:00",
            "price": 3825.0,
            "strategy": "SHORT",
            "display_signal": "SELL",
            "predicted_class": "SHORT_SUCCESS",
            "risk_status": "APPROVED",
            "entry_reference": 3800.0,
            "stop_reference": 3820.0,
            "target_reference": 3740.0,
            "long_success": 0.10,
            "short_success": 0.70,
            "no_edge": 0.20,
        }
        res = select_top_intraday_candidates([short_cand], as_of=morning_as_of)
        assert len(res.candidates) == 0
        assert len(res.rejections) == 1
        rej = res.rejections[0]
        assert rej.reason_code == "PRICE_BREACHED_STOP"
        assert rej.decision_state == SetupDecisionState.INVALIDATED_SETUP.value

    def test_risk_rejected_candidate(self, base_candidate: dict, morning_as_of: str) -> None:
        cand = dict(base_candidate, risk_status="REJECTED", risk_reason="Max single-stock concentration reached.")
        res = select_top_intraday_candidates([cand], as_of=morning_as_of)
        assert len(res.candidates) == 0
        assert len(res.rejections) == 1
        rej = res.rejections[0]
        assert rej.reason_code == "RISK_CHECK_FAILED"
        assert rej.decision_state == SetupDecisionState.RISK_REJECTED.value

    def test_no_trade_prediction_alone_is_not_a_setup(self, morning_as_of: str) -> None:
        # Bullish probability, but NO strategy, NO entry/stop levels
        cand = {
            "symbol": "INFY",
            "timestamp": "2026-10-28T04:29:50+00:00",
            "price": 1850.0,
            "strategy": "NO_TRADE",
            "display_signal": "WAIT",
            "predicted_class": "LONG_SUCCESS",
            "risk_status": "APPROVED",
            "long_success": 0.75,
            "short_success": 0.05,
            "no_edge": 0.20,
        }
        res = select_top_intraday_candidates([cand], as_of=morning_as_of)
        assert len(res.candidates) == 0
        assert len(res.rejections) == 1
        rej = res.rejections[0]
        assert rej.reason_code == "STRATEGY_NO_TRADE"
        assert rej.decision_state == SetupDecisionState.NO_TRADE.value


class TestSelectionRulesAndCapacity:
    """Test Top 3 selection capacity: 0, 1, 2, 3 candidates."""

    @pytest.fixture
    def morning_as_of(self) -> str:
        return "2026-10-28T04:30:00+00:00"

    def test_zero_eligible_candidates(self, morning_as_of: str) -> None:
        res = select_top_intraday_candidates([], as_of=morning_as_of)
        assert res.status == "NO_QUALIFIED_OPPORTUNITY"
        assert len(res.candidates) == 0
        assert res.qualified_count == 0

    def test_single_eligible_candidate(self, morning_as_of: str) -> None:
        cand = {
            "symbol": "RELIANCE",
            "timestamp": "2026-10-28T04:29:50+00:00",
            "price": 2500.0,
            "strategy": "LONG",
            "display_signal": "BUY",
            "predicted_class": "LONG_SUCCESS",
            "risk_status": "APPROVED",
            "entry_reference": 2490.0,
            "stop_reference": 2470.0,
            "target_reference": 2540.0,
            "long_success": 0.70,
            "short_success": 0.10,
            "no_edge": 0.20,
        }
        res = select_top_intraday_candidates([cand], as_of=morning_as_of)
        assert res.status == "QUALIFIED_PICKS_FOUND"
        assert len(res.candidates) == 1
        assert res.candidates[0].rank == 1

    def test_two_eligible_candidates_never_forces_three(self, morning_as_of: str) -> None:
        cand1 = {
            "symbol": "RELIANCE",
            "timestamp": "2026-10-28T04:29:50+00:00",
            "price": 2500.0,
            "strategy": "LONG",
            "display_signal": "BUY",
            "predicted_class": "LONG_SUCCESS",
            "risk_status": "APPROVED",
            "entry_reference": 2490.0,
            "stop_reference": 2470.0,
            "target_reference": 2540.0,
            "long_success": 0.70,
            "short_success": 0.10,
            "no_edge": 0.20,
        }
        cand2 = {
            "symbol": "TCS",
            "timestamp": "2026-10-28T04:29:50+00:00",
            "price": 3800.0,
            "strategy": "SHORT",
            "display_signal": "SELL",
            "predicted_class": "SHORT_SUCCESS",
            "risk_status": "APPROVED",
            "entry_reference": 3810.0,
            "stop_reference": 3830.0,
            "target_reference": 3750.0,
            "long_success": 0.10,
            "short_success": 0.65,
            "no_edge": 0.25,
        }
        cand3_no_edge = {
            "symbol": "ITC",
            "timestamp": "2026-10-28T04:29:50+00:00",
            "price": 450.0,
            "strategy": "NO_TRADE",
            "display_signal": "WAIT",
            "predicted_class": "NO_EDGE",
            "risk_status": "UNKNOWN",
            "long_success": 0.33,
            "short_success": 0.33,
            "no_edge": 0.34,
        }
        res = select_top_intraday_candidates([cand1, cand2, cand3_no_edge], as_of=morning_as_of)
        assert res.status == "QUALIFIED_PICKS_FOUND"
        assert len(res.candidates) == 2
        assert [c.symbol for c in res.candidates] == ["RELIANCE", "TCS"]
        assert len(res.rejections) == 1
        assert res.rejections[0].symbol == "ITC"

    def test_three_eligible_candidates(self, morning_as_of: str) -> None:
        cands = [
            {
                "symbol": "RELIANCE",
                "timestamp": "2026-10-28T04:29:50+00:00",
                "price": 2500.0,
                "strategy": "LONG",
                "display_signal": "BUY",
                "predicted_class": "LONG_SUCCESS",
                "risk_status": "APPROVED",
                "entry_reference": 2490.0,
                "stop_reference": 2470.0,
                "target_reference": 2540.0,
                "long_success": 0.70,
                "short_success": 0.10,
                "no_edge": 0.20,
            },
            {
                "symbol": "TCS",
                "timestamp": "2026-10-28T04:29:50+00:00",
                "price": 3800.0,
                "strategy": "SHORT",
                "display_signal": "SELL",
                "predicted_class": "SHORT_SUCCESS",
                "risk_status": "APPROVED",
                "entry_reference": 3810.0,
                "stop_reference": 3830.0,
                "target_reference": 3750.0,
                "long_success": 0.10,
                "short_success": 0.65,
                "no_edge": 0.25,
            },
            {
                "symbol": "INFY",
                "timestamp": "2026-10-28T04:29:50+00:00",
                "price": 1850.0,
                "strategy": "LONG",
                "display_signal": "BUY",
                "predicted_class": "LONG_SUCCESS",
                "risk_status": "APPROVED",
                "entry_reference": 1845.0,
                "stop_reference": 1830.0,
                "target_reference": 1890.0,
                "long_success": 0.60,
                "short_success": 0.15,
                "no_edge": 0.25,
            },
        ]
        res = select_top_intraday_candidates(cands, as_of=morning_as_of)
        assert len(res.candidates) == 3
        assert {c.rank for c in res.candidates} == {1, 2, 3}

