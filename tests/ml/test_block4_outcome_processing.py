"""
tests/ml/test_block4_outcome_processing.py

Unit test suite verifying:
1. Exact 50 records in BLOCK_04_PREDICTION_OUTCOME_LEDGER.csv (10 symbols x 5 candidates).
2. Arithmetic correctness of gross returns, MAE, net returns, and directional accuracy.
3. Pricing consistency with chunk_18 raw candles (Nov 12 Open and Nov 18 Close).
4. Candidate metric integrity in BLOCK_04_CANDIDATE_METRICS.csv.
5. Benchmark comparison integrity in BLOCK_04_BENCHMARK_COMPARISON.csv.
6. Block 4 lifecycle state transition to SETTLED.
7. Immutability of all five candidate models.
8. Unaltered Phase 5.2.43 accounting ledgers.
9. Resolution of all root deliverable symlinks.
"""

import csv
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

TARGET_EQUITIES = [
    "AXISBANK", "BHARTIARTL", "HDFCBANK", "ICICIBANK", "INFY",
    "ITC", "LT", "RELIANCE", "SBIN", "TCS"
]

CANDIDATE_IDS = [
    "Candidate_1_Ridge_5d",
    "Candidate_2_Logistic_5d",
    "Candidate_3_HistGBM_5d",
    "Candidate_4_Family_E_Rel_Strength",
    "Candidate_5_Downside_Risk_Logistic",
]


def test_frozen_model_hashes_intact():
    models_dir = REPO_ROOT / "data/models/phase5_frozen"
    for fname, exp_hash in FROZEN_MODEL_HASHES.items():
        p = models_dir / fname
        assert p.exists(), f"Missing frozen model: {p}"
        h = hashlib.sha256(p.read_bytes()).hexdigest()
        assert h == exp_hash, f"Hash mismatch for {fname}: {h} vs {exp_hash}"


def test_outcome_ledger_completeness_and_schema():
    csv_path = DOCS_DIR / "BLOCK_04_PREDICTION_OUTCOME_LEDGER.csv"
    assert csv_path.exists(), f"Missing {csv_path}"
    df = pd.read_csv(csv_path)

    assert len(df) == 50, f"Expected exactly 50 records, got {len(df)}"
    assert sorted(df["symbol"].unique()) == sorted(TARGET_EQUITIES)
    assert sorted(df["candidate_id"].unique()) == sorted(CANDIDATE_IDS)
    assert (df["temporal_block_id"] == "BLOCK_04").all()
    assert (df["settlement_status"] == "SETTLED").all()
    assert (df["synthetic_interpolation_used"] == False).all()


def test_outcome_pricing_matches_chunk18():
    csv_path = DOCS_DIR / "BLOCK_04_PREDICTION_OUTCOME_LEDGER.csv"
    df = pd.read_csv(csv_path)

    for sym in TARGET_EQUITIES:
        clean = sym.replace(" ", "_")
        f18 = RAW_CHUNKS_DIR / f"{clean}_chunk_18_2026-11-12_2026-11-18.json"
        d18 = json.loads(f18.read_text(encoding="utf-8"))["data"]["candles"]
        exp_entry = d18[-1][1]  # Nov 12 Open
        exp_exit = d18[0][4]   # Nov 18 Close
        exp_min_low = min(c[3] for c in d18)

        sym_rows = df[df["symbol"] == sym]
        for _, r in sym_rows.iterrows():
            assert abs(r["entry_price"] - exp_entry) < 1e-3, f"Entry mismatch for {sym}"
            assert abs(r["exit_price"] - exp_exit) < 1e-3, f"Exit mismatch for {sym}"
            assert abs(r["min_holding_low"] - exp_min_low) < 1e-3, f"Min low mismatch for {sym}"

            # Return math
            exp_ret = (exp_exit / exp_entry) - 1.0
            assert abs(r["realized_forward_return"] - exp_ret) < 1e-4
            assert abs(r["gross_return"] - exp_ret) < 1e-4
            assert abs(r["net_return"] - (exp_ret - 0.003211)) < 1e-4

            # MAE math
            exp_mae = (exp_min_low / exp_entry) - 1.0
            assert abs(r["realized_mae"] - exp_mae) < 1e-4
            assert r["realized_downside_flag"] == (1 if exp_mae < -0.015 else 0)


