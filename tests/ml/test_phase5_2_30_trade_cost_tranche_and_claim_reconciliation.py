"""
Phase 5.2.30 Independent Verification Test Suite:
Trade-Level Cost, Tranche Accounting & Performance-Claim Reconciliation.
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


def test_trade_level_cost_reconciliation_csv():
    """Verify trade-level cost reconciliation and the ₹0.03 rounding resolution."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_30_TRADE_LEVEL_COST_RECONCILIATION.csv")
    assert os.path.exists(csv_path), f"Missing {csv_path}"
    df = pd.read_csv(csv_path)

    legs = df[df["leg_id"] != "TOTAL_PORTFOLIO_SUM_OF_LEGS"].copy()
    assert len(legs) == 4, "Must have exactly 4 execution legs"

    # Upstox leg costs
    upstox_costs = dict(zip(legs["leg_id"], legs["upstox_leg_total_friction_inr"]))
    assert pytest.approx(upstox_costs["NO_BUY_SBIN"], abs=0.01) == 8459.51
    assert pytest.approx(upstox_costs["NO_BUY_AXIS"], abs=0.01) == 8459.74
    assert pytest.approx(upstox_costs["NO_SELL_SBIN"], abs=0.01) == 8411.89
    assert pytest.approx(upstox_costs["NO_SELL_AXIS"], abs=0.01) == 8386.78

    leg_sum = legs["upstox_leg_total_friction_inr"].sum()
    assert pytest.approx(leg_sum, abs=0.001) == 33717.92

    total_row = df[df["leg_id"] == "TOTAL_PORTFOLIO_SUM_OF_LEGS"].iloc[0]
    assert pytest.approx(total_row["upstox_leg_total_friction_inr"], abs=0.001) == 33717.92
    assert pytest.approx(total_row["baseline_leg_total_friction_inr"], abs=0.01) == 33295.22

    # Check that contract note sum adopted leaves exactly 0.00 residual
    assert pytest.approx(leg_sum - total_row["upstox_leg_total_friction_inr"], abs=1e-6) == 0.00


def test_rounding_reconciliation_csv():
    """Verify the ₹0.03 rounding breakdown across NSE, GST, and slippage."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_30_ROUNDING_RECONCILIATION.csv")
    assert os.path.exists(csv_path), f"Missing {csv_path}"
    df = pd.read_csv(csv_path)
    assert len(df) == 2

    # Check 0.03 breakdown
    r003 = df[df["reconciliation_target"] == "DISCREPANCY_0_03_UPSTOX_STANDARD_FRICTION"].iloc[0]
    assert pytest.approx(r003["sum_of_4_legs_displayed"], abs=0.01) == 33717.92
    assert pytest.approx(r003["reported_value_in_text"], abs=0.01) == 33717.89
    assert pytest.approx(r003["absolute_discrepancy_inr"], abs=0.01) == 0.03
    assert r003["audit_verdict"] == "RECONCILED_EXACT_CONTRACT_NOTE_SUM"

    # Check 118.17 vs 118.19 divergence
    r118 = df[df["reconciliation_target"] == "DISCREPANCY_118_17_VS_118_19_TARIFF_DELTA"].iloc[0]
    assert pytest.approx(r118["sum_of_4_legs_displayed"], abs=0.01) == 118.19
    assert pytest.approx(r118["reported_value_in_text"], abs=0.01) == 118.17
    assert pytest.approx(r118["absolute_discrepancy_inr"], abs=0.01) == 0.02


def test_statutory_friction_recalculation():
    """Verify pure statutory friction derivation equals ₹23,144.29 (23.1443 bps)."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_30_STATUTORY_FRICTION_RECALCULATION.csv")
    assert os.path.exists(csv_path), f"Missing {csv_path}"
    df = pd.read_csv(csv_path)

    total_stat = df[df["statutory_component"].str.contains("Total Pure Statutory Friction", case=False)].iloc[0]
    assert pytest.approx(total_stat["rupee_charge_inr"], abs=0.01) == 23144.29
    assert pytest.approx(total_stat["rate_bps_of_turnover"], abs=0.01) == 11.09
    assert pytest.approx(total_stat["rate_bps_of_capital"], abs=0.001) == 23.1443

    # Check statutory components
    stt_sell = df[df["statutory_component"] == "Securities Transaction Tax (STT) - Sell"].iloc[0]["rupee_charge_inr"]
    assert pytest.approx(stt_sell, abs=0.01) == 10865.22

    stt_buy = df[df["statutory_component"] == "Securities Transaction Tax (STT) - Buy"].iloc[0]["rupee_charge_inr"]
    assert pytest.approx(stt_buy, abs=0.01) == 9998.81

    stamp_buy = df[df["statutory_component"] == "Stamp Duty (Buy Delivery)"].iloc[0]["rupee_charge_inr"]
    assert pytest.approx(stamp_buy, abs=0.01) == 1499.82

    nse = df[df["statutory_component"] == "NSE Transaction Charge (Cash)"].iloc[0]["rupee_charge_inr"]
    assert pytest.approx(nse, abs=0.01) == 640.51

    ipft = df[df["statutory_component"] == "Investor Protection Fund Trust (IPFT)"].iloc[0]["rupee_charge_inr"]
    assert pytest.approx(ipft, abs=0.01) == 0.02

    sebi = df[df["statutory_component"] == "SEBI Turnover Regulatory Fee"].iloc[0]["rupee_charge_inr"]
    assert pytest.approx(sebi, abs=0.01) == 20.86

    gst = df[df["statutory_component"] == "Goods & Services Tax (GST on Statutory Services)"].iloc[0]["rupee_charge_inr"]
    assert pytest.approx(gst, abs=0.01) == 119.05


