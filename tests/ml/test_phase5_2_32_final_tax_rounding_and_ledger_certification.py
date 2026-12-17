"""
Phase 5.2.32 Verification Test Suite:
Final Tax Rounding, Method A/B Allocation & Independent Ledger Certification.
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


def test_rule_4_rounding_legal_audit():
    """Verify official legal attribution to Rule 4 of the STT Rules 2004."""
    doc_path = os.path.join(DOCS_DIR, "PHASE5_2_32_STT_ROUNDING_LEGAL_AUDIT.md")
    assert os.path.exists(doc_path), f"Missing {doc_path}"
    with open(doc_path, "r") as f:
        content = f.read()

    assert "Rule 4" in content
    assert "Securities Transaction Tax Rules, 2004" in content
    assert "S.O. 1059(E)" in content
    assert "fifty paise or more" in content
    assert "nearest rupee" in content


def test_stt_transaction_reconciliation_csv():
    """Verify STT transaction reconciliation table and resolution of the Rs 1.00 anomaly."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_32_STT_TRANSACTION_RECONCILIATION.csv")
    assert os.path.exists(csv_path), f"Missing {csv_path}"
    df = pd.read_csv(csv_path)

    # Leg 1: Buy SBIN
    l1 = df[df["transaction_id"] == "NO_BUY_SBIN"].iloc[0]
    assert pytest.approx(l1["stt_exact_inr"], abs=0.0001) == 4999.3377
    assert l1["stt_rule4_transaction_rounded_inr"] == 4999.00

    # Leg 2: Buy AXIS
    l2 = df[df["transaction_id"] == "NO_BUY_AXIS"].iloc[0]
    assert pytest.approx(l2["stt_exact_inr"], abs=0.0001) == 4999.4703
    assert l2["stt_rule4_transaction_rounded_inr"] == 4999.00

    # Leg 3: Sell SBIN
    l3 = df[df["transaction_id"] == "NO_SELL_SBIN"].iloc[0]
    assert pytest.approx(l3["stt_exact_inr"], abs=0.0001) == 5440.7724
    assert l3["stt_rule4_transaction_rounded_inr"] == 5441.00

    # Leg 4: Sell AXIS
    l4 = df[df["transaction_id"] == "NO_SELL_AXIS"].iloc[0]
    assert pytest.approx(l4["stt_exact_inr"], abs=0.0001) == 5424.4476
    assert l4["stt_rule4_transaction_rounded_inr"] == 5424.00

    # Sum of 4 rounded legs
    legs_sum = df[df["transaction_id"] == "TOTAL_PORTFOLIO_ROUNDED_LEGS_SUM"].iloc[0]
    assert legs_sum["stt_rule4_transaction_rounded_inr"] == 20863.00

    # Subtotals
    b_sub = df[df["transaction_id"] == "SUBTOTAL_BUY_TURNOVER"].iloc[0]
    assert pytest.approx(b_sub["stt_exact_inr"], abs=0.001) == 9998.8080
    assert b_sub["stt_rule4_transaction_rounded_inr"] == 9998.00 # Sum of rounded legs: 4999+4999=9998

    s_sub = df[df["transaction_id"] == "SUBTOTAL_SELL_TURNOVER"].iloc[0]
    assert pytest.approx(s_sub["stt_exact_inr"], abs=0.001) == 10865.2200
    assert s_sub["stt_rule4_transaction_rounded_inr"] == 10865.00

    # Contract note settlement
    cn = df[df["transaction_id"] == "TOTAL_PORTFOLIO_CONTRACT_NOTE_SETTLEMENT"].iloc[0]
    assert cn["stt_rule4_transaction_rounded_inr"] == 20864.00
    assert pytest.approx(cn["stt_paise_rounded_inr"], abs=0.01) == 20864.03


