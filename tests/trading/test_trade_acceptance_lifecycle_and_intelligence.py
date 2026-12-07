"""Production Test Suite for Trade Acceptance, Lifecycle Tracking & Post-Trade Intelligence.

Tests:
1. Trade Acceptance & Invariant Validation (Live broker locked, eligibility gating).
2. Price Lifecycle Tracking (Target progress, SL distance, holding duration, unrealized PnL).
3. Ambiguous OHLC Bar Detection & Gap-through Stop Loss Mechanics.
4. Automatic Post-Trade Failure Investigation (16-Section Report & Internet Intelligence).
5. REST API Integration (/api/trading/trades/accept, /active, /exit, /performance, /investigation).
6. Frontend UI Semantics & Modal Integration.
"""

from __future__ import annotations

import json
from pathlib import Path
import pytest
from unittest.mock import MagicMock, patch

from trading.investigation.failure_analyzer import (
    FailureInvestigationReport,
    PostTradeFailureInvestigator,
)
from trading.lifecycle.contracts import (
    AcceptedTradeRecord,
    FailureRootCause,
    TradeLifecycleStatus,
    TradeOutcome,
)
from trading.lifecycle.service import TradeLifecycleService


@pytest.fixture
def temp_storage(tmp_path: Path) -> Path:
    d = tmp_path / "trade_lifecycle"
    d.mkdir(parents=True, exist_ok=True)
    return d


@pytest.fixture
def lifecycle_service(temp_storage: Path) -> TradeLifecycleService:
    return TradeLifecycleService(storage_dir=temp_storage)


class TestTradeAcceptanceAndValidation:
    """Validates Section 2: Accept Trade Action & Gating."""

    def test_accept_trade_rejects_unconfirmed_or_stand_aside_setup(self, lifecycle_service: TradeLifecycleService):
        setup_unconfirmed = {
            "symbol": "HDFCBANK",
            "direction": "STAND_ASIDE",
            "setup_status": "WAITING FOR CONFIRMATION",
            "entry": 810.0,
            "stop_loss": 805.0,
            "target_1": 820.0,
        }
        with pytest.raises(ValueError, match="Invalid or ineligible directional action"):
            lifecycle_service.accept_trade(setup_unconfirmed)

    def test_accept_trade_rejects_risk_rejected_setup(self, lifecycle_service: TradeLifecycleService):
        setup_rejected = {
            "symbol": "RELIANCE",
            "direction": "LONG",
            "setup_status": "RISK REJECTED / NO_TRADE",
            "entry": 1340.0,
            "stop_loss": 1320.0,
            "target_1": 1380.0,
        }
        with pytest.raises(ValueError, match="Only confirmed, active setups may be accepted"):
            lifecycle_service.accept_trade(setup_rejected)

    def test_accept_trade_rejects_missing_levels(self, lifecycle_service: TradeLifecycleService):
        setup_missing = {
            "symbol": "TCS",
            "direction": "LONG",
            "setup_status": "CONFIRMED",
            "entry": None,
            "stop_loss": None,
            "target_1": None,
        }
        with pytest.raises(ValueError, match="Incomplete geometry"):
            lifecycle_service.accept_trade(setup_missing)

    def test_accept_eligible_trade_records_immutable_journal(self, lifecycle_service: TradeLifecycleService):
        setup_valid = {
            "symbol": "HDFCBANK",
            "company_name": "HDFC Bank Ltd",
            "direction": "LONG",
            "setup_status": "CONFIRMED",
            "entry": 810.29,
            "stop_loss": 806.80,
            "target_1": 817.27,
            "target_2": 824.25,
            "risk_reward": 2.0,
            "decision_id": "DEC-HDFCBANK-101",
        }
        exec_details = {
            "is_broker_executed": True,
            "actual_entry_price": 810.50,
            "quantity": 100,
            "broker_name": "Groww",
            "brokerage_and_charges": 20.0,
            "user_notes": "Executed on 5m pullback",
        }

        trade = lifecycle_service.accept_trade(setup_valid, exec_details)

        assert trade.symbol == "HDFCBANK"
        assert trade.direction == "LONG"
        assert trade.recommended_entry == 810.29
        assert trade.actual_entry_price == 810.50
        assert trade.actual_quantity == 100
        assert trade.is_broker_executed is True
        assert trade.broker_name == "Groww"
        assert trade.current_trade_status == TradeLifecycleStatus.OPEN
        assert trade.live_broker_locked is True
        assert len(trade.decision_fingerprint) == 64
        assert len(trade.lifecycle_events) == 2


