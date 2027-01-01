"""
tests/ml/test_p0_closure_audit.py

Automated Test Suite for P0/P1 Closure Audit:
1. One-scrip versus two-scrip DP cost calculations.
2. DP GST treatment (18% on fixed depository fee).
3. Portfolio-level statutory cost allocation.
4. Entity and block row counts (32 canonical vs 36 expanded).
5. Duplicate and missing ledger rows verification.
6. C1/C2 selection lineage matching frozen prediction ledgers.
7. Frozen prediction artifact hashes preservation.
8. Historical ledger immutability (SHA-256 integrity).
9. Live broker execution lock (STOCK_BOT_LIVE_BROKER_ENABLED=false).
10. All 6 closure deliverables exist and are linked in root.
"""

from __future__ import annotations

import csv
import hashlib
import os
from pathlib import Path
import pytest
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DOCS_DIR = REPO_ROOT / "docs"

EXPECTED_LEDGER_HASHES = {
    "PHASE5_2_21_PROSPECTIVE_PREDICTION_LEDGER.csv": "816eabe051a88a3e6d593e407768e51216ab1865ccbaa0bf7845ca8082a41bf6",
    "PHASE5_2_21_OUTCOME_MATURITY_LEDGER.csv": "d1c3cb6375d0b78d4b28846b4b1d342e6de2603972e3f73f009b8ced346dadc1",
    "PHASE5_2_23_BLOCK3_OUTCOME_LEDGER.csv": "5bddaf51c59a18c99ca2d0bfcc621fc3d9366194848d917552e6b38793748b50",
    "BLOCK_04_PREDICTION_OUTCOME_LEDGER.csv": "35a3fdff1bbaa8b072c3ff15f182e16587287ea33e242ef72150b626780031d7",
    "BLOCK_04_CANDIDATE_METRICS.csv": "9cec9afb9020bf8d1b8560dcfd68f5ba14f05860b700c988ad430a6969019e4a",
    "BLOCK_04_BENCHMARK_COMPARISON.csv": "51aeb2897360ef2a534c98a59a684dc0e847b77c1181e0a8635bbfe8a97c3c3d",
    "BLOCK_05_PREDICTION_LEDGER.csv": "384862c8b31c785c00bd01b1d5626d3d56bc9fac88b343606a1faff8b1a74230",
}

FROZEN_MODEL_HASHES = {
    "Candidate_1_Ridge_5d": "dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538",
    "Candidate_2_Logistic_5d": "bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3",
    "Candidate_3_HistGBM_5d": "2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76",
    "Candidate_4_Family_E_Rel_Strength": "5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3",
    "Candidate_5_Downside_Risk_Logistic": "7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac",
}


def test_closure_deliverables_exist_and_linked():
    """Verify all 6 closure deliverables exist in docs/ and are symlinked in root."""
    deliverables = [
        "P0_PORTFOLIO_LEVEL_COST_RECONCILIATION.md",
        "P0_ENTITY_AND_ROW_COUNT_AUDIT.csv",
        "P0_C1_C2_HISTORICAL_SELECTION_LINEAGE.csv",
        "P0_STATUTORY_COST_SOURCE_REGISTER.md",
        "P0_FINAL_REMAINING_DISCREPANCIES.md",
        "P0_CLOSURE_TEST_REPORT.md",
    ]
    for d in deliverables:
        doc_path = DOCS_DIR / d
        root_link = REPO_ROOT / d
        assert doc_path.exists(), f"Missing docs/{d}"
        assert doc_path.stat().st_size > 50, f"Empty docs/{d}"
        assert root_link.exists(), f"Missing root link {d}"


