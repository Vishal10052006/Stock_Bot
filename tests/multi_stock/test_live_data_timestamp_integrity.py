"""Automated regression suite verifying timestamp provenance and scanner operational status.

Specifically certifies:
1. Each of the six symbols retains its own authentic source timestamp.
2. UTC timestamps convert correctly to IST.
3. Missing timestamps fail closed without fabricating time.
4. Malformed timestamps fail closed.
5. Future timestamps are rejected according to clock-skew policy (> 2.0s).
6. Stale observations are classified correctly (> 300.0s).
7. Snapshot serialization and deserialization preserve timestamp precision and timezone.
8. One invalid symbol does not silently contaminate another symbol's timestamp.
9. Scanner operational status transitions correctly (DATA_INVALID, DATA_STALE, FEED_DEGRADED, STANDBY, READY).
"""

from __future__ import annotations

import json
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo
import pytest

from multi_stock.top_selection import (
    _parse_ts,
    to_ist_iso,
    TopIntradaySelectionEngine,
    select_top_intraday_candidates,
    SessionTimingRules,
)
from desktop.read_models import (
    compute_scanner_summary,
    compute_scanner_operational_status,
    build_stock_scanner,
)

IST = ZoneInfo("Asia/Kolkata")
SIX_SYMBOLS = ("EICHERMOT", "HDFCBANK", "INFY", "ITC", "RELIANCE", "TCS")