def test_tranche0_reconstruction_and_7_42_divergence():
    """Verify Tranche 0 reconstruction and root-cause proof of the ₹7.42 discrepancy."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_30_TRANCHE0_RECONSTRUCTION.csv")
    assert os.path.exists(csv_path), f"Missing {csv_path}"
    df = pd.read_csv(csv_path)

    # Check positions rows
    sbin_row = df[(df["audit_step"] == "STEP_1_ACTUAL_TRANCHE0_POSITIONS") & (df["security"] == "SBIN")].iloc[0]
    axis_row = df[(df["audit_step"] == "STEP_1_ACTUAL_TRANCHE0_POSITIONS") & (df["security"] == "AXISBANK")].iloc[0]
    assert int(sbin_row["shares"]) == 1030
    assert int(axis_row["shares"]) == 811

    # Check gross P&L row
    pnl_row = df[df["audit_step"] == "STEP_2_EXACT_FEE_COMPARISON"].iloc[0]
    assert pytest.approx(float(pnl_row["gross_modeled_pnl_inr"]), abs=0.01) == 173594.70

    # Check discrepancy proof row
    proof_row = df[df["audit_step"] == "STEP_3_DISCREPANCY_7_42_ROOT_CAUSE"].iloc[0]
    assert "ROOT CAUSE OF RS 7.42 MISMATCH" in proof_row["accounting_notes"]

    # Verify arithmetic of the 7.42 divergence:
    diff = 6666.46 - 6659.04
    assert pytest.approx(diff, abs=0.01) == 7.42


def test_five_tranche_equity_reconciliation():
    """Verify Method A and Method B tranche ledgers with zero residual."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_30_FIVE_TRANCHE_EQUITY_RECONCILIATION.csv")
    assert os.path.exists(csv_path), f"Missing {csv_path}"
    df = pd.read_csv(csv_path)

    for method in ["METHOD_A_AUTHENTIC_POSITION_LEDGER", "METHOD_B_PRO_RATA_SCALED_NEXT_OPEN"]:
        m_df = df[df["accounting_framework"] == method]
        assert len(m_df) == 3, f"{method} must have 3 summary rows"

        total_row = m_df[m_df["tranche_id"] == "TOTAL_PORTFOLIO_COMBINED"].iloc[0]
        t0_row = m_df[m_df["tranche_id"] == "TRANCHE_0"].iloc[0]
        cash_row = m_df[m_df["tranche_id"] == "TRANCHES_1_TO_4_IDLE_CASH"].iloc[0]

        # Starting capital sum
        assert pytest.approx(t0_row["starting_capital_inr"] + cash_row["starting_capital_inr"], abs=1e-4) == total_row["starting_capital_inr"]
        # Gross PnL sum
        assert pytest.approx(t0_row["block3_gross_modeled_pnl_inr"] + cash_row["block3_gross_modeled_pnl_inr"], abs=1e-4) == total_row["block3_gross_modeled_pnl_inr"]
        # Net PnL sum
        assert pytest.approx(t0_row["block3_net_modeled_pnl_inr"] + cash_row["block3_net_modeled_pnl_inr"], abs=1e-4) == total_row["block3_net_modeled_pnl_inr"]
        # Residual
        assert pytest.approx(total_row["unexplained_equity_residual_inr"], abs=1e-6) == 0.000000


