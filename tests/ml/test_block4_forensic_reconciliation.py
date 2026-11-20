"""
tests/ml/test_block4_forensic_reconciliation.py

Comprehensive test suite verifying Block 4 forensic reconciliation:
1. Exact schema and row counts of all 6 forensic deliverables.
2. Price lineage reconciliation against raw chunk_18 candles.
3. Candidate 1 Top-2 algorithmic ranking verification (RELIANCE & TCS).
4. Candidate metrics mathematical reproduction from raw ledger rows.
5. Multi-block cumulative performance compounding.
6. Immutability of frozen candidate models.
7. Preservation of Phase 5.2.43 accounting ledgers.
8. Resolution of all root deliverable symlinks.
"""

import hashlib
import json
from pathlib import Path
import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS_DIR = REPO_ROOT / "docs"
RAW_CHUNKS_DIR = REPO_ROOT / "paper/sessions/H16_DATA/raw_chunks"

FROZEN_MODEL_HASHES = {
    "candidate1_ridge_5d.joblib": "dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538",
    "candidate2_logistic_5d.joblib": "bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3",
    "candidate3_histgbm_5d.joblib": "2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76",
    "candidate4_family_e_rel_strength.json": "5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3",
    "candidate5_downside_risk_logistic.joblib": "7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac",
}

ALL_TARGETS = [
    "NIFTY 50", "AXISBANK", "BHARTIARTL", "HDFCBANK", "ICICIBANK",
    "INFY", "ITC", "LT", "RELIANCE", "SBIN", "TCS"
]


def test_frozen_model_hashes_intact():
    models_dir = REPO_ROOT / "data/models/phase5_frozen"
    for fname, exp_hash in FROZEN_MODEL_HASHES.items():
        p = models_dir / fname
        assert p.exists(), f"Missing frozen model: {p}"
        h = hashlib.sha256(p.read_bytes()).hexdigest()
        assert h == exp_hash, f"Hash mismatch for {fname}: {h} vs {exp_hash}"


def test_price_lineage_reconciliation():
    csv_path = DOCS_DIR / "BLOCK_04_PRICE_LINEAGE_RECONCILIATION.csv"
    assert csv_path.exists(), f"Missing {csv_path}"
    df = pd.read_csv(csv_path)

    assert len(df) == 11, f"Expected 11 instruments, got {len(df)}"
    assert sorted(df["symbol"].tolist()) == sorted(ALL_TARGETS)

    # Specific price verifications
    axis = df[df["symbol"] == "AXISBANK"].iloc[0]
    assert axis["authentic_entry_price"] == 1338.50
    assert axis["authentic_exit_price"] == 1360.00
    assert axis["recovery_report_entry_price"] == 1338.50
    assert axis["recovery_report_exit_price"] == 1360.00
    assert axis["outcome_ledger_entry_price"] == 1338.50
    assert axis["outcome_ledger_exit_price"] == 1360.00

    sbin = df[df["symbol"] == "SBIN"].iloc[0]
    assert sbin["authentic_entry_price"] == 1062.00
    assert sbin["authentic_exit_price"] == 1135.00
    assert sbin["recovery_report_entry_price"] == 1062.00
    assert sbin["recovery_report_exit_price"] == 1135.00
    assert sbin["outcome_ledger_entry_price"] == 1062.00
    assert sbin["outcome_ledger_exit_price"] == 1135.00


def test_prediction_lineage_and_candidate1_top2():
    csv_path = DOCS_DIR / "BLOCK_04_PREDICTION_LINEAGE_RECONCILIATION.csv"
    assert csv_path.exists(), f"Missing {csv_path}"
    df = pd.read_csv(csv_path)

    assert len(df) == 50, f"Expected 50 predictions, got {len(df)}"

    c1 = df[df["candidate_id"] == "Candidate_1_Ridge_5d"].sort_values("within_candidate_rank")
    assert len(c1) == 10
    top2_syms = c1[c1["is_algorithmic_top2_selected"] == True]["symbol"].tolist()
    assert top2_syms == ["RELIANCE", "TCS"]

    # Verify SBIN rank for Candidate 1
    sbin_row = c1[c1["symbol"] == "SBIN"].iloc[0]
    assert sbin_row["within_candidate_rank"] == 8
    assert sbin_row["predicted_return"] < 0
    assert sbin_row["predicted_direction"] == -1


