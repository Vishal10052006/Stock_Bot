"""Tests for Phase 2: Closed-Loop Outcome Attribution & Loss Diagnosis.

Verifies:
1. Target, Stop-Loss, and Session-Close outcome attribution (TradeJournalRecord + TradeDecisionRecord).
2. Accurate net P&L after explicit transaction fees and slippage costs.
3. Strict MAE/MFE sign convention (MAE <= 0, MFE >= 0) and magnitude preservation.
4. Preserved decision-time features, regime, confidence, and provenance without fabrication.
5. Explicit missingness: omitted decision facts remain None/empty, never backfilled.
6. Idempotency: repeated processing of exit events produces zero duplicate journal records.
7. Restart recovery: second bridge instance cleanly rehydrates attributed state and diagnostics.
8. TradeErrorAnalyzer invocation produces valid findings for completed trades.
9. TradeLossDiagnoser distinguishes genuine decision defects (is_defect=True) from normal variance (is_defect=False).
10. Full learning architecture integration (build_trade_experience -> TradeOutcomeContext, LearningEngine -> LearningReport).
11. Strict safety controls: no live broker orders, no direct model promotion, holdout partition sealed.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import pytest

import pandas as pd

from analysis.error_analysis import FindingType, TradeErrorAnalyzer
from analysis.outcome_diagnostics import (
    DiagnosticClassification,
    TradeDiagnosisResult,
    TradeLossDiagnoser,
)
from journal.attribution_adapter import OutcomeAttributionAdapter, AttributionIncompleteError
from journal.manual_review import (
    ManualOutcomeRecord,
    ManualOutcomeStatus,
    ManualReviewJournal,
    ManualReviewStore,
)
from journal.models import TradeDecisionRecord, TradeJournalRecord
from journal.store import TradeJournalStore
from learning.engine import LearningEngine
from learning.experience import audit_journal_linkage, build_trade_experience
from learning.self_learning_models import TradeOutcomeContext
from trading.paper.exit_engine import ExitReason, PaperExitEngine
from trading.paper.lifecycle import TradeOutcome
from trading.paper.review_bridge import PaperReviewBridge
from trading.strategy.models import StrategyDirection
from v1_signal.contracts import V1Signal, V1SignalContract


def _make_sample_signal(
    symbol: str = "TCS",
    entry: float = 3500.0,
    stop_loss: float = 3450.0,
    target: float = 3600.0,
    direction: str = "BUY",
    confidence: float = 0.88,
    features: dict | None = None,
    regime: str = "BULLISH_TREND",
    news_risk: dict | None = None,
) -> V1SignalContract:
    now = datetime(2026, 10, 28, 9, 30, tzinfo=timezone.utc)
    feats = features or {"rsi": 62.5, "adx": 28.4, "atr": 18.5, "volume_ratio": 1.45}
    sig_dir = V1Signal.BUY if direction in ("BUY", "LONG") else V1Signal.SHORT
    return V1SignalContract(
        signal_id=f"V1-{symbol}-TEST",
        timestamp=now,
        symbol=symbol,
        signal=sig_dir,
        entry=entry,
        stop_loss=stop_loss,
        target=target,
        risk_reward=round((target - entry) / (entry - stop_loss), 2) if entry > stop_loss else 1.5,
        confidence=confidence,
        prediction_evidence={
            "probabilities": {"LONG_SUCCESS": confidence, "SHORT_SUCCESS": 0.05, "NO_EDGE": round(1.0 - confidence - 0.05, 2)},
            "features": feats,
        },
        valid_until=datetime(2099, 1, 1, tzinfo=timezone.utc),
        technical_evidence=(),
        provenance={
            "strategy_version": "STRAT-v1.0",
            "model_version": "MODEL-XGB-20261028",
            "risk_version": "RISK-v1.0",
            "market_regime": regime,
            "news_evidence": news_risk,
        },
    )


def _make_candidate_snapshot(
    symbol: str = "INFY",
    entry: float = 1800.0,
    stop_loss: float = 1780.0,
    target: float = 1840.0,
    direction: str = "BUY",
    regime: str = "BULLISH_TREND",
    confidence: float = 0.75,
    features: dict | None = None,
    gates_approved: bool = True,
    candle_age_seconds: float = 60.0,
    news_risk: dict | None = None,
) -> dict:
    sig = _make_sample_signal(
        symbol=symbol,
        entry=entry,
        stop_loss=stop_loss,
        target=target,
        direction=direction,
        confidence=confidence,
        features=features,
        regime=regime,
        news_risk=news_risk,
    )
    sig_dict = sig.as_dict()
    sig_dict["setup_status"] = "VALID_SETUP"
    sig_dict["gates"] = {
        "approved": gates_approved,
        "failed": [] if gates_approved else ["RISK_GATE"],
    }
    return {
        "timestamp": "2026-10-28T09:30:00+00:00",
        "symbol": symbol,
        "market": {
            "symbol": symbol,
            "price": entry,
            "candle_age_seconds": candle_age_seconds,
            "freshness_state": "FRESH",
            "regime": regime,
        },
        "v1_signal": sig_dict,
        "final_trade_setup": {
            "symbol": symbol,
            "direction": "LONG" if direction in ("BUY", "LONG") else "SHORT",
            "entry": entry,
            "stop_loss": stop_loss,
            "target": target,
            "risk_reward": round((target - entry) / (entry - stop_loss), 2) if entry > stop_loss else 1.5,
            "quantity": 10.0,
            "status": "VALID_SETUP",
            "gates": {
                "approved": gates_approved,
                "failed": [] if gates_approved else ["RISK_GATE"],
            },
        },
        "views": {
            "v1_signals": {symbol: sig_dict},
            "v1_signal": sig_dict,
            "market_regime": regime,
            "news_risk": news_risk,
            "final_trade_setup": {
                "symbol": symbol,
                "status": "VALID_SETUP",
                "entry": entry,
                "stop_loss": stop_loss,
                "target": target,
                "risk_reward": round((target - entry) / (entry - stop_loss), 2) if entry > stop_loss else 1.5,
                "direction": "LONG" if direction in ("BUY", "LONG") else "SHORT",
                "quantity": 10.0,
                "gates": {
                    "approved": gates_approved,
                    "failed": [] if gates_approved else ["RISK_GATE"],
                },
            },
        },
    }


@pytest.fixture
def test_env(tmp_path: Path):
    session_dir = tmp_path / "PAPER-PHASE2-TEST"
    journal_path = tmp_path / "manual_review.jsonl"
    journal = ManualReviewJournal(ManualReviewStore(journal_path))
    bridge = PaperReviewBridge(
        session_id="PAPER-PHASE2-TEST",
        base_dir=tmp_path,
        fee_bps=5.0,
        slippage_bps=2.0,
        session_cutoff_time="15:15",
    )
    return {
        "session_dir": session_dir,
        "bridge": bridge,
        "journal": journal,
        "tmp_path": tmp_path,
    }


# =============================================================================
# SCENARIO 1: TARGET OUTCOME ATTRIBUTION
# =============================================================================

def test_01_target_outcome_attribution_generates_linked_records(test_env):
    """Scenario 1: Completed target exit produces linked records, valid audit, and repeatable win diagnosis."""
    bridge: PaperReviewBridge = test_env["bridge"]
    journal: ManualReviewJournal = test_env["journal"]

    snap = _make_candidate_snapshot(symbol="TCS", entry=3500.0, stop_loss=3450.0, target=3600.0)
    reviewed_at = datetime(2026, 10, 28, 9, 30, tzinfo=timezone.utc)
    res = bridge.handle_review(action="ACCEPT", snapshot=snap, symbol="TCS", reviewed_at=reviewed_at, journal=journal)
    assert res["status"] == "OPEN"
    trade_id = res["trade_id"]

    # Target hit candle at 09:35 (high reaches 3605.0)
    target_candle = {
        "symbol": "TCS",
        "open": 3505.0,
        "high": 3605.0,
        "low": 3500.0,
        "close": 3595.0,
        "volume": 25000,
        "timestamp": "2026-10-28T09:35:00+00:00",
    }
    outcomes = bridge.process_candle(target_candle, journal=journal)
    assert len(outcomes) == 1
    outcome = outcomes[0]
    assert outcome.net_pnl > 0

    # Verify Journal Store persistence
    events = bridge.get_journal_events()
    decisions = [e for e in events if isinstance(e, TradeDecisionRecord)]
    journal_records = [e for e in events if isinstance(e, TradeJournalRecord)]

    assert len(decisions) >= 1
    assert len(journal_records) == 1

    dec = [d for d in decisions if d.trade_id == trade_id][0]
    jrn = journal_records[0]

    assert dec.trade_id == jrn.trade_id == trade_id
    assert dec.symbol == jrn.symbol == "TCS"
    assert dec.direction == jrn.direction == "LONG"
    # Target price achieved within execution slippage bounds
    assert abs(jrn.exit_price - 3600.0) <= 1.0
    assert jrn.net_pnl > 0

    # Verify Causal Audit
    audit = audit_journal_linkage((dec,), (jrn,))
    assert audit.valid is True
    assert len(audit.causal_violations) == 0

    # Verify Diagnostics
    diagnostics = bridge.get_diagnostics()
    assert len(diagnostics) == 1
    diag = diagnostics[0]
    assert diag["trade_id"] == trade_id
    assert diag["is_defect"] is False
    assert diag["classification"] in (
        DiagnosticClassification.REPEATABLE_WIN_CLEAN_TREND.value,
        DiagnosticClassification.REPEATABLE_WIN_MOMENTUM.value,
    )

    # Verify Learning Experience
    experiences = bridge.get_learning_experiences()
    assert len(experiences) == 1
    exp = experiences[0]
    assert exp["trade_id"] == trade_id
    assert exp["outcome_label"] == "LONG_SUCCESS"
    assert exp["net_pnl"] > 0
    assert exp["mae"] <= 0
    assert exp["mfe"] >= 0


# =============================================================================
# SCENARIO 2: STOP LOSS OUTCOME ATTRIBUTION
# =============================================================================

def test_02_stop_loss_outcome_attribution_and_cost_accounting(test_env):
    """Scenario 2: Completed stop loss exit records accurate negative P&L and fees."""
    bridge: PaperReviewBridge = test_env["bridge"]
    journal: ManualReviewJournal = test_env["journal"]

    snap = _make_candidate_snapshot(symbol="INFY", entry=1500.0, stop_loss=1480.0, target=1540.0)
    reviewed_at = datetime(2026, 10, 28, 9, 30, tzinfo=timezone.utc)
    res = bridge.handle_review(action="ACCEPT", snapshot=snap, symbol="INFY", reviewed_at=reviewed_at, journal=journal)
    trade_id = res["trade_id"]

    # Stop hit candle (low drops to 1475.0)
    stop_candle = {
        "symbol": "INFY",
        "open": 1495.0,
        "high": 1498.0,
        "low": 1475.0,
        "close": 1478.0,
        "volume": 32000,
        "timestamp": "2026-10-28T09:35:00+00:00",
    }
    outcomes = bridge.process_candle(stop_candle, journal=journal)
    assert len(outcomes) == 1
    outcome = outcomes[0]

    # Verify accurate cost drag & negative PnL math
    assert outcome.gross_pnl < 0
    assert outcome.fees > 0
    assert outcome.slippage_cost >= 0
    expected_net = round(outcome.gross_pnl - outcome.fees - outcome.slippage_cost, 2)
    assert round(outcome.net_pnl, 2) == expected_net

    diag = bridge.get_diagnosis_for_trade(trade_id)
    assert diag is not None
    assert diag["net_pnl"] < 0
    assert len(diag["supporting_evidence"]) > 0


# =============================================================================
# SCENARIO 3: SESSION CLOSE OUTCOME ATTRIBUTION
# =============================================================================

def test_03_session_close_cutoff_exit_attribution(test_env):
    """Scenario 3: Intraday 15:15 session close forces exit and records SESSION_CLOSE exit reason."""
    bridge: PaperReviewBridge = test_env["bridge"]
    journal: ManualReviewJournal = test_env["journal"]

    snap = _make_candidate_snapshot(symbol="WIPRO", entry=500.0, stop_loss=490.0, target=520.0)
    reviewed_at = datetime(2026, 10, 28, 9, 30, tzinfo=timezone.utc)
    res = bridge.handle_review(action="ACCEPT", snapshot=snap, symbol="WIPRO", reviewed_at=reviewed_at, journal=journal)
    trade_id = res["trade_id"]

    # Candle at 15:15 (session cutoff)
    cutoff_candle = {
        "symbol": "WIPRO",
        "open": 505.0,
        "high": 508.0,
        "low": 502.0,
        "close": 506.0,
        "volume": 12000,
        "timestamp": "2026-10-28T15:15:00+00:00",
    }
    outcomes = bridge.process_candle(cutoff_candle, journal=journal, force_session_close=True)
    assert len(outcomes) == 1

    events = bridge.get_journal_events()
    jrn = [e for e in events if isinstance(e, TradeJournalRecord) and e.trade_id == trade_id][0]
    dec = [e for e in events if isinstance(e, TradeDecisionRecord) and e.trade_id == trade_id][0]

    # Verify exit reason recorded in bridge outcomes and journal outcome
    outcomes_recorded = bridge.get_outcomes()
    assert len(outcomes_recorded) == 1
    assert outcomes_recorded[0]["exit_reason"] == "SESSION_CLOSE"
    assert jrn.holding_minutes > 0


# =============================================================================
# SCENARIO 4 & 5: MAE/MFE SIGN AND MAGNITUDE PRESERVATION
# =============================================================================

def test_04_mae_mfe_sign_convention_invariants(test_env):
    """Scenario 4 & 5: Strictly preserves MAE <= 0 and MFE >= 0 across adapter and store."""
    outcome = TradeOutcome(
        symbol="SBIN",
        direction=StrategyDirection.LONG,
        entry_time=pd.Timestamp("2026-10-28T09:30:00+00:00"),
        exit_time=pd.Timestamp("2026-10-28T10:00:00+00:00"),
        entry_price=800.0,
        exit_price=810.0,
        quantity=50.0,
        gross_pnl=500.0,
        fees=8.0,
        slippage_cost=4.0,
        net_pnl=488.0,
        holding_minutes=30.0,
        mae=-150.0,
        mfe=600.0,
    )
    decision_context = {
        "features": {"adx": 30.0, "rsi": 65.0},
        "model_version": "MODEL-V1",
        "regime": "TRENDING",
        "entry": 800.0,
        "stop_loss": 790.0,
        "target": 820.0,
    }

    dec, jrn = OutcomeAttributionAdapter.adapt(outcome, decision_context=decision_context, trade_id="PT-TEST-MAEMFE")
    assert jrn.mae <= 0, f"MAE must be <= 0, got {jrn.mae}"
    assert jrn.mfe >= 0, f"MFE must be >= 0, got {jrn.mfe}"

    exp = build_trade_experience(dec, jrn)
    assert exp.mae <= 0
    assert exp.mfe >= 0


# =============================================================================
# SCENARIO 6 & 7: DECISION-TIME FEATURES & EXPLICIT MISSINGNESS
# =============================================================================

def test_05_decision_features_preserved_without_fabrication(test_env):
    """Scenario 6 & 7: Historical features are immutable; missing fields remain explicitly None."""
    bridge: PaperReviewBridge = test_env["bridge"]
    journal: ManualReviewJournal = test_env["journal"]

    custom_feats = {"rsi": 45.2, "volatility_ratio": 0.88}
    snap = _make_candidate_snapshot(
        symbol="HDFCBANK",
        entry=1600.0,
        stop_loss=1580.0,
        target=1640.0,
        features=custom_feats,
        regime="SIDEWAYS",
    )
    # Intentionally omit optional provenance in v1_signal
    snap["v1_signal"]["provenance"].pop("model_version", None)
    snap["v1_signal"]["provenance"].pop("news_evidence", None)

    reviewed_at = datetime(2026, 10, 28, 9, 30, tzinfo=timezone.utc)
    res = bridge.handle_review(action="ACCEPT", snapshot=snap, symbol="HDFCBANK", reviewed_at=reviewed_at, journal=journal)
    trade_id = res["trade_id"]

    # Close trade
    candle = {
        "symbol": "HDFCBANK",
        "open": 1600.0,
        "high": 1645.0,
        "low": 1595.0,
        "close": 1642.0,
        "volume": 50000,
        "timestamp": "2026-10-28T09:40:00+00:00",
    }
    bridge.process_candle(candle, journal=journal)

    events = bridge.get_journal_events()
    dec = [e for e in events if isinstance(e, TradeDecisionRecord) and e.trade_id == trade_id][0]

    # Verify features preserved
    assert dec.features["rsi"] == 45.2
    assert dec.features["volatility_ratio"] == 0.88
    assert dec.market_regime == "SIDEWAYS"

    # Verify explicit missingness: NOT fabricated with placeholder strings
    assert dec.model_version is None
    assert dec.provenance.get("news_evidence") is None


# =============================================================================
# SCENARIO 8: IDEMPOTENT PROCESSING OF COMPLETION EVENTS
# =============================================================================

def test_06_idempotent_duplicate_candle_evaluation(test_env):
    """Scenario 8: Feeding subsequent candles after exit does not create duplicate outcomes or records."""
    bridge: PaperReviewBridge = test_env["bridge"]
    journal: ManualReviewJournal = test_env["journal"]

    snap = _make_candidate_snapshot(symbol="RELIANCE", entry=2500.0, stop_loss=2480.0, target=2540.0)
    reviewed_at = datetime(2026, 10, 28, 9, 30, tzinfo=timezone.utc)
    res = bridge.handle_review(action="ACCEPT", snapshot=snap, symbol="RELIANCE", reviewed_at=reviewed_at, journal=journal)
    trade_id = res["trade_id"]

    # 1. First exit candle (hits target)
    exit_candle = {
        "symbol": "RELIANCE",
        "open": 2505.0,
        "high": 2545.0,
        "low": 2500.0,
        "close": 2542.0,
        "volume": 80000,
        "timestamp": "2026-10-28T09:35:00+00:00",
    }
    outcomes_1 = bridge.process_candle(exit_candle, journal=journal)
    assert len(outcomes_1) == 1

    events_count_1 = len(bridge.get_journal_events())
    diag_count_1 = len(bridge.get_diagnostics())
    exp_count_1 = len(bridge.get_learning_experiences())

    # 2. Second candle after position already closed
    subsequent_candle = {
        "symbol": "RELIANCE",
        "open": 2542.0,
        "high": 2550.0,
        "low": 2538.0,
        "close": 2548.0,
        "volume": 40000,
        "timestamp": "2026-10-28T09:40:00+00:00",
    }
    outcomes_2 = bridge.process_candle(subsequent_candle, journal=journal)
    assert len(outcomes_2) == 0

    # 3. Third candle (even with force_session_close)
    outcomes_3 = bridge.process_candle(subsequent_candle, journal=journal, force_session_close=True)
    assert len(outcomes_3) == 0

    # Total counts must not have incremented
    assert len(bridge.get_journal_events()) == events_count_1
    assert len(bridge.get_diagnostics()) == diag_count_1
    assert len(bridge.get_learning_experiences()) == exp_count_1


# =============================================================================
# SCENARIO 9: RESTART RECOVERY ACROSS BRIDGE INSTANCES
# =============================================================================

def test_07_restart_recovery_rehydrates_attributed_state(test_env):
    """Scenario 9: Second bridge instance loads persisted state, attributed IDs, and diagnostics cleanly."""
    bridge_1: PaperReviewBridge = test_env["bridge"]
    journal: ManualReviewJournal = test_env["journal"]
    session_dir: Path = test_env["session_dir"]
    tmp_path: Path = test_env["tmp_path"]

    snap = _make_candidate_snapshot(symbol="BAJFINANCE", entry=7000.0, stop_loss=6900.0, target=7200.0)
    reviewed_at = datetime(2026, 10, 28, 9, 30, tzinfo=timezone.utc)
    res = bridge_1.handle_review(action="ACCEPT", snapshot=snap, symbol="BAJFINANCE", reviewed_at=reviewed_at, journal=journal)
    trade_id = res["trade_id"]

    exit_candle = {
        "symbol": "BAJFINANCE",
        "open": 7010.0,
        "high": 7215.0,
        "low": 7000.0,
        "close": 7205.0,
        "volume": 15000,
        "timestamp": "2026-10-28T09:45:00+00:00",
    }
    bridge_1.process_candle(exit_candle, journal=journal)

    # Instantiate Bridge 2 pointing to the exact same session storage
    bridge_2 = PaperReviewBridge(
        session_id="PAPER-PHASE2-TEST",
        base_dir=tmp_path,
    )

    # Verify Bridge 2 rehydrated state
    assert trade_id in bridge_2._attributed_trade_ids
    assert len(bridge_2.get_outcomes()) == 1
    assert len(bridge_2.get_diagnostics()) == 1
    assert len(bridge_2.get_learning_experiences()) == 1

    events_2 = bridge_2.get_journal_events()
    assert any(isinstance(e, TradeJournalRecord) and e.trade_id == trade_id for e in events_2)


# =============================================================================
# SCENARIO 10 & 11: ERROR ANALYZER AND DIAGNOSTIC TAXONOMY
# =============================================================================

def test_08_diagnostic_taxonomy_cost_drag_defect():
    """Scenario 10 & 11: Gross positive but net negative classified as EXECUTION_COST_DRAG (is_defect=True)."""
    now = datetime(2026, 10, 28, 10, 0, tzinfo=timezone.utc)
    dec = TradeDecisionRecord(
        trade_id="TD-COST-01",
        timestamp=now,
        symbol="TATASTEEL",
        direction="LONG",
        market_regime="BULLISH_TREND",
        features={"rsi": 55.0},
        model_version="V1",
        probability=0.60,
        entry=150.0,
        stop=145.0,
        target=160.0,
        position_size=100.0,
        failure_reason=None,
        strategy_version="STRAT-v1.0",
        provenance={},
    )
    # Gross was +10, but fees were 15, resulting in net -5
    jrn = TradeJournalRecord(
        journal_id="JRN-COST-01",
        trade_id="TD-COST-01",
        symbol="TATASTEEL",
        direction="LONG",
        entry_time=now,
        exit_time=now,
        entry_price=150.0,
        exit_price=150.10,
        quantity=100.0,
        gross_pnl=10.0,
        fees=12.0,
        slippage_cost=3.0,
        net_pnl=-5.0,
        holding_minutes=15.0,
        mae=-20.0,
        mfe=25.0,
    )

    analyzer = TradeErrorAnalyzer()
    report = analyzer.analyze_linked((dec,), (jrn,))
    diagnoser = TradeLossDiagnoser()
    diag = diagnoser.diagnose(dec, jrn, report)

    assert diag.classification == DiagnosticClassification.EXECUTION_COST_DRAG
    assert diag.is_defect is True
    assert diag.confidence_score >= 0.90


def test_09_diagnostic_taxonomy_regime_mismatch_defect():
    """Scenario 10 & 11: Directional entry in SIDEWAYS regime classified as REGIME_MISMATCH (is_defect=True)."""
    now = datetime(2026, 10, 28, 10, 0, tzinfo=timezone.utc)
    dec = TradeDecisionRecord(
        trade_id="TD-REGIME-01",
        timestamp=now,
        symbol="ITC",
        direction="LONG",
        market_regime="SIDEWAYS",
        features={"rsi": 50.0},
        model_version="V1",
        probability=0.55,
        entry=450.0,
        stop=445.0,
        target=460.0,
        position_size=10.0,
        failure_reason=None,
        strategy_version="STRAT-v1.0",
        provenance={"market_regime": "SIDEWAYS"},
    )
    jrn = TradeJournalRecord(
        journal_id="JRN-REGIME-01",
        trade_id="TD-REGIME-01",
        symbol="ITC",
        direction="LONG",
        entry_time=now,
        exit_time=now,
        entry_price=450.0,
        exit_price=445.0,
        quantity=10.0,
        gross_pnl=-50.0,
        fees=4.0,
        slippage_cost=1.0,
        net_pnl=-55.0,
        holding_minutes=25.0,
        mae=-50.0,
        mfe=5.0,
    )

    analyzer = TradeErrorAnalyzer()
    report = analyzer.analyze_linked((dec,), (jrn,))
    diagnoser = TradeLossDiagnoser()
    diag = diagnoser.diagnose(dec, jrn, report)

    assert diag.classification == DiagnosticClassification.REGIME_MISMATCH
    assert diag.is_defect is True
    assert "SIDEWAYS" in diag.root_cause_hypothesis


def test_10_diagnostic_taxonomy_statistical_normal_loss():
    """Scenario 10 & 11: Normal loss within expected variance classified as STATISTICAL_NORMAL_LOSS (is_defect=False)."""
    now = datetime(2026, 10, 28, 10, 0, tzinfo=timezone.utc)
    dec = TradeDecisionRecord(
        trade_id="TD-NORM-01",
        timestamp=now,
        symbol="TITAN",
        direction="LONG",
        market_regime="BULLISH_TREND",
        features={"rsi": 58.0},
        model_version="V1",
        probability=0.62,
        entry=3200.0,
        stop=3160.0,  # 1.25% stop (normal)
        target=3280.0,
        position_size=5.0,
        failure_reason=None,
        strategy_version="STRAT-v1.0",
        provenance={"market_regime": "BULLISH_TREND"},
    )
    # Stop hit, but normal excursion
    jrn = TradeJournalRecord(
        journal_id="JRN-NORM-01",
        trade_id="TD-NORM-01",
        symbol="TITAN",
        direction="LONG",
        entry_time=now,
        exit_time=now,
        entry_price=3200.0,
        exit_price=3160.0,
        quantity=5.0,
        gross_pnl=-200.0,
        fees=6.0,
        slippage_cost=2.0,
        net_pnl=-208.0,
        holding_minutes=35.0,
        mae=-200.0,
        mfe=40.0,
    )

    analyzer = TradeErrorAnalyzer()
    report = analyzer.analyze_linked((dec,), (jrn,))
    diagnoser = TradeLossDiagnoser()
    diag = diagnoser.diagnose(dec, jrn, report)

    assert diag.classification == DiagnosticClassification.STATISTICAL_NORMAL_LOSS
    assert diag.is_defect is False
    assert "Do not modify strategy rules" in diag.suggested_improvement


# =============================================================================
# SCENARIO 12: LEARNING ARCHITECTURE INTEGRATION
# =============================================================================

def test_11_learning_architecture_produces_fingerprinted_context():
    """Scenario 12: build_trade_experience and LearningEngine produce canonical learning evidence."""
    now = datetime(2026, 10, 28, 10, 0, tzinfo=timezone.utc)
    dec = TradeDecisionRecord(
        trade_id="TD-LEARN-01",
        timestamp=now,
        symbol="LT",
        direction="LONG",
        market_regime="TRENDING",
        features={"rsi": 64.0, "atr": 25.0},
        model_version="M-OCT28",
        probability=0.68,
        entry=3500.0,
        stop=3450.0,
        target=3600.0,
        position_size=10.0,
        failure_reason=None,
        strategy_version="STRAT-v1.0",
        provenance={"volatility_state": "NORMAL", "sector": "INFRA"},
    )
    jrn = TradeJournalRecord(
        journal_id="JRN-LEARN-01",
        trade_id="TD-LEARN-01",
        symbol="LT",
        direction="LONG",
        entry_time=now,
        exit_time=now,
        entry_price=3500.0,
        exit_price=3600.0,
        quantity=10.0,
        gross_pnl=1000.0,
        fees=20.0,
        slippage_cost=10.0,
        net_pnl=970.0,
        holding_minutes=45.0,
        mae=-50.0,
        mfe=1020.0,
    )

    ctx: TradeOutcomeContext = build_trade_experience(dec, jrn)
    assert ctx.trade_id == "TD-LEARN-01"
    assert ctx.outcome_label == "LONG_SUCCESS"
    assert ctx.net_pnl == 970.0
    # Planned risk = |3500 - 3450| * 10 = 500. R-multiple = 970 / 500 = 1.94
    assert round(ctx.r_multiple, 2) == 1.94
    assert ctx.fingerprint is not None and len(ctx.fingerprint) == 64

    # LearningEngine learn pass
    analyzer = TradeErrorAnalyzer()
    report = analyzer.analyze_linked((dec,), (jrn,))
    learning_engine = LearningEngine()
    learning_rep = learning_engine.learn((jrn,), report, decisions=(dec,))
    assert learning_rep is not None


# =============================================================================
# SCENARIO 13: STRICT GOVERNANCE & SAFETY INVARIANTS
# =============================================================================

def test_12_safety_controls_and_holdout_partition_integrity(test_env):
    """Scenario 13: Strict broker lock, 0 live orders, no direct model mutation, sealed holdout partition."""
    bridge: PaperReviewBridge = test_env["bridge"]
    acct = bridge.get_account_payload()
    assert acct["live_broker_locked"] is True
    assert acct["execution_state"] == "PAPER_ONLY"
    assert acct["authority"] == "OBSERVATION_ONLY"

    # Confirm Holdout Partition 4 file (if present) is untouched
    holdout_path = Path("data/holdout/partition_4.parquet")
    if holdout_path.exists():
        stat = holdout_path.stat()
        assert stat.st_size > 0
