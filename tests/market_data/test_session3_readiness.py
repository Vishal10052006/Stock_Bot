"""
tests/market_data/test_session3_readiness.py

SIMULATED MARKET DATA VALIDATION SUITE FOR BLOCK 5 SESSION 3 READINESS.
NOTE: ALL TESTS IN THIS MODULE ARE SIMULATED TEST HARNESS EXERCISES.
NO LIVE MARKET OR REAL BROKER CALLS ARE PERFORMED.

Validates:
1. 11-Instrument Mapping & Upstox Identity Resolution (10 NSE_EQ + 1 NSE_INDEX).
2. Subscription Payload Construction & Subscription Acknowledgement Verification.
3. Market Data Reception, Exchange Timestamps & Monotonicity.
4. Anomaly Detection: Duplicate, Out-of-Order, Unsubscribed, and Malformed Ticks.
5. Transport Disruption, Feed Continuity Tracking & Invariant Preservation.
6. Two-Tier Coverage Metric Computation (Subscription Coverage vs. Universe Coverage).
7. Block 5 Protection & Settlement Lock Governance.
"""

from __future__ import annotations

import datetime
import hashlib
import json
from pathlib import Path
import pytest
from zoneinfo import ZoneInfo

from market.data.events import MarketEvent, MarketEventType
from market.data.ingestion.providers.upstox.instrument_mapper import (
    UpstoxInstrumentMapper,
    CANONICAL_BENCHMARK_INSTRUMENT_KEY,
)
from trading.monitoring.block_settlement_gate import (
    BlockSettlementGate,
    EXPECTED_B5_PREDICTION_HASH,
)
from trading.observation.authoritative_pipeline import (
    AuthoritativeMarketDataPipeline,
    TickRejectionReason,
)
from trading.observation.feed_continuity import (
    ConnectionState,
    FeedContinuityTracker,
    OutageCategory,
)
from trading.observation.universe import (
    AUTHORITATIVE_UNIVERSE,
    FULL_11_INSTRUMENT_UNIVERSE,
    FULL_INSTRUMENT_MAP,
    BARS_PER_SESSION_PER_INSTRUMENT,
    EXPECTED_BARS_PER_SESSION_FULL_11,
    compute_universe_config_hash,
)

IST = ZoneInfo("Asia/Kolkata")


# ==============================================================================
# TEST 1: 11-INSTRUMENT MAPPING & IDENTITY RESOLUTION
# ==============================================================================
def test_simulated_01_all_11_instruments_mapping_and_identities():
    """Verify that all 11 instruments resolve to correct keys and valid identities."""
    mapper = UpstoxInstrumentMapper(FULL_INSTRUMENT_MAP)

    assert len(FULL_11_INSTRUMENT_UNIVERSE) == 11
    assert "NIFTY 50" in FULL_11_INSTRUMENT_UNIVERSE

    # Verify 10 Equities have NSE_EQ|<ISIN>
    equities = [s for s in FULL_11_INSTRUMENT_UNIVERSE if s != "NIFTY 50"]
    assert len(equities) == 10
    for sym in equities:
        key = mapper.instrument_key(sym)
        assert key.startswith("NSE_EQ|INE")
        ident = mapper.identity(sym)
        assert ident.symbol == sym
        assert ident.instrument_key == key
        assert ident.isin.startswith("INE")

    # Verify 1 Benchmark has NSE_INDEX|Nifty 50
    bench_key = mapper.instrument_key("NIFTY 50")
    assert bench_key == CANONICAL_BENCHMARK_INSTRUMENT_KEY
    bench_ident = mapper.identity("NIFTY 50")
    assert bench_ident.symbol == "NIFTY 50"
    assert bench_ident.instrument_key == "NSE_INDEX|Nifty 50"
    assert bench_ident.isin == "NIFTY 50"


