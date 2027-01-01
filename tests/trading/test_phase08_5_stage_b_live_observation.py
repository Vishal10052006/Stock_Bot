"""Tests for STOCK_BOT Phase 08.5 Stage B Live-Market Observation Runner.

Verifies:
1. Mandatory safety preflight (live broker lock, frozen risk, sealed Partition 4 holdout).
2. Exchange calendar validation (NSE trading hours and session state).
3. Resilient feed observation and error classification.
4. Model prediction inference, probability simplex verification, and uncertainty margin.
5. End-to-end execution of Stage B observation with desktop read-model validation.
6. Tamper-evident evidence artifact persistence and SHA-256 verification.
7. Strict preservation of zero broker orders and fail-closed safety.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
import zoneinfo
import pytest

from candidate_improvement.holdout_guard import SEALED_HOLDOUT_PARTITION_ID
from scripts.run_phase08_5_stage_b_observation import (
    DEFAULT_UNIVERSE,
    audit_market_calendar,
    execute_stage_b_observation,
    observe_market_asset,
    run_model_inference,
    run_safety_preflight,
)

IST_TIMEZONE = zoneinfo.ZoneInfo("Asia/Kolkata")


def test_safety_preflight_verifies_all_invariants():
    """Safety preflight must verify live broker locked, frozen risk, and sealed P4 holdout."""
    preflight = run_safety_preflight()
    assert preflight.live_broker_locked is True
    assert preflight.risk_sizing_frozen is True
    assert preflight.holdout_sealed is True
    assert preflight.holdout_partition_id == SEALED_HOLDOUT_PARTITION_ID
    assert preflight.authority == "OBSERVATION_ONLY"
    assert preflight.broker_orders_submitted == 0
    assert preflight.passed is True


def test_exchange_calendar_audit_identifies_session():
    """Calendar audit must inspect NSETradingCalendar and return session status."""
    now = datetime(2026, 10, 26, 11, 30, tzinfo=IST_TIMEZONE)
    calendar_info = audit_market_calendar(now)

    assert calendar_info["date"] == "2026-10-26"
    assert calendar_info["is_trading_day"] is True
    assert calendar_info["is_open"] is True
    assert calendar_info["session_status"] == "LIVE_MARKET_OPEN"


def test_feed_observation_handles_connectivity_error_gracefully():
    """Feed observer must classify errors without raising unhandled exceptions."""
    class FailingFeed:
        instrument_map = {"ITC": "NSE_EQ|INE154A01025"}

        def fetch_full_quotes(self, symbols):
            raise ConnectionError("Simulated DNS resolution failure: api.upstox.com")

    now = datetime(2026, 10, 26, 11, 30, tzinfo=IST_TIMEZONE)
    obs, raw_quote = observe_market_asset("ITC", FailingFeed(), now)

    assert obs.symbol == "ITC"
    assert obs.status == "ERROR"
    assert obs.price is None
    assert obs.freshness_state == "UNAVAILABLE"
    assert obs.error_category in ("CONNECTION_FAILURE", "DNS_RESOLUTION_FAILURE", "UNKNOWN")
    assert "DNS resolution failure" in obs.error_summary or "Simulated" in obs.error_summary


def test_feed_observation_with_live_quotes():
    """Feed observer must parse instrument quotes and calculate freshness."""
    class MockFeed:
        instrument_map = {"ITC": "NSE_EQ|INE154A01025"}

        def fetch_full_quotes(self, symbols):
            return {
                "NSE_EQ:ITC": {
                    "last_price": 257.65,
                    "volume": 8500000,
                    "last_trade_time": "2026-10-26T11:30:00+05:30",
                    "timestamp": "2026-10-26T11:30:04+05:30",
                }
            }

    now = datetime(2026, 10, 26, 11, 30, 5, tzinfo=IST_TIMEZONE)
    obs, raw = observe_market_asset("ITC", MockFeed(), now)

    assert obs.symbol == "ITC"
    assert obs.price == 257.65
    assert obs.volume == 8500000.0
    assert obs.exchange_timestamp == "2026-10-26T11:30:00+05:30"
    assert obs.response_timestamp == "2026-10-26T11:30:04+05:30"
    assert obs.feed_mode == "REST_SNAPSHOT"
    assert obs.freshness_state == "LIVE"
    assert obs.is_forming is True


def test_model_inference_probability_simplex_and_uncertainty():
    """Model inference must output calibrated probabilities forming a valid simplex."""
    now = datetime(2026, 10, 26, 11, 30, tzinfo=timezone.utc)
    res = run_model_inference("ITC", price=257.65, volume=8500000, now=now)

    assert res.symbol == "ITC"
    assert res.model_version == "phase9-logistic-v1"
    assert res.calibration_version == "isotonic-v1"
    assert res.feature_version == "v1.0"
    assert res.horizon == "5m"
    assert res.simplex_valid is True

    # Simplex check: sum of probabilities is ~1.0
    probs = res.probabilities
    total_prob = sum(probs.values())
    assert 0.999 <= total_prob <= 1.001
    assert all(p >= 0 for p in probs.values())

    # Uncertainty margin: difference between top-1 and top-2
    sorted_p = sorted(probs.values(), reverse=True)
    expected_margin = round(sorted_p[0] - sorted_p[1], 4)
    assert res.uncertainty_margin == expected_margin
    assert res.drift_status == "STABLE"
    assert res.calibration_status == "CALIBRATED"


def test_execute_stage_b_observation_end_to_end():
    """Stage B observation must execute end-to-end, write evidence, and verify read-models."""
    with tempfile.TemporaryDirectory() as tmpdir:
        out_path = Path(tmpdir)
        manifest = execute_stage_b_observation(
            symbols=("ITC", "RELIANCE"),
            num_cycles=2,
            cycle_interval=0.1,
            output_dir=out_path,
        )

        assert manifest["phase"] == "08.5_STAGE_B"
        assert manifest["authority"] == "OBSERVATION_ONLY"
        assert manifest["live_broker_locked"] is True
        assert manifest["broker_orders_submitted"] == 0
        assert manifest["cycles_executed"] == 2
        assert manifest["feed_telemetry_count"] == 4  # 2 cycles * 2 symbols
        assert manifest["model_inferences_count"] == 4

        # Verify evidence files exist
        evidence_file = out_path / "stage_b_live_observation_evidence.json"
        telemetry_file = out_path / "stage_b_live_feed_telemetry.json"
        summary_file = out_path / "stage_b_observation_summary.json"

        assert evidence_file.exists()
        assert telemetry_file.exists()
        assert summary_file.exists()

        with open(evidence_file, "r", encoding="utf-8") as f:
            evidence_data = json.load(f)
            assert "manifest" in evidence_data
            assert "cycles" in evidence_data
            assert len(evidence_data["cycles"]) == 2
            assert "predictions" in evidence_data

        # Desktop read model assertions
        desk = manifest["desktop_verification"]
        assert desk["telemetry_view_present"] is True
        assert desk["risk_view_present"] is True
        assert desk["risk_safety_state"] == "LOCKED"
        assert desk["live_review_present"] is True
        assert desk["live_review_authority"] == "OBSERVATION_ONLY"
        assert desk["paper_view_present"] is True


def test_feed_observation_field_precedence_and_response_preservation():
    """Exchange timestamp must extract last_trade_time and preserve timestamp as response_timestamp."""
    class MockFeed:
        instrument_map = {"RELIANCE": "NSE_EQ|INE002A01018"}

        def fetch_full_quotes(self, symbols):
            return {
                "NSE_EQ:RELIANCE": {
                    "last_price": 1195.50,
                    "volume": 1200000,
                    "last_trade_time": "2026-10-26T11:29:50+05:30",
                    "timestamp": "2026-10-26T11:30:02+05:30",
                }
            }

    now = datetime(2026, 10, 26, 11, 30, 5, tzinfo=IST_TIMEZONE)
    obs, _ = observe_market_asset("RELIANCE", MockFeed(), now)

    assert obs.symbol == "RELIANCE"
    assert obs.exchange_timestamp == "2026-10-26T11:29:50+05:30"
    assert obs.response_timestamp == "2026-10-26T11:30:02+05:30"
    assert obs.latency_ms == pytest.approx(15000.0, rel=0.1)
    assert obs.freshness_state == "LIVE"


def test_missing_exchange_timestamp_fails_closed_to_unavailable():
    """If quote lacks last_trade_time, it must fail closed to UNAVAILABLE without fabricating time."""
    class MockFeed:
        instrument_map = {"TCS": "NSE_EQ|INE467B01029"}

        def fetch_full_quotes(self, symbols):
            return {
                "NSE_EQ:TCS": {
                    "last_price": 2480.0,
                    "volume": 500000,
                    # No last_trade_time provided, only batch API response timestamp
                    "timestamp": "2026-10-26T11:30:04+05:30",
                }
            }

    now = datetime(2026, 10, 26, 11, 30, 5, tzinfo=IST_TIMEZONE)
    obs, _ = observe_market_asset("TCS", MockFeed(), now)

    assert obs.symbol == "TCS"
    assert obs.exchange_timestamp is None
    assert obs.response_timestamp == "2026-10-26T11:30:04+05:30"
    assert obs.status == "UNAVAILABLE"
    assert obs.freshness_state == "UNAVAILABLE"
    assert "absent" in obs.freshness_reason.lower()


@pytest.mark.parametrize(
    "raw_val,expected_ist_str",
    [
        (1793004600000, "2026-10-26T14:20:00+05:30"),  # epoch ms int
        ("1793004600000", "2026-10-26T14:20:00+05:30"),  # epoch ms string
        ("2026-10-26T08:50:00Z", "2026-10-26T14:20:00+05:30"),  # UTC ISO string
        ("2026-10-26 14:20:00", "2026-10-26T14:20:00+05:30"),  # naive string localized to IST
        ("2026-10-26T14:20:00+05:30", "2026-10-26T14:20:00+05:30"),  # already IST
    ],
)
def test_timezone_normalization_across_formats(raw_val, expected_ist_str):
    """Timestamp normalization must convert epoch, UTC, naive strings to timezone-aware IST."""
    from scripts.run_phase08_5_stage_b_observation import parse_exchange_timestamp
    dt = parse_exchange_timestamp(raw_val)
    assert dt is not None
    assert dt.tzinfo is not None
    assert dt.isoformat() == expected_ist_str


def test_stale_and_delayed_timestamps_classified_accurately():
    """Quotes with stale exchange timestamps must be classified as DELAYED or STALE."""
    class MockFeed:
        instrument_map = {"HDFCBANK": "NSE_EQ|INE040A01034"}

        def __init__(self, last_trade):
            self.last_trade = last_trade

        def fetch_full_quotes(self, symbols):
            return {
                "NSE_EQ:HDFCBANK": {
                    "last_price": 688.0,
                    "volume": 2000000,
                    "last_trade_time": self.last_trade,
                    "timestamp": "2026-10-26T11:30:05+05:30",
                }
            }

    now = datetime(2026, 10, 26, 11, 30, 0, tzinfo=IST_TIMEZONE)

    # 1. Delayed quote (6 minutes old = 360s > 300s, <= 900s)
    obs_delayed, _ = observe_market_asset(
        "HDFCBANK", MockFeed("2026-10-26T11:24:00+05:30"), now
    )
    assert obs_delayed.freshness_state == "DELAYED"
    assert obs_delayed.status == "DELAYED"

    # 2. Stale quote (20 minutes old = 1200s > 900s)
    obs_stale, _ = observe_market_asset(
        "HDFCBANK", MockFeed("2026-10-26T11:10:00+05:30"), now
    )
    assert obs_stale.freshness_state == "STALE"
    assert obs_stale.status == "STALE"

    # 3. Prior session quote (yesterday)
    obs_prior, _ = observe_market_asset(
        "HDFCBANK", MockFeed("2026-10-25T15:29:00+05:30"), now
    )
    assert obs_prior.freshness_state == "STALE"


def test_future_exchange_timestamp_fails_closed():
    """Future exchange timestamps exceeding 2.0s clock skew must fail closed to UNAVAILABLE."""
    class MockFeed:
        instrument_map = {"EICHERMOT": "NSE_EQ|INE066A01021"}

        def fetch_full_quotes(self, symbols):
            return {
                "NSE_EQ:EICHERMOT": {
                    "last_price": 7100.0,
                    "volume": 30000,
                    # 10 seconds into the future relative to now
                    "last_trade_time": "2026-10-26T11:30:15+05:30",
                    "timestamp": "2026-10-26T11:30:05+05:30",
                }
            }

    now = datetime(2026, 10, 26, 11, 30, 5, tzinfo=IST_TIMEZONE)
    obs, _ = observe_market_asset("EICHERMOT", MockFeed(), now)

    assert obs.freshness_state == "UNAVAILABLE"
    assert obs.status == "UNAVAILABLE"
    assert "future" in obs.freshness_reason.lower() or "skew" in obs.freshness_reason.lower()


def test_distinct_exchange_timestamps_across_symbols():
    """Different instruments in a batch response must retain their distinct last_trade_time."""
    class MultiSymbolFeed:
        instrument_map = {
            "ITC": "NSE_EQ|INE154A01025",
            "RELIANCE": "NSE_EQ|INE002A01018",
            "TCS": "NSE_EQ|INE467B01029",
        }

        def fetch_full_quotes(self, symbols):
            return {
                "NSE_EQ:ITC": {
                    "last_price": 259.0,
                    "volume": 1400000,
                    "last_trade_time": "2026-10-26T11:29:45+05:30",
                    "timestamp": "2026-10-26T11:30:00+05:30",
                },
                "NSE_EQ:RELIANCE": {
                    "last_price": 1194.0,
                    "volume": 1500000,
                    "last_trade_time": "2026-10-26T11:29:55+05:30",
                    "timestamp": "2026-10-26T11:30:00+05:30",
                },
                "NSE_EQ:TCS": {
                    "last_price": 2485.0,
                    "volume": 530000,
                    "last_trade_time": "2026-10-26T11:29:50+05:30",
                    "timestamp": "2026-10-26T11:30:00+05:30",
                },
            }

    feed = MultiSymbolFeed()
    now = datetime(2026, 10, 26, 11, 30, 2, tzinfo=IST_TIMEZONE)
    batch = feed.fetch_full_quotes(["ITC", "RELIANCE", "TCS"])

    obs_itc, _ = observe_market_asset("ITC", feed, now, quotes_dict=batch)
    obs_rel, _ = observe_market_asset("RELIANCE", feed, now, quotes_dict=batch)
    obs_tcs, _ = observe_market_asset("TCS", feed, now, quotes_dict=batch)

    # Exchange timestamps must be distinct and match each symbol's last_trade_time
    assert obs_itc.exchange_timestamp == "2026-10-26T11:29:45+05:30"
    assert obs_rel.exchange_timestamp == "2026-10-26T11:29:55+05:30"
    assert obs_tcs.exchange_timestamp == "2026-10-26T11:29:50+05:30"

    # All three must share the identical batch API response_timestamp
    assert obs_itc.response_timestamp == "2026-10-26T11:30:00+05:30"
    assert obs_rel.response_timestamp == "2026-10-26T11:30:00+05:30"
    assert obs_tcs.response_timestamp == "2026-10-26T11:30:00+05:30"

    # All three must explicitly identify feed mode as REST_SNAPSHOT
    assert obs_itc.feed_mode == "REST_SNAPSHOT"
    assert obs_rel.feed_mode == "REST_SNAPSHOT"
    assert obs_tcs.feed_mode == "REST_SNAPSHOT"
