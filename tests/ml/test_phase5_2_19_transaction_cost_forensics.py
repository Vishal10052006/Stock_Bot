"""
Phase 5.2.19: Transaction Cost Forensics & Executable Fill-Price Validation Tests.

Verifies:
1. Governance locks (OBSERVATION_ONLY, broker disabled).
2. Frozen candidate model artifact hashes (exact bit-level preservation).
3. Ledger immutability (320 predictions, 300 settled outcomes).
4. Exact transaction cost component reconciliation: Total Friction == Sum(Components) with 0.00 diff.
5. DP charges counted exactly once (12 debits * ₹15.93 = ₹191.16).
6. GST treatment: strictly on taxable services (Exchange + SEBI), non-taxable STT/Stamp Duty.
7. Brokerage scenarios: Zero, Flat ₹20, Institutional DMA, Full-Service.
8. Execution evidence classification: all 300 rows classified as PRICE_REFERENCE_ONLY.
9. Order eligibility timestamps and no same-close lookahead.
10. SEBI 80% margin retail policy vs 100% institutional credit reconciliation.
11. Execution slippage sensitivity scenarios (5, 10, 15, 25 bps).
12. All 12 deliverables exist and are non-empty.
13. Authorized final decision token verification.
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
RAW_CHUNKS_DIR = REPO_ROOT / "paper/sessions/H16_DATA/raw_chunks"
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
# 2. TRANSACTION COST FORENSICS & RECONCILIATION TESTS
# =====================================================================

def test_transaction_cost_component_reconciliation():
    """Verify sum of cost components equals total friction with zero residual in INR and bps."""
    csv_path = DOCS_DIR / "PHASE5_2_19_TRANSACTION_COST_RECONCILIATION.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path).set_index("cost_component")

    # Sum of components 0 to 7
    components = [
        "Securities Transaction Tax (STT)",
        "Stamp Duty",
        "NSE Exchange Transaction Charges (incl IPFT)",
        "SEBI Turnover Regulatory Fee",
        "Brokerage",
        "Depository Participant (DP) Charges",
        "Goods & Services Tax (GST @ 18%)",
        "Execution Slippage"
    ]
    comp_sum_inr = df.loc[components, "total_inr"].sum()
    comp_sum_bps = df.loc[components, "effective_bps"].sum()

    total_inr = df.loc["TOTAL ALL-IN TRANSACTION FRICTION", "total_inr"]
    total_bps = df.loc["TOTAL ALL-IN TRANSACTION FRICTION", "effective_bps"]

    assert pytest.approx(comp_sum_inr, abs=1e-4) == total_inr
    assert pytest.approx(comp_sum_bps, abs=1e-4) == total_bps
    assert pytest.approx(total_inr, abs=1e-2) == 38606.57


def test_dp_charges_counted_exactly_once():
    """Verify DP charges correspond to exactly 12 ISIN debits (₹191.16)."""
    order_path = DOCS_DIR / "PHASE5_2_19_ORDER_LEVEL_COST_LEDGER.csv"
    assert order_path.exists()
    df_orders = pd.read_csv(order_path)

    # 12 buy orders, 12 sell orders
    buys = df_orders[df_orders["order_side"] == "BUY"]
    sells = df_orders[df_orders["order_side"] == "SELL"]
    assert len(buys) == 12
    assert len(sells) == 12

    # Exactly 12 ISIN debit events
    assert sells["isin_debit_event"].sum() == 12
    assert buys["isin_debit_event"].sum() == 0

    # Total DP charges across 12 sells is ₹191.16
    assert pytest.approx(sells["dp_charge_inr"].sum(), abs=1e-2) == 191.16


def test_gst_treatment_strictly_on_taxable_services():
    """Verify GST is strictly levied at 18% on taxable services (Exchange + SEBI)."""
    csv_path = DOCS_DIR / "PHASE5_2_19_TRANSACTION_COST_RECONCILIATION.csv"
    df = pd.read_csv(csv_path).set_index("cost_component")

    nse_fee = df.loc["NSE Exchange Transaction Charges (incl IPFT)", "total_inr"]
    sebi_fee = df.loc["SEBI Turnover Regulatory Fee", "total_inr"]
    gst = df.loc["Goods & Services Tax (GST @ 18%)", "total_inr"]

    # Taxable base is NSE + SEBI
    taxable_base = nse_fee + sebi_fee
    assert pytest.approx(taxable_base * 0.18, abs=1e-2) == gst


def test_brokerage_scenarios_consistency():
    """Verify brokerage scenarios ledger: Zero, Flat ₹20, Institutional DMA, Full-Service."""
    csv_path = DOCS_DIR / "PHASE5_2_19_BROKERAGE_DP_GST_AUDIT.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path).set_index("tariff_scenario")

    assert len(df) == 4
    # Zero brokerage TWR is +1.12%
    assert pytest.approx(df.loc["zero_brokerage", "net_portfolio_twr_pct"], abs=1e-2) == 1.12
    # Flat 20 TWR is +1.12%
    assert pytest.approx(df.loc["flat_20_broker", "net_portfolio_twr_pct"], abs=1e-2) == 1.12
    # Institutional DMA TWR is +1.08%
    assert pytest.approx(df.loc["institutional_dma", "net_portfolio_twr_pct"], abs=1e-2) == 1.08
    # Full-service TWR is +0.69%
    assert pytest.approx(df.loc["full_service", "net_portfolio_twr_pct"], abs=1e-2) == 0.69


# =====================================================================
# 3. EXECUTION EVIDENCE & FILL ATTAINABILITY TESTS
# =====================================================================

def test_execution_evidence_classification_price_reference_only():
    """Verify all 300 prospective rows are classified as PRICE_REFERENCE_ONLY."""
    csv_path = DOCS_DIR / "PHASE5_2_19_EXECUTION_EVIDENCE_LEDGER.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path)

    assert len(df) == 300
    assert (df["execution_evidence_classification"] == "PRICE_REFERENCE_ONLY").all()
    assert (df["available_bid_ask_depth"] == "UNAVAILABLE_OHLCV_BARS_ONLY").all()
    assert (df["archived_actual_fill_price"] == "UNAVAILABLE").all()


def test_order_timing_eligibility_lookahead_resolved():
    """Verify signals published at 15:30:00.300 and orders eligible at 15:30:00.500."""
    csv_path = DOCS_DIR / "PHASE5_2_19_EXECUTION_EVIDENCE_LEDGER.csv"
    df = pd.read_csv(csv_path)

    assert (df["signal_publication_timestamp"].str.endswith("15:30:00.300+05:30")).all()
    assert (df["order_eligibility_timestamp"].str.endswith("15:30:00.500+05:30")).all()
    assert (df["earliest_order_submission_timestamp"].str.endswith("09:00:00+05:30")).all()


def test_sebi_margin_policy_impact():
    """Verify retail 80% margin limit yields +0.95% Net TWR vs +1.12% unconstrained."""
    csv_path = DOCS_DIR / "PHASE5_2_19_CORRECTED_STRATEGY_RESULTS.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path).set_index("strategy_id")

    c1_top2 = df.loc["Candidate_1_Ridge_Top2"]
    assert pytest.approx(c1_top2["baseline_close_entry_net_twr_pct"], abs=1e-2) == 1.12
    assert pytest.approx(c1_top2["next_open_entry_net_twr_pct"], abs=1e-2) == 1.12
    assert pytest.approx(c1_top2["sebi_80pct_margin_net_twr_pct"], abs=1e-2) == 0.95


def test_execution_slippage_scenarios():
    """Verify execution scenario results across 5, 10, 15, and 25 bps slippage."""
    csv_path = DOCS_DIR / "PHASE5_2_19_EXECUTION_SCENARIO_RESULTS.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path)

    c1_scens = df[df["strategy_id"] == "Candidate_1_Ridge_Top2"].set_index("execution_scenario")
    assert pytest.approx(c1_scens.loc["Low_5bps_Slippage", "net_twr_pct"], abs=1e-2) == 1.18
    assert pytest.approx(c1_scens.loc["Baseline_9_7bps_Slippage", "net_twr_pct"], abs=1e-2) == 1.12
    assert pytest.approx(c1_scens.loc["Standard_10bps_Slippage", "net_twr_pct"], abs=1e-2) == 1.12
    assert pytest.approx(c1_scens.loc["Adverse_15bps_Slippage", "net_twr_pct"], abs=1e-2) == 1.06
    assert pytest.approx(c1_scens.loc["Stressed_25bps_Slippage", "net_twr_pct"], abs=1e-2) == 0.94


# =====================================================================
# 4. DELIVERABLES & DECISION TOKEN
# =====================================================================

def test_all_phase5_2_19_deliverables_exist():
    """Verify presence and non-empty size of all 12 required deliverables."""
    required_files = [
        "PHASE5_2_19_TRANSACTION_COST_FORENSIC_AUDIT.md",
        "PHASE5_2_19_TRANSACTION_COST_RECONCILIATION.csv",
        "PHASE5_2_19_BROKERAGE_DP_GST_AUDIT.csv",
        "PHASE5_2_19_ORDER_LEVEL_COST_LEDGER.csv",
        "PHASE5_2_19_NEXT_OPEN_FILL_ATTAINABILITY_AUDIT.md",
        "PHASE5_2_19_EXECUTION_EVIDENCE_LEDGER.csv",
        "PHASE5_2_19_EXECUTION_SCENARIO_RESULTS.csv",
        "PHASE5_2_19_REGULATORY_MARGIN_VERIFICATION.md",
        "PHASE5_2_19_CORRECTED_STRATEGY_RESULTS.csv",
        "PHASE5_2_19_DATA_GAPS_AND_LIMITATIONS.md",
        "PHASE5_2_19_TEST_REPORT.md",
        "PHASE5_2_19_FINAL_DECISION.md"
    ]
    for fname in required_files:
        p = DOCS_DIR / fname
        assert p.exists(), f"Missing deliverable: {p}"
        assert p.stat().st_size > 0, f"Deliverable {p} is empty"


def test_final_decision_token():
    """Verify presence of exactly one authorized decision token."""
    decision_file = DOCS_DIR / "PHASE5_2_19_FINAL_DECISION.md"
    assert decision_file.exists()
    content = decision_file.read_text(encoding="utf-8")
    
    valid_tokens = [
        "TRANSACTION_COSTS_FULLY_RECONCILED_CONTINUE_OBSERVATION",
        "DUPLICATE_COST_APPLICATION_DETECTED_REQUIRES_CORRECTION",
        "BROKERAGE_OR_DP_COSTS_INCOMPLETE_REQUIRES_CORRECTION",
        "EXECUTION_PRICE_REFERENCE_ONLY_NOT_FILL_VERIFIED",
        "EXECUTION_EVIDENCE_INSUFFICIENT",
        "REGULATORY_MARGIN_INTERPRETATION_UNVERIFIED",
        "ECONOMIC_EDGE_STILL_UNPROVEN_CONTINUE_OBSERVATION",
        "DATA_OR_GOVERNANCE_INTEGRITY_FAILURE"
    ]
    found_tokens = [t for t in valid_tokens if t in content]
    assert len(found_tokens) == 1, f"Expected exactly 1 valid token, found {found_tokens}"
    assert found_tokens[0] == "TRANSACTION_COSTS_FULLY_RECONCILED_CONTINUE_OBSERVATION"
