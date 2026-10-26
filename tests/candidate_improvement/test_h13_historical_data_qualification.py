"""Unit tests for STOCK_BOT H13 Historical Data Acquisition & Qualification.

Verifies:
1. Preservation of safety invariants (observation-only, live broker lock, baseline freeze).
2. Completeness of provider infrastructure audit (Upstox, Yahoo Finance, NSE Bhavcopy).
3. Verification of provider retention limits (Yahoo Finance 60-day cap, Upstox 24h token expiry).
4. Qualification gate enforcement (failing incomplete/regime-monoculture datasets as UNQUALIFIED).
5. Canonical candle schema, timezone awareness, and OHLC constraints.
6. Dataset validation pipeline integration (HistoricalDatasetValidator).
7. Strict stop condition adherence (refusal to manufacture synthetic prices or recycle bear slices).
"""

from __future__ import annotations

from datetime import datetime, timedelta
import json
import os
from pathlib import Path
from zoneinfo import ZoneInfo
import pytest

from market.candles.models import Candle
from market.data.historical.calendar import MarketSessionCalendar
from market.data.historical.validation import (
    DatasetValidationResult,
    HistoricalDatasetValidator,
)
from trading.risk.engine import RiskConfig


REPO_ROOT = Path(__file__).resolve().parents[2]
H13_DIR = REPO_ROOT / "paper/sessions/H13_DATA"
INV_PATH = H13_DIR / "h13_historical_data_inventory.json"
AUDIT_PATH = H13_DIR / "h13_provider_qualification_audit.json"
MANIFEST_PATH = H13_DIR / "h13_provenance_manifest.json"
BLOCKER_PATH = H13_DIR / "h13_data_blocker_specification.json"

IST = ZoneInfo("Asia/Kolkata")


def test_h13_artifacts_and_provenance_manifest_exist():
    """Verify that all four required machine-readable H13 artifacts exist."""
    assert INV_PATH.exists(), f"Missing {INV_PATH}"
    assert AUDIT_PATH.exists(), f"Missing {AUDIT_PATH}"
    assert MANIFEST_PATH.exists(), f"Missing {MANIFEST_PATH}"
    assert BLOCKER_PATH.exists(), f"Missing {BLOCKER_PATH}"


def test_h13_provider_retention_and_licensing_audit():
    """Verify that provider adapters, limits, and credential states are rigorously audited."""
    with open(AUDIT_PATH, "r", encoding="utf-8") as f:
        providers = json.load(f)
        
    assert "upstox_v3" in providers
    assert "yfinance" in providers
    assert "nse_bhavcopy" in providers
    
    # Upstox V3
    up = providers["upstox_v3"]
    assert "BLOCKED_TOKEN_EXPIRED" in up["operational_status"]
    assert "Developer Pro" in up["historical_depth_limit"]
    
    # Yahoo Finance
    yf = providers["yfinance"]
    assert "60 calendar days" in yf["historical_depth_limit"]
    assert "BLOCKED_RETENTION_HORIZON_EXCEEDED" in yf["operational_status"]
    assert "RESEARCH_ONLY" in yf["licensing"]
    
    # NSE Bhavcopy
    bc = providers["nse_bhavcopy"]
    assert bc["granularity_supported"] == ["1d"]
    assert "LOCAL_ARCHIVE_DAILY_ONLY" in bc["operational_status"]


def test_h13_qualification_gate_enforcement():
    """Verify that incomplete or regime-monoculture datasets are marked UNQUALIFIED."""
    with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
        manifest = json.load(f)
        
    gates = manifest["data_acquisition_gates"]
    assert gates["gate_1_provenance_and_licensing_documented"] is True
    assert gates["gate_2_minimum_6_month_coverage_met"] is False
    assert gates["gate_3_multi_regime_diversity_verified"] is False
    assert gates["gate_4_benchmark_synchronization_complete"] is True
    assert gates["gate_5_zero_synthetic_fabrication_enforced"] is True
    assert gates["overall_qualification_ruling"] == "UNQUALIFIED"
    assert "BLOCKED_UNQUALIFIED" in manifest["governance_determination"]


