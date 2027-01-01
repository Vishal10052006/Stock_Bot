"""STOCK_BOT H20 — Evidence Closure and Research Reset Regression Suite.

Verifies evidence reconciliation, governance invariants, trade accounting parity,
friction sensitivity calculations, and research backlog integrity.
"""

from __future__ import annotations

import json
from pathlib import Path
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
H20_DIR = REPO_ROOT / "paper/sessions/H20_RESEARCH"
DOCS_DIR = REPO_ROOT / "docs"


@pytest.fixture(scope="module")
def h20_evidence():
    path = H20_DIR / "h20_evidence_reconciliation.json"
    assert path.exists(), f"Missing required artifact: {path}"
    with open(path) as f:
        return json.load(f)


@pytest.fixture(scope="module")
def h20_governance():
    path = H20_DIR / "h20_governance_verification.json"
    assert path.exists(), f"Missing required artifact: {path}"
    with open(path) as f:
        return json.load(f)


@pytest.fixture(scope="module")
def h20_backlog():
    path = H20_DIR / "h20_research_backlog.json"
    assert path.exists(), f"Missing required artifact: {path}"
    with open(path) as f:
        return json.load(f)


def test_h20_row_count_and_warmup_reconciliation(h20_evidence):
    """Verify exact 400-row reconciliation and per-instrument coverage."""
    assert h20_evidence["total_expected_raw_bars"] == 165750
    assert h20_evidence["total_actual_strategy_ready_rows"] == 165350
    assert h20_evidence["total_row_delta"] == 400

    p_breakdown = h20_evidence["partition_breakdown"]
    assert p_breakdown["P1_IN_SAMPLE_DISCOVERY"]["excluded_warmup_rows"] == 400
    assert p_breakdown["P1_IN_SAMPLE_DISCOVERY"]["actual_strategy_ready_rows"] == 109100
    assert p_breakdown["P2_WALK_FORWARD_INTERMEDIATE"]["excluded_warmup_rows"] == 0
    assert p_breakdown["P2_WALK_FORWARD_INTERMEDIATE"]["actual_strategy_ready_rows"] == 33000
    assert p_breakdown["P3_PREVIOUSLY_OBSERVED_BEAR"]["excluded_warmup_rows"] == 0
    assert p_breakdown["P3_PREVIOUSLY_OBSERVED_BEAR"]["actual_strategy_ready_rows"] == 23250

    per_symbol = h20_evidence["per_symbol_detail"]
    assert len(per_symbol) == 10
    for sym, details in per_symbol.items():
        assert details["p1_warmup_excluded"] == 40
        assert details["p2_warmup_excluded"] == 0
        assert details["p3_warmup_excluded"] == 0


def test_h20_trade_accounting_parity(h20_evidence):
    """Verify 100% exact trade-level accounting parity across all 12 combinations."""
    trade_audit = h20_evidence["trade_accounting_parity"]
    assert trade_audit["total_trades_audited"] == 1570
    assert trade_audit["total_combinations_audited"] == 12
    assert trade_audit["all_combinations_verified_exact_parity"] is True

    for comb in trade_audit["combinations"]:
        assert comb["is_parity_verified"] is True
        assert comb["delta_gross_pnl"] < 1e-4
        assert comb["delta_net_pnl"] < 1e-4
        assert comb["delta_friction"] < 1e-4


def test_h20_breakeven_friction_and_tier_defect_audit(h20_evidence):
    """Verify Resized Control breakeven calculation and tier labeling discrepancy audit."""
    fric_audit = h20_evidence["friction_sensitivity_audit"]
    rc_breakeven = fric_audit["resized_control_breakeven"]

    assert rc_breakeven["trades_count"] == 580
    assert abs(rc_breakeven["breakeven_friction_bps_rt"] - 0.91097) < 0.001
    assert rc_breakeven["statutory_floor_nse_cash_bps_rt"] == 2.47
    assert rc_breakeven["statutory_gap_ratio"] > 2.70

    label_defect = fric_audit["friction_tier_labeling_defect_audit"]
    assert label_defect["code_parameters"]["rt_bps"] == 6.0
    assert label_defect["recomputed_true_4bps_rt"]["is_still_loss"] is True
    assert label_defect["recomputed_true_4bps_rt"]["net_pnl"] < 0


def test_h20_governance_invariants(h20_governance):
    """Verify broker lock, operational mode, baseline frozen, and P4 sealing."""
    assert h20_governance["broker_lock_verified"] is True
    assert h20_governance["operational_mode"] == "OBSERVATION_ONLY"
    assert h20_governance["production_baseline"]["allow_resize"] is False
    assert h20_governance["production_baseline"]["status"] == "FROZEN_BASELINE"

    holdout = h20_governance["holdout_stewardship"]
    assert holdout["holdout_seal_status"] == "SEALED_PRISTINE"
    assert holdout["p4_trades_executed"] == 0
    assert holdout["strictly_prior_to_holdout"] is True

    decisions = h20_governance["candidate_decisions_reaffirmed"]
    assert decisions["RULE_2_DAY_RETURN"]["decision"] == "REJECTED_FOR_PRODUCTION"
    assert decisions["RULE_4_MACRO_SHORTS_ONLY"]["decision"] == "REJECTED_FOR_PRODUCTION"
    assert decisions["RESIZED_CONTROL"]["decision"] == "REJECTED_FOR_PRODUCTION"
    assert decisions["FROZEN_BASELINE"]["decision"] == "PRESERVE_FROZEN"

    assert "NOT claimed to be profitable" in h20_governance["baseline_profitability_caveat"]


def test_h20_research_backlog_integrity(h20_backlog):
    """Verify structured, ranked research backlog meets all specifications."""
    assert h20_backlog["governance_mode"] == "RESEARCH_RESET"
    assert h20_backlog["p4_holdout_status"] == "SEALED_PRISTINE"

    hypotheses = h20_backlog["hypotheses"]
    assert len(hypotheses) == 4

    ranks = [h["rank"] for h in hypotheses]
    assert ranks == [1, 2, 3, 4]

    required_keys = [
        "rank", "hypothesis_id", "title", "rationale", "required_data",
        "permitted_partitions", "primary_evaluation_metric", "falsification_criterion",
        "cost_and_risk_assumptions", "multiple_testing_controls", "decision_gates"
    ]
    for h in hypotheses:
        for k in required_keys:
            assert k in h, f"Missing key {k} in hypothesis {h.get('hypothesis_id')}"
        assert "P4" not in h["permitted_partitions"], "P4 cannot be permitted for discovery"
        assert h["cost_and_risk_assumptions"]["friction_bps_rt"] == 14.0


def test_h20_report_and_artifact_presence():
    """Verify all H20 report and session artifacts exist."""
    assert (DOCS_DIR / "H20_EVIDENCE_CLOSURE_AND_RESEARCH_RESET_REPORT.md").exists()
    assert (H20_DIR / "h20_evidence_reconciliation.json").exists()
    assert (H20_DIR / "h20_governance_verification.json").exists()
    assert (H20_DIR / "h20_research_backlog.json").exists()

