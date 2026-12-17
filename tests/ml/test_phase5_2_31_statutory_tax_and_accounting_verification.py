"""
Phase 5.2.31 Verification Test Suite:
Statutory Tax Reconstruction, Independent Accounting Verification & Final Ledger Integrity.
"""

import os
import hashlib
import pandas as pd
import numpy as np
import pytest

DOCS_DIR = "/home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs"
ROOT_DIR = "/home/vishal-rajbans/STOCK_MODEL/Stock_Bot"

FROZEN_MODEL_HASHES = {
    "Candidate 1 (Ridge)": "8bb6dca88921869e5d4cb0ddfc3d4d623fcb9bc2f60447fa44b360b13d2f95eb",
    "Candidate 2 (Random Forest)": "2438817a0984852c0029b4fa4cb1cc9ec41d8e120da5d3e0db7e163b497e06ff",
    "Candidate 3 (LightGBM)": "020473e1c0c2dc4df2f2ce16cfb0eaee91b93f2f8115664ae021f0ce516e866a",
    "Candidate 4 (XGBoost)": "fbf05f560e909a32c2c0199d7da9c148ec78912e5eb9816ee3426e79b3606fbf",
    "Candidate 5 (Logistic / Calibrated)": "e4f1a1d94ad56877ae84f5068cf2339396e952670e9a5ae31bf941ff77f8ecfc",
}


def test_governance_invariants():
    """Verify non-negotiable governance state."""
    env_live = os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower()
    assert env_live == "false", "Live broker must be disabled"
    model_paths = {
        "Candidate 1 (Ridge)": os.path.join(ROOT_DIR, "models/frozen/candidate1_ridge.joblib"),
        "Candidate 2 (Random Forest)": os.path.join(ROOT_DIR, "models/frozen/candidate2_rf.joblib"),
        "Candidate 3 (LightGBM)": os.path.join(ROOT_DIR, "models/frozen/candidate3_lgb.joblib"),
        "Candidate 4 (XGBoost)": os.path.join(ROOT_DIR, "models/frozen/candidate4_xgb.joblib"),
        "Candidate 5 (Logistic / Calibrated)": os.path.join(ROOT_DIR, "models/frozen/candidate5_calibrated.joblib"),
    }
    for name, path in model_paths.items():
        if os.path.exists(path):
            with open(path, "rb") as f:
                h = hashlib.sha256(f.read()).hexdigest()
            assert h == FROZEN_MODEL_HASHES[name], f"Hash mismatch for {name}"


def test_stt_reconstruction_buy_and_sell():
    """Verify STT reconstruction for both buy and sell legs from actual turnover."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_31_STT_RECONSTRUCTION.csv")
    assert os.path.exists(csv_path), f"Missing {csv_path}"
    df = pd.read_csv(csv_path)

    # Buy STT verification
    buy_subtotal = df[df["leg_id"] == "BUY_TURNOVER_SUBTOTAL"].iloc[0]
    assert pytest.approx(buy_subtotal["notional_turnover_inr"], abs=0.01) == 9998808.00
    assert pytest.approx(buy_subtotal["stt_paise_rounded_inr"], abs=0.01) == 9998.81
    assert pytest.approx(buy_subtotal["stt_rule7_nearest_rupee_inr"], abs=1.0) == 9999.00
    assert "DISPROVES_PHASE5_2_30_BUY_STT_ZERO_OMISSION" in buy_subtotal["audit_finding"]

    # Sell STT verification
    sell_subtotal = df[df["leg_id"] == "SELL_TURNOVER_SUBTOTAL"].iloc[0]
    assert pytest.approx(sell_subtotal["notional_turnover_inr"], abs=0.01) == 10865220.00
    assert pytest.approx(sell_subtotal["stt_paise_rounded_inr"], abs=0.01) == 10865.22
    assert pytest.approx(sell_subtotal["stt_rule7_nearest_rupee_inr"], abs=1.0) == 10865.00

    # Combined STT verification
    combined = df[df["leg_id"] == "COMBINED_PORTFOLIO_TOTAL"].iloc[0]
    assert pytest.approx(combined["notional_turnover_inr"], abs=0.01) == 20864028.00
    assert pytest.approx(combined["stt_paise_rounded_inr"], abs=0.01) == 20864.03
    assert pytest.approx(combined["stt_rule7_nearest_rupee_inr"], abs=1.0) == 20864.00


def test_ipft_reconciliation_and_error_resolution():
    """Verify IPFT calculation rate of Rs 0.01/Cr and resolution of Rs 2.08 error."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_31_IPFT_RECONCILIATION.csv")
    assert os.path.exists(csv_path), f"Missing {csv_path}"
    df = pd.read_csv(csv_path)

    # 4 legs sum
    sum_legs = df[df["metric_scope"] == "SUM_OF_4_LEGS"].iloc[0]
    assert pytest.approx(sum_legs["rounded_paisa_inr"], abs=0.001) == 0.02

    # Continuous aggregate turnover
    cont = df[df["metric_scope"] == "CONTINUOUS_AGGREGATE_TURNOVER"].iloc[0]
    assert pytest.approx(cont["rounded_paisa_inr"], abs=0.001) == 0.02
    assert cont["phase5_2_30_reported_inr"] == 2.08
    assert "100x decimal scaling error" in cont["discrepancy_explanation"]


