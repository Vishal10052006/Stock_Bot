"""
Phase 5.2.20: Broker Tariff Reconciliation & Pre-Open Execution Mechanics Audit Tests.

Verifies:
1. Governance locks (OBSERVATION_ONLY, broker disabled).
2. Frozen candidate model artifact hashes (exact bit-level preservation).
3. Ledger immutability (320 predictions, 300 settled outcomes).
4. Depository Participant (DP) scenario arithmetic:
   - Pre-tax Base == CDSL Base + Broker Markup
   - Embedded GST (18%) == Pre-tax Base * 0.18
   - Total DP Charges == Pre-tax Base + Embedded GST (Zero residual across all 4 scenarios)
5. Event-level DP charge ledger integrity (48 rows across 12 debit events * 4 scenarios).
6. Total transaction cost disaggregation: Pre-tax + Total GST == All-in Friction (₹38,606.57).
7. GST applied strictly to taxable services (Exchange, SEBI, Brokerage, and DP charges).
8. Broker tariff source verification status and institutional DMA illustrative classification.
9. Pre-open session mechanics, AMO broker policy comparison, and PRICE_REFERENCE_ONLY evidence classification.
10. Retail 80% proceeds policy vs institutional 100% margin purchasing power comparison.
11. Strategy performance metrics and rejection permanence of HistGBM and Family E.
12. All 13 deliverables present and non-empty.
13. Authorized decision token verification: BROKER_COST_SCENARIOS_FULLY_RECONCILED_CONTINUE_OBSERVATION.
"""

import hashlib
import json
from pathlib import Path
import numpy as np
import pandas as pd
import pytest
from ml.evaluation.model_integrity_monitor import REGISTERED_MODEL_MANIFEST

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS_DIR = REPO_ROOT / "docs"
MODELS_DIR = REPO_ROOT / "data/models/phase5_frozen"
DATA_DIR = REPO_ROOT / "data"
PRED_PARQUET = DATA_DIR / "evaluation/phase5_2_prediction_ledger.parquet"
OUTCOME_PARQUET = DATA_DIR / "evaluation/phase5_2_outcome_ledger.parquet"

EXPECTED_BASELINE_HASHES = {
    "Candidate_1_Ridge_5d": "dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538",
    "Candidate_2_Logistic_5d": "bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3",
    "Candidate_3_HistGBM_5d": "2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76",
    "Candidate_4_Family_E_Rel_Strength": "5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3",
    "Candidate_5_Downside_Risk_Logistic": "7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac",
}


# =====================================================================
# 1. GOVERNANCE & INTEGRITY TESTS
# =====================================================================

def test_governance_observation_only_and_broker_disabled():
    """Verify strictly OBSERVATION_ONLY authority and disabled broker."""
    settings_file = REPO_ROOT / "config/trading_settings.json"
    if settings_file.exists():
        settings = json.loads(settings_file.read_text(encoding="utf-8"))
        assert settings.get("STOCK_BOT_LIVE_BROKER_ENABLED") is False or settings.get("live_broker_enabled") is False

    pipeline_file = REPO_ROOT / "trading/observation/daily_scheduler.py"
    if pipeline_file.exists():
        content = pipeline_file.read_text(encoding="utf-8")
        assert "OBSERVATION_ONLY" in content


def test_frozen_candidate_model_hashes():
    """Verify all 5 frozen candidate model artifacts exactly match registered SHA-256 hashes."""
    for cand, expected_sha in EXPECTED_BASELINE_HASHES.items():
        fname = REGISTERED_MODEL_MANIFEST[cand]["filename"]
        fpath = MODELS_DIR / fname
        assert fpath.exists(), f"Model file {fpath} does not exist."
        calculated_hash = hashlib.sha256(fpath.read_bytes()).hexdigest()
        assert calculated_hash == expected_sha, f"Hash mismatch for {cand}"


def test_ledger_immutability():
    """Verify prediction (320) and outcome (300) ledgers remain intact and unchanged."""
    df_p = pd.read_parquet(PRED_PARQUET)
    assert len(df_p) == 320
    df_o = pd.read_parquet(OUTCOME_PARQUET)
    assert len(df_o) == 300


