"""
Unit and regression test suite for Phase 5.2.2: Deterministic Portfolio Reconciliation & Prospective Readiness Audit.

Verifies:
1. Governance invariants and authoritative final verdict: RECONCILED — PROSPECTIVE OBSERVATION MAY CONTINUE.
2. Existence and validity of all 7 required Phase 5.2.2 deliverables and root symlinks.
3. Trade-level difference dataset integrity (307 discordant execution events).
4. Single-deduction accounting verification (R_net = R_gross - 39 bps base, 54 bps stress).
5. Ridge 5d reconciliation determinism (281 original trades vs. 205 strict trades).
6. Benchmark reconciliation determinism (Simple Trend: 568 vs 335; Random Entry: 308 vs 207).
7. Prospective engine protection (5 frozen candidate hashes, 2026-10-15 cutoff, immutable ledgers).
"""

import json
from pathlib import Path
import pytest
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS_DIR = REPO_ROOT / "docs"

DIFF_CSV = DOCS_DIR / "PHASE5_2_2_TRADE_LEVEL_DIFFERENCES.csv"
ACCOUNTING_JSON = DOCS_DIR / "PHASE5_2_2_ACCOUNTING_VERIFICATION.json"
RIDGE_MD = DOCS_DIR / "PHASE5_2_2_RIDGE_RECONCILIATION.md"
TREND_MD = DOCS_DIR / "PHASE5_2_2_TREND_BENCHMARK_RECONCILIATION.md"
RANDOM_MD = DOCS_DIR / "PHASE5_2_2_RANDOM_BENCHMARK_AUDIT.md"
PROTECTION_MD = DOCS_DIR / "PHASE5_2_2_PROSPECTIVE_PROTECTION_AUDIT.md"
DECISION_MD = DOCS_DIR / "PHASE5_2_2_FINAL_DECISION.md"

FROZEN_MODELS_DIR = REPO_ROOT / "data" / "models" / "phase5_frozen"
PILOT_PATH = REPO_ROOT / "data" / "research" / "derived" / "adjusted" / "derived_adjusted_daily_pilot_v2.parquet"
CERTIFIED_PATH = REPO_ROOT / "data" / "certified" / "phase4_4_1_eligible_bars.parquet"
PRED_LEDGER = REPO_ROOT / "data" / "evaluation" / "phase5_2_prediction_ledger.jsonl"

from ml.evaluation.forward_prediction_engine import sha256_file


def test_phase5_2_2_governance_invariants():
    """Verify non-negotiable governance controls and pilot data immutability."""
    assert PILOT_PATH.exists(), "Pilot parquet file missing"
    assert PILOT_PATH.stat().st_size == 433735, "Pilot file size modified"
    assert sha256_file(PILOT_PATH) == "dbadfe99769557e7d600dbcc532fdf5b0ad5bd217d7d0acab128d317b899df1a"


def test_phase5_2_2_final_decision_verdict():
    """Verify authoritative final verdict in decision document."""
    assert DECISION_MD.exists(), "Phase 5.2.2 final decision document missing"
    text = DECISION_MD.read_text()
    assert "RECONCILED — PROSPECTIVE OBSERVATION MAY CONTINUE" in text
    assert "OBSERVATION_ONLY" in text
    assert "STOCK_BOT_LIVE_BROKER_ENABLED=false" in text


def test_phase5_2_2_deliverables_and_symlinks_exist():
    """Verify all 7 deliverables exist in docs/ and are symlinked at repo root."""
    deliverables = [
        "PHASE5_2_2_RIDGE_RECONCILIATION.md",
        "PHASE5_2_2_TRADE_LEVEL_DIFFERENCES.csv",
        "PHASE5_2_2_TREND_BENCHMARK_RECONCILIATION.md",
        "PHASE5_2_2_RANDOM_BENCHMARK_AUDIT.md",
        "PHASE5_2_2_ACCOUNTING_VERIFICATION.json",
        "PHASE5_2_2_PROSPECTIVE_PROTECTION_AUDIT.md",
        "PHASE5_2_2_FINAL_DECISION.md",
    ]
    for name in deliverables:
        doc_path = DOCS_DIR / name
        root_path = REPO_ROOT / name
        assert doc_path.exists(), f"Missing docs/{name}"
        assert root_path.is_symlink(), f"Missing root symlink for {name}"
        assert root_path.resolve() == doc_path.resolve(), f"Root symlink does not target docs/{name}"