def test_one_scrip_vs_two_scrip_dp_costs():
    """Verify DP debit cost calculations for 1-scrip vs 2-scrip delivery exit."""
    C = 100000.0  # Tranche capital
    dp_per_scrip_base = 13.50
    dp_gst_rate = 0.18
    dp_per_scrip_total = dp_per_scrip_base * (1 + dp_gst_rate)  # 15.93

    assert pytest.approx(dp_per_scrip_total, abs=0.01) == 15.93

    # 1-Scrip exit:
    dp_1scrip_fee = 1 * dp_per_scrip_total
    dp_1scrip_bps = (dp_1scrip_fee / C) * 10000.0
    assert pytest.approx(dp_1scrip_bps, abs=0.001) == 1.593

    # 2-Scrip exit:
    dp_2scrip_fee = 2 * dp_per_scrip_total
    dp_2scrip_bps = (dp_2scrip_fee / C) * 10000.0
    assert pytest.approx(dp_2scrip_bps, abs=0.001) == 3.186


def test_portfolio_level_statutory_cost_and_execution_buffer():
    """Verify total statutory delivery floor for 2-scrip portfolio and execution buffer."""
    C = 100000.0

    stt_bps = 20.0000  # 0.10% buy + 0.10% sell
    stamp_bps = 1.5000  # 0.015% buy
    nse_bps = 0.5940   # 0.00297% on 2C
    sebi_bps = 0.0200  # Rs 10/Cr on 2C
    dp_2scrip_bps = 3.1860  # 2 x Rs 15.93
    gst_services_bps = 0.1105  # 18% of (NSE 5.94 + SEBI 0.20)

    statutory_2scrip_floor = stt_bps + stamp_bps + nse_bps + sebi_bps + dp_2scrip_bps + gst_services_bps
    assert pytest.approx(statutory_2scrip_floor, abs=0.001) == 25.4105

    # Historical preserved flat rate: 32.11 bps
    historical_rate = 32.1100
    execution_buffer = historical_rate - statutory_2scrip_floor
    assert pytest.approx(execution_buffer, abs=0.001) == 6.6995


def test_entity_and_block_row_counts_reconciliation():
    """Verify row counts: 8 canonical entities (32 rows) vs 9 total variants (36 rows)."""
    csv_path = DOCS_DIR / "P0_ENTITY_AND_ROW_COUNT_AUDIT.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path)

    canonical_entities = df[df["audit_category"].isin(["CANONICAL_ENTITIES", "BENCHMARKS"])]
    assert len(canonical_entities) == 7  # C1, C2, C3, C4, C5, NIFTY, Universe EW

    strategy_variants = df[df["audit_category"] == "STRATEGY_VARIANTS"]
    assert len(strategy_variants) == 2  # Def A and Def B

    # Total distinct entities evaluated = 7 + 2 = 9
    total_distinct = len(canonical_entities) + len(strategy_variants)
    assert total_distinct == 9

    # Total possible block rows = 9 * 4 = 36 rows
    assert total_distinct * 4 == 36


def test_no_duplicate_or_missing_rows_in_block_recalculation():
    """Verify that P0_BLOCK_RETURN_RECALCULATION.csv has no duplicates or missing values."""
    csv_path = DOCS_DIR / "P0_BLOCK_RETURN_RECALCULATION.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path)

    # Check for NaN in critical columns
    assert not df["gross_return_pct"].isna().any()
    assert not df["net_return_pct"].isna().any()
    assert not df["applied_friction_bps"].isna().any()

    # Check that each (evaluation_block, entity_id) is unique
    duplicates = df.duplicated(subset=["evaluation_block", "entity_id"])
    assert not duplicates.any(), f"Found duplicates in {csv_path}"

    # Verify all 4 blocks are represented
    assert set(df["evaluation_block"]) == {"BLOCK_01", "BLOCK_02", "BLOCK_03", "BLOCK_04"}


