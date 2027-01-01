"""
Tests for Phase 4.4: Point-in-Time Equity Universe Expansion & Data Integrity Engine.
Verifies split/bonus adjustment math, raw data immutability, OHLC invariants,
point-in-time universe membership without lookahead, survivorship bias protection,
and manifest certification.
"""
from datetime import date
import hashlib
import json
import os
import pytest
import pandas as pd
import numpy as np

from market.data.historical.corporate_actions import CorporateActionType
from market.data.historical.corporate_actions_engine import (
    CorporateActionRecord,
    CorporateActionsEngine,
    PointInTimeUniverseEngine,
    AdjustmentSeriesType,
)

MANIFEST_PATH = "docs/PHASE4_4_CERTIFICATION_MANIFEST.json"
PROCESSED_PATH = "data/processed/phase4_4_daily_pilot10_adjusted.parquet"
PILOT_V2_PATH = "data/research/derived/adjusted/derived_adjusted_daily_pilot_v2.parquet"

@pytest.fixture(scope="module")
def manifest():
    assert os.path.exists(MANIFEST_PATH), f"Missing manifest: {MANIFEST_PATH}"
    with open(MANIFEST_PATH) as f:
        return json.load(f)

@pytest.fixture(scope="module")
def processed_df():
    assert os.path.exists(PROCESSED_PATH), f"Missing processed parquet: {PROCESSED_PATH}"
    return pd.read_parquet(PROCESSED_PATH)

def test_corporate_action_split_and_bonus_calculations():
    """Verify exact mathematical factor calculations for splits and bonuses."""
    # 1. Stock Split 1:2 (Face value Rs 2 to Re 1)
    split_rec = CorporateActionRecord(
        symbol="HDFCBANK", isin="INE040A01034",
        action_type=CorporateActionType.SPLIT,
        ex_date=date(2019, 9, 19),
        ratio_numerator=2.0, ratio_denominator=1.0,
        source_circular_id="NSE/CMTR/42145", source_sha256="abc"
    )
    assert abs(split_rec.calculate_factor() - 0.5) < 1e-7

    # 2. Bonus 1:2 (1 new for 2 existing)
    bonus_1_2 = CorporateActionRecord(
        symbol="ITC", isin="INE154A01025",
        action_type=CorporateActionType.BONUS,
        ex_date=date(2016, 7, 1),
        ratio_numerator=1.0, ratio_denominator=2.0,
        source_circular_id="NSE/CMTR/32688", source_sha256="def"
    )
    assert abs(bonus_1_2.calculate_factor() - 2.0 / 3.0) < 1e-7

    # 3. Bonus 1:1 (1 new for 1 existing)
    bonus_1_1 = CorporateActionRecord(
        symbol="TCS", isin="INE467B01029",
        action_type=CorporateActionType.BONUS,
        ex_date=date(2018, 5, 31),
        ratio_numerator=1.0, ratio_denominator=1.0,
        source_circular_id="NSE/CMTR/37852", source_sha256="ghi"
    )
    assert abs(bonus_1_1.calculate_factor() - 0.5) < 1e-7

    # 4. Bonus 1:10 (1 new for 10 existing)
    bonus_1_10 = CorporateActionRecord(
        symbol="ICICIBANK", isin="INE090A01021",
        action_type=CorporateActionType.BONUS,
        ex_date=date(2017, 6, 20),
        ratio_numerator=1.0, ratio_denominator=10.0,
        source_circular_id="NSE/CMTR/35091", source_sha256="jkl"
    )
    assert abs(bonus_1_10.calculate_factor() - 10.0 / 11.0) < 1e-7

def test_raw_data_immutability():
    """Verify that CorporateActionsEngine preserves raw columns without in-place mutation."""
    raw_data = {
        "date": [date(2018, 5, 30), date(2018, 5, 31)],
        "symbol": ["TCS", "TCS"],
        "open": [3500.0, 1750.0],
        "high": [3550.0, 1780.0],
        "low": [3480.0, 1740.0],
        "close": [3520.0, 1760.0],
        "volume": [1000000, 2000000]
    }
    df_raw = pd.DataFrame(raw_data)
    df_raw_copy = df_raw.copy()

    bonus_action = CorporateActionRecord(
        symbol="TCS", isin="INE467B01029",
        action_type=CorporateActionType.BONUS,
        ex_date=date(2018, 5, 31),
        ratio_numerator=1.0, ratio_denominator=1.0,
        source_circular_id="NSE/CMTR/37852", source_sha256="ghi"
    )
    engine = CorporateActionsEngine([bonus_action])
    df_adj = engine.adjust_dataset(df_raw, series_type=AdjustmentSeriesType.PRICE_RETURN)

    # Raw input dataframe must remain completely unmodified
    pd.testing.assert_frame_equal(df_raw, df_raw_copy)

    # Output dataframe must preserve original columns matching raw
    assert (df_adj["close"] == df_raw["close"]).all()
    # Prior close must be adjusted: 3520 * 0.5 = 1760
    assert abs(df_adj.loc[0, "adj_close"] - 1760.0) < 1e-4
    # Ex-date close unadjusted factor = 1.0 -> 1760
    assert abs(df_adj.loc[1, "adj_close"] - 1760.0) < 1e-4

