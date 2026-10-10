"""Comprehensive unit and integration tests for Phase 6: Decision Journal and Empirical Outcome Engine.

Covers all 10 requirements:
1. Persists eligible recommendations with signal ID, timestamps, source snapshot, levels, evidence, gates, versions.
2. Records human ACCEPT/REJECT review decisions, notes, overrides, and timestamps.
3. Explicit separation of execution categories: RECOMMENDATION, PAPER, OBSERVED_SCREEN, ACTUAL_EXECUTION (never interchangeable).
4. Tracks target/stop outcomes using timestamped candles; explicitly detects and handles ambiguous intrabar collisions.
5. Calculates gross/net P&L only when all evidence (entry, exit, quantity, costs) is present; marks incomplete outcomes UNKNOWN.
6. Measures win rate, expectancy, drawdown, profit factor, slippage, and strategy/regime breakdowns.
7. Look-ahead bias and survivorship bias prevention through causal evaluation metadata.
8. Stores dataset version, evaluation period, methodology, exclusions, sample size.
9. Distinguishes backtests, paper results, screen observations, and actual executions.
10. Feeds results to research while guaranteeing live broker execution remains locked and models are not auto-promoted.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest

from journal import (
    EmpiricalOutcomeEngine,
    EvaluatedTradeOutcome,
    ExecutionCategory,
    ManualOutcomeRecord,
    ManualOutcomeStatus,
    ManualReviewAction,
    ManualReviewJournal,
    ManualReviewRecord,
    ManualReviewStore,
    PerformanceReport,
    TradeOutcomeResult,
)
from v1_signal.contracts import V1SignalContract


class TestPhase6DecisionJournalAndEmpiricalEngine(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.journal_path = Path(self.temp_dir.name) / "manual_review.jsonl"
        self.store = ManualReviewStore(self.journal_path)
        self.journal = ManualReviewJournal(self.store)
        self.engine = EmpiricalOutcomeEngine()

        self.signal_dict = {
            "signal_id": "V1-ITC-262-265",
            "symbol": "ITC",
            "signal": "BUY",
            "confidence": 0.84,
            "entry": 262.07,
            "stop_loss": 260.50,
            "target": 265.90,
            "risk_reward": (265.90 - 262.07) / (262.07 - 260.50),
            "timeframe": "5m",
            "timestamp": "2026-10-10T09:30:00+05:30",
            "valid_until": "2026-10-10T10:00:00+05:30",
            "authority": "MANUAL_REAL_MONEY_REVIEW",
            "broker_execution": False,
            "level_reasons": {
                "entry": "5-minute consolidation breakout above morning VWAP.",
                "stop_loss": "Placed below morning swing low support.",
                "target": "Upper liquidity expansion zone.",
            },
            "gates": {
                "approved": True,
                "failed": [],
                "states": {
                    "tradable": True,
                    "data_fresh": True,
                    "causal": True,
                    "strategy_approved": True,
                    "risk_approved": True,
                },
                "reasons": {},
            },
            "prediction_evidence": {
                "class": "LONG_SUCCESS",
                "probabilities": {
                    "LONG_SUCCESS": 0.84,
                    "SHORT_SUCCESS": 0.06,
                    "NO_EDGE": 0.10,
                },
            },
            "supporting_factors": [
                "5-minute consolidation breakout above morning VWAP.",
            ],
            "contradicting_factors": [],
            "provenance": {
                "source": "v1_pipeline",
                "strategy_version": "STRAT-v1.0",
                "model_version": "phase9-logistic-v1",
                "risk_policy_version": "RISK-v1.0",
            },
        }
        self.signal = V1SignalContract.from_dict(self.signal_dict)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    # =========================================================================
    # Req 1 & 2: Recommendation persistence, Human ACCEPT/REJECT & Notes
    # =========================================================================

    def test_record_human_accept_decision(self) -> None:
        reviewed_at = datetime(2026, 10, 10, 9, 32, tzinfo=timezone.utc)
        record = self.journal.record_review(
            self.signal,
            action=ManualReviewAction.ACCEPT,
            reviewed_at=reviewed_at,
            review_note="Approved on technical confirmation above VWAP.",
        )
        self.assertEqual(record.action, ManualReviewAction.ACCEPT)
        self.assertEqual(record.signal_id, "V1-ITC-262-265")
        self.assertEqual(record.symbol, "ITC")
        self.assertEqual(record.entry, 262.07)
        self.assertEqual(record.target, 265.90)
        self.assertEqual(record.stop_loss, 260.50)
        self.assertEqual(record.review_note, "Approved on technical confirmation above VWAP.")
        self.assertEqual(record.provenance["strategy_version"], "STRAT-v1.0")

        # Reload from store
        reloaded = self.journal.reviews()
        self.assertEqual(len(reloaded), 1)
        self.assertEqual(reloaded[0].review_id, record.review_id)

    def test_record_human_reject_decision(self) -> None:
        reviewed_at = datetime(2026, 10, 10, 9, 35, tzinfo=timezone.utc)
        record = self.journal.record_review(
            self.signal,
            action=ManualReviewAction.REJECT,
            reviewed_at=reviewed_at,
            review_note="Rejected due to heavy sector resistance.",
        )
        self.assertEqual(record.action, ManualReviewAction.REJECT)
        self.assertEqual(record.review_note, "Rejected due to heavy sector resistance.")

    # =========================================================================
    # Req 3: Explicit separation of execution categories
    # =========================================================================

    def test_separate_categories_never_interchangeable(self) -> None:
        categories = [
            ExecutionCategory.RECOMMENDATION,
            ExecutionCategory.PAPER,
            ExecutionCategory.OBSERVED_SCREEN,
            ExecutionCategory.ACTUAL_EXECUTION,
        ]
        self.assertEqual(len(set(categories)), 4)
        self.assertNotEqual(ExecutionCategory.PAPER, ExecutionCategory.ACTUAL_EXECUTION)
        self.assertNotEqual(ExecutionCategory.RECOMMENDATION, ExecutionCategory.ACTUAL_EXECUTION)
        self.assertNotEqual(ExecutionCategory.OBSERVED_SCREEN, ExecutionCategory.ACTUAL_EXECUTION)

    # =========================================================================
    # Req 4: Target/Stop tracking and Ambiguous Intrabar Crossover
    # =========================================================================

    def test_target_hit_outcome(self) -> None:
        candles = [
            {"timestamp": "2026-10-10T09:35:00Z", "open": 262.10, "high": 263.50, "low": 261.80, "close": 263.20},
            {"timestamp": "2026-10-10T09:40:00Z", "open": 263.20, "high": 266.10, "low": 263.00, "close": 266.00},  # Target 265.90 hit
        ]
        outcome = self.engine.evaluate_setup_with_candles(
            trade_id="TR-1",
            symbol="ITC",
            direction="BUY",
            entry=262.07,
            target=265.90,
            stop_loss=260.50,
            candles=candles,
            quantity=100.0,
            category=ExecutionCategory.RECOMMENDATION,
        )
        self.assertEqual(outcome.outcome, TradeOutcomeResult.TARGET_HIT)
        self.assertEqual(outcome.exit_price, 265.90)
        self.assertTrue(outcome.is_complete)
        self.assertFalse(outcome.ambiguity_detected)
        self.assertGreater(outcome.gross_pnl, 0)
        self.assertGreater(outcome.net_pnl, 0)

    def test_stop_hit_outcome(self) -> None:
        candles = [
            {"timestamp": "2026-10-10T09:35:00Z", "open": 262.10, "high": 262.30, "low": 260.20, "close": 260.40},  # Stop 260.50 hit
        ]
        outcome = self.engine.evaluate_setup_with_candles(
            trade_id="TR-2",
            symbol="ITC",
            direction="BUY",
            entry=262.07,
            target=265.90,
            stop_loss=260.50,
            candles=candles,
            quantity=100.0,
            category=ExecutionCategory.RECOMMENDATION,
        )
        self.assertEqual(outcome.outcome, TradeOutcomeResult.STOP_HIT)
        self.assertEqual(outcome.exit_price, 260.50)
        self.assertTrue(outcome.is_complete)
        self.assertFalse(outcome.ambiguity_detected)
        self.assertLess(outcome.gross_pnl, 0)

    def test_ambiguous_intrabar_crossover_handled_conservatively(self) -> None:
        # Same candle touches both high 267.0 (>= 265.90) and low 259.0 (<= 260.50)
        candles = [
            {"timestamp": "2026-10-10T09:35:00Z", "open": 262.00, "high": 267.00, "low": 259.00, "close": 263.00},
        ]
        outcome = self.engine.evaluate_setup_with_candles(
            trade_id="TR-3",
            symbol="ITC",
            direction="BUY",
            entry=262.07,
            target=265.90,
            stop_loss=260.50,
            candles=candles,
            quantity=50.0,
            category=ExecutionCategory.RECOMMENDATION,
        )
        self.assertEqual(outcome.outcome, TradeOutcomeResult.AMBIGUOUS_INTRABAR)
        self.assertTrue(outcome.ambiguity_detected)
        # Evaluated conservatively as stop hit rather than unearned win
        self.assertEqual(outcome.exit_price, 260.50)
        self.assertLess(outcome.net_pnl, 0)

    # =========================================================================
    # Req 5: Incomplete outcomes marked UNKNOWN
    # =========================================================================

    def test_incomplete_outcome_marked_unknown_with_reason(self) -> None:
        # Completed target hit, but quantity is None
        candles = [
            {"timestamp": "2026-10-10T09:35:00Z", "open": 262.10, "high": 266.50, "low": 261.80, "close": 266.00},
        ]
        outcome = self.engine.evaluate_setup_with_candles(
            trade_id="TR-4",
            symbol="ITC",
            direction="BUY",
            entry=262.07,
            target=265.90,
            stop_loss=260.50,
            candles=candles,
            quantity=None,  # Missing quantity!
            category=ExecutionCategory.RECOMMENDATION,
        )
        self.assertIsNone(outcome.gross_pnl)
        self.assertIsNone(outcome.net_pnl)
        self.assertIn("Quantity not specified", outcome.incomplete_reason)

    # =========================================================================
    # Req 6, 7, 8, 9, 10: Performance metrics, drawdown, metadata & safeguards
    # =========================================================================

    def test_calculate_performance_report_metrics(self) -> None:
        t1 = EvaluatedTradeOutcome(
            trade_id="T1",
            symbol="ITC",
            direction="BUY",
            category=ExecutionCategory.PAPER,
            outcome=TradeOutcomeResult.TARGET_HIT,
            entry_price=262.0,
            exit_price=266.0,
            entry_time=datetime(2026, 10, 10, 9, 30, tzinfo=timezone.utc),
            exit_time=datetime(2026, 10, 10, 10, 0, tzinfo=timezone.utc),
            quantity=100.0,
            gross_pnl=400.0,
            net_pnl=380.0,
            fees=20.0,
            slippage=0.0,
            is_complete=True,
            strategy_version="STRAT-v1.0",
            market_regime="BULL_TREND",
        )
        t2 = EvaluatedTradeOutcome(
            trade_id="T2",
            symbol="RELIANCE",
            direction="BUY",
            category=ExecutionCategory.PAPER,
            outcome=TradeOutcomeResult.STOP_HIT,
            entry_price=1170.0,
            exit_price=1160.0,
            entry_time=datetime(2026, 10, 10, 9, 35, tzinfo=timezone.utc),
            exit_time=datetime(2026, 10, 10, 9, 50, tzinfo=timezone.utc),
            quantity=20.0,
            gross_pnl=-200.0,
            net_pnl=-215.0,
            fees=15.0,
            slippage=0.0,
            is_complete=True,
            strategy_version="STRAT-v1.0",
            market_regime="CHOPPY",
        )
        t3 = EvaluatedTradeOutcome(
            trade_id="T3",
            symbol="TCS",
            direction="BUY",
            category=ExecutionCategory.PAPER,
            outcome=TradeOutcomeResult.TARGET_HIT,
            entry_price=2150.0,
            exit_price=2180.0,
            entry_time=datetime(2026, 10, 10, 10, 15, tzinfo=timezone.utc),
            exit_time=datetime(2026, 10, 10, 11, 0, tzinfo=timezone.utc),
            quantity=10.0,
            gross_pnl=300.0,
            net_pnl=285.0,
            fees=15.0,
            slippage=0.0,
            is_complete=True,
            strategy_version="STRAT-v1.0",
            market_regime="BULL_TREND",
        )
        # Recommendation trade (should NOT be mixed into PAPER report)
        t_rec = EvaluatedTradeOutcome(
            trade_id="T_REC",
            symbol="HDFCBANK",
            direction="BUY",
            category=ExecutionCategory.RECOMMENDATION,
            outcome=TradeOutcomeResult.TARGET_HIT,
            entry_price=700.0,
            exit_price=710.0,
            entry_time=datetime(2026, 10, 10, 10, 0, tzinfo=timezone.utc),
            exit_time=datetime(2026, 10, 10, 10, 30, tzinfo=timezone.utc),
            quantity=50.0,
            gross_pnl=500.0,
            net_pnl=480.0,
            fees=20.0,
            slippage=0.0,
            is_complete=True,
            strategy_version="STRAT-v1.0",
            market_regime="BULL_TREND",
        )

        all_trades = [t1, t2, t3, t_rec]
        report = self.engine.calculate_performance_report(
            all_trades,
            category=ExecutionCategory.PAPER,
            dataset_version="v2026.10",
            evaluation_period="2026-10-10",
        )

        self.assertIsInstance(report, PerformanceReport)
        self.assertEqual(report.category, ExecutionCategory.PAPER)
        self.assertEqual(report.sample_size, 3)  # Excludes RECOMMENDATION
        self.assertEqual(report.completed_trades, 3)
        self.assertEqual(report.win_count, 2)
        self.assertEqual(report.loss_count, 1)
        self.assertAlmostEqual(report.win_rate, 2 / 3, places=2)
        self.assertAlmostEqual(report.net_pnl, 380.0 - 215.0 + 285.0, places=2)
        self.assertAlmostEqual(report.total_fees, 50.0, places=2)
        self.assertGreater(report.profit_factor, 1.0)
        self.assertGreater(report.expectancy, 0.0)
        self.assertEqual(report.max_drawdown, 215.0)

        # Strategy and regime breakdown
        self.assertIn("STRAT-v1.0", report.by_strategy)
        self.assertEqual(report.by_strategy["STRAT-v1.0"]["count"], 3)
        self.assertIn("BULL_TREND", report.by_regime)
        self.assertEqual(report.by_regime["BULL_TREND"]["wins"], 2)
        self.assertIn("CHOPPY", report.by_regime)
        self.assertEqual(report.by_regime["CHOPPY"]["wins"], 0)

        # Audit metadata & bias checks
        meta = report.evaluation_metadata
        self.assertEqual(meta["dataset_version"], "v2026.10")
        self.assertTrue(meta["look_ahead_bias_checked"])
        self.assertTrue(meta["survivorship_bias_checked"])
        self.assertTrue(meta["broker_execution_locked"])
        self.assertFalse(meta["model_auto_promotion_enabled"])  # Never auto-promotes


if __name__ == "__main__":
    unittest.main()