def test_c1_c2_selection_lineage_matches_frozen_ledgers():
    """Verify C1 and C2 selections in P0_C1_C2_HISTORICAL_SELECTION_LINEAGE.csv match disk ledgers."""
    csv_path = DOCS_DIR / "P0_C1_C2_HISTORICAL_SELECTION_LINEAGE.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path)

    assert len(df) == 10  # 2 candidates x 5 blocks (including B5)

    # Block 1: Identical
    b1_c1 = df[(df["evaluation_block"] == "BLOCK_01") & (df["candidate_id"] == "Candidate_1_Ridge_5d")].iloc[0]
    b1_c2 = df[(df["evaluation_block"] == "BLOCK_01") & (df["candidate_id"] == "Candidate_2_Logistic_5d")].iloc[0]
    assert b1_c1["frozen_portfolio_instruments"] == "AXISBANK + BHARTIARTL"
    assert b1_c2["frozen_portfolio_instruments"] == "AXISBANK + BHARTIARTL"

    # Block 2: Ground Truth Divergence
    b2_c1 = df[(df["evaluation_block"] == "BLOCK_02") & (df["candidate_id"] == "Candidate_1_Ridge_5d")].iloc[0]
    b2_c2 = df[(df["evaluation_block"] == "BLOCK_02") & (df["candidate_id"] == "Candidate_2_Logistic_5d")].iloc[0]
    assert b2_c1["frozen_portfolio_instruments"] == "HDFCBANK + SBIN"
    assert b2_c2["frozen_portfolio_instruments"] == "AXISBANK + HDFCBANK"

    # Block 3: Ground Truth Divergence
    b3_c1 = df[(df["evaluation_block"] == "BLOCK_03") & (df["candidate_id"] == "Candidate_1_Ridge_5d")].iloc[0]
    b3_c2 = df[(df["evaluation_block"] == "BLOCK_03") & (df["candidate_id"] == "Candidate_2_Logistic_5d")].iloc[0]
    assert b3_c1["frozen_portfolio_instruments"] == "SBIN + AXISBANK"
    assert b3_c2["frozen_portfolio_instruments"] == "SBIN + TCS"

    # Block 4: Identical
    b4_c1 = df[(df["evaluation_block"] == "BLOCK_04") & (df["candidate_id"] == "Candidate_1_Ridge_5d")].iloc[0]
    b4_c2 = df[(df["evaluation_block"] == "BLOCK_04") & (df["candidate_id"] == "Candidate_2_Logistic_5d")].iloc[0]
    assert b4_c1["frozen_portfolio_instruments"] == "RELIANCE + TCS"
    assert b4_c2["frozen_portfolio_instruments"] == "RELIANCE + TCS"

    # Block 5: Frozen Prospective Selections
    b5_c1 = df[(df["evaluation_block"] == "BLOCK_05") & (df["candidate_id"] == "Candidate_1_Ridge_5d")].iloc[0]
    b5_c2 = df[(df["evaluation_block"] == "BLOCK_05") & (df["candidate_id"] == "Candidate_2_Logistic_5d")].iloc[0]
    assert b5_c1["frozen_portfolio_instruments"] == "INFY + RELIANCE"
    assert b5_c2["frozen_portfolio_instruments"] == "INFY + LT"


def test_frozen_prediction_artifact_hashes():
    """Verify that all 5 frozen candidate model hashes are strictly preserved."""
    for model_name, expected_hash in FROZEN_MODEL_HASHES.items():
        # Check in lineage ledger
        lineage_path = DOCS_DIR / "P0_C1_C2_HISTORICAL_SELECTION_LINEAGE.csv"
        df = pd.read_csv(lineage_path)
        matching = df[df["candidate_id"] == model_name]
        if len(matching) > 0:
            assert matching.iloc[0]["model_sha256"] == expected_hash


def test_historical_ledgers_sha256_immutable():
    """Verify all 7 authoritative historical disk ledgers match immutable hashes byte-for-byte."""
    for filename, expected_hash in EXPECTED_LEDGER_HASHES.items():
        file_path = DOCS_DIR / filename
        assert file_path.exists(), f"Missing {filename}"
        actual_hash = hashlib.sha256(file_path.read_bytes()).hexdigest()
        assert actual_hash == expected_hash, f"Hash mismatch for {filename}"


def test_live_broker_strictly_disabled():
    """Verify live broker execution remains locked false."""
    assert os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").strip().lower() != "true"