# =====================================================================
# 2. DP SCENARIO ARITHMETIC RECONCILIATION TESTS
# =====================================================================

def test_dp_scenario_exact_arithmetic():
    """Verify DP fee arithmetic: PreTax = Base + Markup, Embedded GST = 18%, Total = PreTax + GST."""
    csv_path = DOCS_DIR / "PHASE5_2_20_BROKERAGE_DP_GST_SCENARIOS.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path).set_index("scenario_key")

    for scenario in ["zero_brokerage", "flat_20_broker", "institutional_dma", "full_service"]:
        row = df.loc[scenario]
        cdsl_base = row["total_cdsl_base_tariff_inr"]
        markup = row["total_broker_markup_inr"]
        pre_tax = row["total_pre_tax_dp_fee_inr"]
        embedded_gst = row["embedded_dp_gst_18pct_inr"]
        final_dp = row["final_dp_charges_gst_inclusive_inr"]

        # Exact addition: CDSL base + broker markup == pre-tax DP fee
        assert pytest.approx(cdsl_base + markup, abs=1e-2) == pre_tax
        # Exact 18% GST calculation (allowing 1 cent rounding)
        assert pytest.approx(pre_tax * 0.18, abs=1e-2) == embedded_gst
        # Exact total DP charges
        assert pytest.approx(pre_tax + embedded_gst, abs=1e-2) == final_dp
        # Verified reconciliation status
        assert row["arithmetic_reconciliation_status"] == "EXACT_BIT_LEVEL_ZERO_RESIDUAL"

    # Specific scenario values
    assert pytest.approx(df.loc["zero_brokerage", "final_dp_charges_gst_inclusive_inr"], abs=1e-2) == 191.16
    assert pytest.approx(df.loc["flat_20_broker", "final_dp_charges_gst_inclusive_inr"], abs=1e-2) == 283.20
    assert pytest.approx(df.loc["institutional_dma", "final_dp_charges_gst_inclusive_inr"], abs=1e-2) == 60.00
    assert pytest.approx(df.loc["full_service", "final_dp_charges_gst_inclusive_inr"], abs=1e-2) == 354.00


def test_dp_event_level_ledger_consistency():
    """Verify event-level DP charges ledger has 48 rows and correct event calculations."""
    csv_path = DOCS_DIR / "PHASE5_2_20_DP_EVENT_LEVEL_RECONCILIATION.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path)

    # 12 debit events * 4 scenarios = 48 rows
    assert len(df) == 48

    for _, row in df.iterrows():
        base = row["cdsl_base_tariff_inr"]
        markup = row["broker_markup_inr"]
        pre_tax = row["total_pre_tax_dp_inr"]
        gst = row["embedded_gst_18pct_inr"]
        total = row["total_dp_charge_gst_inclusive_inr"]

        assert pytest.approx(base + markup, abs=1e-2) == pre_tax
        assert pytest.approx(pre_tax * 0.18, abs=1e-2) == gst
        assert pytest.approx(pre_tax + gst, abs=1e-2) == total
        assert row["arithmetic_reconciliation_check"] == "EXACT_RECONCILED"


# =====================================================================
# 3. TRANSACTION COST DISAGGREGATION & GST RECONCILIATION TESTS
# =====================================================================

def test_transaction_cost_disaggregation_and_zero_residual():
    """Verify complete transaction friction disaggregation and zero unexplained residual."""
    csv_path = DOCS_DIR / "PHASE5_2_20_TRANSACTION_COST_RECONCILIATION.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path).set_index("cost_component")

    # Sum of individual pre-tax components
    components = [
        "Securities Transaction Tax (STT)",
        "Stamp Duty",
        "NSE Exchange Charges (incl IPFT)",
        "SEBI Turnover Regulatory Fee",
        "Brokerage",
        "Depository CDSL Base Tariff",
        "Broker Depository Markup",
        "Execution Slippage"
    ]
    pre_tax_sum = df.loc[components, "pre_tax_amount_inr"].sum()
    gst_sum = df.loc[components, "gst_amount_inr"].sum()
    final_sum = df.loc[components, "final_amount_inr"].sum()

    total_row = df.loc["TOTAL TRANSACTION FRICTION"]
    assert pytest.approx(pre_tax_sum, abs=1e-2) == total_row["pre_tax_amount_inr"]
    assert pytest.approx(gst_sum, abs=1e-2) == total_row["gst_amount_inr"]
    assert pytest.approx(final_sum, abs=1e-2) == total_row["final_amount_inr"]
    assert pytest.approx(pre_tax_sum + gst_sum, abs=1e-2) == 38606.57
    assert total_row["reconciliation_status"] == "ZERO_UNEXPLAINED_RESIDUAL"


