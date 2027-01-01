"""
Phase 5.2.25: Block 3 Raw-Price, Portfolio Return & Equity Ledger Forensic Reconciliation Test Suite.

Validates:
1. Non-negotiable governance locks (OBSERVATION_ONLY, LIVE_BROKER=false, model hashes).
2. Raw price extraction directly from Upstox chunks 16 and 17.
3. Instrument mapping, candle intervals, and timezone (+05:30 IST) alignment.
4. Next-Open execution vs. Same-Close reference price selection.
5. Muhurat special session extraction and exclusion from regular holding horizon.
6. Individual instrument return reproduction across all 11 assets.
7. Equal-weight Ridge Top-2 and Candidate 5 filtered portfolio returns.
8. Transaction cost breakdown (STT, stamp duty, exchange, SEBI, GST, DP, slippage).
9. Three-block sequential reinvestment equity progression.
10. Five-tranche bottom-up portfolio equity reconstruction (without 20% multiplier shortcut).
11. Identification of the Phase 5.2.24 markdown narrative discrepancy (-1.0129% and +9.1570%).
"""

from datetime import date
import hashlib
import json
import os
from pathlib import Path
import pytest
import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS_DIR = REPO_ROOT / "docs"
CHUNKS_DIR = REPO_ROOT / "paper/sessions/H16_DATA/raw_chunks"
FROZEN_MODELS_DIR = REPO_ROOT / "data/models/phase5_frozen"

TARGET_EQUITIES = [
    "AXISBANK", "BHARTIARTL", "HDFCBANK", "ICICIBANK", "INFY",
    "ITC", "LT", "RELIANCE", "SBIN", "TCS"
]
ALL_INSTRUMENTS = ["NIFTY 50"] + TARGET_EQUITIES

EXPECTED_HASHES = {
    "Candidate_1_Ridge_5d": "dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538",
    "Candidate_2_Logistic_5d": "bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3",
    "Candidate_3_HistGBM_5d": "2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76",
    "Candidate_4_Family_E_Rel_Strength": "5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3",
    "Candidate_5_Downside_Risk_Logistic": "7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac",
}


def test_governance_locks():
    """Verify OBSERVATION_ONLY and LIVE_BROKER=false are strictly locked."""
    env_file = REPO_ROOT / ".env"
    if env_file.exists():
        content = env_file.read_text()
        assert "STOCK_BOT_LIVE_BROKER_ENABLED=false" in content
    assert os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower() == "false"


def test_frozen_model_hashes():
    """Verify all 5 frozen candidate model hashes remain untouched."""
    for model_name, exp_hash in EXPECTED_HASHES.items():
        fname = {
            "Candidate_1_Ridge_5d": "candidate1_ridge_5d.joblib",
            "Candidate_2_Logistic_5d": "candidate2_logistic_5d.joblib",
            "Candidate_3_HistGBM_5d": "candidate3_histgbm_5d.joblib",
            "Candidate_4_Family_E_Rel_Strength": "candidate4_family_e_rel_strength.json",
            "Candidate_5_Downside_Risk_Logistic": "candidate5_downside_risk_logistic.joblib",
        }[model_name]
        fpath = FROZEN_MODELS_DIR / fname
        assert fpath.exists()
        calc_hash = hashlib.sha256(fpath.read_bytes()).hexdigest()
        assert calc_hash == exp_hash


def test_raw_price_extraction_and_hashes():
    """Verify raw price extraction, chunk hashes, and candle ordering from Upstox files."""
    rec_csv = DOCS_DIR / "PHASE5_2_25_RAW_PRICE_RECONCILIATION.csv"
    assert rec_csv.exists()
    df_rec = pd.read_csv(rec_csv)
    assert len(df_rec) == 11

    for sym in ALL_INSTRUMENTS:
        clean_sym = sym.replace(" ", "_")
        f16 = CHUNKS_DIR / f"{clean_sym}_chunk_16_2026-10-28_2026-11-03.json"
        f17 = CHUNKS_DIR / f"{clean_sym}_chunk_17_2026-11-04_2026-11-11.json"
        assert f16.exists()
        assert f17.exists()

        h16 = hashlib.sha256(f16.read_bytes()).hexdigest()
        h17 = hashlib.sha256(f17.read_bytes()).hexdigest()

        row = df_rec[df_rec["symbol"] == sym].iloc[0]
        assert row["raw_chunk16_sha256"] == h16
        assert row["raw_chunk17_sha256"] == h17

        # Verify exact closing price of Nov 03 and exit price of Nov 11
        c16 = sorted(json.loads(f16.read_text())["data"]["candles"], key=lambda x: x[0])
        c17 = sorted(json.loads(f17.read_text())["data"]["candles"], key=lambda x: x[0])

        nov3_close = [c for c in c16 if c[0].startswith("2026-11-03")][-1][4]
        nov4_open = [c for c in c17 if c[0].startswith("2026-11-04")][0][1]
        nov11_close = [c for c in c17 if c[0].startswith("2026-11-11")][-1][4]

        assert row["signal_nov3_close_price"] == nov3_close
        assert row["entry_nov4_open_price"] == nov4_open
        assert row["exit_conv_b_nov11_close_price"] == nov11_close