class TestPriceLifecycleAndEventMechanics:
    """Validates Sections 4 & 5: Lifecycle Tracking & Price Event Monitoring."""

    def test_target_progress_and_sl_distance_telemetry(self, lifecycle_service: TradeLifecycleService):
        setup = {
            "symbol": "SBIN",
            "direction": "LONG",
            "setup_status": "CONFIRMED",
            "entry": 800.0,
            "stop_loss": 790.0,
            "target_1": 820.0,
            "target_2": 840.0,
        }
        trade = lifecycle_service.accept_trade(setup, {"actual_entry_price": 800.0, "quantity": 10, "is_broker_executed": True})

        # Tick up to 810.0 (50% progress to Target 1)
        updated = lifecycle_service.update_price_and_evaluate("SBIN", 810.0)
        assert len(updated) == 1
        t1 = updated[0]
        assert t1.current_market_price == 810.0
        assert t1.unrealized_pnl == 100.0  # (810 - 800) * 10
        assert t1.target_progress_pct == 50.0
        assert t1.stop_loss_distance_pts == 20.0  # 810 - 790

    def test_target_hit_transition(self, lifecycle_service: TradeLifecycleService):
        setup = {
            "symbol": "INFY",
            "direction": "LONG",
            "setup_status": "CONFIRMED",
            "entry": 1800.0,
            "stop_loss": 1780.0,
            "target_1": 1840.0,
            "target_2": 1880.0,
        }
        lifecycle_service.accept_trade(setup, {"actual_entry_price": 1800.0, "quantity": 5, "is_broker_executed": True})

        # Price hits Target 1
        updated = lifecycle_service.update_price_and_evaluate("INFY", 1845.0)
        assert updated[0].current_trade_status == TradeLifecycleStatus.TARGET_1_HIT
        assert updated[0].unrealized_pnl == 225.0
        assert updated[0].net_pnl == 0.0

        # Price hits Target 2 -> realizes WIN PnL and never downgrades on pullback
        updated2 = lifecycle_service.update_price_and_evaluate("INFY", 1885.0)
        assert updated2[0].current_trade_status == TradeLifecycleStatus.TARGET_2_HIT
        assert updated2[0].realized_pnl == 425.0
        assert updated2[0].net_pnl == 405.0  # 425 - 20 charges

        updated3 = lifecycle_service.update_price_and_evaluate("INFY", 1850.0)
        assert updated3[0].current_trade_status == TradeLifecycleStatus.TARGET_2_HIT

    def test_ambiguous_ohlc_candle_detection(self, lifecycle_service: TradeLifecycleService):
        setup = {
            "symbol": "TCS",
            "direction": "LONG",
            "setup_status": "CONFIRMED",
            "entry": 4000.0,
            "stop_loss": 3950.0,
            "target_1": 4100.0,
            "target_2": 4200.0,
        }
        lifecycle_service.accept_trade(setup, {"actual_entry_price": 4000.0, "quantity": 2, "is_broker_executed": True})

        # Bar touches BOTH SL (low=3940) and Target (high=4120) in same candle
        updated = lifecycle_service.update_price_and_evaluate("TCS", 4000.0, high=4120.0, low=3940.0)
        assert updated[0].ambiguous_candle_flag is True
        # Must not fabricate an SL or target fill sequence while ambiguous
        assert updated[0].current_trade_status == TradeLifecycleStatus.OPEN

    def test_stop_loss_hit_triggers_loss_and_investigation(self, lifecycle_service: TradeLifecycleService):
        setup = {
            "symbol": "EICHERMOT",
            "company_name": "Eicher Motors Ltd",
            "direction": "LONG",
            "setup_status": "CONFIRMED",
            "entry": 4800.0,
            "stop_loss": 4750.0,
            "target_1": 4900.0,
            "target_2": 5000.0,
        }
        trade = lifecycle_service.accept_trade(setup, {"actual_entry_price": 4800.0, "quantity": 10, "is_broker_executed": True, "brokerage_and_charges": 20.0})

        # Gap-through breach to 4740.0
        updated = lifecycle_service.update_price_and_evaluate("EICHERMOT", 4740.0)
        t = updated[0]

        assert t.current_trade_status == TradeLifecycleStatus.STOP_LOSS_HIT
        assert t.outcome == TradeOutcome.LOSS
        assert t.exit_price == 4740.0
        assert t.realized_pnl == -600.0  # (4740 - 4800) * 10
        assert t.net_pnl == -620.0  # -600 - 20 charges
        assert t.investigation_report is not None


