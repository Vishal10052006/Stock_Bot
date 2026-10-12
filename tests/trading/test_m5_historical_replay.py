"""Tests for Module M5 — Historical Replay & Validation subsystem.

Covers:
- Replay determinism (identical configs + data yield identical results).
- Strict point-in-time causality enforcement (zero future candle or news leakage).
- Data quality validation (anomalies, duplicates, inversions, gaps).
- Replay checkpoint persistence and fingerprint-safe resume.
- Real M4 decision pipeline & M3 news risk gate invocation in historical replay.
- Trade execution simulation with realistic slippage and transaction costs.
- Metrics calculation (decision distributions, Sharpe, drawdown, zero-trade safety).
- Walk-forward chronological splits and controlled ablation (M3 ON vs OFF).
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd
import pytest

from market.candles.models import Candle
from research.contracts import ResearchDocument
from research.contracts.models import EventType, ResearchEvent
from research.events.taxonomy import EventCategory, EventSubtype
from trading.decision.contracts import DecisionStatus, EligibilityStatus
from trading.replay import (
    AblationEngine,
    CausalityViolation,
    DataQualityValidator,
    ExecutionSimulator,
    HistoricalReplayDataLoader,
    HistoricalReplayEngine,
    LookaheadProtectionMode,
    MetricsCalculator,
    MissingDataPolicy,
    PointInTimeResearchReconstructor,
    PointInTimeValidator,
    ReplayClock,
    ReplayConfig,
    ReplayReporter,
    ReplayStatus,
    ReplayStore,
    WalkForwardValidator,
)


def _utc(y: int, m: int, d: int, h: int = 9, minute: int = 15) -> datetime:
    return datetime(y, m, d, h, minute, 0, tzinfo=timezone.utc)


def _make_candle_series(
    symbol: str = "ITC",
    start_time: datetime | None = None,
    num_bars: int = 10,
    base_price: float = 260.0,
    timeframe_minutes: int = 5,
) -> tuple[Candle, ...]:
    st = start_time or _utc(2026, 10, 12, 9, 15)
    bars: list[Candle] = []
    for i in range(num_bars):
        bar_time = st + timedelta(minutes=i * timeframe_minutes)
        price = base_price + (i * 0.5)
        bars.append(
            Candle(
                symbol=symbol.upper(),
                exchange="NSE",
                timeframe_minutes=timeframe_minutes,
                timestamp=bar_time,
                open=price - 0.2,
                high=price + 0.4,
                low=price - 0.3,
                close=price,
                volume=10_000.0 + (i * 500.0),
            )
        )
    return tuple(bars)


def _make_event(
    symbol: str = "ITC",
    available_at: datetime | None = None,
    is_blocked: bool = False,
) -> ResearchEvent:
    avail = available_at or _utc(2026, 10, 12, 9, 20)
    subtype = EventSubtype.REGULATORY_BAN.value if is_blocked else EventSubtype.ORDER_WIN.value
    category = EventCategory.REGULATORY_POLICY.value if is_blocked else EventCategory.ORDERS_CONTRACTS.value
    score = -0.95 if is_blocked else 0.80

    return ResearchEvent(
        event_id=f"ev-{symbol}-{int(avail.timestamp())}",
        document_id=f"doc-{symbol}-1",
        symbol=symbol.upper(),
        event_type=EventType.REGULATORY if is_blocked else EventType.NEWS,
        event_time=avail,
        available_at=avail,
        confidence=0.95,
        importance=0.95 if is_blocked else 0.50,
        evidence=f"Evidence for {subtype}",
        attributes={
            "category": category,
            "subtype": subtype,
            "sentiment_score": score,
            "is_rumor": False,
        },
    )


# ==============================================================================
# 1. REPLAY CLOCK & DETERMINISM TESTS
# ==============================================================================
class TestReplayClockAndDeterminism:
    def test_clock_chronological_stepping(self):
        t0 = _utc(2026, 10, 12, 9, 15)
        t1 = _utc(2026, 10, 12, 10, 0)
        clock = ReplayClock(start_time=t0, end_time=t1, step_delta=timedelta(minutes=15))

        steps = list(clock)
        assert len(steps) == 4
        assert steps[0] == t0
        assert steps[-1] == t1
        # Monotonically increasing
        for i in range(len(steps) - 1):
            assert steps[i] < steps[i + 1]

    def test_replay_determinism_identical_runs(self):
        """Identical inputs and configs produce bitwise identical decision outcomes."""
        t0 = _utc(2026, 10, 12, 9, 15)
        t1 = _utc(2026, 10, 12, 9, 45)
        candles = {"ITC": _make_candle_series("ITC", start_time=t0, num_bars=7)}

        cfg = ReplayConfig(
            replay_id="TEST-DET-1",
            start_time=t0,
            end_time=t1,
            symbols=("ITC",),
            initial_capital=100_000.0,
        )

        with TemporaryDirectory() as tmp_dir1, TemporaryDirectory() as tmp_dir2:
            store1 = ReplayStore(base_dir=tmp_dir1)
            store2 = ReplayStore(base_dir=tmp_dir2)

            res1 = HistoricalReplayEngine(cfg, candles_by_symbol=candles, store=store1).run()
            res2 = HistoricalReplayEngine(cfg, candles_by_symbol=candles, store=store2).run()

            assert res1.passed is True
            assert res2.passed is True
            assert res1.decision_steps_count == res2.decision_steps_count
            assert res1.metrics.total_candidates_evaluated == res2.metrics.total_candidates_evaluated
            assert res1.metrics.eligible_for_review_count == res2.metrics.eligible_for_review_count
            assert res1.metrics.total_net_pnl == res2.metrics.total_net_pnl
            assert res1.config_fingerprint == res2.config_fingerprint


# ==============================================================================
# 2. CAUSALITY & LOOKAHEAD LEAKAGE TESTS
# ==============================================================================
class TestCausalityAndLeakage:
    def test_future_candle_leakage_detected(self):
        validator = PointInTimeValidator(mode=LookaheadProtectionMode.AUDIT_ONLY)
        t_cur = _utc(2026, 10, 12, 9, 30)

        # Candle in future
        future_candle = Candle(
            symbol="ITC",
            exchange="NSE",
            timeframe_minutes=5,
            timestamp=_utc(2026, 10, 12, 9, 35),
            open=260.0,
            high=261.0,
            low=259.0,
            close=260.5,
            volume=1000.0,
        )

        valid = validator.validate_candle(future_candle, t_cur)
        assert valid is False
        assert len(validator.violations) == 1
        viol = validator.violations[0]
        assert viol.data_type == "CANDLE"
        assert viol.lead_time_seconds == 300.0

    def test_future_news_event_excluded(self):
        t_cur = _utc(2026, 10, 12, 9, 30)
        reconstructor = PointInTimeResearchReconstructor()

        past_event = _make_event("ITC", available_at=_utc(2026, 10, 12, 9, 25))
        future_event = _make_event("ITC", available_at=_utc(2026, 10, 12, 9, 45))

        reconstructor.events = (past_event, future_event)
        ctx = reconstructor.reconstruct_for_symbol("ITC", as_of=t_cur)

        # Future event is strictly excluded!
        assert len(ctx.events) == 1
        assert ctx.events[0].event_id == past_event.event_id

    def test_strict_lookahead_mode_raises(self):
        validator = PointInTimeValidator(mode=LookaheadProtectionMode.STRICT)
        t_cur = _utc(2026, 10, 12, 9, 30)
        future_doc = ResearchDocument(
            document_id="doc-fut",
            source_id="src-1",
            external_id="ext-fut",
            title="Future News",
            content="Leak",
            symbols=("ITC",),
            published_at=_utc(2026, 10, 12, 9, 35),
            observed_at=_utc(2026, 10, 12, 9, 35),
            processed_at=_utc(2026, 10, 12, 9, 35),
            available_at=_utc(2026, 10, 12, 9, 35),
        )

        with pytest.raises(ValueError, match="Future document leak"):
            validator.validate_research_document(future_doc, t_cur)


# ==============================================================================
# 3. DATA QUALITY VALIDATION TESTS
# ==============================================================================
class TestDataQualityValidation:
    def test_anomalies_detected_and_filtered(self):
        validator = DataQualityValidator()
        loader = HistoricalReplayDataLoader(validator=validator)
        t0 = _utc(2026, 10, 12, 9, 15)

        raw_records = [
            # 1. Normal valid
            {"timestamp": t0, "open": 260.0, "high": 262.0, "low": 259.0, "close": 261.0, "volume": 1000.0},
            # 2. Inverted High < Low
            {"timestamp": t0 + timedelta(minutes=5), "open": 260.0, "high": 258.0, "low": 262.0, "close": 260.0, "volume": 1000.0},
            # 3. Negative price
            {"timestamp": t0 + timedelta(minutes=10), "open": -260.0, "high": 260.0, "low": -260.0, "close": 260.0, "volume": 1000.0},
            # 4. Duplicate timestamp
            {"timestamp": t0, "open": 260.0, "high": 262.0, "low": 259.0, "close": 261.0, "volume": 500.0},
        ]

        valid = loader.load_candles_from_records(raw_records, "ITC")
        assert len(valid) == 1
        assert len(validator.issues) >= 3
        types = [i.issue_type for i in validator.issues]
        assert any("MALFORMED" in t or "INVERSION" in t or "INVALID" in t for t in types)
        assert "DUPLICATE_CANDLE" in types


# ==============================================================================
# 4. DECISION PIPELINE & M3 NEWS RISK GATE INTEGRATION
# ==============================================================================
class TestReplayPipelineIntegration:
    def test_m3_news_risk_blocks_candidate_during_replay(self):
        """M3 Regulatory block transitions candidate to BLOCKED during historical replay."""
        t0 = _utc(2026, 10, 12, 9, 15)
        t1 = _utc(2026, 10, 12, 9, 35)

        candles = {"RELIANCE": _make_candle_series("RELIANCE", start_time=t0, num_bars=5, base_price=2800.0)}

        # Regulatory ban event available at 9:20
        bad_event = _make_event("RELIANCE", available_at=_utc(2026, 10, 12, 9, 20), is_blocked=True)

        cfg = ReplayConfig(
            replay_id="TEST-M3-BLOCK-REPLAY",
            start_time=t0,
            end_time=t1,
            symbols=("RELIANCE",),
            news_risk_enabled=True,
        )

        with TemporaryDirectory() as tmp_dir:
            store = ReplayStore(base_dir=tmp_dir)
            engine = HistoricalReplayEngine(
                cfg,
                candles_by_symbol=candles,
                research_events=(bad_event,),
                store=store,
            )
            result = engine.run()

            assert result.status == ReplayStatus.COMPLETED
            # After 9:20, the candidate should be blocked by M3 News Risk Gate
            blocked_steps = [s for s in engine._decision_steps if s.news_risk_gate_status == "BLOCK"]
            assert len(blocked_steps) > 0
            for bs in blocked_steps:
                assert bs.decision_status == "BLOCKED"
                assert bs.eligibility_status == "NOT_ELIGIBLE"
                assert bs.order_simulated is False


# ==============================================================================
# 5. SIMULATED EXECUTION & COST MODELING TESTS
# ==============================================================================
class TestExecutionSimulation:
    def test_trade_lifecycle_with_fees_and_slippage(self):
        sim = ExecutionSimulator(
            initial_capital=100_000.0,
            slippage_bps=5.0,  # 0.05%
            fee_bps=2.0,       # 0.02%
            max_holding_minutes=30.0,
            fixed_allocation_per_trade=26_000.0,
        )

        t_entry = _utc(2026, 10, 12, 9, 15)
        c_entry = Candle("ITC", "NSE", 5, t_entry, 260.0, 261.0, 259.0, 260.0, 1000.0)

        # Mock approved decision
        from trading.decision.contracts import CanonicalDecisionRecord
        rec = CanonicalDecisionRecord(
            decision_id="DEC-TEST",
            candidate_id="CAND-TEST",
            symbol="ITC",
            decision_time=t_entry,
            decision_available_at=t_entry,
            evaluated_at=t_entry,
            decision_status=DecisionStatus.ELIGIBLE_FOR_REVIEW,
            eligibility_status=EligibilityStatus.ELIGIBLE_FOR_REVIEW,
            strategy_assessment={"direction": "BUY", "target": 265.0, "stop_loss": 255.0},
            prediction_assessment={},
            market_data_status={},
            research_context_status={},
            news_risk_assessment={},
            portfolio_assessment={},
            risk_assessment={},
            gate_results=(),
            reason_codes=(),
            evidence_references={},
            policy_version="M4",
            warnings=(),
            uncertainty_flags=(),
            explanation="Approved",
            audit_metadata={},
            manual_review_required=True,
            execution_locked=True,
        )

        fill = sim.process_decision(rec, c_entry)
        assert fill is not None
        assert sim.open_positions_count == 1
        assert fill.price > 260.0  # Slippage added to BUY

        # Next bar triggers target at 266.0
        t_exit = _utc(2026, 10, 12, 9, 20)
        c_exit = Candle("ITC", "NSE", 5, t_exit, 262.0, 266.0, 261.5, 265.5, 2000.0)
        exited = sim.update_positions_on_candle(c_exit, t_exit)

        assert len(exited) == 1
        trade = exited[0]
        assert trade.exit_reason == "TARGET"
        assert trade.net_pnl > 0.0
        assert trade.total_fees > 0.0
        assert trade.total_slippage > 0.0
        assert sim.open_positions_count == 0


# ==============================================================================
# 6. METRICS & SAFE REPORTING TESTS
# ==============================================================================
class TestMetricsAndReporting:
    def test_metrics_on_zero_trades(self):
        """Zero trades run computes safe 0.0 metrics without NaN or ZeroDivisionError."""
        metrics = MetricsCalculator.calculate(
            decision_steps=(),
            trades=(),
            causality_violations=(),
            data_quality_issues=(),
            initial_capital=500_000.0,
            decision_timestamps_count=10,
        )
        assert metrics.total_trades_count == 0
        assert metrics.win_rate == 0.0
        assert metrics.sharpe_ratio == 0.0
        assert metrics.max_drawdown == 0.0
        assert metrics.profit_factor == 0.0

    def test_markdown_report_generation(self):
        t0 = _utc(2026, 10, 12, 9, 15)
        t1 = _utc(2026, 10, 12, 9, 45)
        candles = {"ITC": _make_candle_series("ITC", start_time=t0, num_bars=7)}
        cfg = ReplayConfig(replay_id="REPORT-TEST", start_time=t0, end_time=t1, symbols=("ITC",))

        with TemporaryDirectory() as tmp_dir:
            store = ReplayStore(base_dir=tmp_dir)
            engine = HistoricalReplayEngine(cfg, candles_by_symbol=candles, store=store)
            res = engine.run()

            report = ReplayReporter.generate_markdown_report(res, cfg)
            assert "Historical Replay & Validation Report" in report
            assert "Zero causality violations detected" in report
            assert "Executive Summary & Audit Verdict" in report
            assert "Known Limitations & Disclosure" in report


# ==============================================================================
# 7. RESUME & CHECKPOINT RECOVERY TESTS
# ==============================================================================
class TestResumeAndRecovery:
    def test_fingerprint_mismatch_fails_resume(self):
        t0 = _utc(2026, 10, 12, 9, 15)
        t1 = _utc(2026, 10, 12, 9, 45)
        candles = {"ITC": _make_candle_series("ITC", start_time=t0, num_bars=7)}

        with TemporaryDirectory() as tmp_dir:
            store = ReplayStore(base_dir=tmp_dir)
            store.save_checkpoint(
                replay_id="RESUME-TEST",
                config_fingerprint="DIFFERENT_HASH",
                completed_timestamp=t0,
                steps_count=1,
                trades_count=0,
                cash=100_000.0,
            )

            cfg = ReplayConfig(replay_id="RESUME-TEST", start_time=t0, end_time=t1, symbols=("ITC",))
            engine = HistoricalReplayEngine(cfg, candles_by_symbol=candles, store=store)

            with pytest.raises(ValueError, match="config fingerprint mismatch"):
                engine.run(resume=True)


# ==============================================================================
# 8. WALK-FORWARD & ABLATION WORKFLOW TESTS
# ==============================================================================
class TestWalkForwardAndAblation:
    def test_walk_forward_splits_generator(self):
        t0 = _utc(2026, 10, 12, 9, 15)
        t1 = _utc(2026, 10, 12, 11, 15)
        splits = WalkForwardValidator.generate_splits(
            start_time=t0,
            end_time=t1,
            train_duration=timedelta(minutes=30),
            test_duration=timedelta(minutes=30),
            step_duration=timedelta(minutes=30),
        )
        assert len(splits) == 3
        assert splits[0].train_start == t0
        assert splits[0].test_start == t0 + timedelta(minutes=30)
        assert splits[0].test_end == t0 + timedelta(minutes=60)

    def test_ablation_engine_m3_comparison(self):
        t0 = _utc(2026, 10, 12, 9, 15)
        t1 = _utc(2026, 10, 12, 9, 45)
        candles = {"RELIANCE": _make_candle_series("RELIANCE", start_time=t0, num_bars=7)}
        bad_event = _make_event("RELIANCE", available_at=_utc(2026, 10, 12, 9, 20), is_blocked=True)

        cfg = ReplayConfig(
            replay_id="ABLATION-TEST",
            start_time=t0,
            end_time=t1,
            symbols=("RELIANCE",),
        )

        ablation_engine = AblationEngine()
        comparison = ablation_engine.compare_news_risk_gate(
            base_config=cfg,
            candles_by_symbol=candles,
            research_events=(bad_event,),
        )

        assert comparison.name == "NEWS_RISK_GATE_ABLATION"
        assert comparison.baseline_result.metrics.blocked_count >= comparison.ablated_result.metrics.blocked_count
        assert comparison.delta_blocked >= 0