def test_method_a_position_reconstruction():
    """Verify Method A integer-share modeled portfolio calculations."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_32_METHOD_A_POSITION_RECONSTRUCTION.csv")
    assert os.path.exists(csv_path), f"Missing {csv_path}"
    df = pd.read_csv(csv_path)

    tot = df[df["position_id"] == "METHOD_A_TRANCHE_0_TOTAL"].iloc[0]
    assert pytest.approx(tot["notional_inr"], abs=0.01) == 4180118.10
    assert pytest.approx(tot["gross_pnl_inr"], abs=0.01) == 173594.70
    assert pytest.approx(tot["total_leg_friction_inr"], abs=0.01) == 6868.62
    assert tot["brokerage_inr"] == 80.00
    assert tot["dp_charges_inr"] == 40.00


def test_method_b_pro_rata_reconstruction():
    """Verify Method B hypothetical 20% pro-rata scaled model."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_32_METHOD_B_PRO_RATA_RECONSTRUCTION.csv")
    assert os.path.exists(csv_path), f"Missing {csv_path}"
    df = pd.read_csv(csv_path)

    gross = df[df["cost_or_pnl_component"] == "Gross Modeled P&L"].iloc[0]
    assert pytest.approx(gross["method_b_20pct_tranche_inr"], abs=0.01) == 173282.40

    friction = df[df["cost_or_pnl_component"] == "Total Modeled Friction"].iloc[0]
    assert pytest.approx(friction["method_b_20pct_tranche_inr"], abs=0.01) == 6743.58

    net = df[df["cost_or_pnl_component"] == "Net Modeled P&L"].iloc[0]
    assert pytest.approx(net["method_b_20pct_tranche_inr"], abs=0.01) == 166538.82


def test_method_variance_bridge_complete():
    """Verify the complete variance bridge reconciling the Rs 125.04 and Rs 187.26 deltas."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_32_METHOD_VARIANCE_BRIDGE.csv")
    assert os.path.exists(csv_path), f"Missing {csv_path}"
    df = pd.read_csv(csv_path)

    # Gross delta
    gross = df[df["component_name"] == "Gross Modeled P&L"].iloc[0]
    assert pytest.approx(gross["variance_inr"], abs=0.01) == 312.30

    # Fixed fee delta
    fixed = df[df["component_name"] == "Total Fixed Fee Delta (incl GST)"].iloc[0]
    assert pytest.approx(fixed["variance_inr"], abs=0.01) == 113.28

    # Variable fee delta
    var_sub = df[df["component_name"] == "Total Variable Fee Delta"].iloc[0]
    assert pytest.approx(var_sub["variance_inr"], abs=0.01) == 11.76

    # Total friction delta
    tot_fric = df[df["component_name"] == "Total Comprehensive Friction Delta"].iloc[0]
    assert pytest.approx(tot_fric["variance_inr"], abs=0.01) == 125.04
    assert pytest.approx(fixed["variance_inr"] + var_sub["variance_inr"], abs=0.01) == 125.04

    # Net P&L delta
    net = df[df["component_name"] == "Total Net Modeled P&L Variance"].iloc[0]
    assert pytest.approx(net["variance_inr"], abs=0.01) == 187.26
    assert pytest.approx(gross["variance_inr"] - tot_fric["variance_inr"], abs=0.01) == 187.26


def test_gst_reconciliation_csv():
    """Verify GST reconciliation between per-leg (Rs 140.66) and continuous (Rs 140.65)."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_32_GST_RECONCILIATION.csv")
    assert os.path.exists(csv_path), f"Missing {csv_path}"
    df = pd.read_csv(csv_path)

    leg_sum = df[df["calculation_level"] == "SUM_OF_4_LEGS_CONTRACT_NOTE"].iloc[0]
    assert pytest.approx(leg_sum["displayed_leg_gst_inr"], abs=0.01) == 140.66

    cont = df[df["calculation_level"] == "CONTINUOUS_AGGREGATE_TAXABLE_BASE"].iloc[0]
    assert pytest.approx(cont["displayed_leg_gst_inr"], abs=0.01) == 140.65

    diff = df[df["calculation_level"] == "DISCREPANCY_BRIDGE"].iloc[0]
    assert pytest.approx(diff["displayed_leg_gst_inr"], abs=0.001) == 0.01


