"""
Phase 5.2.35 Verification Test Suite:
Tranche Equity Bridge, Signal Lineage & Final Cost Rounding Audit.
"""

import os
import json
import hashlib
from decimal import Decimal
import pandas as pd
import pytest

REPO_ROOT = "/home/vishal-rajbans/STOCK_MODEL/Stock_Bot"
DOCS_DIR = os.path.join(REPO_ROOT, "docs")
DATA_DIR = os.path.join(REPO_ROOT, "data")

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
    models_dir = os.path.join(DATA_DIR, "models/phase5_frozen")
    for fname, exp_hash in FROZEN_MODEL_HASHES.items():
        p = os.path.join(models_dir, fname)
        assert os.path.exists(p), f"Missing frozen model: {p}"
        with open(p, "rb") as f:
            h = hashlib.sha256(f.read()).hexdigest()
        assert h == exp_hash, f"Hash mismatch for {fname}"


def test_tranche_equity_reconciliation_and_plug_resolution():
    """Verify Tranche 0 chronological equity bridge and resolution of historical plugs."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_35_TRANCHE_EQUITY_RECONCILIATION.csv")
    assert os.path.exists(csv_path)
    df = pd.read_csv(csv_path)

    # Method B Chronological Roll
    row_b = df[df["framework"] == "CHRONOLOGICAL_ROLL_METHOD_B"].iloc[0]
    assert Decimal(str(row_b["opening_balance_inr"])) == Decimal("2000000.00")
    assert Decimal(str(row_b["block_1_pnl_inr"])) == Decimal("24310.00")
    assert Decimal(str(row_b["equity_post_block_1_inr"])) == Decimal("2024310.00")
    assert Decimal(str(row_b["block_2_pnl_inr"])) == Decimal("87844.26")
    assert Decimal(str(row_b["equity_post_block_2_inr"])) == Decimal("2112154.26")
    assert Decimal(str(row_b["block_3_net_pnl_inr"])) == Decimal("166538.82")
    assert Decimal(str(row_b["authentic_closing_equity_inr"])) == Decimal("2278693.08")
    assert Decimal(str(row_b["stale_reported_equity_inr"])) == Decimal("2293227.10")
    assert Decimal(str(row_b["unexplained_gap_in_prior_phases_inr"])) == Decimal("14534.02")

    # Method A Chronological Roll
    row_a = df[df["framework"] == "CHRONOLOGICAL_ROLL_METHOD_A"].iloc[0]
    assert Decimal(str(row_a["opening_balance_inr"])) == Decimal("2000000.00")
    assert Decimal(str(row_a["equity_post_block_2_inr"])) == Decimal("2112154.26")
    assert Decimal(str(row_a["block_3_net_pnl_inr"])) == Decimal("166726.08")
    assert Decimal(str(row_a["authentic_closing_equity_inr"])) == Decimal("2278880.34")
    assert Decimal(str(row_a["unexplained_gap_in_prior_phases_inr"])) == Decimal("9884.79")

    # Idle Cash holdings
    row_idle = df[df["framework"] == "IDLE_CASH_HOLDINGS"].iloc[0]
    assert Decimal(str(row_idle["opening_balance_inr"])) == Decimal("8000000.00")
    assert Decimal(str(row_idle["authentic_closing_equity_inr"])) == Decimal("8000156.36")

    # Consolidated Fund Method B
    row_fund = df[df["framework"] == "CONSOLIDATED_FUND_METHOD_B"].iloc[0]
    assert Decimal(str(row_fund["opening_balance_inr"])) == Decimal("10000000.00")
    assert Decimal(str(row_fund["authentic_closing_equity_inr"])) == Decimal("10278849.44")
    assert Decimal(str(row_b["authentic_closing_equity_inr"])) + Decimal(str(row_idle["authentic_closing_equity_inr"])) == Decimal(str(row_fund["authentic_closing_equity_inr"]))


def test_block_pnl_bridge():
    """Verify chronological P&L progression across settled Blocks 1, 2, and 3."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_35_BLOCK_PNL_BRIDGE.csv")
    assert os.path.exists(csv_path)
    df = pd.read_csv(csv_path)

    # Block 1
    b1 = df[df["block_id"] == "BLOCK_01"].iloc[0]
    assert Decimal(str(b1["net_pnl_inr"])) == Decimal("24310.00")
    assert Decimal(str(b1["opening_equity_inr"])) == Decimal("2000000.00")
    assert Decimal(str(b1["closing_equity_inr"])) == Decimal("2024310.00")

    # Block 2
    b2 = df[df["block_id"] == "BLOCK_02"].iloc[0]
    assert Decimal(str(b2["net_pnl_inr"])) == Decimal("87844.26")
    assert Decimal(str(b2["opening_equity_inr"])) == Decimal("2024310.00")
    assert Decimal(str(b2["closing_equity_inr"])) == Decimal("2112154.26")

    # Block 3 Method B
    b3_b = df[df["block_id"] == "BLOCK_03_METHOD_B"].iloc[0]
    assert Decimal(str(b3_b["net_pnl_inr"])) == Decimal("166538.82")
    assert Decimal(str(b3_b["opening_equity_inr"])) == Decimal("2112154.26")
    assert Decimal(str(b3_b["closing_equity_inr"])) == Decimal("2278693.08")

    # Block 3 Method A
    b3_a = df[df["block_id"] == "BLOCK_03_METHOD_A"].iloc[0]
    assert Decimal(str(b3_a["net_pnl_inr"])) == Decimal("166726.08")
    assert Decimal(str(b3_a["opening_equity_inr"])) == Decimal("2112154.26")
    assert Decimal(str(b3_a["closing_equity_inr"])) == Decimal("2278880.34")