def test_gst_treatment_taxable_services_only():
    """Verify GST is applied strictly at 18% to taxable services and 0% to statutory taxes."""
    csv_path = DOCS_DIR / "PHASE5_2_20_TRANSACTION_COST_RECONCILIATION.csv"
    df = pd.read_csv(csv_path).set_index("cost_component")

    # Non-taxable
    assert df.loc["Securities Transaction Tax (STT)", "gst_rate_pct"] == 0.0
    assert df.loc["Securities Transaction Tax (STT)", "gst_amount_inr"] == 0.0
    assert df.loc["Stamp Duty", "gst_rate_pct"] == 0.0
    assert df.loc["Stamp Duty", "gst_amount_inr"] == 0.0
    assert df.loc["Execution Slippage", "gst_rate_pct"] == 0.0
    assert df.loc["Execution Slippage", "gst_amount_inr"] == 0.0

    # Taxable services
    for service in [
        "NSE Exchange Charges (incl IPFT)",
        "SEBI Turnover Regulatory Fee",
        "Depository CDSL Base Tariff",
        "Broker Depository Markup"
    ]:
        row = df.loc[service]
        assert row["gst_rate_pct"] == 18.0
        assert pytest.approx(row["pre_tax_amount_inr"] * 0.18, abs=1e-2) == row["gst_amount_inr"]


# =====================================================================
# 4. BROKER TARIFF SOURCES & INSTITUTIONAL DMA CLASSIFICATION
# =====================================================================

def test_broker_tariff_sources_and_dma_classification():
    """Verify broker sources are registered and Institutional DMA is classified as illustrative."""
    scenarios_csv = DOCS_DIR / "PHASE5_2_20_BROKERAGE_DP_GST_SCENARIOS.csv"
    df_scenarios = pd.read_csv(scenarios_csv).set_index("scenario_key")

    assert df_scenarios.loc["zero_brokerage", "tariff_verification_status"] == "VERIFIED_OFFICIAL_BROKER_TARIFF"
    assert df_scenarios.loc["flat_20_broker", "tariff_verification_status"] == "VERIFIED_OFFICIAL_BROKER_TARIFF"
    assert df_scenarios.loc["full_service", "tariff_verification_status"] == "VERIFIED_OFFICIAL_BROKER_TARIFF"
    assert df_scenarios.loc["institutional_dma", "tariff_verification_status"] == "ILLUSTRATIVE_INSTITUTIONAL_ASSUMPTION"

    register_doc = DOCS_DIR / "PHASE5_2_20_BROKER_TARIFF_SOURCE_REGISTER.md"
    assert register_doc.exists()
    content = register_doc.read_text(encoding="utf-8")
    assert "https://zerodha.com/charges/" in content
    assert "https://www.angelone.in/brokerage-charges" in content
    assert "https://upstox.com/pricing/" in content
    assert "https://www.icicidirect.com/pricing" in content
    assert "ILLUSTRATIVE_INSTITUTIONAL_ASSUMPTION" in content


# =====================================================================
# 5. PRE-OPEN AUCTION MECHANICS & EXECUTION EVIDENCE TESTS
# =====================================================================

def test_amo_broker_policies_and_preopen_routing():
    """Verify AMO broker policies and NSE pre-open auction routing audit."""
    csv_path = DOCS_DIR / "PHASE5_2_20_AMO_BROKER_POLICY_COMPARISON.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path)

    assert len(df) == 5
    for _, row in df.iterrows():
        assert row["verification_status"] in ["VERIFIED_OFFICIAL_POLICY", "VERIFIED_EXCHANGE_REGULATION"]
        assert "0900" in row["preopen_auction_routing"]


