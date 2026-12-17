"""Tests for Market Data Quality Monitoring Subsystem."""

from __future__ import annotations

from datetime import datetime, timezone
import pytest

from trading.observation.data_quality import (
    FreshnessStatus,
    MarketDataQualityEngine,
    MarketDataQualityReport,
)
from trading.observation.metric_governance import MetricStatus


class TestMarketDataQuality:
    def test_freshness_classification(self) -> None:
        """Symbol event age correctly classifies LIVE, DELAYED, STALE, MISSING."""
        engine = MarketDataQualityEngine(
            monitored_symbols=["ITC", "RELIANCE", "TCS"],
            expected_update_interval_seconds=300.0,
        )
        now = datetime.now(timezone.utc)

        # 1. LIVE event: age 50s <= 300s
        t_live = datetime.fromtimestamp(now.timestamp() - 50, tz=timezone.utc).isoformat()
        engine.update_symbol_event("ITC", t_live)
        assert engine._freshness["ITC"].status == FreshnessStatus.LIVE
        assert engine._freshness["ITC"].is_live is True

        # 2. DELAYED event: age 450s (300s < age <= 600s)
        t_delayed = datetime.fromtimestamp(now.timestamp() - 450, tz=timezone.utc).isoformat()
        engine.update_symbol_event("RELIANCE", t_delayed)
        assert engine._freshness["RELIANCE"].status == FreshnessStatus.DELAYED
        assert engine._freshness["RELIANCE"].is_live is False

        # 3. STALE event: age 1200s > 600s
        t_stale = datetime.fromtimestamp(now.timestamp() - 1200, tz=timezone.utc).isoformat()
        engine.update_symbol_event("TCS", t_stale)
        assert engine._freshness["TCS"].status == FreshnessStatus.STALE
        assert engine._freshness["TCS"].is_live is False

        report = engine.evaluate(total_expected_candles=300, total_received_candles=300)
        assert report.live_symbols_count == 1
        assert report.freshness_rate_pct == pytest.approx(33.33, abs=0.5)

    def test_duplicate_event_rejection(self) -> None:
        """Duplicate events with identical key are detected and rejected."""
        engine = MarketDataQualityEngine(["ITC"])
        t = "2026-10-28T10:00:00Z"
        res1 = engine.update_symbol_event("ITC", t, sequence_id="SEQ-001")
        assert res1 is True

        # Duplicate submission
        res2 = engine.update_symbol_event("ITC", t, sequence_id="SEQ-001")
        assert res2 is False
        assert len(engine._duplicates) == 1
        assert engine._duplicates[0].detection_reason == "DUPLICATE_KEY"

    def test_out_of_order_detection(self) -> None:
        """Out-of-order events are flagged in duplicate records without crashing."""
        engine = MarketDataQualityEngine(["ITC"])
        engine.update_symbol_event("ITC", "2026-10-28T10:15:00Z", sequence_id="SEQ-002")
        # Preceding timestamp arriving later
        res = engine.update_symbol_event("ITC", "2026-10-28T10:10:00Z", sequence_id="SEQ-001")
        assert res is True
        assert engine._out_of_order_count == 1

    def test_composite_data_quality_score_formula(self) -> None:
        """Composite score matches 40% fresh + 30% completeness + 15% dedup + 15% latency."""
        engine = MarketDataQualityEngine(["ITC", "RELIANCE"])
        now = datetime.now(timezone.utc).isoformat()
        # Both live
        engine.update_symbol_event("ITC", now, latency_ms=100.0)
        engine.update_symbol_event("RELIANCE", now, latency_ms=120.0)

        # 100% fresh, 100% comp (385/385), 100% dedup, 100% latency (< 250ms)
        report = engine.evaluate(total_expected_candles=385, total_received_candles=385)
        assert report.freshness_rate_pct == 100.0
        assert report.bar_completeness_pct == 100.0
        assert report.composite_quality_score == pytest.approx(100.0, abs=0.1)
        assert report.overall_status == MetricStatus.HEALTHY

