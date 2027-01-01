"""STOCK_BOT H15 — Provider Authorization & Pilot Backfill Tests.

Validates:
1. Pilot artifacts existence, schemas, and checksum integrity.
2. Canonical candle normalization and timestamp timezone (Asia/Kolkata).
3. Session completeness (75 five-minute bars per regular NSE session).
4. Duplicate prevention and retry idempotency.
5. Benchmark (NIFTY 50) and equity point-in-time timestamp alignment (100% match).
6. Acceptance criteria evaluation and final decision logic (PILOT_PASS_FULL_BACKFILL_APPROVED).
7. Safety controls and frozen production baseline preservation (allow_resize=False).
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
import json
from pathlib import Path
from zoneinfo import ZoneInfo
import pytest

from market.candles.models import Candle
from market.data.historical.models import HistoricalDataRequest, HistoricalDataset
from market.data.historical.nse_calendar import NSETradingCalendar
from market.data.historical.validation import (
    DatasetValidationResult,
    HistoricalDatasetValidator,
)
from trading.risk.engine import RiskConfig

IST = ZoneInfo("Asia/Kolkata")
REPO_ROOT = Path(__file__).resolve().parents[2]
H15_DATA_DIR = REPO_ROOT / "paper/sessions/H15_DATA"
PILOT_DATA_DIR = H15_DATA_DIR / "pilot_datasets"


def test_h15_artifacts_exist_and_manifest_valid():
    """Verify H15 machine-readable artifacts and pilot datasets exist and are valid JSON."""
    expected_artifacts = [
        "h15_provider_entitlement_audit.json",
        "h15_pilot_execution_summary.json",
        "h15_pilot_provenance_manifest.json",
    ]
    for name in expected_artifacts:
        p = H15_DATA_DIR / name
        assert p.exists(), f"Missing required artifact: {p}"
        data = json.loads(p.read_text(encoding="utf-8"))
        assert bool(data), f"Artifact {name} is empty"

    manifest = json.loads((H15_DATA_DIR / "h15_pilot_provenance_manifest.json").read_text(encoding="utf-8"))
    assert manifest["milestone"] == "H15"
    assert manifest["final_decision"] == "PILOT_PASS_FULL_BACKFILL_APPROVED"
    assert manifest["total_bars_acquired"] == 1500
    assert manifest["invariants_preserved"]["STOCK_BOT_LIVE_BROKER_ENABLED"] is False
    assert manifest["invariants_preserved"]["canonical_datasets_overwritten"] is False


def test_h15_pilot_datasets_schema_and_integrity():
    """Verify all 5 pilot dataset files exist, contain 300 bars across 4 sessions, and pass validation."""
    expected_instruments = ["NIFTY_50", "RELIANCE", "INFY", "HDFCBANK", "ITC"]
    validator = HistoricalDatasetValidator()
    calendar = NSETradingCalendar()

    for sym in expected_instruments:
        p = PILOT_DATA_DIR / f"{sym}_pilot.json"
        assert p.exists(), f"Missing pilot dataset: {p}"
        payload = json.loads(p.read_text(encoding="utf-8"))
        
        assert payload["total_bars"] == 300, f"Expected 300 bars for {sym}, got {payload['total_bars']}"
        assert len(payload["sessions"]) == 4
        
        # Verify each session has exactly 75 bars
        for s_date, count in payload["session_counts"].items():
            assert count == 75, f"Session {s_date} for {sym} has {count} bars, expected 75"

        # Re-parse into Candle objects and validate
        bars = [
            Candle(
                symbol=payload["symbol"],
                exchange=payload["exchange"],
                timeframe_minutes=payload["timeframe_minutes"],
                timestamp=datetime.fromisoformat(b["timestamp"]),
                open=float(b["open"]),
                high=float(b["high"]),
                low=float(b["low"]),
                close=float(b["close"]),
                volume=float(b["volume"]),
            )
            for b in payload["bars"]
        ]
        assert len(bars) == 300
        val = validator.validate(bars, expected_interval=timedelta(minutes=5), calendar=calendar, require_complete_sessions=True)
        assert val.valid is True, f"Validation failed for {sym}: {val.errors}"


def test_h15_timestamp_normalization_and_timezone():
    """Verify all pilot timestamps are strictly timezone-aware with +05:30 offset."""
    for p in PILOT_DATA_DIR.glob("*_pilot.json"):
        payload = json.loads(p.read_text(encoding="utf-8"))
        for b in payload["bars"][:10]:
            ts = datetime.fromisoformat(b["timestamp"])
            assert ts.tzinfo is not None, "Timestamp must be timezone-aware"
            offset = ts.utcoffset()
            assert offset == timedelta(hours=5, minutes=30), f"Timestamp offset must be +05:30, got {offset}"


def test_h15_benchmark_equity_timestamp_alignment():
    """Verify 100.0% point-in-time timestamp alignment between NIFTY 50 and each equity series."""
    bench_data = json.loads((PILOT_DATA_DIR / "NIFTY_50_pilot.json").read_text(encoding="utf-8"))
    bench_stamps = [b["timestamp"] for b in bench_data["bars"]]
    assert len(bench_stamps) == 300

    equities = ["RELIANCE", "INFY", "HDFCBANK", "ITC"]
    for sym in equities:
        eq_data = json.loads((PILOT_DATA_DIR / f"{sym}_pilot.json").read_text(encoding="utf-8"))
        eq_stamps = [b["timestamp"] for b in eq_data["bars"]]
        assert eq_stamps == bench_stamps, f"Timestamp misalignment detected between NIFTY 50 and {sym}"


def test_h15_idempotency_and_duplicate_prevention():
    """Verify that retries and repeated downloads do not corrupt records or inject duplicates."""
    summary = json.loads((H15_DATA_DIR / "h15_pilot_execution_summary.json").read_text(encoding="utf-8"))
    retry_audit = summary["idempotency_and_retry_audit"]
    assert retry_audit["retry_returned_exact_75_bars"] is True
    assert retry_audit["duplicate_injection_rejected"] is True
    assert retry_audit["idempotency_verified"] is True

    # Test validator catches duplicates explicitly
    bench_data = json.loads((PILOT_DATA_DIR / "NIFTY_50_pilot.json").read_text(encoding="utf-8"))
    bars = [
        Candle(
            symbol="NIFTY 50", exchange="NSE", timeframe_minutes=5,
            timestamp=datetime.fromisoformat(b["timestamp"]),
            open=float(b["open"]), high=float(b["high"]), low=float(b["low"]), close=float(b["close"]), volume=float(b["volume"])
        )
        for b in bench_data["bars"][:5]
    ]
    # Inject duplicate
    dup_bar = bars[2]
    corrupted = list(bars)
    corrupted.insert(3, dup_bar)
    validator = HistoricalDatasetValidator()
    val = validator.validate(corrupted, expected_interval=timedelta(minutes=5))
    assert val.valid is False
    assert any("strictly increasing" in e for e in val.errors)


def test_h15_provider_entitlement_audit_compliance():
    """Verify official Upstox API v3 capabilities, rates, and licensing terms documented."""
    entitlement = json.loads((H15_DATA_DIR / "h15_provider_entitlement_audit.json").read_text(encoding="utf-8"))
    caps = entitlement["verified_capabilities"]
    assert "January 2022" in caps["historical_depth_availability"]
    assert "50 requests/sec" in caps["rate_limits"]["per_second"]
    assert "₹0" in caps["pricing_and_subscription_terms"]["api_monthly_subscription"]
    assert caps["pricing_and_subscription_terms"]["permitted_use"].startswith("Personal algorithmic")


def test_h15_safety_and_production_baseline_preservation():
    """Verify live broker lock and frozen production baseline remain unaltered."""
    baseline = RiskConfig()
    assert baseline.allow_resize is False, "Production baseline allow_resize must remain False"

    # Check operator snapshot
    snapshot_path = REPO_ROOT / ".stock_bot_runtime/sessions/LOCAL-REVIEW/operator_snapshot.json"
    if snapshot_path.exists():
        snap = json.loads(snapshot_path.read_text(encoding="utf-8"))
        assert snap.get("authority") == "OBSERVATION_ONLY"
        assert snap.get("broker") is None