def test_h13_canonical_schema_and_timestamp_constraints():
    """Verify canonical Candle schema, timezone awareness, and OHLC relationships."""
    dt = datetime(2026, 9, 1, 9, 15, tzinfo=IST)
    c = Candle(
        symbol="SBIN",
        exchange="NSE",
        timeframe_minutes=5,
        timestamp=dt,
        open=1000.0,
        high=1010.0,
        low=995.0,
        close=1005.0,
        volume=10000.0,
    )
    assert c.symbol == "SBIN"
    assert c.timeframe_minutes == 5
    assert c.timestamp.tzinfo is not None
    assert c.low <= c.open <= c.high
    assert c.low <= c.close <= c.high


def test_h13_validation_pipeline_integration():
    """Verify that HistoricalDatasetValidator correctly qualifies valid bars and flags defects."""
    validator = HistoricalDatasetValidator()
    
    # Construct sequence of valid 5-minute bars
    bars = []
    base_time = datetime(2026, 8, 3, 9, 15, tzinfo=IST)
    for i in range(10):
        t = base_time + timedelta(minutes=5 * i)
        bars.append(Candle(
            symbol="INFY",
            exchange="NSE",
            timeframe_minutes=5,
            timestamp=t,
            open=1800.0 + i,
            high=1805.0 + i,
            low=1798.0 + i,
            close=1802.0 + i,
            volume=5000.0,
        ))
        
    res = validator.validate(bars, expected_interval=timedelta(minutes=5))
    assert res.valid is True
    assert len(res.errors) == 0
    
    # Verify Candle contract raises ValueError on invalid OHLC relationships
    with pytest.raises(ValueError, match="high must be greater than or equal"):
        Candle(
            symbol="INFY",
            exchange="NSE",
            timeframe_minutes=5,
            timestamp=base_time + timedelta(minutes=50),
            open=1800.0,
            high=1790.0,  # Invalid: high < open
            low=1780.0,
            close=1800.0,
            volume=1000.0,
        )

    # Test sequence-level validation failure (out-of-order / duplicate timestamp)
    bad_sequence = list(bars)
    bad_sequence.append(Candle(
        symbol="INFY",
        exchange="NSE",
        timeframe_minutes=5,
        timestamp=base_time,  # Duplicate timestamp
        open=1800.0,
        high=1805.0,
        low=1795.0,
        close=1800.0,
        volume=1000.0,
    ))
    bad_res = validator.validate(bad_sequence, expected_interval=timedelta(minutes=5))
    assert bad_res.valid is False
    assert len(bad_res.errors) > 0


def test_h13_refusal_to_fabricate_synthetic_data():
    """Verify that Stop Conditions strictly refuse synthetic data and preserve baseline."""
    with open(BLOCKER_PATH, "r", encoding="utf-8") as f:
        blocker = json.load(f)
        
    stop_conds = blocker["strictly_enforced_stop_conditions"]
    assert "REJECTED" in stop_conds["synthetic_price_fabrication"]
    assert "REJECTED" in stop_conds["bearish_slice_recycling"]
    assert "BLOCKED" in stop_conds["candidate_strategy_promotion"]
    assert "LOCKED" in stop_conds["live_broker_trading"]
    assert len(blocker["next_viable_acquisition_routes"]) == 3


def test_h13_safety_controls_and_production_baseline_preservation():
    """Verify observation-only broker lock and frozen production baseline."""
    assert os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower() == "false"
    
    baseline_cfg = RiskConfig()
    assert baseline_cfg.allow_resize is False
    assert baseline_cfg.max_gross_exposure == 0.75
    assert baseline_cfg.risk_per_trade == 0.005