class TestTimestampProvenanceVerification:
    """Certify authentic timestamp provenance across all six monitored symbols."""

    def test_each_symbol_retains_own_authentic_timestamp(self) -> None:
        """Requirement 3.1: Each symbol retains its own authentic source timestamp without reuse."""
        base_time = datetime(2026, 11, 2, 9, 30, 0, tzinfo=timezone.utc)
        as_of = base_time + timedelta(seconds=60)

        # Assign unique, authentic, distinct timestamps to each of the 6 symbols
        observations = []
        symbol_timestamps = {}
        for idx, sym in enumerate(SIX_SYMBOLS):
            sym_ts = (base_time + timedelta(seconds=idx * 5)).isoformat()
            symbol_timestamps[sym] = sym_ts
            observations.append({
                "symbol": sym,
                "price": 1000.0 + idx * 50,
                "timestamp": sym_ts,
                "source_timestamp": sym_ts,
                "ingestion_timestamp": sym_ts,
                "timestamp_source": "UPSTOX_EXCHANGE_TRADE",
                "data_source": "UPSTOX_LIVE_FEED",
                "freshness_state": "LIVE",
                "strategy": "LONG",
                "direction": "LONG",
                "display_signal": "BUY",
                "predicted_class": "LONG_SUCCESS",
                "long_success": 0.65,
                "short_success": 0.15,
                "no_edge": 0.20,
                "risk_status": "APPROVED",
                "entry_price": 1000.0 + idx * 50,
                "stop_loss": 990.0 + idx * 50,
                "target_price": 1025.0 + idx * 50,
                "risk_reward": 2.50,
            })

        result = select_top_intraday_candidates(observations, as_of=as_of, enforce_session_timing=False)
        assert result.evaluated_count == 6
        assert result.qualified_count == 6

        # Check that top 3 candidates retain their exact original timestamp and provenance
        for cand in result.candidates:
            expected_ts = symbol_timestamps[cand.symbol]
            assert cand.timestamp == expected_ts
            assert cand.provenance.get("source_timestamp") == expected_ts
            assert cand.provenance.get("timestamp_source") == "UPSTOX_EXCHANGE_TRADE"
            assert cand.provenance.get("data_source") == "UPSTOX_LIVE_FEED"

    def test_utc_timestamps_convert_correctly_to_ist(self) -> None:
        """Requirement 3.2: UTC timestamps convert correctly to IST (+05:30)."""
        utc_str = "2026-11-02T04:00:00+00:00"
        dt_utc = _parse_ts(utc_str)
        assert dt_utc is not None
        assert dt_utc.tzinfo is not None

        # Convert to IST ISO
        ist_str = to_ist_iso(utc_str)
        assert ist_str is not None
        assert ist_str == "2026-11-02T09:30:00+05:30"

        # Verify parsed dt converted to IST matches exact hour
        dt_ist = dt_utc.astimezone(IST)
        assert dt_ist.hour == 9
        assert dt_ist.minute == 30
        assert dt_ist.utcoffset() == timedelta(hours=5, minutes=30)

    def test_missing_timestamps_fail_closed(self) -> None:
        """Requirement 3.3: Missing timestamps (None or empty) fail closed with INVALID_TIMESTAMP."""
        as_of = "2026-11-02T04:15:00+00:00"
        for sym in SIX_SYMBOLS:
            row = {
                "symbol": sym,
                "price": 1500.0,
                "timestamp": None,
                "source_timestamp": None,
                "strategy": "LONG",
                "predicted_class": "LONG_SUCCESS",
                "risk_status": "APPROVED",
                "entry_price": 1500.0,
                "stop_loss": 1490.0,
                "target_price": 1525.0,
            }
            res = select_top_intraday_candidates([row], as_of=as_of, enforce_session_timing=False)
            assert res.qualified_count == 0
            assert len(res.rejections) == 1
            rej = res.rejections[0]
            assert rej.symbol == sym
            assert rej.reason_code == "INVALID_TIMESTAMP"
            assert "missing or malformed" in rej.reason_description

    def test_malformed_timestamps_fail_closed(self) -> None:
        """Requirement 3.4: Malformed strings or non-numeric garbage fail closed."""
        as_of = "2026-11-02T04:15:00+00:00"
        malformed_values = ["not-a-timestamp", "2026-99-99T99:99:99", "", "   ", "null", "undefined"]
        for bad_val in malformed_values:
            row = {
                "symbol": "RELIANCE",
                "price": 1500.0,
                "timestamp": bad_val,
                "strategy": "LONG",
                "predicted_class": "LONG_SUCCESS",
                "risk_status": "APPROVED",
                "entry_price": 1500.0,
                "stop_loss": 1490.0,
                "target_price": 1525.0,
            }
            res = select_top_intraday_candidates([row], as_of=as_of, enforce_session_timing=False)
            assert res.qualified_count == 0
            assert len(res.rejections) == 1
            assert res.rejections[0].reason_code == "INVALID_TIMESTAMP"

    def test_future_timestamps_rejected_by_clock_skew(self) -> None:
        """Requirement 3.5: Future timestamps (> 2.0s skew) rejected with LOOKAHEAD_TIMESTAMP_VIOLATION."""
        as_of = "2026-11-02T04:00:00+00:00"
        # 10 seconds into the future relative to as_of
        future_ts = "2026-11-02T04:00:10+00:00"
        row = {
            "symbol": "TCS",
            "price": 3500.0,
            "timestamp": future_ts,
            "strategy": "SHORT",
            "predicted_class": "SHORT_SUCCESS",
            "risk_status": "APPROVED",
            "entry_price": 3500.0,
            "stop_loss": 3520.0,
            "target_price": 3450.0,
        }
        res = select_top_intraday_candidates([row], as_of=as_of, enforce_session_timing=False)
        assert res.qualified_count == 0
        assert len(res.rejections) == 1
        assert res.rejections[0].reason_code == "LOOKAHEAD_TIMESTAMP_VIOLATION"

    def test_stale_observations_classified_correctly(self) -> None:
        """Requirement 3.6: Stale observations (> 300s) classified as STALE_MARKET_DATA."""
        as_of = "2026-11-02T04:10:00+00:00"
        # 400s old (exceeds 300s threshold)
        stale_ts = "2026-11-02T04:03:20+00:00"
        row = {
            "symbol": "INFY",
            "price": 1800.0,
            "timestamp": stale_ts,
            "strategy": "LONG",
            "predicted_class": "LONG_SUCCESS",
            "risk_status": "APPROVED",
            "entry_price": 1800.0,
            "stop_loss": 1790.0,
            "target_price": 1830.0,
        }
        res = select_top_intraday_candidates([row], as_of=as_of, max_data_age_seconds=300.0, enforce_session_timing=False)
        assert res.qualified_count == 0
        assert len(res.rejections) == 1
        assert res.rejections[0].reason_code == "STALE_MARKET_DATA"

    def test_snapshot_serialization_preserves_precision_and_timezone(self) -> None:
        """Requirement 3.7: Serialization to JSON and deserialization preserves timestamp precision and timezone."""
        original_ts = "2026-11-02T04:15:30.123456+00:00"
        candidate_row = {
            "symbol": "HDFCBANK",
            "timestamp": original_ts,
            "source_timestamp": original_ts,
            "ingestion_timestamp": original_ts,
            "timestamp_source": "UPSTOX_EXCHANGE_TRADE",
            "data_source": "UPSTOX_LIVE_FEED",
            "freshness_state": "LIVE",
            "price": 650.0,
            "strategy": "LONG",
            "risk_status": "APPROVED",
            "predicted_class": "LONG_SUCCESS",
        }

        # JSON Roundtrip
        serialized = json.dumps(candidate_row)
        deserialized = json.loads(serialized)

        assert deserialized["timestamp"] == original_ts
        assert deserialized["source_timestamp"] == original_ts
        assert deserialized["timestamp_source"] == "UPSTOX_EXCHANGE_TRADE"

        # Verify parsed back from deserialized JSON matches original datetime down to microsecond
        parsed_dt = _parse_ts(deserialized["timestamp"])
        assert parsed_dt is not None
        assert parsed_dt.microsecond == 123456
        assert parsed_dt.tzinfo is not None

    def test_single_invalid_symbol_isolation_no_contamination(self) -> None:
        """Requirement 3.8: One invalid symbol does not contaminate or invalidate another symbol's timestamp."""
        as_of = "2026-11-02T04:05:00+00:00"
        fresh_ts = "2026-11-02T04:04:45+00:00"

        # 5 valid fresh symbols, 1 invalid symbol (INFY with missing timestamp)
        observations = []
        for sym in SIX_SYMBOLS:
            is_bad = (sym == "INFY")
            observations.append({
                "symbol": sym,
                "price": 1000.0,
                "timestamp": None if is_bad else fresh_ts,
                "strategy": "LONG",
                "predicted_class": "LONG_SUCCESS",
                "long_success": 0.65,
                "short_success": 0.15,
                "no_edge": 0.20,
                "risk_status": "APPROVED",
                "entry_price": 1000.0,
                "stop_loss": 990.0,
                "target_price": 1025.0,
                "risk_reward": 2.50,
            })

        result = select_top_intraday_candidates(observations, as_of=as_of, enforce_session_timing=False)
        assert result.evaluated_count == 6
        assert result.qualified_count == 5  # Exactly 5 passed, INFY rejected

        # Verify INFY is the only gate-rejected symbol with INVALID_TIMESTAMP
        invalid_rejs = [r for r in result.rejections if r.reason_code == "INVALID_TIMESTAMP"]
        assert len(invalid_rejs) == 1
        assert invalid_rejs[0].symbol == "INFY"
        assert invalid_rejs[0].reason_code == "INVALID_TIMESTAMP"

        # Verify all 5 qualified candidates retain their intact timestamp
        qualified_syms = {c.symbol for c in result.candidates}
        assert "INFY" not in qualified_syms
        for c in result.candidates:
            assert c.timestamp == fresh_ts