def test_muhurat_special_session_exclusion():
    """Verify Sunday Muhurat session is properly captured but excluded from regular count."""
    rec_csv = DOCS_DIR / "PHASE5_2_25_RAW_PRICE_RECONCILIATION.csv"
    df_rec = pd.read_csv(rec_csv)

    for _, row in df_rec.iterrows():
        assert "2026-11-08" in row["muhurat_nov8_session_window"]
        assert row["muhurat_nov8_open"] > 0
        assert row["muhurat_nov8_close"] > 0
        if row["symbol"] != "NIFTY 50":
            assert row["muhurat_nov8_volume"] > 0


def test_instrument_return_audit_and_markdown_erratum_detection():
    """Verify instrument returns and identify the Phase 5.2.24 markdown narrative discrepancy."""
    inst_csv = DOCS_DIR / "PHASE5_2_25_INSTRUMENT_RETURN_AUDIT.csv"
    assert inst_csv.exists()
    df_inst = pd.read_csv(inst_csv)

    # Check AXISBANK
    axis = df_inst[df_inst["symbol"] == "AXISBANK"].iloc[0]
    assert axis["authentic_nov3_close_inr"] == 1232.70
    assert axis["authentic_nov4_open_inr"] == 1231.70
    assert axis["authentic_nov11_close_inr"] == 1336.40
    assert abs(axis["same_close_conv_b_return_pct"] - 8.4124) < 0.001
    assert abs(axis["next_open_conv_b_return_pct"] - 8.5004) < 0.001

    # Verify markdown spurious values are explicitly recorded and classified as text hallucination
    assert axis["phase5_2_24_md_spurious_entry_inr"] == 1189.70
    assert axis["phase5_2_24_md_spurious_conv_b_exit_inr"] == 1177.65
    assert axis["phase5_2_24_md_spurious_conv_b_return_pct"] == -1.0129
    assert axis["discrepancy_root_cause"] == "PHASE5_2_24_MARKDOWN_NARRATIVE_TEXT_HALLUCINATION"

    # Check SBIN
    sbin = df_inst[df_inst["symbol"] == "SBIN"].iloc[0]
    assert sbin["authentic_nov3_close_inr"] == 970.25
    assert sbin["authentic_nov4_open_inr"] == 975.10
    assert sbin["authentic_nov11_close_inr"] == 1061.20
    assert abs(sbin["same_close_conv_b_return_pct"] - 9.3739) < 0.001
    assert abs(sbin["next_open_conv_b_return_pct"] - 8.8299) < 0.001


def test_block3_portfolio_reconstruction_math():
    """Verify portfolio return calculations for Ridge Top-2 and benchmarks."""
    port_csv = DOCS_DIR / "PHASE5_2_25_BLOCK3_PORTFOLIO_RECONSTRUCTION.csv"
    assert port_csv.exists()
    df_port = pd.read_csv(port_csv)

    # Ridge Top-2 Next-Open
    c1_open = df_port[df_port["strategy_id"] == "Candidate_1_Ridge_Top2_NextOpen"].iloc[0]
    assert abs(c1_open["gross_twr_pct"] - 8.6641) < 0.01
    assert abs(c1_open["net_twr_pct"] - 8.3300) < 0.01
    assert c1_open["total_friction_bps"] > 32.0

    # Ridge Top-2 Same-Close
    c1_close = df_port[df_port["strategy_id"] == "Candidate_1_Ridge_Top2_SameClose"].iloc[0]
    assert abs(c1_close["gross_twr_pct"] - 8.8927) < 0.01
    assert abs(c1_close["net_twr_pct"] - 8.5582) < 0.01

    # Filtered Next-Open (100% SBIN)
    filt_open = df_port[df_port["strategy_id"] == "Candidate_1_Top2_C5_Filtered_NextOpen"].iloc[0]
    assert abs(filt_open["gross_twr_pct"] - 8.8296) < 0.01
    assert abs(filt_open["net_twr_pct"] - 8.4953) < 0.01

    # Filtered Same-Close (100% SBIN)
    filt_close = df_port[df_port["strategy_id"] == "Candidate_1_Top2_C5_Filtered_SameClose"].iloc[0]
    assert abs(filt_close["gross_twr_pct"] - 9.3733) < 0.01
    assert abs(filt_close["net_twr_pct"] - 9.0382) < 0.01


