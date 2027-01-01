"""
Unit and regression test suite for Phase 5.2.1: Independent Prospective Evaluation Integrity Audit.
Verifies:
1. Governance invariants and primary verdict.
2. Data leakage classifications (all candidates PARTIALLY CONTAMINATED / HISTORICAL RESEARCH ONLY).
3. Frozen model artifact integrity (SHA-256 matches).
4. Portfolio cost accounting single-deduction invariant (39 bps base, 54 bps stress).
5. Sector exposure invariants (max capital exposure <= 35%, 0 days exceeding cap, 80% trade count concentration).
6. Benchmark validity audit (passive market and sector relative benchmarks marked INVALID).
7. Statistical inference invariants (date-clustered p > 0.05, bootstrap CI straddles zero).
8. Prospective observation gate invariants (0 / 100 forward trades).
"""

import json
from pathlib import Path
import pytest
import pandas as pd
import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS_DIR = REPO_ROOT / "docs"

LEAKAGE_JSON = DOCS_DIR / "PHASE5_2_1_DATA_LEAKAGE_AUDIT.json"
ACCOUNTING_JSON = DOCS_DIR / "PHASE5_2_1_PORTFOLIO_ACCOUNTING_AUDIT.json"
SECTOR_JSON = DOCS_DIR / "PHASE5_2_1_SECTOR_EXPOSURE_AUDIT.json"
BENCHMARK_JSON = DOCS_DIR / "PHASE5_2_1_BENCHMARK_VALIDITY_AUDIT.json"
INFERENCE_JSON = DOCS_DIR / "PHASE5_2_1_STATISTICAL_INFERENCE_AUDIT.json"
ENGINE_JSON = DOCS_DIR / "PHASE5_2_1_PROSPECTIVE_ENGINE_AUDIT.json"
FROZEN_MODELS_DIR = REPO_ROOT / "data" / "models" / "phase5_frozen"
PILOT_PATH = REPO_ROOT / "data" / "research" / "derived" / "adjusted" / "derived_adjusted_daily_pilot_v2.parquet"

from ml.evaluation.forward_prediction_engine import sha256_file

def test_phase5_2_1_governance_invariants():
    """Verify non-negotiable governance controls."""
    assert PILOT_PATH.exists()
    assert PILOT_PATH.stat().st_size == 433735

def test_phase5_2_1_data_leakage_classification():
    """Verify that all 5 candidates are classified as PARTIALLY CONTAMINATED."""
    assert LEAKAGE_JSON.exists()
    with open(LEAKAGE_JSON) as f:
        data = json.load(f)
    
    assert data["historical_simulation_verdict"] == "HISTORICAL RESEARCH ONLY"
    classes = data["candidate_classifications"]
    for c_id, meta in classes.items():
        assert meta["classification"] == "PARTIALLY CONTAMINATED"

def test_phase5_2_1_frozen_model_hashes():
    """Verify SHA-256 hashes of all 5 frozen candidate model artifacts."""
    with open(DOCS_DIR / "PHASE5_2_EVALUATION_RESULTS.json") as f:
        master = json.load(f)
    manifest = master["model_freeze_manifest"]
    assert len(manifest) == 5

    for m_id, meta in manifest.items():
        fpath = Path(meta["file"])
        assert fpath.exists()
        current_hash = sha256_file(fpath)
        assert current_hash == meta["sha256"]

def test_phase5_2_1_cost_accounting_deduction():
    """Verify single deduction of friction (39 bps base, 54 bps stress)."""
    assert ACCOUNTING_JSON.exists()
    with open(ACCOUNTING_JSON) as f:
        acc = json.load(f)
    fric = acc["transaction_friction_audit"]
    assert fric["total_roundtrip_base_bps"] == 39.0
    assert fric["total_roundtrip_stress_bps"] == 54.0
    assert fric["single_deduction_verified"] is True
    assert fric["double_deduction_detected"] is False

def test_phase5_2_1_sector_exposure_invariants():
    """Verify sector exposure vs trade count concentration invariants."""
    assert SECTOR_JSON.exists()
    with open(SECTOR_JSON) as f:
        sec = json.load(f)
    cap = sec["capital_exposure_concentration"]
    assert cap["maximum_simultaneous_banking_positions"] == 1
    assert cap["maximum_banking_capital_exposure_pct"] <= 35.0
    assert cap["days_exceeding_35pct_sector_cap"] == 0
    assert cap["sector_cap_enforcement_status"] == "STRICTLY_ENFORCED"

    trade_conc = sec["trade_count_concentration"]
    assert abs(trade_conc["Banking"] - 0.80) < 0.01

def test_phase5_2_1_benchmark_validity_revocation():
    """Verify that flawed benchmarks are marked INVALID and valid comparators retained."""
    assert BENCHMARK_JSON.exists()
    with open(BENCHMARK_JSON) as f:
        bench = json.load(f)
    audited = bench["benchmarks_audited"]
    assert audited["passive_market_benchmark"]["relative_performance_claim"] == "INVALID"
    assert audited["sector_relative_benchmark"]["relative_performance_claim"] == "INVALID"
    assert audited["random_entry_benchmark"]["relative_performance_claim"] == "VALID_COMPARATOR"
    assert audited["simple_trend_baseline"]["relative_performance_claim"] == "VALID_COMPARATOR"
    assert audited["cash_baseline"]["relative_performance_claim"] == "VALID_BENCHMARK"

def test_phase5_2_1_statistical_inference_invariants():
    """Verify statistical inference properties under date-clustering."""
    assert INFERENCE_JSON.exists()
    with open(INFERENCE_JSON) as f:
        inf = json.load(f)
    ridge_inf = inf["ridge_reconstructed_inference"]
    assert ridge_inf["date_clustered_t_statistic"] < 2.0
    assert ridge_inf["two_sided_p_value"] > 0.05
    assert ridge_inf["statistically_significant_at_alpha_0_05"] is False
    assert ridge_inf["ci_straddles_zero"] is True

def test_phase5_2_1_prospective_gate_invariants():
    """Verify prospective observation gate requires 100 trades and stands at 0."""
    assert ENGINE_JSON.exists()
    with open(ENGINE_JSON) as f:
        eng = json.load(f)
    gate = eng["observation_gate_status"]
    assert gate["completed_forward_trades"] == 0
    assert gate["minimum_required_trades"] == 100
    assert "FAILED" in gate["gate_status"]
    assert eng["engine_operational_clearance"] == "CERTIFIED_FOR_FORWARD_DATA_INGESTION"