def test_five_tranche_equity_reconciliation_zero_residual():
    """Verify both Method A and Method B reconcile all five tranches with zero residual."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_32_FIVE_TRANCHE_EQUITY_RECONCILIATION.csv")
    assert os.path.exists(csv_path), f"Missing {csv_path}"
    df = pd.read_csv(csv_path)

    for fw in ["METHOD_A_INTEGER_SHARE_MODELED", "METHOD_B_PRO_RATA_SCALED"]:
        sub = df[df["accounting_framework"] == fw]
        tot = sub[sub["tranche_id"] == "TOTAL_PORTFOLIO_COMBINED"].iloc[0]
        assert pytest.approx(tot["unexplained_residual_inr"], abs=1e-6) == 0.00

    tot_a = df[(df["accounting_framework"] == "METHOD_A_INTEGER_SHARE_MODELED") & (df["tranche_id"] == "TOTAL_PORTFOLIO_COMBINED")].iloc[0]
    assert pytest.approx(tot_a["closing_equity_inr"], abs=0.01) == 10288921.49

    tot_b = df[(df["accounting_framework"] == "METHOD_B_PRO_RATA_SCALED") & (df["tranche_id"] == "TOTAL_PORTFOLIO_COMBINED")].iloc[0]
    assert pytest.approx(tot_b["closing_equity_inr"], abs=0.01) == 10293383.46


def test_full_cost_reconciliation_and_bps():
    """Verify full cost schedule across all 6 categories and standardized BPS."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_32_FULL_COST_RECONCILIATION.csv")
    assert os.path.exists(csv_path), f"Missing {csv_path}"
    df = pd.read_csv(csv_path)

    tot = df[df["category_id"] == "TOTAL_PORTFOLIO_FRICTION"].iloc[0]
    assert pytest.approx(tot["charge_amount_inr"], abs=0.01) == 33717.92
    assert pytest.approx(tot["bps_of_combined_turnover"], abs=0.01) == 16.1608
    assert pytest.approx(tot["bps_of_initial_capital"], abs=0.001) == 33.7179

    pure_stat = df[df["category_id"] == "SUBTOTAL_PURE_STATUTORY"].iloc[0]
    assert pytest.approx(pure_stat["charge_amount_inr"], abs=0.01) == 23144.29
    assert pytest.approx(pure_stat["bps_of_initial_capital"], abs=0.001) == 23.1443


def test_all_deliverables_exist():
    """Verify that all 12 Phase 5.2.32 deliverables exist in docs/ and are non-empty."""
    expected_files = [
        "PHASE5_2_32_STT_ROUNDING_LEGAL_AUDIT.md",
        "PHASE5_2_32_STT_TRANSACTION_RECONCILIATION.csv",
        "PHASE5_2_32_METHOD_A_POSITION_RECONSTRUCTION.csv",
        "PHASE5_2_32_METHOD_B_PRO_RATA_RECONSTRUCTION.csv",
        "PHASE5_2_32_METHOD_VARIANCE_BRIDGE.csv",
        "PHASE5_2_32_GST_RECONCILIATION.csv",
        "PHASE5_2_32_FULL_COST_RECONCILIATION.csv",
        "PHASE5_2_32_FIVE_TRANCHE_EQUITY_RECONCILIATION.csv",
        "PHASE5_2_32_REGULATORY_SOURCE_REGISTER.md",
        "PHASE5_2_32_RECONCILIATION_REPORT.md",
        "PHASE5_2_32_FINAL_DECISION.md",
        "PHASE5_2_32_TEST_REPORT.md",
    ]
    for fn in expected_files:
        p = os.path.join(DOCS_DIR, fn)
        assert os.path.exists(p), f"Missing {p}"
        assert os.path.getsize(p) > 0, f"File {p} is empty"