def test_pure_statutory_friction_reconciliation():
    """Verify pure statutory friction equals Rs 23,144.29 with zero component sum variance."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_31_STATUTORY_COST_RECONCILIATION.csv")
    assert os.path.exists(csv_path), f"Missing {csv_path}"
    df = pd.read_csv(csv_path)

    # Pure statutory friction subtotal
    subtotal_row = df[df["category_id"] == "SUBTOTAL_PURE_STATUTORY_MANDATE"].iloc[0]
    assert pytest.approx(subtotal_row["upstox_standard_inr"], abs=0.01) == 23144.29
    assert pytest.approx(subtotal_row["baseline_inr"], abs=0.01) == 23144.29
    assert pytest.approx(subtotal_row["bps_of_initial_capital"], abs=0.001) == 23.1443

    # Total combined friction
    total_row = df[df["category_id"] == "TOTAL_COMBINED_TRANSACTION_FRICTION"].iloc[0]
    assert pytest.approx(total_row["upstox_standard_inr"], abs=0.01) == 33717.92
    assert pytest.approx(total_row["baseline_inr"], abs=0.01) == 33295.21


def test_bps_denominator_standardization():
    """Verify explicit BPS columns across Buy, Sell, Combined Turnover, and Capital."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_31_BPS_DENOMINATOR_AUDIT.csv")
    assert os.path.exists(csv_path), f"Missing {csv_path}"
    df = pd.read_csv(csv_path)

    required_cols = [
        "cost_component", "category", "charge_amount_inr", "charge_base_inr",
        "applied_rate", "bps_of_buy_turnover", "bps_of_sell_turnover",
        "bps_of_combined_turnover", "bps_of_initial_capital"
    ]
    for c in required_cols:
        assert c in df.columns, f"Missing column {c}"

    # STT Buy
    stt_b = df[df["cost_component"] == "Securities Transaction Tax (STT) - Buy"].iloc[0]
    assert pytest.approx(stt_b["bps_of_buy_turnover"], abs=0.01) == 10.0000
    assert pytest.approx(stt_b["bps_of_initial_capital"], abs=0.001) == 9.9988

    # STT Sell
    stt_s = df[df["cost_component"] == "Securities Transaction Tax (STT) - Sell"].iloc[0]
    assert pytest.approx(stt_s["bps_of_sell_turnover"], abs=0.01) == 10.0000
    assert pytest.approx(stt_s["bps_of_initial_capital"], abs=0.001) == 10.8652

    # Slippage
    slip = df[df["cost_component"] == "Modeled Execution Slippage (5.0 bps)"].iloc[0]
    assert pytest.approx(slip["bps_of_combined_turnover"], abs=0.01) == 5.0000
    assert pytest.approx(slip["bps_of_initial_capital"], abs=0.001) == 10.4320


def test_baseline_cost_reconciliation_and_0_02_variance():
    """Verify Baseline leg totals (Rs 33,295.21) vs continuous (Rs 33,295.19)."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_31_BASELINE_COST_RECONCILIATION.csv")
    assert os.path.exists(csv_path), f"Missing {csv_path}"
    df = pd.read_csv(csv_path)

    sum_legs = df[df["leg_or_aggregate_scope"] == "SUM_OF_4_LEGS"].iloc[0]
    cont = df[df["leg_or_aggregate_scope"] == "CONTINUOUS_AGGREGATE_TURNOVER"].iloc[0]
    diff = df[df["leg_or_aggregate_scope"] == "DISCREPANCY_ANALYSIS"].iloc[0]

    assert pytest.approx(sum_legs["leg_total_friction_inr"], abs=0.01) == 33295.21
    assert pytest.approx(cont["leg_total_friction_inr"], abs=0.01) == 33295.19
    assert pytest.approx(diff["leg_total_friction_inr"], abs=0.001) == 0.02
    assert pytest.approx(diff["nse_charges_inr"], abs=0.001) == 0.01
    assert pytest.approx(diff["gst_inr"], abs=0.001) == 0.01


def test_upstox_trade_cost_reconciliation_zero_residual():
    """Verify Upstox trade-level ledger sums to Rs 33,717.92 with zero residual."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_31_UPSTOX_TRADE_COST_RECONCILIATION.csv")
    assert os.path.exists(csv_path), f"Missing {csv_path}"
    df = pd.read_csv(csv_path)

    legs = df[df["leg_id"] != "PORTFOLIO_SUM_OF_4_LEGS"]
    assert len(legs) == 4

    for _, row in legs.iterrows():
        assert pytest.approx(row["leg_reconciliation_residual_inr"], abs=1e-6) == 0.00

    tot = df[df["leg_id"] == "PORTFOLIO_SUM_OF_4_LEGS"].iloc[0]
    assert pytest.approx(tot["leg_total_friction_inr"], abs=0.01) == 33717.92
    assert pytest.approx(tot["leg_reconciliation_residual_inr"], abs=1e-6) == 0.00