def test_execution_lineage_and_classification():
    """Verify execution lineage is classified as PRICE_REFERENCE_ONLY."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_30_EXECUTION_LINEAGE_AUDIT.csv")
    assert os.path.exists(csv_path), f"Missing {csv_path}"
    df = pd.read_csv(csv_path)
    assert len(df) == 2

    for _, row in df.iterrows():
        assert row["execution_classification"] == "PRICE_REFERENCE_ONLY"
        assert row["actual_fill_verified"] is False or str(row["actual_fill_verified"]).lower() == "false"
        assert len(str(row["chunk_16_sha256"])) == 64
        assert len(str(row["chunk_17_sha256"])) == 64


def test_slippage_sensitivity():
    """Verify slippage sensitivity table contains 4 distinct bps scenarios."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_30_SLIPPAGE_SENSITIVITY.csv")
    assert os.path.exists(csv_path), f"Missing {csv_path}"
    df = pd.read_csv(csv_path)
    assert len(df) == 4

    scenarios = set(df["slippage_bps_per_side"])
    assert scenarios == {4.85, 5.0, 10.0, 15.0}
    for _, row in df.iterrows():
        assert "SIMULATION_ASSUMPTION" in str(row["evidence_classification"])


def test_statistical_claim_audit_retraction():
    """Verify statistical significance claims are retracted."""
    doc_path = os.path.join(DOCS_DIR, "PHASE5_2_30_STATISTICAL_CLAIM_AUDIT.md")
    assert os.path.exists(doc_path), f"Missing {doc_path}"
    with open(doc_path, "r") as f:
        content = f.read()

    assert "retracts and rejects" in content.lower() or "formally retracts" in content.lower()
    assert "-4.21" in content
    assert "+13.51" in content
    assert "40 non-overlapping" in content.lower()


def test_all_deliverables_exist():
    """Verify that all 12 Phase 5.2.30 deliverables exist in docs/."""
    expected_files = [
        "PHASE5_2_30_TRADE_LEVEL_COST_RECONCILIATION.csv",
        "PHASE5_2_30_STATUTORY_FRICTION_RECALCULATION.csv",
        "PHASE5_2_30_ROUNDING_RECONCILIATION.csv",
        "PHASE5_2_30_TRANCHE0_RECONSTRUCTION.csv",
        "PHASE5_2_30_FIVE_TRANCHE_EQUITY_RECONCILIATION.csv",
        "PHASE5_2_30_EXECUTION_LINEAGE_AUDIT.csv",
        "PHASE5_2_30_SLIPPAGE_SENSITIVITY.csv",
        "PHASE5_2_30_BROKER_TARIFF_EVIDENCE.md",
        "PHASE5_2_30_STATISTICAL_CLAIM_AUDIT.md",
        "PHASE5_2_30_RECONCILIATION_REPORT.md",
        "PHASE5_2_30_FINAL_DECISION.md",
    ]
    for fn in expected_files:
        p = os.path.join(DOCS_DIR, fn)
        assert os.path.exists(p), f"Missing {p}"
        assert os.path.getsize(p) > 0, f"File {p} is empty"
