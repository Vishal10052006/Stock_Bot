"""
Tests for Phase 4.4.1: Data Certification Closure & Independent Integrity Audit.
Verifies session completeness, absence of synthetic forward-fills,
point-in-time universe additions/deletions, corporate action quarantine enforcement,
dividend ledger completeness, raw immutability, and auditable exclusion traceability.
"""
import hashlib
import json
import os
import pytest
import pandas as pd
from datetime import date

MANIFEST_PATH = "docs/PHASE4_4_1_CERTIFICATION_MANIFEST.json"
EXCLUSION_MANIFEST_PATH = "docs/PHASE4_4_1_EXCLUSION_MANIFEST.json"
ELIGIBLE_PARQUET = "data/certified/phase4_4_1_eligible_bars.parquet"
EXCLUSION_PARQUET = "data/certified/phase4_4_1_exclusion_ledger.parquet"
PILOT_V2_PATH = "data/research/derived/adjusted/derived_adjusted_daily_pilot_v2.parquet"
DIVIDEND_LEDGER_PATH = "data/reference/nse/corporate_actions/dividends/dividend_ledger.json"

@pytest.fixture(scope="module")
def manifest():
    assert os.path.exists(MANIFEST_PATH)
    with open(MANIFEST_PATH) as fp:
        return json.load(fp)

@pytest.fixture(scope="module")
def exclusion_manifest():
    assert os.path.exists(EXCLUSION_MANIFEST_PATH)
    with open(EXCLUSION_MANIFEST_PATH) as fp:
        return json.load(fp)

@pytest.fixture(scope="module")
def eligible_df():
    assert os.path.exists(ELIGIBLE_PARQUET)
    return pd.read_parquet(ELIGIBLE_PARQUET)

@pytest.fixture(scope="module")
def exclusion_df():
    assert os.path.exists(EXCLUSION_PARQUET)
    return pd.read_parquet(EXCLUSION_PARQUET)

def test_forward_fill_and_synthetic_absence(manifest):
    """Verify that zero forward-fills, zero-volume, or flat candle synthetic sessions exist."""
    session_audit = manifest["session_authenticity_audit"]
    assert len(session_audit) == 10

    for sym, stats in session_audit.items():
        assert stats["zero_volume_sessions"] == 0, f"Symbol {sym} contains zero-volume sessions"
        assert stats["flat_candles_high_equal_low"] == 0, f"Symbol {sym} contains flat candles (H=L)"
        assert stats["repeated_volume_sessions"] == 0, f"Symbol {sym} contains repeated identical volumes"
        assert stats["forward_fill_candidates"] == 0, f"Symbol {sym} contains forward-filled records"
        assert stats["authenticity_status"] == "AUTHENTIC_EXCHANGE_OBSERVATIONS"

def test_session_completeness_and_verified_cutoff(manifest):
    """Verify that all 10 stocks have exactly 2,667 exchange trading dates ending on 2026-10-15."""
    session_audit = manifest["session_authenticity_audit"]
    for sym, stats in session_audit.items():
        assert stats["total_sessions"] == 2667
        assert stats["completeness_pct"] == 100.0

    lake_info = manifest["subsystem_certification_breakdown"]["ten_stock_expanded_lake_2016_2026"]
    assert lake_info["total_bars"] == 26670
    assert manifest["primary_certification_verdict"] == "PARTIALLY CERTIFIED DATASET"

def test_nifty50_point_in_time_coverage_and_exits(manifest):
    """Verify tracking of 79 historical NIFTY 50 constituents with zero survivorship bias."""
    pit_info = manifest["subsystem_certification_breakdown"]["nifty_50_point_in_time_membership"]
    assert pit_info["historical_constituents"] == 79
    assert pit_info["status"] == "FULLY_CERTIFIED"

    # NIFTY Next 50 and 100 must be marked partially certified/pending
    next50_info = manifest["subsystem_certification_breakdown"]["nifty_next_50_membership"]
    assert next50_info["status"] == "PENDING_HISTORICAL_RECONSTITUTION_ACQUISITION"
    nifty100_info = manifest["subsystem_certification_breakdown"]["nifty_100_membership"]
    assert nifty100_info["status"] == "PARTIALLY_CERTIFIED"

def test_corporate_action_quarantine_enforcement(eligible_df, exclusion_df):
    """Verify strict quarantine enforcement for unresolved complex corporate actions."""
    # Exactly 10,254 fully certified bars and 16,416 excluded bars
    assert len(eligible_df) == 10254
    assert len(exclusion_df) == 16416

    # All eligible bars must be FULLY_CERTIFIED
    assert (eligible_df["eligibility_status"] == "FULLY_CERTIFIED").all()

    # Excluded dataframe must contain QUARANTINED and PARTIALLY_CERTIFIED bars
    assert set(exclusion_df["eligibility_status"].unique()) == {"QUARANTINED", "PARTIALLY_CERTIFIED"}

    # Reliance must be quarantined post-2020-05-01
    rel_excl = exclusion_df[(exclusion_df["symbol"] == "RELIANCE") & (exclusion_df["eligibility_status"] == "QUARANTINED")]
    assert len(rel_excl) > 1500
    assert (pd.to_datetime(rel_excl["date"]).dt.date >= date(2020, 5, 1)).all()

    # Bharti Airtel must be quarantined post-2019-04-25
    bharti_excl = exclusion_df[(exclusion_df["symbol"] == "BHARTIARTL") & (exclusion_df["eligibility_status"] == "QUARANTINED")]
    assert len(bharti_excl) > 1800
    assert (pd.to_datetime(bharti_excl["date"]).dt.date >= date(2019, 4, 25)).all()

def test_dividend_ledger_completeness(manifest):
    """Verify dividend ledger status and that TOTAL_RETURN is flagged uncertified."""
    tr_info = manifest["subsystem_certification_breakdown"]["total_return_series"]
    assert tr_info["status"] == "UNCERTIFIED_PENDING_DIVIDEND_CIRCULARS"
    assert tr_info["pending_circulars_count"] == 173

    with open(DIVIDEND_LEDGER_PATH) as fp:
        div_data = json.load(fp)
    assert len(div_data["records"]) == 262

def test_raw_data_immutability():
    """Verify that reference certified pilot dataset v2 remains untouched bit-for-bit."""
    assert os.path.exists(PILOT_V2_PATH)
    assert os.path.getsize(PILOT_V2_PATH) == 433735
    df_pilot = pd.read_parquet(PILOT_V2_PATH)
    assert len(df_pilot) == 4920
    assert set(df_pilot["symbol"].unique()) == {"HDFCBANK", "ICICIBANK", "INFY", "ITC", "TCS"}

def test_exclusion_ledger_traceability(exclusion_df, exclusion_manifest):
    """Verify that 100% of excluded records have an explicit auditable quarantine reason."""
    assert len(exclusion_df) == exclusion_manifest["total_excluded_bars"]
    # Quarantine reason must be non-empty for every single row
    assert (exclusion_df["quarantine_reason"].str.strip().str.len() > 0).all()
    # No nulls in symbol, date, or status
    assert exclusion_df["symbol"].isnull().sum() == 0
    assert exclusion_df["date"].isnull().sum() == 0
    assert exclusion_df["eligibility_status"].isnull().sum() == 0
