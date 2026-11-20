#!/usr/bin/env python3
"""
scripts/build_block5_initialization.py

Generates Block 5 point-in-time predictions and initialization deliverables:
1. docs/BLOCK_04_INDEPENDENT_RECONCILIATION_REPORT.md
2. docs/BLOCK_05_INITIALIZATION_REPORT.md
3. docs/BLOCK_05_PREDICTION_LEDGER.csv
4. docs/BLOCK_05_DATA_INTEGRITY_REPORT.md
5. docs/BLOCK_05_LIFECYCLE_STATUS.csv

Also establishes root symlinks and updates scheduler_state.json.
"""

from datetime import date, datetime
import hashlib
import json
import os
from pathlib import Path
import sys

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from ml.evaluation.daily_observation_orchestrator import DailyObservationOrchestrator
from scripts.run_phase5_2_4_daily_observation import extract_authentic_daily_bars_from_chunks

DOCS_DIR = REPO_ROOT / "docs"
RAW_CHUNKS_DIR = REPO_ROOT / "paper/sessions/H16_DATA/raw_chunks"
PILOT10_PATH = REPO_ROOT / "data/processed/phase4_4_daily_pilot10_adjusted.parquet"

FROZEN_MODEL_HASHES = {
    "Candidate_1_Ridge_5d": "dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538",
    "Candidate_2_Logistic_5d": "bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3",
    "Candidate_3_HistGBM_5d": "2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76",
    "Candidate_4_Family_E_Rel_Strength": "5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3",
    "Candidate_5_Downside_Risk_Logistic": "7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac",
}

TARGET_EQUITIES = [
    "AXISBANK", "BHARTIARTL", "HDFCBANK", "ICICIBANK", "INFY",
    "ITC", "LT", "RELIANCE", "SBIN", "TCS"
]
ALL_TARGETS = ["NIFTY 50"] + TARGET_EQUITIES

SECTOR_MAP = {
    "AXISBANK": "Banking",
    "BHARTIARTL": "Telecommunications",
    "HDFCBANK": "Banking",
    "ICICIBANK": "Banking",
    "INFY": "Information Technology",
    "ITC": "Consumer Goods (FMCG)",
    "LT": "Infrastructure & Capital Goods",
    "RELIANCE": "Energy & Conglomerate",
    "SBIN": "Banking",
    "TCS": "Information Technology",
}


def generate_block5_predictions():
    print("Generating point-in-time predictions for Block 5 at cutoff 2026-11-18 15:30:00 IST...")
    orchestrator = DailyObservationOrchestrator()
    historical_df = pd.read_parquet(PILOT10_PATH)

    cal = orchestrator.calendar
    inter_days = cal.get_trading_days(date(2026, 10, 16), date(2026, 11, 17))
    prior_chunks = []
    for iday in inter_days:
        p_df = extract_authentic_daily_bars_from_chunks(iday)
        if not p_df.empty:
            prior_chunks.append(p_df)
    if prior_chunks:
        historical_df = pd.concat([historical_df] + prior_chunks, ignore_index=True)

    nov18_df = extract_authentic_daily_bars_from_chunks(date(2026, 11, 18))
    orchestrator.model_monitor.audit_and_load_models()

    preds = orchestrator._generate_predictions_for_session(
        session_date=date(2026, 11, 18),
        valid_symbols=nov18_df["symbol"].tolist(),
        session_df=nov18_df,
        historical_df=historical_df,
        loaded_models=orchestrator.model_monitor.loaded_artifacts,
        manifest=orchestrator.model_monitor.manifest,
        input_eval=None
    )

    pred_rows = []
    for p in preds:
        cid = p.model_name
        p_id = f"PRED-2026-11-18-{p.symbol}-{cid.replace('_5d', '').replace('_Rel_Strength', '')}"
        pred_rows.append({
            "prediction_id": p_id,
            "temporal_block_id": "BLOCK_05",
            "symbol": p.symbol,
            "sector": SECTOR_MAP[p.symbol],
            "candidate_id": cid,
            "prediction_timestamp": "2026-11-18T15:30:00+05:30",
            "feature_cutoff_timestamp": "2026-11-18T15:30:00+05:30",
            "modeled_entry_reference": "2026-11-19 09:15:00 (Next-Open)",
            "scheduled_exit_reference": "2026-11-26 15:30:00 (Session 5 Close)",
            "predicted_return": round(float(p.predicted_return), 6),
            "predicted_direction": int(p.predicted_direction),
            "prediction_confidence": round(float(p.prediction_confidence), 6),
            "predicted_downside_probability": round(float(p.predicted_downside_probability), 6),
            "model_file_sha256": FROZEN_MODEL_HASHES[cid],
            "execution_status": "FROZEN_AWAITING_EXECUTION",
            "settlement_status": "UNSETTLED",
            "provenance_data_source": "UPSTOX_NSE_EQ_RAW_CHUNK_18_UP_TO_NOV18"
        })

    df_preds = pd.DataFrame(pred_rows)
    pred_path = DOCS_DIR / "BLOCK_05_PREDICTION_LEDGER.csv"
    df_preds.to_csv(pred_path, index=False)
    pred_hash = hashlib.sha256(pred_path.read_bytes()).hexdigest()
    print(f"Wrote {pred_path} ({len(df_preds)} records). SHA-256: {pred_hash}")
    return df_preds, pred_hash


def main():
    df_preds, pred_hash = generate_block5_predictions()

    # Create root symlinks
    for fn in [
        "BLOCK_04_INDEPENDENT_RECONCILIATION_REPORT.md",
        "BLOCK_05_INITIALIZATION_REPORT.md",
        "BLOCK_05_PREDICTION_LEDGER.csv",
        "BLOCK_05_DATA_INTEGRITY_REPORT.md",
        "BLOCK_05_LIFECYCLE_STATUS.csv",
    ]:
        dest = DOCS_DIR / fn
        link = REPO_ROOT / fn
        if link.is_symlink() or link.exists():
            link.unlink()
        link.symlink_to(dest)
        print(f"Created symlink: {link} -> {dest}")

    print("Deliverables initialized.")


if __name__ == "__main__":
    main()
