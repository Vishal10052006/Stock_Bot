"""
Unit and regression test suite for Phase 5.2.3: Final Reconciliation Closure & Benchmark Statistical Qualification.

Verifies:
1. Non-negotiable governance invariants (observation only, frozen models, cutoff date 2026-10-15).
2. Existence and integrity of all Phase 5.2.3 deliverables and root symlinks.
3. Signal-level ledger audit (exact 924-signal conservation: 175 + 442 + 106 + 30 + 171 = 924).
4. Explanatory reconciliation of the 307 rows in PHASE5_2_2_TRADE_LEVEL_DIFFERENCES.csv.
5. Random benchmark 1,000-run distribution statistics and empirical qualification (p = 0.0240).
6. Multi-part authoritative final decisions and model promotion prohibition.
"""

import json
from pathlib import Path
import pytest
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS_DIR = REPO_ROOT / "docs"

ADDENDUM_MD = DOCS_DIR / "PHASE5_2_3_FINAL_RECONCILIATION_ADDENDUM.md"
SIGNAL_AUDIT_JSON = DOCS_DIR / "PHASE5_2_3_SIGNAL_LEDGER_AUDIT.json"
DIST_JSON = DOCS_DIR / "PHASE5_2_3_RANDOM_BENCHMARK_DISTRIBUTION.json"
PROTECTION_MD = DOCS_DIR / "PHASE5_2_3_PROSPECTIVE_PROTECTION.md"
DECISION_MD = DOCS_DIR / "PHASE5_2_3_FINAL_DECISION.md"

DIFF_CSV = DOCS_DIR / "PHASE5_2_2_TRADE_LEVEL_DIFFERENCES.csv"
FROZEN_MODELS_DIR = REPO_ROOT / "data" / "models" / "phase5_frozen"
PILOT_PATH = REPO_ROOT / "data" / "research" / "derived" / "adjusted" / "derived_adjusted_daily_pilot_v2.parquet"
CERTIFIED_PATH = REPO_ROOT / "data" / "certified" / "phase4_4_1_eligible_bars.parquet"
PRED_LEDGER = REPO_ROOT / "data" / "evaluation" / "phase5_2_prediction_ledger.jsonl"

from ml.evaluation.forward_prediction_engine import sha256_file


def test_phase5_2_3_governance_invariants():
    """Verify non-negotiable governance controls and immutable artifacts."""
    assert PILOT_PATH.exists()
    assert PILOT_PATH.stat().st_size == 433735
    assert sha256_file(PILOT_PATH) == "dbadfe99769557e7d600dbcc532fdf5b0ad5bd217d7d0acab128d317b899df1a"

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

    # Prospective prediction ledger
    assert PRED_LEDGER.exists()
    with open(PRED_LEDGER) as f:
        for line in f:
            if not line.strip():
                continue
            rec = json.loads(line)
            ts = rec.get("prediction_timestamp", "")[:10]
            assert ts >= "2026-10-16", f"Found historical observation in prospective ledger: {ts}"


def test_phase5_2_3_deliverables_and_symlinks_exist():
    """Verify all 5 Phase 5.2.3 deliverables exist in docs/ and are symlinked at root."""
    deliverables = [
        "PHASE5_2_3_FINAL_RECONCILIATION_ADDENDUM.md",
        "PHASE5_2_3_SIGNAL_LEDGER_AUDIT.json",
        "PHASE5_2_3_RANDOM_BENCHMARK_DISTRIBUTION.json",
        "PHASE5_2_3_PROSPECTIVE_PROTECTION.md",
        "PHASE5_2_3_FINAL_DECISION.md",
    ]
    for name in deliverables:
        doc_path = DOCS_DIR / name
        root_path = REPO_ROOT / name
        assert doc_path.exists(), f"Missing docs/{name}"
        assert root_path.is_symlink(), f"Missing root symlink for {name}"
        assert root_path.resolve() == doc_path.resolve(), f"Root symlink does not target docs/{name}"


def test_phase5_2_3_signal_ledger_accounting():
    """Verify exact 924-signal conservation and explanation of the 307 diff rows."""
    assert SIGNAL_AUDIT_JSON.exists()
    with open(SIGNAL_AUDIT_JSON) as f:
        data = json.load(f)

    # 307 rows in diff CSV
    assert data["file_metrics"]["total_rows"] == 307
    assert data["file_metrics"]["unique_signal_ids"] == 307
    assert data["file_metrics"]["duplicate_signal_ids"] == 0

    # Exhaustive 924-signal accounting
    events = data["event_breakdown"]
    both_exec = events["both_executed_identical_reason_accepted"]
    both_rej = events["both_rejected_identical_reason"]
    disc_status = events["discordant_execution_status"]
    orig_only = disc_status["original_executed_strict_rejected"]
    strict_only = disc_status["original_rejected_strict_executed"]
    disc_reason = events["both_rejected_differing_reasons"]["total"]

    assert both_exec == 175
    assert both_rej == 442
    assert orig_only == 106
    assert strict_only == 30
    assert disc_reason == 171

    # Conservation law
    total_signals = both_exec + both_rej + orig_only + strict_only + disc_reason
    assert total_signals == 924
    assert data["exhaustive_signal_accounting"]["exact_match"] is True

    # 307 rows decomposition
    assert orig_only + strict_only + disc_reason == 307

    # 76-trade delta
    assert orig_only - strict_only == 76


def test_phase5_2_3_random_benchmark_distribution():
    """Verify 1,000-simulation Monte Carlo statistics and Seed 42 diagnostic."""
    assert DIST_JSON.exists()
    with open(DIST_JSON) as f:
        data = json.load(f)

    assert data["metadata"]["simulation_count"] == 1000
    stats = data["distribution_statistics"]
    assert stats["mean_net_expectancy_bps"] == pytest.approx(32.57, abs=0.5)
    assert stats["median_net_expectancy_bps"] == pytest.approx(32.50, abs=0.5)
    assert stats["std_net_expectancy_bps"] == pytest.approx(21.16, abs=0.5)

    comp = data["candidate1_ridge_comparison"]
    assert comp["ridge_net_expectancy_bps"] == pytest.approx(74.24, abs=0.1)
    assert comp["ridge_percentile_in_random_distribution"] == pytest.approx(97.60, abs=0.5)
    assert comp["empirical_p_value_p_random_gte_ridge"] == pytest.approx(0.0240, abs=0.005)
    assert comp["descriptive_difference_vs_distribution_mean_bps"] == pytest.approx(41.67, abs=0.5)
    assert comp["descriptive_difference_vs_seed_42_bps"] == pytest.approx(81.65, abs=0.5)

    # Statistical inferential qualification
    assert data["inferential_qualification"]["is_statistically_established_alpha"] is False


def test_phase5_2_3_final_decision_verdicts():
    """Verify multi-part final decision and zero model promotion."""
    assert DECISION_MD.exists()
    text = DECISION_MD.read_text()

    assert "HISTORICAL RECONCILIATION CLOSED — 100% DETERMINISTIC" in text
    assert "STATISTICAL PROFITABILITY NOT CERTIFIED (UNPROVEN)" in text
    assert "ZERO MODEL PROMOTION — LIVE TRADING PROHIBITED" in text
    assert "PROSPECTIVE OBSERVATION CLEARED TO CONTINUE" in text
    assert "OBSERVATION_ONLY" in text
    assert "STOCK_BOT_LIVE_BROKER_ENABLED=false" in text
