"""Tests for Raj Jarvis Trading Assistant Conversational Integration."""

from datetime import datetime, timezone
import pytest

from jarvis.core.adapters import register_all_roadmap_tools
from jarvis.core.intents import IntentType
from jarvis.core.intent_parser import IntentParser
from jarvis.core.orchestrator import JarvisOrchestrator
from jarvis.core.planner import Planner
from jarvis.core.tools import ToolRegistry
from jarvis.integrations.trading_assistant import TradingAssistantService
from journal.user_trading.models import TradeOutcomeStatus, UserTradeRecord
from journal.user_trading.reconciliation import UserTradeReconciliationService
from trading.recommendation.models import (
    RecommendationDirection,
    RecommendationRecord,
    RecommendationStatus,
)
from trading.recommendation.store import RecommendationStore


@pytest.fixture
def populated_orchestrator(tmp_path):
    rec_store = RecommendationStore(storage_dir=tmp_path / "recommendations")
    reconciliation = UserTradeReconciliationService(
        storage_dir=tmp_path / "user_trades",
        recommendation_store=rec_store,
    )

    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    # Seed one recommendation
    rec = RecommendationRecord(
        recommendation_id="REC-RELIANCE-101",
        symbol="RELIANCE",
        exchange="NSE",
        decision_timestamp=f"{today_str}T09:30:00+05:30",
        market_timeframe="15m",
        recommended_direction=RecommendationDirection.BUY,
        entry_price=2450.0,
        entry_zone_low=2448.0,
        entry_zone_high=2452.0,
        stop_loss_price=2430.0,
        target_1=2480.0,
        target_2=2500.0,
        target_3=None,
        expected_risk_reward=1.5,
        expected_return=0.012,
        directional_probability=0.68,
        probability_calibrated=True,
        prediction_uncertainty=0.008,
        strategy_name="TrendBreakoutStrategy",
        strategy_version="v1.2",
        model_name="EnsemblePredictor",
        model_version="v2.0-calibrated",
        market_regime="TRENDING_BULLISH",
        regime_confidence=0.85,
        supporting_evidence=("Strong trend",),
        invalidation_conditions=("SL breach",),
        expiry_time=f"{today_str}T15:15:00+05:30",
        risk_assessment_status="APPROVE",
        risk_reason_code="APPROVED",
        suggested_quantity=25.0,
        reference_capital=100000.0,
        estimated_capital_required=61250.0,
        estimated_max_loss=500.0,
        estimated_charges=15.0,
        estimated_slippage_bps=2.0,
    )
    rec_store.save(rec)

    # Seed one executed winning trade and one SL trade
    reconciliation.record_user_trade(
        UserTradeRecord(
            trade_id="TRD-001",
            symbol="RELIANCE",
            direction="BUY",
            actual_entry_price=2450.0,
            actual_exit_price=2480.0,
            quantity=25.0,
            entry_timestamp=f"{today_str}T09:35:00+05:30",
            exit_timestamp=f"{today_str}T11:45:00+05:30",
            charges=20.0,
            gross_pnl=750.0,
            net_pnl=730.0,
            outcome_status=TradeOutcomeStatus.WIN,
            recommendation_id=rec.recommendation_id,
        )
    )

    reconciliation.record_user_trade(
        UserTradeRecord(
            trade_id="TRD-002",
            symbol="SBIN",
            direction="BUY",
            actual_entry_price=800.0,
            actual_exit_price=790.0,
            quantity=50.0,
            entry_timestamp=f"{today_str}T12:00:00+05:30",
            exit_timestamp=f"{today_str}T12:30:00+05:30",
            charges=25.0,
            gross_pnl=-500.0,
            net_pnl=-525.0,
            outcome_status=TradeOutcomeStatus.LOSS,
        )
    )

    registry = ToolRegistry()
    register_all_roadmap_tools(registry)

    # Override the TradingAssistantService with the fixture's stores
    from jarvis.integrations.trading_assistant import TradingAssistantAdapter, TradingAssistantService
    svc = TradingAssistantService(recommendation_store=rec_store, reconciliation_service=reconciliation)
    TradingAssistantAdapter(svc).register_tools(registry)

    from jarvis.core.audit import AuditLog
    from jarvis.core.permissions import PermissionManager
    pm = PermissionManager()
    audit = AuditLog()
    return JarvisOrchestrator(tool_registry=registry, permission_manager=pm, audit_log=audit)