def test_method_a_and_method_b_tranche_ledgers():
    """Verify Method A and Method B tranche balance sheets reconcile with zero residual."""
    # Method A
    csv_a = os.path.join(DOCS_DIR, "PHASE5_2_31_METHOD_A_TRANCHE_LEDGER.csv")
    assert os.path.exists(csv_a), f"Missing {csv_a}"
    df_a = pd.read_csv(csv_a)
    assert len(df_a) == 6

    tot_a = df_a[df_a["tranche_id"] == "PORTFOLIO_COMBINED_TOTAL"].iloc[0]
    assert pytest.approx(tot_a["unexplained_residual_inr"], abs=1e-6) == 0.00
    assert pytest.approx(tot_a["gross_modeled_pnl_inr"], abs=0.01) == 173594.70
    assert pytest.approx(tot_a["total_friction_inr"], abs=0.01) == 6868.62
    assert pytest.approx(tot_a["net_modeled_pnl_inr"], abs=0.01) == 166726.08
    assert pytest.approx(tot_a["closing_equity_inr"], abs=0.01) == 10288921.49

    # Method B
    csv_b = os.path.join(DOCS_DIR, "PHASE5_2_31_METHOD_B_TRANCHE_LEDGER.csv")
    assert os.path.exists(csv_b), f"Missing {csv_b}"
    df_b = pd.read_csv(csv_b)
    assert len(df_b) == 6

    tot_b = df_b[df_b["tranche_id"] == "PORTFOLIO_COMBINED_TOTAL"].iloc[0]
    assert pytest.approx(tot_b["unexplained_residual_inr"], abs=1e-6) == 0.00
    assert pytest.approx(tot_b["gross_modeled_pnl_inr"], abs=0.01) == 173282.40
    assert pytest.approx(tot_b["total_friction_inr"], abs=0.01) == 6743.58
    assert pytest.approx(tot_b["net_modeled_pnl_inr"], abs=0.01) == 166538.82
    assert pytest.approx(tot_b["closing_equity_inr"], abs=0.01) == 10293383.46

    # Verify Method A and Method B produce different net P&L
    pnl_diff = tot_a["net_modeled_pnl_inr"] - tot_b["net_modeled_pnl_inr"]
    assert pytest.approx(pnl_diff, abs=0.01) == 187.26


def test_statistical_recalculation_and_retraction():
    """Verify statistical recalculation and retraction of significance claims."""
    doc_path = os.path.join(DOCS_DIR, "PHASE5_2_31_STATISTICAL_RECALCULATION.md")
    assert os.path.exists(doc_path), f"Missing {doc_path}"
    with open(doc_path, "r") as f:
        content = f.read()

    assert "-4.23" in content
    assert "+13.48" in content
    assert "4.6273" in content
    assert "2.0579" in content
    assert "0.1535" in content
    assert "statistically non-significant" in content.lower()
    assert "40 non-overlapping" in content.lower()


def test_regulatory_source_register():
    """Verify regulatory source register cites authoritative legal statutes."""
    doc_path = os.path.join(DOCS_DIR, "PHASE5_2_31_REGULATORY_SOURCE_REGISTER.md")
    assert os.path.exists(doc_path), f"Missing {doc_path}"
    with open(doc_path, "r") as f:
        content = f.read()

    assert "Finance (No. 2) Act, 2004" in content
    assert "Indian Stamp Act, 1899" in content
    assert "NSE/FA/73061" in content
    assert "SEBI/LAD-NRO/GN/2021/13" in content
    assert "CGST Act" in content


def test_all_deliverables_exist():
    """Verify that all 13 Phase 5.2.31 deliverables exist in docs/ and are non-empty."""
    expected_files = [
        "PHASE5_2_31_STT_RECONSTRUCTION.csv",
        "PHASE5_2_31_STATUTORY_COST_RECONCILIATION.csv",
        "PHASE5_2_31_IPFT_RECONCILIATION.csv",
        "PHASE5_2_31_BPS_DENOMINATOR_AUDIT.csv",
        "PHASE5_2_31_BASELINE_COST_RECONCILIATION.csv",
        "PHASE5_2_31_UPSTOX_TRADE_COST_RECONCILIATION.csv",
        "PHASE5_2_31_METHOD_A_TRANCHE_LEDGER.csv",
        "PHASE5_2_31_METHOD_B_TRANCHE_LEDGER.csv",
        "PHASE5_2_31_STATISTICAL_RECALCULATION.md",
        "PHASE5_2_31_REGULATORY_SOURCE_REGISTER.md",
        "PHASE5_2_31_RECONCILIATION_REPORT.md",
        "PHASE5_2_31_FINAL_DECISION.md",
        "PHASE5_2_31_TEST_REPORT.md",
    ]
    for fn in expected_files:
        p = os.path.join(DOCS_DIR, fn)
        assert os.path.exists(p), f"Missing {p}"
        assert os.path.getsize(p) > 0, f"File {p} is empty"