class TestPostTradeFailureInvestigation:
    """Validates Sections 6, 7, 8: 16-Section Investigation & Internet Intelligence."""

    def test_full_16_section_report_contract(self, lifecycle_service: TradeLifecycleService):
        setup = {
            "symbol": "HDFCBANK",
            "company_name": "HDFC Bank Ltd",
            "direction": "LONG",
            "setup_status": "CONFIRMED",
            "entry": 810.0,
            "stop_loss": 805.0,
            "target_1": 820.0,
            "target_2": 830.0,
        }
        lifecycle_service.accept_trade(setup, {"actual_entry_price": 810.0, "quantity": 20, "is_broker_executed": True})
        updated = lifecycle_service.update_price_and_evaluate("HDFCBANK", 804.0)

        rep = updated[0].investigation_report
        assert rep is not None

        # Verify required 16 section fields
        expected_keys = [
            "executive_summary",
            "trade_id",
            "symbol",
            "company_name",
            "direction",
            "accepted_at",
            "executed_at",
            "exit_timestamp",
            "actual_quantity",
            "decision_id",
            "strategy_version",
            "prediction_reference",
            "risk_reference",
            "decision_fingerprint",
            "model_confidence",
            "market_regime_at_entry",
            "nifty_trend_at_entry",
            "sector_trend_at_entry",
            "volatility_at_entry_atr",
            "recommended_entry",
            "actual_entry_price",
            "entry_slippage_pts",
            "entry_slippage_bps",
            "broker_name",
            "execution_type",
            "holding_duration_minutes",
            "maximum_adverse_excursion_pts",
            "maximum_favorable_excursion_pts",
            "volatility_expansion_detected",
            "stop_loss_level",
            "exit_price",
            "breach_gap_pts",
            "ambiguous_candle",
            "trigger_reason",
            "trend_reversal_evidence",
            "support_resistance_breach",
            "momentum_failure_signal",
            "volume_behavior_summary",
            "false_breakout_identified",
            "nifty_movement_during_trade_pct",
            "sector_movement_during_trade_pct",
            "market_wide_adverse_pressure",
            "news_items",
            "causal_news_detected",
            "news_intelligence_summary",
            "strategy_rule_adherence",
            "prediction_calibration_assessment",
            "primary_root_cause",
            "root_cause_explanation",
            "is_defect",
            "confidence_score",
            "variance_assessment",
            "proposed_parameter_adjustments",
            "candidate_hypothesis_id",
            "sl26_governance_notes",
            "required_walk_forward_tests",
            "investigation_timestamp",
            "audit_hash",
            "live_broker_locked",
        ]
        for k in expected_keys:
            assert k in rep, f"Missing report key: {k}"

        assert rep["live_broker_locked"] is True
        assert len(rep["audit_hash"]) == 64
        assert rep["primary_root_cause"] in [e.value for e in FailureRootCause]
        assert len(rep["news_items"]) > 0


class TestPerformanceSummaryScorecard:
    """Validates Section 9: Trade Performance Metrics."""

    def test_performance_attribution(self, lifecycle_service: TradeLifecycleService):
        # 1. Winning trade
        setup_win = {
            "symbol": "ITC",
            "direction": "LONG",
            "setup_status": "CONFIRMED",
            "entry": 450.0,
            "stop_loss": 445.0,
            "target_1": 460.0,
            "target_2": 470.0,
        }
        t_win = lifecycle_service.accept_trade(setup_win, {"actual_entry_price": 450.0, "quantity": 10, "is_broker_executed": True})
        lifecycle_service.manual_exit(t_win.trade_id, 460.0)

        # 2. Losing trade
        setup_loss = {
            "symbol": "RELIANCE",
            "direction": "LONG",
            "setup_status": "CONFIRMED",
            "entry": 1340.0,
            "stop_loss": 1330.0,
            "target_1": 1360.0,
            "target_2": 1380.0,
        }
        t_loss = lifecycle_service.accept_trade(setup_loss, {"actual_entry_price": 1340.0, "quantity": 10, "is_broker_executed": True})
        lifecycle_service.update_price_and_evaluate("RELIANCE", 1325.0)

        perf = lifecycle_service.get_performance_summary()

        assert perf["total_recorded_trades"] == 2
        assert perf["total_closed_trades"] == 2
        assert perf["winning_trades"] == 1
        assert perf["losing_trades"] == 1
        assert perf["win_rate"] == 0.50
        assert perf["live_broker_locked"] is True
        assert "ITC" in perf["symbol_breakdown"]
        assert "RELIANCE" in perf["symbol_breakdown"]

    def test_target_hit_generates_detailed_target_report(self, lifecycle_service: TradeLifecycleService):
        setup = {
            "symbol": "TCS",
            "direction": "LONG",
            "setup_status": "CONFIRMED",
            "entry": 2448.78,
            "stop_loss": 2434.08,
            "target_1": 2467.16,
            "target_2": 2478.18,
        }
        trade = lifecycle_service.accept_trade(setup, {"actual_entry_price": 2448.78, "quantity": 10, "is_broker_executed": True})

        # Price reaches target 1
        updated = lifecycle_service.update_price_and_evaluate("TCS", 2468.0)
        assert updated[0].current_trade_status == TradeLifecycleStatus.TARGET_1_HIT
        assert updated[0].target_hit_report is not None

        rep = updated[0].target_hit_report
        assert rep["trade_id"] == trade.trade_id
        assert rep["symbol"] == "TCS"
        assert rep["target_name"] == "TARGET_1"
        assert rep["r_multiple_achieved"] >= 1.0
        assert "executive_summary" in rep
        assert "primary_success_driver" in rep
        assert "momentum_confirmation" in rep
        assert "volume_expansion_summary" in rep
        assert "milestones" in rep
        assert rep["live_broker_locked"] is True

    def test_closed_trades_history_and_on_demand_target_report(self, lifecycle_service: TradeLifecycleService):
        setup = {
            "symbol": "WIPRO",
            "direction": "LONG",
            "setup_status": "CONFIRMED",
            "entry": 500.0,
            "stop_loss": 490.0,
            "target_1": 515.0,
            "target_2": 530.0,
        }
        trade = lifecycle_service.accept_trade(setup, {"actual_entry_price": 500.0, "quantity": 10, "is_broker_executed": True})
        closed_trade = lifecycle_service.manual_exit(trade.trade_id, 520.0)

        assert closed_trade.current_trade_status == TradeLifecycleStatus.CLOSED
        assert closed_trade.outcome == TradeOutcome.WIN

        # Verify it appears in closed trades history
        closed_list = lifecycle_service.get_closed_trades()
        assert any(t.trade_id == trade.trade_id for t in closed_list)

        # On-demand target report retrieval
        rep = lifecycle_service.run_target_investigation_for_trade(trade.trade_id)
        assert rep["trade_id"] == trade.trade_id
        assert rep["realized_gain_pts"] == 20.0
        assert rep["r_multiple_achieved"] == 2.0