def test_intent_parsing_for_all_section_6_4_queries():
    cases = [
        ("Show today's stock recommendations.", IntentType.RECOMMENDATIONS_QUERY),
        ("How much profit did I make today?", IntentType.DAILY_PNL_QUERY),
        ("Which trades hit SL?", IntentType.SL_TRADES_QUERY),
        ("Why did this trade hit SL?", IntentType.SL_INVESTIGATION_QUERY),
        ("Compare today's predictions with actual trades.", IntentType.PREDICTION_VS_ACTUAL_QUERY),
        ("Which strategy performed best?", IntentType.STRATEGY_PERFORMANCE_QUERY),
        ("Show my last seven days' performance.", IntentType.HISTORICAL_PERFORMANCE_QUERY),
        ("What mistakes are repeatedly happening?", IntentType.REPEATED_MISTAKES_QUERY),
        ("What improvements should STOCK_BOT investigate?", IntentType.IMPROVEMENTS_INVESTIGATION_QUERY),
    ]

    for query, expected_intent in cases:
        parsed = IntentParser.parse(query)
        assert parsed.intent_type == expected_intent, f"Query '{query}' expected {expected_intent}, got {parsed.intent_type}"


def test_conversational_turn_recommendations(populated_orchestrator):
    turn = populated_orchestrator.handle_user_turn("Show today's stock recommendations.")
    assert turn.intent_type == IntentType.RECOMMENDATIONS_QUERY.value
    assert "Stock Recommendations (Manual Execution Only — No Automated Orders):" in turn.response_text
    assert "RELIANCE" in turn.response_text


def test_conversational_turn_daily_pnl(populated_orchestrator):
    turn = populated_orchestrator.handle_user_turn("How much profit did I make today?")
    assert turn.intent_type == IntentType.DAILY_PNL_QUERY.value
    assert "Today's Trading Performance:" in turn.response_text
    assert "Net Realized P&L:" in turn.response_text


def test_conversational_turn_sl_trades(populated_orchestrator):
    turn = populated_orchestrator.handle_user_turn("Which trades hit SL?")
    assert turn.intent_type == IntentType.SL_TRADES_QUERY.value
    assert "Stop Loss Trades:" in turn.response_text
    assert "SBIN" in turn.response_text


def test_conversational_turn_investigate_sl(populated_orchestrator):
    turn = populated_orchestrator.handle_user_turn("Why did this trade hit SL?")
    assert turn.intent_type == IntentType.SL_INVESTIGATION_QUERY.value
    assert "Stop Loss Root Cause Investigation" in turn.response_text
    assert "Governance Note:" in turn.response_text


def test_conversational_turn_compare_predictions(populated_orchestrator):
    turn = populated_orchestrator.handle_user_turn("Compare today's predictions with actual trades.")
    assert turn.intent_type == IntentType.PREDICTION_VS_ACTUAL_QUERY.value
    assert "Prediction vs Actual Trade Comparison:" in turn.response_text


def test_conversational_turn_strategy_performance(populated_orchestrator):
    turn = populated_orchestrator.handle_user_turn("Which strategy performed best?")
    assert turn.intent_type == IntentType.STRATEGY_PERFORMANCE_QUERY.value
    assert "Strategy Evaluation:" in turn.response_text


def test_conversational_turn_historical_performance(populated_orchestrator):
    turn = populated_orchestrator.handle_user_turn("Show my last seven days' performance.")
    assert turn.intent_type == IntentType.HISTORICAL_PERFORMANCE_QUERY.value
    assert "Last 7 Days' Performance Summary:" in turn.response_text


def test_conversational_turn_repeated_mistakes(populated_orchestrator):
    turn = populated_orchestrator.handle_user_turn("What mistakes are repeatedly happening?")
    assert turn.intent_type == IntentType.REPEATED_MISTAKES_QUERY.value
    assert "Repeated Error Analysis" in turn.response_text


def test_conversational_turn_improvements(populated_orchestrator):
    turn = populated_orchestrator.handle_user_turn("What improvements should STOCK_BOT investigate?")
    assert turn.intent_type == IntentType.IMPROVEMENTS_INVESTIGATION_QUERY.value
    assert "Candidate Improvements for STOCK_BOT Investigation:" in turn.response_text
    assert "All candidates require backtesting" in turn.response_text


def test_jarvis_mtf_status_and_calibration_metrics(tmp_path) -> None:
    """Verify Jarvis assistant retrieves MTF status and calibration quality metrics."""
    trading_service = TradingAssistantService(recommendation_store=RecommendationStore(storage_dir=tmp_path / "recs"))
    # 1. MTF Status
    mtf_status = trading_service.get_symbol_mtf_status("RELIANCE")
    assert mtf_status["symbol"] == "RELIANCE"
    assert "timeframe_rules" in mtf_status
    assert "1h_primary_trend" in mtf_status["timeframe_rules"]

    # 2. Calibration Metrics
    cal_metrics = trading_service.get_calibration_metrics()
    assert cal_metrics["is_calibrated"] is True
    assert cal_metrics["model_version"] == "phase9-logistic-v1"
    assert cal_metrics["status"] == "VERIFIED"
    assert "calibrated_expected_calibration_error" in cal_metrics["metrics"]
    assert cal_metrics["metrics"]["calibrated_expected_calibration_error"] == 0.0453

    # 3. Observation Batch Summary
    summary = trading_service.get_observation_batch_summary()
    assert summary["status"] in ("SUCCESS", "UNAVAILABLE")