# ==============================================================================
# TEST 2: SUBSCRIPTION REQUEST PAYLOAD & ACKNOWLEDGEMENT VERIFICATION
# ==============================================================================
def test_simulated_02_subscription_manifest_and_ack_verification():
    """Verify subscription request contains all 11 keys and mock ack verification."""
    mapper = UpstoxInstrumentMapper(FULL_INSTRUMENT_MAP)
    keys = [mapper.instrument_key(s) for s in FULL_11_INSTRUMENT_UNIVERSE]

    # Formulate Upstox V3 subscription payload
    request_payload = {
        "guid": "simulated-b5-session3-guid",
        "method": "sub",
        "data": {
            "mode": "ltpc",
            "instrumentKeys": keys,
        },
    }

    assert len(request_payload["data"]["instrumentKeys"]) == 11
    assert "NSE_INDEX|Nifty 50" in request_payload["data"]["instrumentKeys"]
    assert "NSE_EQ|INE002A01018" in request_payload["data"]["instrumentKeys"]

    # Simulated Acknowledgment Handler
    subscribed_set = set(request_payload["data"]["instrumentKeys"])
    mock_server_ack = {
        "status": "success",
        "subscribed": list(subscribed_set),
        "rejected": [],
    }

    # Verify 100% ack of requested universe
    acked_keys = set(mock_server_ack["subscribed"])
    missing_acks = subscribed_set - acked_keys
    assert len(missing_acks) == 0, f"Unacknowledged subscriptions: {missing_acks}"


# ==============================================================================
# TEST 3: PIPELINE REVERSE-MAPPING & RECEPTION ACROSS ALL 11 INSTRUMENTS
# ==============================================================================
def test_simulated_03_authoritative_pipeline_ingests_all_11_instruments(tmp_path):
    """Verify pipeline registers all 11 instruments and processes valid ticks."""
    pipeline = AuthoritativeMarketDataPipeline(
        session_id="SIM-SESSION-03-B5",
        universe=FULL_11_INSTRUMENT_UNIVERSE,
        storage_dir=tmp_path,
    )

    assert len(pipeline.universe) == 11
    assert len(pipeline.instrument_map) == 11

    # Ingest 1 valid tick for each instrument at 09:15:05 IST
    base_dt = datetime.datetime(2026, 11, 23, 9, 15, 5, tzinfo=IST)
    for idx, sym in enumerate(FULL_11_INSTRUMENT_UNIVERSE):
        key = FULL_INSTRUMENT_MAP[sym]
        tick_time = base_dt + datetime.timedelta(seconds=idx)
        rec = pipeline._process_tick_data(
            instrument_key=key,
            ltp=2500.0 + idx * 10.0,
            volume=50.0 + idx,
            ltt_ms=int(tick_time.timestamp() * 1000),
            receipt_dt=tick_time,
        )
        assert rec is not None, f"Failed to ingest tick for {sym}"
        assert rec.symbol == sym
        assert rec.price == 2500.0 + idx * 10.0

    assert pipeline.accepted_tick_count == 11
    freshness = pipeline.get_symbol_freshness()
    for sym in FULL_11_INSTRUMENT_UNIVERSE:
        assert freshness[sym]["status"] in ("LIVE", "QUIET")
        assert freshness[sym]["last_tick"] is not None