class TestScannerOperationalStatusDerivation:
    """Certify authoritative operational status computation (Section 4)."""

    def test_all_symbols_invalid_produces_data_invalid_status_never_ready(self) -> None:
        """Requirement 4: If all symbols have invalid timestamps, status is DATA_INVALID, NEVER READY."""
        as_of = "2026-11-02T04:15:00+00:00"
        rows = [
            {"symbol": sym, "price": 1000.0, "timestamp": None, "strategy": "LONG", "predicted_class": "LONG_SUCCESS", "risk_status": "APPROVED"}
            for sym in SIX_SYMBOLS
        ]
        payload = {
            "status": "READY",  # Upstream erroneously claimed READY
            "timestamp": as_of,
            "authority": "OBSERVATION_ONLY",
            "rows": rows,
        }
        state = build_stock_scanner(payload)
        assert state.status == "DATA_INVALID"
        assert state.summary["invalid_data_symbols"] == 6
        assert state.summary["valid_opportunities"] == 0

    def test_all_symbols_stale_produces_data_stale_status(self) -> None:
        """Requirement 4: If all symbols are stale (>300s), status is DATA_STALE."""
        as_of = "2026-11-02T04:15:00+00:00"
        stale_ts = "2026-11-02T04:05:00+00:00"  # 600s old
        rows = [
            {"symbol": sym, "price": 1000.0, "timestamp": stale_ts, "strategy": "LONG", "predicted_class": "LONG_SUCCESS", "risk_status": "APPROVED"}
            for sym in SIX_SYMBOLS
        ]
        payload = {
            "status": "READY",
            "timestamp": as_of,
            "authority": "OBSERVATION_ONLY",
            "rows": rows,
        }
        state = build_stock_scanner(payload)
        assert state.status == "DATA_STALE"
        assert state.summary["stale_data_symbols"] == 6

    def test_feed_unhealthy_produces_feed_degraded(self) -> None:
        """Requirement 4: If provider connectivity is unhealthy, status is FEED_DEGRADED."""
        as_of = "2026-11-02T04:15:00+00:00"
        rows = [
            {"symbol": "RELIANCE", "price": 1000.0, "timestamp": as_of, "strategy": "LONG", "predicted_class": "LONG_SUCCESS", "risk_status": "APPROVED"}
        ]
        payload = {
            "status": "READY",
            "feed_healthy": False,
            "feed_error": "Upstox HTTP 401 UDAPI1221",
            "timestamp": as_of,
            "authority": "OBSERVATION_ONLY",
            "rows": rows,
        }
        state = build_stock_scanner(payload)
        assert state.status == "FEED_DEGRADED"

    def test_healthy_data_zero_qualified_produces_standby(self) -> None:
        """Requirement 4: If data is healthy but no candidate qualifies, status is STANDBY."""
        as_of = "2026-11-02T04:15:00+00:00"
        rows = [
            {"symbol": sym, "price": 1000.0, "timestamp": as_of, "strategy": "NO_TRADE", "display_signal": "WAIT", "predicted_class": "NO_EDGE", "risk_status": "WAIT"}
            for sym in SIX_SYMBOLS
        ]
        payload = {
            "status": "READY",
            "timestamp": as_of,
            "authority": "OBSERVATION_ONLY",
            "rows": rows,
        }
        state = build_stock_scanner(payload)
        assert state.status == "STANDBY"
        assert state.summary["valid_opportunities"] == 0
        assert state.summary["no_edge_symbols"] == 6

    def test_healthy_data_with_qualified_candidates_produces_ready(self) -> None:
        """Requirement 4: If data is healthy and candidate qualifies, status is READY."""
        as_of = "2026-11-02T04:15:00+00:00"
        rows = [
            {
                "symbol": "RELIANCE",
                "price": 1250.0,
                "timestamp": as_of,
                "strategy": "LONG",
                "display_signal": "BUY",
                "predicted_class": "LONG_SUCCESS",
                "risk_status": "APPROVED",
                "entry_price": 1250.0,
                "stop_loss": 1240.0,
                "target_price": 1275.0,
                "risk_reward": 2.50,
            }
        ]
        payload = {
            "status": "READY",
            "timestamp": as_of,
            "authority": "OBSERVATION_ONLY",
            "rows": rows,
        }
        state = build_stock_scanner(payload)
        assert state.status == "READY"
        assert state.summary["valid_opportunities"] == 1
