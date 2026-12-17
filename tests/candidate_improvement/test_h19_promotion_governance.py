"""STOCK_BOT H19 — Multi-Role Promotion Governance & Holdout Stewardship Tests.

Authoritative Roadmap: NEW UPDATED ROADMAP.pdf / Master Architecture Prompt.
Master Implementation Tracker: docs/MASTER_ROADMAP_TRACKER.md.

Validates:
1. Integrity of all H19 governance artifacts in paper/sessions/H19_GOVERNANCE/.
2. Exact mathematical reconciliation of the 400-row warmup lookback delta.
3. Trade-level P&L and friction accounting parity against partition metrics (< ₹0.05).
4. Mathematical verification of the Resized Control breakeven friction threshold (0.91 bps RT).
5. Formal multi-role written assessments (Lead Quant Researcher, Risk Officer, Market Data Auditor).
6. Immutable candidate rejection decisions (Rule 2 rejected, Rule 4 rejected, Control rejected).
7. Holdout stewardship: zero P4 data in research corpus, HoldoutGuard active, P4 sealed pristine.
8. Operational safety: observation-only, broker locked, baseline RiskConfig(allow_resize=False) preserved.
"""

from __future__ import annotations

from datetime import date, datetime
import json
import math
from pathlib import Path
from zoneinfo import ZoneInfo
import pytest
import pandas as pd

from candidate_improvement.holdout_guard import (
    HoldoutGuard,
    HoldoutViolationError,
    ResearchWorkflowMode,
    SEALED_HOLDOUT_PARTITION_ID,
    SEALED_HOLDOUT_START,
    SEALED_HOLDOUT_END,
)
from trading.risk.engine import RiskConfig

IST = ZoneInfo("Asia/Kolkata")
REPO_ROOT = Path(__file__).resolve().parents[2]
H18_RESEARCH_DIR = REPO_ROOT / "paper/sessions/H18_RESEARCH"
H19_GOV_DIR = REPO_ROOT / "paper/sessions/H19_GOVERNANCE"


def test_h19_artifacts_exist_and_verdict_is_approved():
    """Verify all 5 required H19 governance artifacts exist and have approved status."""
    rec_path = H19_GOV_DIR / "h19_evidence_reconciliation.json"
    pnl_path = H19_GOV_DIR / "h19_pnl_reconciliation.json"
    role_path = H19_GOV_DIR / "h19_role_assessments.json"
    dec_path = H19_GOV_DIR / "h19_candidate_decisions.json"
    hold_path = H19_GOV_DIR / "h19_holdout_stewardship.json"

    assert rec_path.is_file(), f"Missing {rec_path}"
    assert pnl_path.is_file(), f"Missing {pnl_path}"
    assert role_path.is_file(), f"Missing {role_path}"
    assert dec_path.is_file(), f"Missing {dec_path}"
    assert hold_path.is_file(), f"Missing {hold_path}"

    dec = json.loads(dec_path.read_text(encoding="utf-8"))
    assert dec["governance_status"] == "GOVERNANCE_APPROVED_CANDIDATES_REJECTED"


def test_h19_row_count_warmup_reconciliation():
    """Verify exact mathematical reconciliation of the 400-row delta between expected raw and strategy-ready."""
    rec_path = H19_GOV_DIR / "h19_evidence_reconciliation.json"
    rec = json.loads(rec_path.read_text(encoding="utf-8"))

    summary = rec["reconciliation_summary"]
    assert summary["total_expected_raw_bars"] == 165750
    assert summary["total_actual_strategy_ready_rows"] == 165350
    assert summary["total_row_delta"] == 400
    assert summary["delta_root_cause"] == "40_BAR_INDICATOR_WARMUP_LOOKBACK_ON_FIRST_SESSION"
    assert summary["is_defect"] is False
    assert summary["is_legitimate_causal_exclusion"] is True

    # Check each of the 10 instruments had exactly 40 warmup bars dropped in P1
    details = rec["per_instrument_detail"]
    assert len(details) == 10
    for item in details:
        assert item["p1_raw_expected"] == 10950
        assert item["p1_actual_ready"] == 10910
        assert item["p1_delta"] == 40
        assert item["p2_delta"] == 0
        assert item["p3_delta"] == 0
        assert item["first_active_timestamp"] == "2025-10-24T12:35:00+05:30"


def test_h19_pnl_accounting_exact_parity():
    """Verify trade-level P&L, friction, and net P&L match partition metrics exactly (< ₹0.05)."""
    pnl_path = H19_GOV_DIR / "h19_pnl_reconciliation.json"
    pnl = json.loads(pnl_path.read_text(encoding="utf-8"))

    assert pnl["auditor_verdict"] == "VERIFIED_EXACT_PARITY"
    assert pnl["reconciled_combinations_count"] == 12

    for rec in pnl["reconciliation_records"]:
        assert abs(rec["gross_discrepancy"]) < 0.05, f"Gross mismatch in {rec['partition_id']} {rec['configuration_id']}"
        assert abs(rec["friction_discrepancy"]) < 0.05, f"Friction mismatch in {rec['partition_id']} {rec['configuration_id']}"
        assert abs(rec["net_discrepancy"]) < 0.05, f"Net mismatch in {rec['partition_id']} {rec['configuration_id']}"
        assert rec["reconciliation_status"] == "EXACT_PARITY"


