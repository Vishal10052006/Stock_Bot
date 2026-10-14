"""Tests for 10:00:00 AM IST hard decision deadline and setup lifecycle isolation."""

from __future__ import annotations

from datetime import datetime, time, timezone
from zoneinfo import ZoneInfo
import pandas as pd
import pytest

from nse_universe.final_decision import (
    DEFAULT_10AM_IST_CUTOFF,
    FinalCandidateEngine,
    FinalCandidateInput,
    FinalCandidateResult,
    IST_TZ,
)
from nse_universe.models import Candidate
from nse_universe.v1_gates import V1HardGateReport, check_10am_cutoff
from trading.risk.gate import RiskDecision, RiskDecisionStatus
from trading.strategy.models import StrategyDecision, StrategyDirection
from v1_signal import ConfirmedSetup, SetupStore, V1SetupStatus, V1Signal


def _candidate(symbol: str = "TCS") -> Candidate:
    return Candidate(
        rank=1,
        symbol=symbol,
        instrument_key=f"NSE_EQ|{symbol}",
        sector="IT",
        price=3500.0,
        change_pct=0.015,
        turnover=5_000_000.0,
        liquidity_score=0.95,
        market_score=0.90,
        sector_score=0.85,
        opportunity_score=0.92,
        direction_hint="LONG",
        sector_status="AVAILABLE",
    )


def _input(symbol: str, ts: pd.Timestamp) -> FinalCandidateInput:
    c = _candidate(symbol)
    s = StrategyDecision(
        timestamp=ts,
        symbol=symbol,
        direction=StrategyDirection.LONG,
        strategy_version="STRAT-v1.0",
        rationale="10am cutoff test setup",
        prediction_probability=0.85,
        prediction_margin=0.25,
        prediction_model_version="model-v1",
        feature_version="features-v1",
        entry_reference=3500.0,
        stop_reference=3480.0,
        target_reference=3540.0,
    )
    r = RiskDecision(
        timestamp=ts,
        symbol=symbol,
        status=RiskDecisionStatus.APPROVED,
        strategy_direction=StrategyDirection.LONG,
        reason="approved",
        approved_quantity=1.0,
        approved_notional=3500.0,
    )
    g = V1HardGateReport(
        states={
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
        reasons={},
    )
    return FinalCandidateInput(
        candidate=c,
        strategy=s,
        risk=r,
        portfolio_approved=True,
        evidence_complete=True,
        gate_report=g,
    )


def test_check_10am_cutoff_function_boundary():
    """Verify check_10am_cutoff boundary behavior in Asia/Kolkata timezone."""
    # 09:59:59 IST -> True (allowed)
    t_before = datetime(2026, 10, 14, 9, 59, 59, tzinfo=ZoneInfo("Asia/Kolkata"))
    assert check_10am_cutoff(t_before) is True

    # 10:00:00 IST -> False (blocked)
    t_exact = datetime(2026, 10, 14, 10, 0, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
    assert check_10am_cutoff(t_exact) is False

    # 10:00:01 IST -> False (blocked)
    t_after = datetime(2026, 10, 14, 10, 0, 1, tzinfo=ZoneInfo("Asia/Kolkata"))
    assert check_10am_cutoff(t_after) is False

    # UTC equivalent: 10:00:00 IST is 04:30:00 UTC
    t_utc_before = datetime(2026, 10, 14, 4, 29, 59, tzinfo=timezone.utc)
    assert check_10am_cutoff(t_utc_before) is True

    t_utc_exact = datetime(2026, 10, 14, 4, 30, 0, tzinfo=timezone.utc)
    assert check_10am_cutoff(t_utc_exact) is False


def test_ranking_before_10am_selects_candidate():
    """Decision timestamp at 09:59:59 IST produces valid selected candidates."""
    ts_0959 = pd.Timestamp("2026-10-14 09:59:59+05:30")
    items = [_input("TCS", ts_0959)]
    engine = FinalCandidateEngine()
    res = engine.rank(items, decision_time=ts_0959)
    assert res.status == "VALID_SETUP"
    assert len(res.selected_candidates) == 1
    assert res.selected is not None
    assert res.selected.candidate.symbol == "TCS"


def test_ranking_at_10am_cutoff_blocks_fresh_setups():
    """Decision timestamp at 10:00:00 IST blocks fresh candidate selection."""
    ts_1000 = pd.Timestamp("2026-10-14 10:00:00+05:30")
    items = [_input("TCS", ts_1000)]
    engine = FinalCandidateEngine()
    res = engine.rank(items, decision_time=ts_1000)
    assert res.status == "WAIT"
    assert res.selected is None
    assert res.selected_candidates == ()


def test_ranking_after_10am_cutoff_blocks_fresh_setups():
    """Decision timestamp at 10:05:00 IST blocks fresh candidate selection."""
    ts_1005 = pd.Timestamp("2026-10-14 10:05:00+05:30")
    items = [_input("TCS", ts_1005)]
    engine = FinalCandidateEngine()
    res = engine.rank(items, decision_time=ts_1005)
    assert res.status == "WAIT"
    assert res.selected is None
    assert res.selected_candidates == ()


def test_existing_setups_can_be_monitored_or_invalidated_after_10am(tmp_path):
    """Existing setups created before 10:00 AM remain in SetupStore and can be transitioned/monitored after 10:00 AM."""
    store = SetupStore(tmp_path / "setups.jsonl")
    t_create = pd.Timestamp("2026-10-14 09:45:00+05:30")
    setup = ConfirmedSetup.create(
        symbol="TCS",
        exchange="NSE",
        direction=V1Signal.BUY,
        entry_price=3500.0,
        stop_loss_price=3480.0,
        target_price=3540.0,
        decision_timestamp=t_create,
        valid_until=t_create + pd.Timedelta(hours=4),
        entry_trigger="Breakout above 3500",
        created_at=t_create,
    )
    store.save(setup)

    # After 10:00 AM (e.g. 10:30 IST), existing setup can be retrieved and monitored
    t_monitor = pd.Timestamp("2026-10-14 10:30:00+05:30")
    active = store.get_active_setup("TCS", as_of=t_monitor)
    assert active is not None
    assert active.symbol == "TCS"
    assert active.entry_price == 3500.0

    # Invalidation after 10:00 AM is permitted
    invalidated = store.invalidate(active.setup_id, reason="Stop loss breached post 10am", as_of=t_monitor)
    assert invalidated.status == V1SetupStatus.INVALIDATED
    assert invalidated.invalidation_reason == "Stop loss breached post 10am"