def test_phase5_2_2_trade_level_differences_dataset():
    """Verify the trade-level difference dataset contains 307 discordant execution events."""
    assert DIFF_CSV.exists()
    df_diff = pd.read_csv(DIFF_CSV)
    assert len(df_diff) == 307, f"Expected 307 differences, got {len(df_diff)}"
    expected_cols = {"signal_id", "date", "symbol", "sector", "phase5_2_status", "phase5_2_reason", "phase5_2_1_status", "phase5_2_1_reason"}
    assert expected_cols.issubset(df_diff.columns)


def test_phase5_2_2_accounting_verification():
    """Verify single-deduction accounting invariants for Ridge and benchmarks."""
    assert ACCOUNTING_JSON.exists()
    with open(ACCOUNTING_JSON) as f:
        data = json.load(f)

    # Ridge Original
    ridge_orig = data["candidate1_ridge_5d_original"]
    assert ridge_orig["executed_trades"] == 281
    assert ridge_orig["gross_expectancy_bps"] == 86.28
    assert ridge_orig["net_expectancy_bps"] == 47.28
    assert pytest.approx(ridge_orig["gross_expectancy_bps"] - ridge_orig["delivery_friction_bps"], abs=1e-2) == ridge_orig["net_expectancy_bps"]

    # Ridge Strict
    ridge_strict = data["candidate1_ridge_5d_strict"]
    assert ridge_strict["executed_trades"] == 205
    assert ridge_strict["gross_expectancy_bps"] == 113.24
    assert ridge_strict["net_expectancy_bps"] == 74.24
    assert pytest.approx(ridge_strict["gross_expectancy_bps"] - ridge_strict["delivery_friction_bps"], abs=1e-2) == ridge_strict["net_expectancy_bps"]

    # Invariant flags
    assert data["accounting_verification"]["single_friction_deduction_verified"] is True
    assert data["accounting_verification"]["zero_double_counting_verified"] is True


def test_phase5_2_2_benchmark_reconciliation():
    """Verify Simple Trend and Random Entry trade counts and metrics."""
    with open(ACCOUNTING_JSON) as f:
        data = json.load(f)

    # Simple Trend
    trend_orig = data["simple_trend_benchmark_original"]
    trend_strict = data["simple_trend_benchmark_strict"]
    assert trend_orig["executed_trades"] == 568
    assert trend_orig["net_expectancy_bps"] == -5.58
    assert trend_strict["executed_trades"] == 335
    assert trend_strict["net_expectancy_bps"] == -12.02

    # Random Entry
    random_orig = data["random_entry_benchmark_original"]
    random_strict = data["random_entry_benchmark_strict"]
    assert random_orig["executed_trades"] == 308
    assert random_orig["net_expectancy_bps"] == 1.17
    assert random_strict["executed_trades"] == 207
    assert random_strict["net_expectancy_bps"] == -7.41


def test_phase5_2_2_prospective_engine_protection():
    """Verify frozen models, SHA-256 hashes, historical cutoff and prediction ledger isolation."""
    expected_hashes = {
        "candidate1_ridge_5d.joblib": "dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538",
        "candidate2_logistic_5d.joblib": "bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3",
        "candidate3_histgbm_5d.joblib": "2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76",
        "candidate4_family_e_rel_strength.json": "5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3",
        "candidate5_downside_risk_logistic.joblib": "7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac",
    }
    for fname, exp_hash in expected_hashes.items():
        fpath = FROZEN_MODELS_DIR / fname
        assert fpath.exists(), f"Frozen model {fname} missing"
        assert sha256_file(fpath) == exp_hash, f"Hash mismatch for {fname}"

    # Historical cutoff verification
    assert CERTIFIED_PATH.exists()
    df_cert = pd.read_parquet(CERTIFIED_PATH)
    assert str(df_cert["date"].max())[:10] == "2026-10-15"

    # Prediction ledger timestamps strictly post-cutoff
    assert PRED_LEDGER.exists()
    with open(PRED_LEDGER) as f:
        for line in f:
            if not line.strip():
                continue
            rec = json.loads(line)
            ts = rec.get("prediction_timestamp", "")[:10]
            assert ts >= "2026-10-16", f"Found historical prediction timestamp in prospective ledger: {ts}"