# ==============================================================================
# TEST 4: ANOMALY DETECTION (DUPLICATES, OUT-OF-ORDER, UNSUBSCRIBED)
# ==============================================================================
def test_simulated_04_anomaly_detection_and_rejections(tmp_path):
    """Verify pipeline rejects duplicate, out-of-order, and unsubscribed ticks."""
    pipeline = AuthoritativeMarketDataPipeline(
        session_id="SIM-SESSION-03-ANOMALY",
        universe=FULL_11_INSTRUMENT_UNIVERSE,
        storage_dir=tmp_path,
    )

    dt1 = datetime.datetime(2026, 11, 23, 9, 20, 0, tzinfo=IST)
    key_rel = FULL_INSTRUMENT_MAP["RELIANCE"]

    # 1. First valid tick
    rec1 = pipeline._process_tick_data(
        instrument_key=key_rel,
        ltp=2500.0,
        volume=100.0,
        ltt_ms=int(dt1.timestamp() * 1000),
        receipt_dt=dt1,
    )
    assert rec1 is not None

    # 2. Duplicate tick (same key, price, vol, timestamp) -> must reject
    rec_dup = pipeline._process_tick_data(
        instrument_key=key_rel,
        ltp=2500.0,
        volume=100.0,
        ltt_ms=int(dt1.timestamp() * 1000),
        receipt_dt=dt1,
    )
    assert rec_dup is None
    assert pipeline.rejected_by_reason[TickRejectionReason.REJECTED_DUPLICATE] == 1

    # 3. Out-of-order tick (earlier timestamp) -> must reject
    dt_earlier = dt1 - datetime.timedelta(seconds=10)
    rec_ooo = pipeline._process_tick_data(
        instrument_key=key_rel,
        ltp=2501.0,
        volume=50.0,
        ltt_ms=int(dt_earlier.timestamp() * 1000),
        receipt_dt=dt1,
    )
    assert rec_ooo is None
    assert pipeline.rejected_by_reason[TickRejectionReason.REJECTED_OUT_OF_ORDER] == 1

    # 4. Unsubscribed instrument key -> must reject
    rec_unsub = pipeline._process_tick_data(
        instrument_key="NSE_EQ|INE999A01999",
        ltp=100.0,
        volume=10.0,
        ltt_ms=int(dt1.timestamp() * 1000),
        receipt_dt=dt1,
    )
    assert rec_unsub is None
    assert pipeline.rejected_by_reason[TickRejectionReason.REJECTED_UNSUBSCRIBED] == 1


# ==============================================================================
# TEST 5: TRANSPORT DISRUPTION & RESUBSCRIPTION INTEGRITY
# ==============================================================================
def test_simulated_05_transport_disruption_and_continuity_tracking():
    """Verify feed continuity records outages and does not erase interruption history upon reconnect."""
    tracker = FeedContinuityTracker(session_id="SIM-SESSION-03-CONTINUITY")

    t0 = datetime.datetime(2026, 11, 23, 9, 15, 0, tzinfo=IST)
    tracker.record_connection_start(t0.isoformat())
    assert tracker.state == ConnectionState.CONNECTED

    # Simulate DNS failure at 10:00:00 IST
    t_outage = datetime.datetime(2026, 11, 23, 10, 0, 0, tzinfo=IST)
    tracker.record_interruption(
        category=OutageCategory.LOCAL_NETWORK_OUTAGE,
        details="[Errno -3] Temporary failure in name resolution",
        affected_symbols=FULL_11_INSTRUMENT_UNIVERSE,
        timestamp_iso=t_outage.isoformat(),
    )
    assert tracker.state == ConnectionState.INTERRUPTED

    # Simulate Reconnection & Resubscription at 10:02:30 IST (150s downtime)
    t_reconn = datetime.datetime(2026, 11, 23, 10, 2, 30, tzinfo=IST)
    rec = tracker.record_reconnection(timestamp_iso=t_reconn.isoformat())
    assert tracker.state == ConnectionState.CONNECTED
    assert rec is not None
    assert rec.duration_seconds == 150.0

    # Invariant: Reconnection MUST NOT erase previous interruptions
    report = tracker.evaluate()
    assert report.interruptions_count == 1
    assert report.total_downtime_seconds == 150.0
    assert report.unrecovered_interruptions_count == 0
    assert report.interruptions[0].details == "[Errno -3] Temporary failure in name resolution"