def test_signal_timestamp_lineage_and_holiday_provenance():
    """Verify Block 1 signal date provenance: Oct 19 15:30 IST close, Oct 20 Dussehra holiday, Oct 21 Next-Open."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_35_SIGNAL_TIMESTAMP_LINEAGE.csv")
    assert os.path.exists(csv_path)
    df = pd.read_csv(csv_path)

    b1 = df[df["block_id"] == "BLOCK_01"].iloc[0]
    assert b1["authoritative_signal_timestamp"] == "2026-10-19T15:30:00+05:30"
    assert "Dussehra" in b1["market_holiday_intervening"]
    assert "2026-10-21T09:15:00+05:30" in b1["execution_entry_timestamp"]
    assert b1["immutable_prediction_id"] == "PRED-2026-10-19-Candidate1_Ridge_5d"

    # Also independently inspect data/evaluation/phase5_2_prediction_ledger.jsonl
    ledger_path = os.path.join(DATA_DIR, "evaluation/phase5_2_prediction_ledger.jsonl")
    assert os.path.exists(ledger_path)
    found_pred = False
    with open(ledger_path, "r") as f:
        for line in f:
            if not line.strip():
                continue
            rec = json.loads(line)
            if rec.get("prediction_timestamp") == "2026-10-19T15:30:00+05:30" and rec.get("model_name") == "Candidate_1_Ridge_5d":
                found_pred = True
                assert rec["prediction_timestamp"] == "2026-10-19T15:30:00+05:30"
                assert rec["available_ohlcv_timestamp"] == "2026-10-19T15:30:00+05:30"
                break
    assert found_pred, "Missing authoritative Block 1 prediction record in ledger"


def test_feature_cutoff_zero_lookahead():
    """Verify feature cutoffs and strict absence of lookahead bias across all blocks."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_35_FEATURE_CUTOFF_AUDIT.csv")
    assert os.path.exists(csv_path)
    df = pd.read_csv(csv_path)

    for _, row in df.iterrows():
        val = str(row["lookahead_bias_detected"]).lower()
        assert val in ("false", "0", "none")


def test_slippage_rounding_reconciliation():
    """Verify slippage rounding: 10432.01 aggregate base vs 10432.02 leg sum (+0.01 delta)."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_35_SLIPPAGE_ROUNDING_RECONCILIATION.csv")
    assert os.path.exists(csv_path)
    df = pd.read_csv(csv_path)

    # Legs row
    legs_row = df[df["convention_name"] == "SUM_OF_ROUNDED_TRADE_LEGS"].iloc[0]
    assert Decimal(str(legs_row["buy_sbin_slippage_inr"])) == Decimal("2499.67")
    assert Decimal(str(legs_row["buy_axis_slippage_inr"])) == Decimal("2499.74")
    assert Decimal(str(legs_row["sell_sbin_slippage_inr"])) == Decimal("2720.39")
    assert Decimal(str(legs_row["sell_axis_slippage_inr"])) == Decimal("2712.22")
    assert Decimal(str(legs_row["reported_slippage_total_inr"])) == Decimal("10432.02")
    assert Decimal(str(legs_row["rounding_delta_vs_aggregate_inr"])) == Decimal("0.01")

    # Aggregate row
    agg_row = df[df["convention_name"] == "CONTINUOUS_AGGREGATE_PORTFOLIO_TURNOVER"].iloc[0]
    assert Decimal(str(agg_row["exact_unrounded_sum_inr"])) == Decimal("10432.0140")
    assert Decimal(str(agg_row["reported_slippage_total_inr"])) == Decimal("10432.01")
    assert Decimal(str(agg_row["rounding_delta_vs_aggregate_inr"])) == Decimal("0.00")


def test_gst_rounding_reconciliation():
    """Verify GST taxable base Rs 781.39: aggregate Rs 140.65 vs displayed sum Rs 140.66 (+Rs 0.01)."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_35_GST_ROUNDING_RECONCILIATION.csv")
    assert os.path.exists(csv_path)
    df = pd.read_csv(csv_path)

    # 4 Legs displayed
    leg_sum = df[df["transaction_leg"] == "SUM_OF_4_LEGS_CONTRACT_NOTE"].iloc[0]
    assert Decimal(str(leg_sum["brokerage_inr"])) == Decimal("80.00")
    assert Decimal(str(leg_sum["dp_charges_inr"])) == Decimal("40.00")
    assert Decimal(str(leg_sum["nse_charges_inr"])) == Decimal("640.51")
    assert Decimal(str(leg_sum["sebi_fee_inr"])) == Decimal("20.86")
    assert Decimal(str(leg_sum["leg_rounded_gst_inr"])) == Decimal("140.66")

    # Continuous aggregate base
    agg_row = df[df["transaction_leg"] == "CONTINUOUS_AGGREGATE_BASE"].iloc[0]
    assert Decimal(str(agg_row["exact_taxable_base_inr"])) == Decimal("781.3900")
    assert Decimal(str(agg_row["leg_rounded_gst_inr"])) == Decimal("140.65")