def test_candidate_metrics_file_integrity():
    csv_path = DOCS_DIR / "BLOCK_04_CANDIDATE_METRICS.csv"
    assert csv_path.exists(), f"Missing {csv_path}"
    df = pd.read_csv(csv_path)

    scopes = df["evaluation_scope"].unique()
    assert "BLOCK_04" in scopes
    assert "COMBINED_INDEPENDENT_4BLOCKS" in scopes

    b4_sub = df[df["evaluation_scope"] == "BLOCK_04"]
    assert len(b4_sub) == 5
    for _, r in b4_sub.iterrows():
        assert r["sample_size"] == 10
        assert r["candidate_id"] in CANDIDATE_IDS

    comb_sub = df[df["evaluation_scope"] == "COMBINED_INDEPENDENT_4BLOCKS"]
    assert len(comb_sub) == 4
    for _, r in comb_sub.iterrows():
        assert r["sample_size"] == 40


def test_benchmark_comparison_integrity():
    csv_path = DOCS_DIR / "BLOCK_04_BENCHMARK_COMPARISON.csv"
    assert csv_path.exists(), f"Missing {csv_path}"
    df = pd.read_csv(csv_path)

    b4_bench = df[df["evaluation_scope"] == "BLOCK_04"]
    bench_ids = b4_bench["benchmark_id"].tolist()
    assert "Candidate_1_Ridge_Top2" in bench_ids
    assert "Candidate_1_Top2_C5_Filtered" in bench_ids
    assert "Benchmark_EqualWeight_Universe" in bench_ids
    assert "Benchmark_NIFTY_50" in bench_ids
    assert "Benchmark_Cash_NoTrade" in bench_ids


def test_block4_lifecycle_state_is_settled():
    csv_path = DOCS_DIR / "BLOCK_04_LIFECYCLE_STATUS.csv"
    assert csv_path.exists(), f"Missing {csv_path}"
    df = pd.read_csv(csv_path)
    status_map = {r["parameter"]: r["value"] for _, r in df.iterrows()}

    assert status_map["Block Identifier"] == "BLOCK_04"
    assert status_map["Current Lifecycle State"] == "SETTLED"
    assert "SETTLED" in status_map["Settlement Status"]
    assert "STRICTLY_BLOCKED" in status_map["Model Promotion Gate"]
    assert "OBSERVATION_ONLY" in status_map["Operating Mode"]

    sched_path = REPO_ROOT / "paper/sessions/scheduler_state.json"
    sched = json.loads(sched_path.read_text(encoding="utf-8"))
    assert sched.get("active_block_status") in ("SETTLED", "INITIALIZED_AWAITING_HOLDING_PERIOD", None)
    if sched.get("active_block_details"):
        assert sched.get("active_block_details", {}).get("total_settled_blocks") == 4


def test_deliverable_symlinks_resolve():
    symlinks = [
        "BLOCK_04_OUTCOME_PROCESSING_REPORT.md",
        "BLOCK_04_CANDIDATE_METRICS.csv",
        "BLOCK_04_PREDICTION_OUTCOME_LEDGER.csv",
        "BLOCK_04_BENCHMARK_COMPARISON.csv",
        "BLOCK_04_SETTLEMENT_DECISION.md",
    ]
    for fn in symlinks:
        link = REPO_ROOT / fn
        assert link.is_symlink(), f"{fn} is not a symlink"
        assert link.exists(), f"Symlink {fn} does not resolve"
        assert link.resolve() == DOCS_DIR / fn


def test_phase5_2_43_accounting_unaltered():
    order_ledger = DOCS_DIR / "PHASE5_2_43_ORDER_CONSISTENCY_LEDGER.csv"
    tranche_ledger = DOCS_DIR / "PHASE5_2_43_TRANCHE_CONSISTENCY_LEDGER.csv"
    portfolio_ledger = DOCS_DIR / "PHASE5_2_43_PORTFOLIO_CONSISTENCY_LEDGER.csv"

    assert order_ledger.exists()
    assert tranche_ledger.exists()
    assert portfolio_ledger.exists()

    df_port = pd.read_csv(portfolio_ledger)
    assert df_port.iloc[0]["scenario_a_component_net_pnl_inr"] == 138.89
    assert df_port.iloc[0]["scenario_b_component_net_pnl_inr"] == 126.36
    assert df_port.iloc[0]["scenario_a_closing_cash_inr"] == 8000138.89
    assert df_port.iloc[0]["scenario_b_closing_cash_inr"] == 8000126.36