class TestDesktopServerApiIntegration:
    """Validates REST endpoints for trade acceptance and lifecycle in desktop/server.py."""

    def test_desktop_server_routes_registered(self):
        with open("desktop/server.py", "r", encoding="utf-8") as f:
            content = f.read()

        assert 'if route == "/api/trading/trades/accept":' in content
        assert 'if route == "/api/trading/trades/active":' in content
        assert 'if route == "/api/trading/trades/history":' in content
        assert 'if route == "/api/trading/trades/performance":' in content
        assert 'if route == "/api/trading/trades/investigation":' in content
        assert 'if route in ("/api/trading/trades/target_investigation", "/api/trading/trades/target_report"):' in content
        assert 'if route == "/api/trading/trades/exit":' in content
        assert 'def _get_trade_lifecycle_service(self)' in content

    def test_read_models_has_active_trades_and_performance(self):
        from desktop.read_models import build_market_dashboard
        dash = build_market_dashboard(market={"symbol": "HDFCBANK", "price": 812.85})
        d = dash.as_dict()
        assert "active_accepted_trades" in d
        assert "accepted_trade_history" in d
        assert "trade_performance" in d
        assert d["trade_performance"]["live_broker_locked"] is True

    def test_desktop_index_html_has_complete_ui(self):
        with open("desktop/index.html", "r", encoding="utf-8") as f:
            html = f.read()

        assert "accept-btn" in html
        assert "ACCEPT TRADE" in html
        assert "accept-trade-modal-dialog" in html
        assert "failure-investigation-modal-dialog" in html
        assert "target-hit-modal-dialog" in html
        assert "Active Monitored Trades &amp; Lifecycle Tracking" in html
        assert "openAcceptModal" in html
        assert "submitAcceptTrade" in html
        assert "manualExitTrade" in html
        assert "openInvestigationModal" in html
        assert "renderInvestigationReportHTML" in html
        assert "openTargetReportModal" in html
        assert "renderTargetReportHTML" in html
        assert "setLifecycleTab" in html
        assert "toggleTradeAudit" in html


def test_pre_entry_historical_tick_is_ignored(tmp_path: Path):
    svc = TradeLifecycleService(storage_dir=tmp_path)
    trade = svc.accept_trade(
        {
            "symbol": "HDFCBANK",
            "direction": "SHORT",
            "entry": 862.98,
            "stop_loss": 867.72,
            "target_1": 858.24,
            "target_2": 853.50,
            "setup_status": "CONFIRMED SETUP",
        },
        execution_details={
            "actual_entry_price": 862.98,
            "actual_quantity": 100.0,
            "executed_at": "2026-12-01T04:25:04+00:00",
        },
    )
    # A stale historical tick from weeks earlier (even if below target_2) must be ignored
    updated = svc.update_price_and_evaluate(
        "HDFCBANK",
        810.50,
        timestamp="2026-11-12T10:00:00+05:30",
    )
    assert updated == []
    active = [t for t in svc.get_active_trades() if t.trade_id == trade.trade_id]
    assert len(active) == 1
    assert active[0].current_trade_status == TradeLifecycleStatus.ACCEPTED
    assert active[0].target_hit_report is None