def test_dual_cost_ledgers_separation():
    """Verify strict separation of pure cash charges (Ledger A: Rs 23,285.87) vs non-cash slippage (Ledger B: Rs 10,432.02)."""
    cash_csv = os.path.join(DOCS_DIR, "PHASE5_2_35_MODELED_CASH_COST_LEDGER.csv")
    assump_csv = os.path.join(DOCS_DIR, "PHASE5_2_35_EXECUTION_ASSUMPTION_LEDGER.csv")
    assert os.path.exists(cash_csv)
    assert os.path.exists(assump_csv)

    df_cash = pd.read_csv(cash_csv)
    tot_cash = df_cash[df_cash["cost_head"] == "TOTAL_MODELED_CASH_PAYABLE_CHARGES"].iloc[0]
    assert Decimal(str(tot_cash["rounded_amount_inr"])) == Decimal("23285.87")

    df_assump = pd.read_csv(assump_csv)
    tot_assump = df_assump[df_assump["execution_assumption_head"] == "MODELED_SLIPPAGE_5BPS"].iloc[0]
    assert Decimal(str(tot_assump["rounded_amount_inr"])) == Decimal("10432.02")
    assert Decimal(str(tot_assump["exact_unrounded_amount_inr"])) == Decimal("10432.0140")


def test_portfolio_scope_isolation():
    """Verify isolation of 4 portfolio scopes."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_35_PORTFOLIO_SCOPE_RECONCILIATION.csv")
    assert os.path.exists(csv_path)
    df = pd.read_csv(csv_path)

    # Scope 1
    s1 = df[df["scope_id"] == "SCOPE_1_FULL_FUND_100PCT"].iloc[0]
    assert Decimal(str(s1["closing_equity_inr"])) == Decimal("10832694.11")

    # Scope 2
    s2 = df[df["scope_id"] == "SCOPE_2_METHOD_B_PRO_RATA_TRANCHE"].iloc[0]
    assert Decimal(str(s2["closing_equity_inr"])) == Decimal("2278693.08")

    # Scope 3
    s3 = df[df["scope_id"] == "SCOPE_3_METHOD_A_INTEGER_TRANCHE"].iloc[0]
    assert Decimal(str(s3["closing_equity_inr"])) == Decimal("2278880.34")

    # Scope 4
    s4 = df[df["scope_id"] == "SCOPE_4_CONSOLIDATED_FIVE_TRANCHE_FUND"].iloc[0]
    assert Decimal(str(s4["closing_equity_inr"])) == Decimal("10278849.44")


def test_block_4_in_progress_and_gate_control():
    """Verify Block 4 is IN_PROGRESS (Session 4 active today Nov 17, Session 5 pending Nov 18)."""
    bridge_path = os.path.join(DOCS_DIR, "PHASE5_2_35_BLOCK_PNL_BRIDGE.csv")
    assert os.path.exists(bridge_path)
    df = pd.read_csv(bridge_path)

    b4 = df[df["block_id"] == "BLOCK_04"].iloc[0]
    assert b4["net_pnl_inr"] == "PENDING_MATURITY"

    # Verify 40-block gate progress
    b_boundary = os.path.join(DOCS_DIR, "PHASE5_2_34_BLOCK_BOUNDARY_RECONCILIATION.csv")
    df_b = pd.read_csv(b_boundary)
    settled = (df_b["settlement_status"] == "SETTLED").sum()
    assert settled == 3
    in_prog = (df_b["settlement_status"] == "IN_PROGRESS").sum()
    assert in_prog == 1
    unelapsed = (df_b["settlement_status"] == "AWAITING_FUTURE_SESSIONS").sum()
    assert unelapsed == 36
    assert settled + in_prog + unelapsed == 40


def test_final_decision_token():
    """Verify PHASE5_2_35_FINAL_DECISION.md declares PHASE5_2_35_PARTIALLY_VERIFIED."""
    decision_path = os.path.join(DOCS_DIR, "PHASE5_2_35_FINAL_DECISION.md")
    assert os.path.exists(decision_path)
    with open(decision_path, "r") as f:
        content = f.read()
    assert "PHASE5_2_35_PARTIALLY_VERIFIED" in content
    assert "Tranche 0 Chronological Equity Bridge" in content
    assert "Signal Timestamp Lineage" in content