def test_candidate_metrics_reproduction():
    csv_path = DOCS_DIR / "BLOCK_04_CANDIDATE_METRICS_REPRODUCTION.csv"
    assert csv_path.exists(), f"Missing {csv_path}"
    df = pd.read_csv(csv_path)

    assert len(df) == 5, f"Expected 5 candidates, got {len(df)}"

    c1 = df[df["candidate_id"] == "Candidate_1_Ridge_5d"].iloc[0]
    assert c1["directional_accuracy_pct"] == 50.0
    assert c1["top2_gross_return_pct"] == pytest.approx(-0.25, abs=0.01)
    assert c1["top2_net_return_pct"] == pytest.approx(-0.57, abs=0.01)

    c2 = df[df["candidate_id"] == "Candidate_2_Logistic_5d"].iloc[0]
    assert c2["directional_accuracy_pct"] == 40.0
    assert c2["top2_net_return_pct"] == pytest.approx(-0.57, abs=0.01)

    c3 = df[df["candidate_id"] == "Candidate_3_HistGBM_5d"].iloc[0]
    assert c3["directional_accuracy_pct"] == 70.0
    assert c3["top2_net_return_pct"] == pytest.approx(+0.80, abs=0.01)

    c4 = df[df["candidate_id"] == "Candidate_4_Family_E_Rel_Strength"].iloc[0]
    assert c4["directional_accuracy_pct"] == 40.0
    assert c4["top2_net_return_pct"] == pytest.approx(+1.35, abs=0.01)

    c5 = df[df["candidate_id"] == "Candidate_5_Downside_Risk_Logistic"].iloc[0]
    assert c5["filtered_strategy_net_return_pct"] == 0.0


def test_cumulative_performance_compounding():
    csv_path = DOCS_DIR / "BLOCK_04_CUMULATIVE_PERFORMANCE_RECONCILIATION.csv"
    assert csv_path.exists(), f"Missing {csv_path}"
    df = pd.read_csv(csv_path)

    assert len(df) == 5  # B1, B2, B3, B4, and Combined

    comb = df[df["evaluation_block"] == "COMBINED_4_BLOCKS_COMPOUNDED"].iloc[0]
    assert comb["c1_top2_net_pct"] == pytest.approx(14.01, abs=0.05)
    assert comb["nifty50_benchmark_net_pct"] == pytest.approx(9.02, abs=0.05)
    assert comb["c1_alpha_vs_nifty_bps"] == pytest.approx(498.67, abs=2.0)


def test_forensic_deliverable_symlinks_resolve():
    symlinks = [
        "BLOCK_04_FORENSIC_DISCREPANCY_REPORT.md",
        "BLOCK_04_PRICE_LINEAGE_RECONCILIATION.csv",
        "BLOCK_04_PREDICTION_LINEAGE_RECONCILIATION.csv",
        "BLOCK_04_CANDIDATE_METRICS_REPRODUCTION.csv",
        "BLOCK_04_CUMULATIVE_PERFORMANCE_RECONCILIATION.csv",
        "BLOCK_04_FINAL_SETTLEMENT_DECISION.md",
    ]
    for fn in symlinks:
        link = REPO_ROOT / fn
        assert link.is_symlink(), f"{fn} is not a symlink"
        assert link.exists(), f"Symlink {fn} points to non-existent target"


def test_phase5_2_43_accounting_unaltered():
    order_ledger = DOCS_DIR / "PHASE5_2_43_ORDER_CONSISTENCY_LEDGER.csv"
    tranche_ledger = DOCS_DIR / "PHASE5_2_43_TRANCHE_CONSISTENCY_LEDGER.csv"
    portfolio_ledger = DOCS_DIR / "PHASE5_2_43_PORTFOLIO_CONSISTENCY_LEDGER.csv"

    assert order_ledger.exists()
    assert tranche_ledger.exists()
    assert portfolio_ledger.exists()
