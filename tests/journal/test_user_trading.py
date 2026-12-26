"""Unit tests for User Trade Extraction, Reconciliation, and Error Analysis."""

from datetime import datetime, timezone
import pytest

from journal.user_trading.error_analysis_bridge import UserTradeErrorInvestigator
from journal.user_trading.models import (
    TradeOutcomeStatus,
    UserTradeRecord,
)
from journal.user_trading.reconciliation import UserTradeReconciliationService
from journal.user_trading.screenshot_extractor import TradeScreenshotExtractor
from trading.recommendation.models import (
    RecommendationDirection,
    RecommendationRecord,
    RecommendationStatus,
)
from trading.recommendation.store import RecommendationStore


@pytest.fixture
def extractor():
    return TradeScreenshotExtractor()


@pytest.fixture
def temp_stores(tmp_path):
    rec_store = RecommendationStore(storage_dir=tmp_path / "recommendations")
    reconciliation = UserTradeReconciliationService(
        storage_dir=tmp_path / "user_trades",
        recommendation_store=rec_store,
    )
    return rec_store, reconciliation


def test_screenshot_extraction_from_groww_text(extractor):
    sample_groww_text = """
    Groww
    Orders History
    RELIANCE INDUSTRIES LTD - NSE
    BUY INTRADAY
    Avg Price: ₹2450.50
    Qty: 25 / 25
    Executed at 09:35 AM
    Charges: ₹18.50
    """
    res = extractor.extract_from_text(sample_groww_text, filename="groww_trade.png")
    assert res.broker_detected == "Groww"
    assert res.symbol.value == "RELIANCE"
    assert res.direction.value == "BUY"
    assert res.actual_entry_price.value == 2450.50
    assert res.quantity.value == 25.0
    assert res.charges.value == 18.50
    assert res.overall_confidence > 0.70
    assert res.needs_confirmation is False


def test_screenshot_extraction_from_zerodha_text(extractor):
    sample_zerodha_text = """
    Zerodha Kite
    Positions (1)
    INFY MIS
    Sell Avg: 1420.00
    LTP: 1400.00
    Qty: 50
    P&L: +₹1,000.00
    """
    res = extractor.extract_from_text(sample_zerodha_text, filename="zerodha_pos.png")
    assert res.broker_detected == "Zerodha Kite"
    assert res.symbol.value == "INFY"
    assert res.direction.value == "SHORT"
    assert res.actual_entry_price.value == 1420.00
    assert res.quantity.value == 50.0
    assert res.realized_pnl.value == 1000.00


def test_screenshot_extraction_missing_fields_requests_confirmation(extractor):
    incomplete_text = """
    Trade confirmed
    Bought 10 shares
    """
    res = extractor.extract_from_text(incomplete_text)
    assert res.needs_confirmation is True
    assert "symbol" in res.missing_fields or "actual_entry_price" in res.missing_fields


def test_reconciliation_and_daily_report(temp_stores):
    rec_store, reconciliation = temp_stores

    # Create dummy recommendation
    rec = RecommendationRecord(
        recommendation_id="REC-RELIANCE-001",
        symbol="RELIANCE",
        exchange="NSE",
        decision_timestamp="2026-11-11T09:30:00+05:30",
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
        directional_probability=0.70,
        probability_calibrated=True,
        prediction_uncertainty=0.008,
        strategy_name="TrendBreakout",
        strategy_version="v1.2",
        model_name="Ensemble",
        model_version="v2.0",
        market_regime="TRENDING_BULLISH",
        regime_confidence=0.85,
        supporting_evidence=("Strong trend",),
        invalidation_conditions=("SL breach",),
        expiry_time="2026-11-11T15:15:00+05:30",
        risk_assessment_status="APPROVED",
        risk_reason_code="APPROVED",
        suggested_quantity=25.0,
        reference_capital=100000.0,
        estimated_capital_required=61250.0,
        estimated_max_loss=500.0,
        estimated_charges=15.0,
        estimated_slippage_bps=2.0,
    )
    rec_store.save(rec)

    # Create executed user trade linked to recommendation
    user_trade = UserTradeRecord(
        trade_id="TRD-001",
        symbol="RELIANCE",
        direction="BUY",
        actual_entry_price=2451.0,  # 1 pt slippage
        actual_exit_price=2480.0,  # hit target 1
        quantity=25.0,
        entry_timestamp="2026-11-11T09:35:00+05:30",
        exit_timestamp="2026-11-11T11:45:00+05:30",
        charges=20.0,
        recommendation_id=rec.recommendation_id,
    )
    reconciliation.record_user_trade(user_trade)

    trades = reconciliation.list_user_trades()
    assert len(trades) == 1
    assert trades[0].outcome_status == TradeOutcomeStatus.WIN
    assert trades[0].net_pnl == (2480.0 - 2451.0) * 25.0 - 20.0  # 725 - 20 = 705

    # Generate daily report
    report = reconciliation.generate_daily_report("2026-11-11")
    assert report.total_recommendations == 1
    assert report.trades_executed_by_user == 1
    assert report.winning_trades == 1
    assert report.losing_trades == 0
    assert report.net_pnl == 705.0
    assert report.win_rate == 1.0
    assert len(report.comparisons) == 1
    assert report.comparisons[0].discipline_score >= 80.0
    assert report.recommendation_pnl_est > 0  # Separate model metric


def test_error_investigation_sl_hit():
    investigator = UserTradeErrorInvestigator()

    losing_trade = UserTradeRecord(
        trade_id="TRD-LOSS-001",
        symbol="SBIN",
        direction="BUY",
        actual_entry_price=800.0,
        actual_exit_price=790.0,
        quantity=50.0,
        entry_timestamp="2026-11-11T09:30:00+05:30",
        exit_timestamp="2026-11-11T09:50:00+05:30",
        charges=25.0,
        gross_pnl=-500.0,
        net_pnl=-525.0,
        outcome_status=TradeOutcomeStatus.LOSS,
    )

    report = investigator.investigate_trade_loss(losing_trade)
    assert report.trade_id == "TRD-LOSS-001"
    assert report.symbol == "SBIN"
    assert report.classification is not None
    assert report.confidence > 0.0
    assert len(report.supporting_evidence) > 0
    assert len(report.required_validation) > 0
    assert report.proposed_improvement != ""