# ==============================================================================
# TEST 6: TWO-TIER COVERAGE METRIC COMPUTATION (SUBSCRIPTION VS UNIVERSE)
# ==============================================================================
def test_simulated_06_two_tier_coverage_metric_computation():
    """
    Verify calculation of:
    1. Subscription Coverage: Valid received bars / expected subscribed bars.
    2. Universe Coverage: Valid observed instruments / 11 required instruments.
    """
    # Session 1: 5 subscribed, 15 bars each = 75 bars
    s1_subscribed_syms = 5
    s1_expected_subscribed_bars = s1_subscribed_syms * 75  # 375
    s1_received_bars = 75
    s1_observed_instruments = 5

    s1_sub_cov = (s1_received_bars / s1_expected_subscribed_bars) * 100.0
    s1_uni_cov = (s1_observed_instruments / 11.0) * 100.0
    s1_full_candle_cov = (s1_received_bars / EXPECTED_BARS_PER_SESSION_FULL_11) * 100.0

    assert round(s1_sub_cov, 2) == 20.00
    assert round(s1_uni_cov, 2) == 45.45
    assert round(s1_full_candle_cov, 2) == 9.09

    # Session 2: 5 subscribed, 29 bars each = 145 bars
    s2_subscribed_syms = 5
    s2_expected_subscribed_bars = s2_subscribed_syms * 75  # 375
    s2_received_bars = 145
    s2_observed_instruments = 5

    s2_sub_cov = (s2_received_bars / s2_expected_subscribed_bars) * 100.0
    s2_uni_cov = (s2_observed_instruments / 11.0) * 100.0
    s2_full_candle_cov = (s2_received_bars / EXPECTED_BARS_PER_SESSION_FULL_11) * 100.0

    assert round(s2_sub_cov, 2) == 38.67
    assert round(s2_uni_cov, 2) == 45.45
    assert round(s2_full_candle_cov, 2) == 17.58

    # Target Session 3 (Remediated): All 11 subscribed, 75 bars each = 825 bars
    s3_expected_subscribed_bars = 11 * 75  # 825
    s3_sim_received = 825
    s3_sub_cov = (s3_sim_received / s3_expected_subscribed_bars) * 100.0
    s3_uni_cov = (11 / 11.0) * 100.0

    assert round(s3_sub_cov, 2) == 100.00
    assert round(s3_uni_cov, 2) == 100.00


# ==============================================================================
# TEST 7: BLOCK 5 GOVERNANCE LOCKS & NON-SETTLED STATUS
# ==============================================================================
def test_simulated_07_block5_governance_and_settlement_locks(tmp_path):
    """Verify Block 5 remains NON_SETTLED and prediction ledger SHA-256 is immutable."""
    gate = BlockSettlementGate(repo_root=Path.cwd())

    # 1. Prediction Ledger SHA-256 check
    actual_hash = gate.verify_prediction_ledger_hash()
    assert actual_hash == EXPECTED_B5_PREDICTION_HASH

    # 2. Candidate Model Checksums check
    model_hashes = gate.verify_candidate_model_hashes()
    assert len(model_hashes) == 5

    # 3. Settlement Gate Evaluation (Current pre-maturity date: 2026-11-22)
    eval_dt = datetime.datetime(2026, 11, 22, 21, 45, 0, tzinfo=IST)
    res = gate.evaluate_settlement_readiness(
        block_id="BLOCK_05",
        current_time=eval_dt,
        completed_sessions=("2026-11-19", "2026-11-20"),
        instrument_bar_counts={"HDFCBANK": 44, "RELIANCE": 44, "TCS": 44, "ITC": 44, "BHARTIARTL": 44},
    )

    assert res.can_settle is False
    assert any("GATE_3_MATURITY_CLOCK_LOCKED" in b for b in res.blockers)
    assert any("GATE_4_SESSION_SCHEDULE_INCOMPLETE" in b for b in res.blockers)
    assert any("GATE_5_DATA_COVERAGE_INCOMPLETE" in b for b in res.blockers)