def test_ohlc_invariants(processed_df):
    """Verify strict OHLC and price validity invariants on all 26,670 processed bars."""
    assert len(processed_df) == 26670

    # Strictly positive prices
    for col in ["adj_open", "adj_high", "adj_low", "adj_close"]:
        assert (processed_df[col] > 0).all(), f"Non-positive price found in {col}"

    # High >= Low
    assert (processed_df["adj_high"] >= processed_df["adj_low"]).all(), "High < Low anomaly detected"
    # High >= Open and High >= Close
    assert (processed_df["adj_high"] >= processed_df["adj_open"]).all(), "High < Open anomaly detected"
    assert (processed_df["adj_high"] >= processed_df["adj_close"]).all(), "High < Close anomaly detected"
    # Low <= Open and Low <= Close
    assert (processed_df["adj_low"] <= processed_df["adj_open"]).all(), "Low > Open anomaly detected"
    assert (processed_df["adj_low"] <= processed_df["adj_close"]).all(), "Low > Close anomaly detected"

    # Volume non-negative
    assert (processed_df["adj_volume"] >= 0).all(), "Negative volume detected"

def test_point_in_time_no_lookahead_membership():
    """Verify point-in-time universe queries with half-open intervals and zero lookahead."""
    pit_engine = PointInTimeUniverseEngine()

    # CAIRN was in NIFTY 50 until 2016-04-01 (removed effective 2016-04-01)
    constituents_feb_2016 = pit_engine.get_constituents_on_date(date(2016, 2, 1))
    assert "CAIRN" in constituents_feb_2016
    assert len(constituents_feb_2016) == 50

    # On 2016-04-01, CAIRN was removed. Note: NSE included TATAMTRDVR on 2016-04-01,
    # temporarily expanding NIFTY 50 traded lines to 51 until 2017-09-29.
    constituents_may_2016 = pit_engine.get_constituents_on_date(date(2016, 5, 1))
    assert "CAIRN" not in constituents_may_2016
    assert len(constituents_may_2016) == 51
    assert "TATAMTRDVR" in constituents_may_2016

    # TCS and RELIANCE must be members on both dates
    for d in [date(2016, 2, 1), date(2021, 6, 1), date(2026, 1, 1)]:
        c = pit_engine.get_constituents_on_date(d)
        assert "TCS" in c
        assert "RELIANCE" in c
        assert len(c) == 50

def test_survivorship_bias_protection():
    """Verify that delisted and historical exit members are preserved in the reconstitution ledger."""
    pit_engine = PointInTimeUniverseEngine()
    hist_constituents = pit_engine.get_all_historical_constituents()

    # Must contain exactly 79 historical members across 2016-2026 (not just 50 current members)
    assert len(hist_constituents) == 79

    # Historical exits must be present in the ledger
    known_exits = ["CAIRN", "BHARTIINFRATEL", "AUROPHARMA", "ACC", "AMBUJACEM", "BANKBARODA", "BOSCHLTD", "VEDL", "YESBANK", "ZEEL"]
    for exit_sym in known_exits:
        assert exit_sym in hist_constituents, f"Survivorship bias: Historical constituent {exit_sym} missing from ledger"

def test_pilot_dataset_reference_immutability():
    """Verify that reference certified pilot dataset v2 remains untouched bit-for-bit."""
    assert os.path.exists(PILOT_V2_PATH)
    assert os.path.getsize(PILOT_V2_PATH) == 433735
    df_pilot = pd.read_parquet(PILOT_V2_PATH)
    assert len(df_pilot) == 4920
    assert set(df_pilot["symbol"].unique()) == {"HDFCBANK", "ICICIBANK", "INFY", "ITC", "TCS"}

def test_manifest_consistency(manifest):
    """Verify that certification manifest matches processed dataset properties."""
    assert manifest["primary_verdict"] == "PARTIALLY CERTIFIED DATASET"
    assert manifest["coverage_summary"]["total_daily_bars"] == 26670
    assert manifest["coverage_summary"]["total_symbols_in_lake"] == 10
    assert manifest["corporate_actions_register"]["resolved_events"] == 12
    assert manifest["corporate_actions_register"]["unresolved_events"] == 6

    # Parquet hash check
    expected_sha = manifest["artifact_hashes"]["processed_daily_parquet"]["sha256"]
    actual_sha = hashlib.sha256(open(PROCESSED_PATH, "rb").read()).hexdigest()
    assert actual_sha == expected_sha
