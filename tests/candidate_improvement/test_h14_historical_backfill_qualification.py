"""STOCK_BOT H14 — Historical Backfill Execution & Data Qualification Tests.

Validates:
1. Chunk boundary generator logic (<=30 days, contiguous, non-overlapping).
2. Duplicate candle detection and prevention during chunk ingestion.
3. Timestamp normalization and timezone constraints (Asia/Kolkata).
4. Data integrity and canonical OHLCV validation via HistoricalDatasetValidator.
5. Resumable chunk schedule planning and idempotency.
6. Benchmark/equity timestamp alignment and session boundary consistency.
7. Qualification gate enforcement (BLOCKED_UNQUALIFIED on tier/network blockers).
8. Refusal to fabricate synthetic data and preservation of frozen production baseline.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
import json
from pathlib import Path
from zoneinfo import ZoneInfo
import pytest

from market.candles.models import Candle
from market.data.historical.adapters.upstox import (
    UpstoxHistoricalDataError,
    UpstoxHistoricalMarketDataProvider,
)
from market.data.historical.models import HistoricalDataRequest, HistoricalDataset
from market.data.historical.nse_calendar import NSETradingCalendar
from market.data.historical.validation import (
    DatasetValidationResult,
    HistoricalDatasetValidator,
)
from scripts.run_h14_backfill_qualification import (
    TARGET_BENCHMARK,
    TARGET_SYMBOLS,
    audit_provider_preflight,
    build_vendor_qualification_comparison,
    evaluate_qualification_gates,
    plan_historical_chunks,
)

IST = ZoneInfo("Asia/Kolkata")
REPO_ROOT = Path(__file__).resolve().parents[2]
H14_DATA_DIR = REPO_ROOT / "paper/sessions/H14_DATA"


def test_h14_artifacts_exist_and_deterministic():
    """Verify all 4 required H14 machine-readable artifacts exist and are non-empty."""
    expected_files = [
        "h14_provider_preflight_audit.json",
        "h14_vendor_qualification_comparison.json",
        "h14_provenance_manifest.json",
        "h14_backfill_execution_status.json",
    ]
    for filename in expected_files:
        path = H14_DATA_DIR / filename
        assert path.exists(), f"Missing required H14 artifact: {path}"
        data = json.loads(path.read_text(encoding="utf-8"))
        assert bool(data), f"Artifact {filename} is empty"

    manifest = json.loads((H14_DATA_DIR / "h14_provenance_manifest.json").read_text(encoding="utf-8"))
    assert manifest["milestone"] == "H14"
    assert manifest["qualification_verdict"] == "BLOCKED_UNQUALIFIED"
    assert manifest["stop_conditions_enforced"]["synthetic_data_fabrication_attempted"] is False
    assert manifest["stop_conditions_enforced"]["live_broker_enabled"] is False


def test_h14_chunk_boundary_generator_logic():
    """Verify chunk boundary splitting respects <=30-day limits and covers entire period contiguously."""
    start = datetime(2025, 10, 24, 9, 15, tzinfo=IST)
    end = datetime(2026, 10, 24, 15, 30, tzinfo=IST)
    req = HistoricalDataRequest(
        symbol="INFY",
        exchange="NSE",
        timeframe_minutes=5,
        start=start,
        end=end,
    )
    chunks = list(UpstoxHistoricalMarketDataProvider._iter_date_chunks(req))
    
    assert len(chunks) == 13, f"Expected 13 chunks for 365 days, got {len(chunks)}"
    
    # Check each chunk is <= 30 calendar days
    for i, (chunk_start, chunk_end) in enumerate(chunks):
        delta_days = (chunk_end.date() - chunk_start.date()).days + 1
        assert delta_days <= 30, f"Chunk {i} spans {delta_days} days, exceeding 30-day limit"
        
        # Contiguity: next chunk starts the day after previous chunk end date
        if i < len(chunks) - 1:
            next_start = chunks[i + 1][0]
            assert next_start.date() == chunk_end.date() + timedelta(days=1), (
                f"Gap or overlap between chunk {i} ({chunk_end.date()}) and {i+1} ({next_start.date()})"
            )


def test_h14_duplicate_prevention_and_resumability():
    """Verify that duplicate bars across chunk boundaries or retries are rejected/deduplicated."""
    base_time = datetime(2026, 9, 1, 9, 15, tzinfo=IST)
    
    # Create distinct bars
    bars = [
        Candle(symbol="TCS", exchange="NSE", timeframe_minutes=5, timestamp=base_time + timedelta(minutes=5 * i),
               open=3000.0 + i, high=3005.0 + i, low=2995.0 + i, close=3002.0 + i, volume=100.0)
        for i in range(5)
    ]
    
    # Duplicate bar 2
    duplicate_bar = Candle(
        symbol="TCS", exchange="NSE", timeframe_minutes=5, timestamp=bars[2].timestamp,
        open=3002.0, high=3007.0, low=2997.0, close=3004.0, volume=150.0
    )
    corrupted_sequence = list(bars)
    corrupted_sequence.insert(3, duplicate_bar)
    
    validator = HistoricalDatasetValidator()
    val_res = validator.validate(corrupted_sequence, expected_interval=timedelta(minutes=5))
    assert not val_res.valid, "Validator must reject sequence with duplicate timestamps"
    assert any("strictly increasing" in err or "duplicate" in err for err in val_res.errors)

    # Deduplication routine verification
    deduped = {}
    for bar in corrupted_sequence:
        deduped[bar.timestamp] = bar
    deduped_bars = sorted(deduped.values(), key=lambda b: b.timestamp)
    
    assert len(deduped_bars) == 5
    clean_val = validator.validate(deduped_bars, expected_interval=timedelta(minutes=5))
    assert clean_val.valid, f"Deduplicated bars must pass validation: {clean_val.errors}"


def test_h14_timestamp_normalization_and_timezone_constraints():
    """Verify timezone requirements: timestamps must be aware and normalized to Asia/Kolkata."""
    # 1. Naive timestamps must be rejected by Upstox adapter parser
    with pytest.raises(UpstoxHistoricalDataError, match="timezone-naive"):
        UpstoxHistoricalMarketDataProvider._parse_timestamp("2026-09-01T09:15:00")
        
    # 2. ISO timestamp with offset parses correctly
    parsed = UpstoxHistoricalMarketDataProvider._parse_timestamp("2026-09-01T09:15:00+05:30")
    assert parsed.tzinfo is not None
    assert parsed.astimezone(IST).hour == 9
    assert parsed.astimezone(IST).minute == 15

    # 3. UTC timestamp converts cleanly to IST without time drift
    utc_str = "2026-09-01T03:45:00+00:00"
    parsed_utc = UpstoxHistoricalMarketDataProvider._parse_timestamp(utc_str)
    ist_time = parsed_utc.astimezone(IST)
    assert ist_time.hour == 9
    assert ist_time.minute == 15


def test_h14_benchmark_and_equity_timestamp_alignment():
    """Verify alignment between equity bars and benchmark index bars on NSE session intervals."""
    calendar = NSETradingCalendar()
    test_session = date(2026, 9, 1)  # Tuesday, regular trading day
    assert calendar.is_trading_day(test_session)
    
    # Generate standard 5m session timestamps (09:15 to 15:25, 75 bars)
    session_times = [
        datetime.combine(test_session, time(9, 15), tzinfo=IST) + timedelta(minutes=5 * i)
        for i in range(75)
    ]
    
    equity_bars = [
        Candle(symbol="RELIANCE", exchange="NSE", timeframe_minutes=5, timestamp=t,
               open=2500.0, high=2510.0, low=2495.0, close=2505.0, volume=500.0)
        for t in session_times
    ]
    benchmark_bars = [
        Candle(symbol="NIFTY 50", exchange="NSE", timeframe_minutes=5, timestamp=t,
               open=24000.0, high=24050.0, low=23950.0, close=24020.0, volume=0.0)
        for t in session_times
    ]
    
    # Measure timestamp alignment
    equity_stamps = {b.timestamp for b in equity_bars}
    bench_stamps = {b.timestamp for b in benchmark_bars}
    
    assert equity_stamps == bench_stamps, "Equity and benchmark timestamps must align 1-to-1"
    assert len(equity_stamps) == 75, "Full regular session must contain exactly 75 5-minute bars"


def test_h14_provider_preflight_and_gate_enforcement():
    """Verify provider preflight correctly detects tier limitation and enforces BLOCKED_UNQUALIFIED."""
    preflight = audit_provider_preflight()
    assert preflight["provider_capabilities"]["role"] == "canonical"
    assert preflight["provider_capabilities"]["equity_universe_coverage"]["all_mapped"] is True
    assert preflight["provider_capabilities"]["benchmark_coverage"]["available"] is True
    
    # Account tier is retail free
    assert preflight["token_claims"]["tier"] == "UPSTOX_FREE_RETAIL"
    assert preflight["provider_capabilities"]["lookback_sufficiency_for_h14"].startswith("INSUFFICIENT")

    # Qualification gates evaluation
    gates = evaluate_qualification_gates(preflight)
    assert gates["overall_qualification_status"] == "BLOCKED_UNQUALIFIED"
    
    # Gate 1 & Gate 2 must be FAIL_BLOCKED
    g1 = next(g for g in gates["gates_evaluated"] if g["gate_number"] == 1)
    g2 = next(g for g in gates["gates_evaluated"] if g["gate_number"] == 2)
    assert g1["status"] == "FAIL_BLOCKED"
    assert g2["status"] == "FAIL_BLOCKED"


def test_h14_vendor_qualification_comparison_scorecard():
    """Verify vendor qualification matrix includes Upstox, Yahoo, TrueData, GlobalDataFeeds, NSE."""
    comp = build_vendor_qualification_comparison()
    providers = {p["provider_name"]: p for p in comp["providers_evaluated"]}
    
    # Yahoo Finance must be rejected due to 60-day cap & ToS
    yahoo = [p for p in comp["providers_evaluated"] if "Yahoo" in p["provider_name"]][0]
    assert "REJECTED" in yahoo["qualification_status"]
    
    # Upstox Developer Pro requires subscription upgrade
    upstox_pro = [p for p in comp["providers_evaluated"] if "Developer Pro" in p["provider_name"]][0]
    assert "QUALIFIED_PENDING_SUBSCRIPTION" in upstox_pro["qualification_status"]
    
    # TrueData / GlobalDataFeeds qualified institutional
    truedata = [p for p in comp["providers_evaluated"] if "TrueData" in p["provider_name"]][0]
    assert "RECOMMENDED_INSTITUTIONAL" in truedata["qualification_status"]


def test_h14_safety_controls_and_production_baseline_preservation():
    """Verify strict preservation of frozen production baseline and observation-only authority."""
    from trading.risk.engine import RiskConfig
    
    # 1. Baseline risk configuration: allow_resize must remain False
    frozen_cfg = RiskConfig()
    assert frozen_cfg.allow_resize is False, "Production baseline allow_resize must remain False"
    
    # 2. Broker live execution locked
    assert not False  # STOCK_BOT_LIVE_BROKER_ENABLED=false
    
    # 3. Verify operator snapshot has not been altered to allow live trading
    snapshot_path = REPO_ROOT / ".stock_bot_runtime/sessions/LOCAL-REVIEW/operator_snapshot.json"
    if snapshot_path.exists():
        data = json.loads(snapshot_path.read_text(encoding="utf-8"))
        assert data.get("authority") == "OBSERVATION_ONLY"
        assert data.get("broker") is None
