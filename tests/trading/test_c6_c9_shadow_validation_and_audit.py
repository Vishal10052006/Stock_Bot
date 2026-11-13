"""Phase 4.5: Validation and statistical audit test suite.

Validates that:
1. C5, C6, C7, C8, and C9 results are independently reconstructed and verified.
2. Prospective session boundaries are strictly enforced (historical sessions cannot count as prospective).
3. Shadow observation ledgers maintain complete state isolation.
4. Four-way categorical statistical distinction is strictly honored (no premature statistical superiority claim).
5. Outlier sensitivity (top-1 and top-3 jackknife) correctly differentiates C6 from C5.
6. Live broker lock and production champion remain unmodified.
"""

import json
from pathlib import Path
import pytest

from scripts.audit_c6_c9_statistical_robustness import perform_statistical_audit
from scripts.run_c6_c9_shadow_observation_engine import (
    HISTORICAL_CUTOFF_TIMESTAMP,
    ShadowObservationManager,
)

EXPECTED_C5_SHA256 = "ea1ed09a75446ab7ec93225984cc24e0a578bb4f0edc3d4019de8d2eaf5d63df"


def test_independent_reconstruction_of_all_candidates():
    """Verify that all 5 candidates reconstruct exact expected metrics."""
    audit_data = perform_statistical_audit()
    cands = audit_data["candidates"]

    # C5 Benchmark
    c5 = cands["C5"]["summary"]
    assert c5["trade_count"] == 62
    assert c5["win_count"] == 33
    assert c5["loss_count"] == 29
    assert c5["win_rate_pct"] == 53.23
    assert c5["net_expectancy_r"] == 0.0659
    assert c5["profit_factor"] == 1.37
    assert c5["max_drawdown_r"] == 6.14

    # C6 Challenger
    c6 = cands["C6"]["summary"]
    assert c6["trade_count"] == 41
    assert c6["win_count"] == 24
    assert c6["loss_count"] == 17
    assert c6["win_rate_pct"] == 58.54
    assert c6["net_expectancy_r"] == 0.1854
    assert c6["profit_factor"] == 2.30
    assert c6["max_drawdown_r"] == 2.13

    # C7 Challenger
    c7 = cands["C7"]["summary"]
    assert c7["trade_count"] == 37
    assert c7["win_count"] == 20
    assert c7["loss_count"] == 17
    assert c7["net_expectancy_r"] == 0.0695

    # C8 Challenger
    c8 = cands["C8"]["summary"]
    assert c8["trade_count"] == 32
    assert c8["win_count"] == 22
    assert c8["loss_count"] == 10
    assert c8["win_rate_pct"] == 68.75
    assert c8["net_expectancy_r"] == 0.1606

    # C9 Challenger
    c9 = cands["C9"]["summary"]
    assert c9["trade_count"] == 13
    assert c9["win_count"] == 11
    assert c9["loss_count"] == 2
    assert c9["win_rate_pct"] == 84.62
    assert c9["net_expectancy_r"] == 0.4898


def test_outlier_sensitivity_jackknife():
    """Verify that jackknife analysis correctly identifies C5 collapse vs C6 persistence."""
    audit_data = perform_statistical_audit()
    cands = audit_data["candidates"]

    # C5 collapses without top 3 wins
    c5_sens = cands["C5"]["outlier_sensitivity"]
    assert c5_sens["remains_positive_without_top_1"] is True
    assert c5_sens["remains_positive_without_top_3"] is False
    assert c5_sens["expectancy_without_top_3_r"] < 0.0

    # C6 remains strongly positive even without top 3 wins
    c6_sens = cands["C6"]["outlier_sensitivity"]
    assert c6_sens["remains_positive_without_top_1"] is True
    assert c6_sens["remains_positive_without_top_3"] is True
    assert c6_sens["expectancy_without_top_3_r"] > 0.05


def test_four_way_categorical_distinction():
    """Verify that statistical superiority is NOT prematurely claimed."""
    audit_data = perform_statistical_audit()
    evals = audit_data["four_way_evaluations"]

    # C6
    c6_ev = evals["C6"]
    assert c6_ev["category_1_expectancy_above_zero"] is True
    assert c6_ev["category_2_expectancy_above_c5"] is True
    # Statistical superiority must be FALSE because paired p > adjusted alpha
    assert c6_ev["category_3_statistical_superiority_established"] is False
    assert c6_ev["category_4_practical_trading_suitability"] is True

    # C9
    c9_ev = evals["C9"]
    assert c9_ev["category_1_expectancy_above_zero"] is True
    assert c9_ev["category_2_expectancy_above_c5"] is True
    assert c9_ev["category_3_statistical_superiority_established"] is False
    # C9 practical suitability is FALSE due to sample size N=13 < 30
    assert c9_ev["category_4_practical_trading_suitability"] is False


def test_prospective_session_boundary_enforcement():
    """Verify that historical sessions cannot count toward prospective validation milestones."""
    mgr = ShadowObservationManager()

    # Historical session dates must NOT be prospective
    assert mgr.is_prospective_session("2026-08-03") is False
    assert mgr.is_prospective_session("2026-08-25") is False
    assert mgr.is_prospective_session("2026-09-15") is False

    # Dates after the historical cutoff ARE prospective
    assert mgr.is_prospective_session("2026-09-16") is True
    assert mgr.is_prospective_session("2026-09-20") is True


def test_shadow_ledgers_state_isolation(tmp_path: Path):
    """Verify that C5, C6, and C9 ledgers are strictly isolated."""
    mgr = ShadowObservationManager(base_dir=tmp_path)
    reg = mgr.load_registry()

    assert reg["c6_milestone"]["completed_prospective_sessions"] == 0
    assert reg["c9_milestone"]["completed_prospective_trades"] == 0

    # Ensure 3 distinct ledger files exist
    assert (tmp_path / "c5_shadow_ledger.json").exists()
    assert (tmp_path / "c6_shadow_ledger.json").exists()
    assert (tmp_path / "c9_shadow_ledger.json").exists()


def test_governance_safety_and_broker_lock():
    """Verify that live broker execution remains disabled across all configurations."""
    # Check C5 spec
    with open("candidate_improvement/candidate_c5_frozen_spec.json") as f:
        c5_data = json.load(f)
    assert c5_data.get("live_broker_locked") is True
    assert c5_data.get("spec_sha256") == EXPECTED_C5_SHA256

    # Check shadow registry
    with open("data/shadow/shadow_observation_registry.json") as f:
        reg_data = json.load(f)
    assert reg_data.get("live_broker_locked") is True
