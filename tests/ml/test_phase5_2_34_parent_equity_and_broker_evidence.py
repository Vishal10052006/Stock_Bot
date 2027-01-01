"""
Phase 5.2.34 Verification Test Suite:
Parent Equity, Broker Evidence & Block Boundary Certification.
"""

import os
import hashlib
from decimal import Decimal, ROUND_HALF_UP
import pandas as pd
import pytest

REPO_ROOT = "/home/vishal-rajbans/STOCK_MODEL/Stock_Bot"
DOCS_DIR = os.path.join(REPO_ROOT, "docs")

FROZEN_MODEL_HASHES = {
    "candidate1_ridge_5d.joblib": "dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538",
    "candidate2_logistic_5d.joblib": "bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3",
    "candidate3_histgbm_5d.joblib": "2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76",
    "candidate4_family_e_rel_strength.json": "5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3",
    "candidate5_downside_risk_logistic.joblib": "7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac",
}


def test_governance_invariants():
    """Verify non-negotiable governance state: OBSERVATION_ONLY and LIVE_BROKER=false."""
    env_live = os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower()
    assert env_live == "false", "Live broker must be strictly disabled"
    models_dir = os.path.join(REPO_ROOT, "data/models/phase5_frozen")
    for fname, exp_hash in FROZEN_MODEL_HASHES.items():
        p = os.path.join(models_dir, fname)
        assert os.path.exists(p), f"Missing frozen model: {p}"
        with open(p, "rb") as f:
            h = hashlib.sha256(f.read()).hexdigest()
        assert h == exp_hash, f"Hash mismatch for {fname}"


def test_parent_fund_equity_scope_reconciliation():
    """Verify reconciliation between Full-Fund scope (Rs 10.83M) and Multi-Tranche scope (Rs 10.29M)."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_34_PARENT_FUND_EQUITY_RECONCILIATION.csv")
    assert os.path.exists(csv_path)
    df = pd.read_csv(csv_path)

    # Full fund 100% unconstrained
    ff = df[df["accounting_scope"] == "FULL_FUND_100PCT_UNCONSTRAINED"].iloc[0]
    opening_ff = Decimal(str(ff["opening_equity_inr"]))
    net_pnl_ff = Decimal(str(ff["net_pnl_inr"]))
    closing_ff = Decimal(str(ff["closing_equity_inr"]))
    assert opening_ff + net_pnl_ff == closing_ff
    assert closing_ff == Decimal("10832694.11")

    # Multi-tranche Method B
    mt_b = df[df["accounting_scope"] == "MULTI_TRANCHE_METHOD_B_PRO_RATA"].iloc[0]
    opening_mt_b = Decimal(str(mt_b["opening_equity_inr"]))
    net_pnl_mt_b = Decimal(str(mt_b["net_pnl_inr"]))
    closing_mt_b = Decimal(str(mt_b["closing_equity_inr"]))
    assert opening_mt_b + net_pnl_mt_b == closing_mt_b
    assert closing_mt_b == Decimal("10293383.46")

    # Multi-tranche Method A
    mt_a = df[df["accounting_scope"] == "MULTI_TRANCHE_METHOD_A_INTEGER"].iloc[0]
    opening_mt_a = Decimal(str(mt_a["opening_equity_inr"]))
    net_pnl_mt_a = Decimal(str(mt_a["net_pnl_inr"]))
    closing_mt_a = Decimal(str(mt_a["closing_equity_inr"]))
    assert opening_mt_a + net_pnl_mt_a == closing_mt_a
    assert closing_mt_a == Decimal("10288921.49")


def test_tranche_equity_timeline_and_conservation():
    """Verify chronological timeline across Blocks 1-3 and equity conservation."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_34_TRANCHE_EQUITY_TIMELINE.csv")
    assert os.path.exists(csv_path)
    df = pd.read_csv(csv_path)

    # Check Method B Tranche 0 closing
    t0_b = df[df["tranche_id"] == "TRANCHE_0_METHOD_B"].iloc[0]
    assert Decimal(str(t0_b["post_block_3_closing_equity_inr"])) == Decimal("2293227.10")

    # Check Idle Cash Tranches (1-4)
    idle = df[df["tranche_id"] == "TRANCHES_1_TO_4_IDLE_CASH"].iloc[0]
    assert Decimal(str(idle["post_block_3_closing_equity_inr"])) == Decimal("8000156.36")

    # Sum of Tranche 0 + Idle Cash == Total Fund Equity
    total_b = df[df["tranche_id"] == "TOTAL_FUND_METHOD_B"].iloc[0]
    assert Decimal(str(t0_b["post_block_3_closing_equity_inr"])) + Decimal(str(idle["post_block_3_closing_equity_inr"])) == Decimal(str(total_b["post_block_3_closing_equity_inr"]))
    assert Decimal(str(total_b["post_block_3_closing_equity_inr"])) == Decimal("10293383.46")


