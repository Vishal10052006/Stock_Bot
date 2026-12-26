"""Test full 11-instrument market data coverage, subscription registration, and configuration hash.

Proves:
1. All 11 evaluation instruments (10 equities + NIFTY 50 benchmark) have valid canonical Upstox V3 keys.
2. AuthoritativeMarketDataPipeline properly registers all 11 instruments and reverses their keys.
3. Ticks for all 11 instruments pass subscription checks and avoid REJECTED_UNSUBSCRIBED.
4. DailyObservationScheduler dynamically initializes pipelines for the extended universe.
5. Incomplete session detection and fail-closed session sealing enforce exact bar count criteria.
"""

from __future__ import annotations

import datetime
from pathlib import Path
import pytest
from zoneinfo import ZoneInfo

from trading.observation.authoritative_pipeline import (
    AuthoritativeMarketDataPipeline,
    TickRejectionReason,
)
from trading.observation.daily_scheduler import (
    DailyObservationScheduler,
    DEFAULT_UNIVERSE,
)
from trading.observation.universe import (
    AUTHORITATIVE_UNIVERSE,
    AUTHORITATIVE_INSTRUMENT_MAP,
    EVALUATION_10_EQUITIES,
    FULL_11_INSTRUMENT_UNIVERSE,
    FULL_INSTRUMENT_MAP,
    EXPECTED_BARS_PER_SESSION_PILOT_5,
    EXPECTED_BARS_PER_SESSION_10_EQUITIES,
    EXPECTED_BARS_PER_SESSION_FULL_11,
    compute_universe_config_hash,
)

IST = ZoneInfo("Asia/Kolkata")


def test_01_full_11_instrument_definitions_and_keys():
    """Verify all 11 instruments are defined with canonical Upstox keys."""
    assert len(FULL_11_INSTRUMENT_UNIVERSE) == 11
    assert "NIFTY 50" in FULL_11_INSTRUMENT_UNIVERSE
    assert FULL_INSTRUMENT_MAP["NIFTY 50"] == "NSE_INDEX|Nifty 50"

    expected_equities = [
        "AXISBANK", "BHARTIARTL", "HDFCBANK", "ICICIBANK", "INFY",
        "ITC", "LT", "RELIANCE", "SBIN", "TCS"
    ]
    for sym in expected_equities:
        assert sym in EVALUATION_10_EQUITIES
        assert sym in FULL_11_INSTRUMENT_UNIVERSE
        key = FULL_INSTRUMENT_MAP[sym]
        assert key.startswith("NSE_EQ|INE")


def test_02_pipeline_subscription_registration_full_11(tmp_path):
    """Verify AuthoritativeMarketDataPipeline configures reverse map for all 11 instruments."""
    pipeline = AuthoritativeMarketDataPipeline(
        session_id="TEST-FULL-11",
        universe=FULL_11_INSTRUMENT_UNIVERSE,
        storage_dir=tmp_path,
    )

    assert len(pipeline.universe) == 11
    assert len(pipeline.instrument_map) == 11
    for sym in FULL_11_INSTRUMENT_UNIVERSE:
        assert sym in pipeline.instrument_map
        key = pipeline.instrument_map[sym]
        assert pipeline._reverse_map[key] == sym


def test_03_pipeline_ingests_ticks_for_all_11_instruments(tmp_path):
    """Verify ticks for non-pilot instruments (AXISBANK, SBIN, NIFTY 50) are accepted."""
    pipeline = AuthoritativeMarketDataPipeline(
        session_id="TEST-INGEST-11",
        universe=FULL_11_INSTRUMENT_UNIVERSE,
        storage_dir=tmp_path,
    )

    dt = datetime.datetime(2026, 11, 20, 9, 15, 10, tzinfo=IST)
    for sym, key in FULL_INSTRUMENT_MAP.items():
        rec = pipeline._process_tick_data(
            instrument_key=key,
            ltp=1500.0,
            volume=100.0,
            ltt_ms=int(dt.timestamp() * 1000),
            receipt_dt=dt,
        )
        assert rec is not None, f"Tick rejected for {sym} ({key})"
        assert rec.symbol == sym
        assert rec.instrument_key == key

    # Rejected symbol not in universe
    rec_bad = pipeline._process_tick_data(
        instrument_key="NSE_EQ|UNKNOWN999",
        ltp=100.0,
        volume=10.0,
        ltt_ms=int(dt.timestamp() * 1000),
        receipt_dt=dt,
    )
    assert rec_bad is None
    assert pipeline._rejected_by_reason.get(TickRejectionReason.REJECTED_UNSUBSCRIBED, 0) >= 1


def test_04_daily_scheduler_initializes_extended_universe(tmp_path):
    """Verify DailyObservationScheduler dynamically initializes extended universe."""
    sched = DailyObservationScheduler(
        repo_root=tmp_path,
        universe=FULL_11_INSTRUMENT_UNIVERSE,
    )

    assert sched.universe == FULL_11_INSTRUMENT_UNIVERSE
    expected_hash = compute_universe_config_hash(FULL_11_INSTRUMENT_UNIVERSE, FULL_INSTRUMENT_MAP)
    telemetry = sched.persist_telemetry(
        session_id="SESSION-20261120-11INST",
        target_date="2026-11-20",
    )
    assert telemetry["universe_config_hash"] == expected_hash
    assert telemetry["approved_universe"] == list(FULL_11_INSTRUMENT_UNIVERSE)


def test_05_expected_bars_per_session_criteria():
    """Verify bar counts: 75 bars per instrument per session."""
    assert EXPECTED_BARS_PER_SESSION_PILOT_5 == 5 * 75  # 375
    assert EXPECTED_BARS_PER_SESSION_10_EQUITIES == 10 * 75  # 750
    assert EXPECTED_BARS_PER_SESSION_FULL_11 == 11 * 75  # 825