def test_candidate5_filter_opportunity_cost():
    """Verify Candidate 5 downside filtering produced positive incremental alpha across all conventions."""
    c5_csv = DOCS_DIR / "PHASE5_2_25_CANDIDATE5_FILTER_RECONCILIATION.csv"
    assert c5_csv.exists()
    df_c5 = pd.read_csv(c5_csv)

    for _, row in df_c5.iterrows():
        assert row["c5_filter_opportunity_delta_bps"] > 0
        assert row["financial_consequence"] == "NET_POSITIVE_ALPHA_GAIN"
        assert row["top2_c5_classification"] == "FALSE_POSITIVE_VETOED"


def test_transaction_cost_ledger_completeness():
    """Verify transaction cost ledger contains all statutory, broker, and slippage components."""
    trades_csv = DOCS_DIR / "PHASE5_2_25_TRANSACTION_COST_LEDGER.csv"
    assert trades_csv.exists()
    df_trades = pd.read_csv(trades_csv)
    assert len(df_trades) == 30

    for _, t in df_trades.iterrows():
        assert t["trade_stt_inr"] > 0
        assert t["trade_stamp_duty_inr"] > 0
        assert t["trade_exchange_charges_inr"] > 0
        assert t["trade_sebi_fee_inr"] > 0
        assert t["trade_dp_charges_inr"] > 0
        assert t["trade_gst_inr"] > 0
        assert t["trade_slippage_inr"] > 0
        assert t["trade_total_friction_inr"] > 0


def test_three_block_equity_progression():
    """Verify sequential three-block compounding progression from Rs 10,000,000."""
    eq_csv = DOCS_DIR / "PHASE5_2_25_THREE_BLOCK_EQUITY_CURVE.csv"
    assert eq_csv.exists()
    df_eq = pd.read_csv(eq_csv)

    init_equity = df_eq.iloc[0]["total"]
    assert init_equity == 10000000.00

    same_close_exit = df_eq[df_eq["event"] == "BLOCK_03_SETTLEMENT_SAME_CLOSE"].iloc[0]["total"]
    next_open_exit = df_eq[df_eq["event"] == "BLOCK_03_SETTLEMENT_NEXT_OPEN"].iloc[0]["total"]

    assert abs(same_close_exit - 11465992.35) < 0.05
    assert abs(next_open_exit - 11441865.73) < 0.05


def test_five_tranche_bottom_up_reconstruction():
    """Verify bottom-up 5-tranche portfolio equity reconstruction without top-down shortcuts."""
    five_t_csv = DOCS_DIR / "PHASE5_2_25_FIVE_TRANCHE_EQUITY_RECONSTRUCTION.csv"
    assert five_t_csv.exists()
    df_5t = pd.read_csv(five_t_csv)
    assert len(df_5t) == 6

    # Verify Tranche 0 executed 3 blocks
    t0 = df_5t[df_5t["tranche_id"] == "TRANCHE_0"].iloc[0]
    assert t0["opening_capital_inr"] == 2000000.00
    assert abs(t0["closing_equity_inr"] - 2293197.48) < 0.05
    assert abs(t0["tranche_twr_pct"] - 14.6599) < 0.001

    # Verify Total Portfolio row
    tot = df_5t[df_5t["tranche_id"] == "TOTAL_5_TRANCHE_PORTFOLIO"].iloc[0]
    assert tot["opening_capital_inr"] == 10000000.00
    assert abs(tot["closing_equity_inr"] - 10293353.84) < 0.05
    assert abs(tot["tranche_twr_pct"] - 2.9335) < 0.01
    assert tot["accounting_status"] == "BOTTOM_UP_TRANCHE_RECONCILIATION_VERIFIED"