def test_execution_evidence_all_price_reference_only():
    """Verify all 300 prospective records are classified as PRICE_REFERENCE_ONLY."""
    csv_path = DOCS_DIR / "PHASE5_2_20_EXECUTION_ELIGIBILITY_AUDIT.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path)

    assert len(df) == 300
    assert (df["execution_evidence_classification"] == "PRICE_REFERENCE_ONLY").all()
    assert (df["preopen_auction_routing_feasibility"] == "FEASIBLE_ROUTED_AT_0900").all()
    assert (df["fill_guarantee_status"] == "FILL_NOT_GUARANTEED_NO_AUCTION_DEPTH").all()


# =====================================================================
# 6. RETAIL 80% PROCEEDS VS 100% INSTITUTIONAL PURCHASING POWER
# =====================================================================

def test_retail_80pct_margin_vs_100pct_purchasing_power():
    """Verify strategy metrics under 100% and 80% purchasing power scenarios."""
    csv_path = DOCS_DIR / "PHASE5_2_20_CORRECTED_STRATEGY_RESULTS.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path).set_index("strategy_id")

    c1_top2 = df.loc["Candidate_1_Ridge_Top2"]
    # 100% purchasing power: +1.12%
    assert pytest.approx(c1_top2["next_open_entry_net_twr_pct"], abs=1e-2) == 1.12
    # 80% retail proceeds policy: +0.95%
    assert pytest.approx(c1_top2["sebi_80pct_margin_net_twr_pct"], abs=1e-2) == 0.95

    # Permanently rejected models remain rejected
    assert df.loc["Candidate_3_HistGBM_Top2", "governance_status"] == "PERMANENTLY_REJECTED"
    assert df.loc["Candidate_4_Family_E_Top2", "governance_status"] == "PERMANENTLY_REJECTED"

    # All rows have PRICE_REFERENCE_ONLY classification
    assert (df["evidence_classification"] == "PRICE_REFERENCE_ONLY").all()


# =====================================================================
# 7. DELIVERABLES & DECISION TOKEN TESTS
# =====================================================================

REQUIRED_DELIVERABLES = [
    "docs/PHASE5_2_20_DP_EVENT_LEVEL_RECONCILIATION.csv",
    "docs/PHASE5_2_20_BROKERAGE_DP_GST_SCENARIOS.csv",
    "docs/PHASE5_2_20_TRANSACTION_COST_RECONCILIATION.csv",
    "docs/PHASE5_2_20_AMO_BROKER_POLICY_COMPARISON.csv",
    "docs/PHASE5_2_20_EXECUTION_ELIGIBILITY_AUDIT.csv",
    "docs/PHASE5_2_20_CORRECTED_STRATEGY_RESULTS.csv",
    "docs/PHASE5_2_20_DP_SCENARIO_ARITHMETIC_AUDIT.md",
    "docs/PHASE5_2_20_BROKER_TARIFF_SOURCE_REGISTER.md",
    "docs/PHASE5_2_20_NSE_PREOPEN_MECHANICS_AUDIT.md",
    "docs/PHASE5_2_20_RETAIL_PROCEEDS_POLICY_VERIFICATION.md",
    "docs/PHASE5_2_20_DATA_GAPS_AND_LIMITATIONS.md",
    "docs/PHASE5_2_20_FINAL_DECISION.md",
]


def test_all_deliverables_exist_and_non_empty():
    """Verify all 12 core Phase 5.2.20 deliverable files exist and are non-empty."""
    for rel_path in REQUIRED_DELIVERABLES:
        fpath = REPO_ROOT / rel_path
        assert fpath.exists(), f"Deliverable missing: {rel_path}"
        assert fpath.stat().st_size > 0, f"Deliverable empty: {rel_path}"


def test_authorized_decision_token():
    """Verify presence of authoritative decision token in PHASE5_2_20_FINAL_DECISION.md."""
    decision_file = DOCS_DIR / "PHASE5_2_20_FINAL_DECISION.md"
    assert decision_file.exists()
    content = decision_file.read_text(encoding="utf-8")
    assert "BROKER_COST_SCENARIOS_FULLY_RECONCILED_CONTINUE_OBSERVATION" in content