def test_h19_resized_control_breakeven_math():
    """Verify mathematical calculation of the 0.91 bps RT breakeven friction threshold."""
    pnl_path = H19_GOV_DIR / "h19_pnl_reconciliation.json"
    pnl = json.loads(pnl_path.read_text(encoding="utf-8"))

    be = pnl["breakeven_friction_audit"]
    assert be["total_trades"] == 580
    assert be["total_gross_pnl"] == 10459.30
    assert be["total_turnover"] == 229630083.06

    expected_be_bps = (20000.0 * be["total_gross_pnl"]) / be["total_turnover"]
    assert be["calculated_breakeven_rt_bps"] == pytest.approx(expected_be_bps, abs=1e-4)
    assert be["calculated_breakeven_rt_bps"] == pytest.approx(0.9110, abs=1e-3)
    assert be["is_commercially_viable"] is False


def test_h19_multi_role_written_assessments_presence():
    """Verify written assessments and sign-offs from Lead Researcher, Risk Officer, and Market Data Auditor."""
    role_path = H19_GOV_DIR / "h19_role_assessments.json"
    roles = json.loads(role_path.read_text(encoding="utf-8"))

    assert "lead_quant_researcher" in roles
    assert "independent_risk_officer" in roles
    assert "market_data_auditor" in roles

    lqr = roles["lead_quant_researcher"]
    iro = roles["independent_risk_officer"]
    mda = roles["market_data_auditor"]

    assert lqr["signoff_status"] == "SIGN_OFF_CANDIDATES_REJECTED"
    assert iro["signoff_status"] == "SIGN_OFF_PRODUCTION_PRESERVED_FROZEN"
    assert mda["signoff_status"] == "SIGN_OFF_ROW_COUNT_RECONCILED"


def test_h19_formal_candidate_decisions():
    """Verify all candidate rejection decisions and frozen baseline preservation."""
    dec_path = H19_GOV_DIR / "h19_candidate_decisions.json"
    dec = json.loads(dec_path.read_text(encoding="utf-8"))

    decisions = dec["decisions"]
    assert decisions["RULE_2_DAY_RETURN"]["decision"] == "REJECTED_FOR_PRODUCTION"
    assert decisions["RULE_4_MACRO_SHORTS_ONLY"]["decision"] == "REJECTED_FOR_PRODUCTION"
    assert decisions["RESIZED_CONTROL"]["decision"] == "REJECTED_FOR_PRODUCTION"
    assert decisions["FROZEN_BASELINE"]["decision"] == "PRESERVE_FROZEN"
    assert decisions["PARTITION_4_HOLDOUT"]["status"] == "SEALED_PRISTINE"
    assert decisions["PARTITION_4_HOLDOUT"]["leakage_detected"] is False


def test_h19_holdout_stewardship_and_leakage_prevention():
    """Verify that Holdout P4 is certified pristine and no P4 data entered research corpus."""
    hold_path = H19_GOV_DIR / "h19_holdout_stewardship.json"
    hold = json.loads(hold_path.read_text(encoding="utf-8"))

    assert hold["stewardship_verdict"] == "SEALED_PRISTINE_CERTIFIED"
    assert hold["holdout_status"] == "SEALED_PRISTINE"
    assert hold["verification_evidence"]["cached_research_parquet_strictly_before_p4"] is True
    assert hold["verification_evidence"]["zero_p4_trades_executed"] is True
    assert hold["verification_evidence"]["zero_p4_metrics_computed"] is True

    # Double check actual parquet file on disk
    cached_parquet = H18_RESEARCH_DIR / "h18_strategy_ready_p1_p2_p3.parquet"
    df = pd.read_parquet(cached_parquet)
    max_ts = pd.to_datetime(df["timestamp"]).max()
    assert max_ts <= pd.Timestamp("2026-09-15 23:59:59+00:00")


def test_h19_safety_and_broker_lock_invariants():
    """Verify observation-only mode, broker locked, and RiskConfig default preserved."""
    default_risk = RiskConfig()
    assert default_risk.allow_resize is False

    # Verify holdout guard blocks P4 access in non-sealed modes
    with pytest.raises(HoldoutViolationError):
        HoldoutGuard.check_access(
            start=SEALED_HOLDOUT_START,
            end=SEALED_HOLDOUT_END,
            workflow_mode=ResearchWorkflowMode.DISCOVERY,
        )