def test_turnover_changelog_and_raw_data_lineage():
    """Verify transaction-level changelog: sell turnover is Rs 10,865,220.00 (-Rs 2.80 delta)."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_34_TURNOVER_CHANGELOG.csv")
    assert os.path.exists(csv_path)
    df = pd.read_csv(csv_path)

    sbin_row = df[df["trade_id"] == "SELL_SBIN_PARENT"].iloc[0]
    assert Decimal(str(sbin_row["corrected_authentic_turnover"])) == Decimal("5440772.40")

    axis_row = df[df["trade_id"] == "SELL_AXIS_PARENT"].iloc[0]
    assert Decimal(str(axis_row["corrected_authentic_turnover"])) == Decimal("5424447.60")

    tot_row = df[df["trade_id"] == "TOTAL_SELL_TURNOVER_PORTFOLIO"].iloc[0]
    assert Decimal(str(tot_row["corrected_authentic_turnover"])) == Decimal("10865220.00")
    assert Decimal(str(tot_row["reported_in_phase_5_2_32_turnover"])) == Decimal("10865222.80")
    assert Decimal(str(tot_row["turnover_delta_inr"])) == Decimal("-2.80")


def test_final_payable_cost_ledger_separation():
    """Verify separation of pure cash payable friction (Rs 23,285.87) vs non-cash slippage (Rs 10,432.02)."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_34_FINAL_PAYABLE_COST_LEDGER.csv")
    assert os.path.exists(csv_path)
    df = pd.read_csv(csv_path)

    cash_subtotal = df[df["cost_head"] == "SUBTOTAL_CASH_OUTFLOW_FRICTION"].iloc[0]
    assert Decimal(str(cash_subtotal["rule_4_contract_note_payable_inr"])) == Decimal("23285.87")

    slippage = df[df["cost_head"] == "MODELED_SLIPPAGE_5BPS"].iloc[0]
    assert Decimal(str(slippage["rule_4_contract_note_payable_inr"])) == Decimal("10432.02")

    tot = df[df["cost_head"] == "TOTAL_COMPREHENSIVE_FRICTION"].iloc[0]
    assert Decimal(str(tot["rule_4_contract_note_payable_inr"])) == Decimal("33717.89")
    assert Decimal(str(tot["paise_rounded_inr"])) == Decimal("33717.92")


def test_bps_denominator_schedule():
    """Verify BPS schedule calculations across distinct bases."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_34_BPS_DENOMINATOR_AUDIT.csv")
    assert os.path.exists(csv_path)
    df = pd.read_csv(csv_path)

    tot_row = df[df["cost_category"].str.startswith("TOTAL_COMPREHENSIVE_FRICTION")].iloc[0]
    assert "33.7219 bps" in tot_row["buy_turnover_bps (Base Rs 9,998,808)"]
    assert "31.0329 bps" in tot_row["sell_turnover_bps (Base Rs 10,865,220)"]
    assert "16.1608 bps" in tot_row["combined_turnover_bps (Base Rs 20,864,028)"]
    assert "33.7179 bps" in tot_row["total_initial_capital_bps (Base Rs 10,000,000)"]


def test_block_2_boundary_reconciliation():
    """Verify Block 2 ended strictly on November 03, 2026 at 15:30 close, correcting Nov 04 narrative error."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_34_BLOCK_BOUNDARY_RECONCILIATION.csv")
    assert os.path.exists(csv_path)
    df = pd.read_csv(csv_path)

    b2 = df[df["block_id"] == "BLOCK_02"].iloc[0]
    assert b2["signal_date"] == "2026-10-27"
    assert "2026-10-28" in b2["entry_timestamp"]
    assert "2026-11-03" in b2["exit_timestamp"]
    assert "2026-11-04" not in b2["exit_timestamp"]
    assert b2["settlement_status"] == "SETTLED"


def test_block_4_in_progress_and_gate_control():
    """Verify Block 4 is IN_PROGRESS and premature settlement is strictly blocked."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_34_BLOCK_BOUNDARY_RECONCILIATION.csv")
    assert os.path.exists(csv_path)
    df = pd.read_csv(csv_path)

    b4 = df[df["block_id"] == "BLOCK_04"].iloc[0]
    assert b4["settlement_status"] == "IN_PROGRESS"
    assert b4["candidate_1_net_return"] == "PENDING_MATURITY"

    # Check 40-block gate progress: exactly 3 settled
    settled = (df["settlement_status"] == "SETTLED").sum()
    assert settled == 3
    in_prog = (df["settlement_status"] == "IN_PROGRESS").sum()
    assert in_prog == 1
    unelapsed = (df["settlement_status"] == "AWAITING_FUTURE_SESSIONS").sum()
    assert unelapsed == 36
    assert settled + in_prog + unelapsed == 40


def test_stt_broker_evidence_audit_report():
    """Verify STT Broker Evidence Audit report exists and explicitly marks physical settlement uncertified."""
    md_path = os.path.join(DOCS_DIR, "PHASE5_2_34_STT_BROKER_EVIDENCE_AUDIT.md")
    assert os.path.exists(md_path)
    with open(md_path, "r") as f:
        content = f.read()
    assert "Rule 4" in content
    assert "MODELED_STATUTORY_ASSUMPTION" in content
    assert "physical broker settlement is EXPLICITLY NOT CERTIFIED" in content
