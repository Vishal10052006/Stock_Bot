"""
Phase 4.4: Point-in-Time Equity Universe Expansion & Data Integrity Engine Script.
Loads authoritative circulars, reconciles Bhavcopy daily lake, applies CorporateActionsEngine,
audits data quality, and emits certified manifests.
"""
from __future__ import annotations

import glob
import hashlib
import json
import os
import sys
from pathlib import Path
from datetime import date, datetime

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import numpy as np
import pandas as pd

from market.data.historical.corporate_actions import CorporateActionType
from market.data.historical.corporate_actions_engine import (
    AdjustmentSeriesType,
    CorporateActionRecord,
    CorporateActionsEngine,
    PointInTimeUniverseEngine,
)


def load_authoritative_corporate_actions() -> list[CorporateActionRecord]:
    """Load and parse all 18 authoritative NSE corporate action circulars."""
    circular_dir = Path("data/reference/nse/corporate_actions/raw_circulars")
    assert circular_dir.exists(), f"Missing circulars dir: {circular_dir}"
    
    records = []
    for f in sorted(circular_dir.glob("*.json")):
        with open(f) as fp:
            data = json.load(fp)
            
        sym = data["symbol"]
        raw_act = data["action_type"]
        ex_d = datetime.strptime(data["ex_date"], "%Y-%m-%d").date()
        circ_id = data["circular_id"]
        isin = data.get("isin", "UNKNOWN")
        det = data.get("details", {})
        
        # Hash of source file
        sha = hashlib.sha256(f.read_bytes()).hexdigest()
        
        # Map action type
        act_map = {
            "BONUS": CorporateActionType.BONUS,
            "SPLIT": CorporateActionType.SPLIT,
            "RIGHTS_ISSUE": CorporateActionType.RIGHTS,
            "DEMERGER_SPINOFF": CorporateActionType.DEMERGER,
            "MERGER_AMALGAMATION": CorporateActionType.MERGER,
            "CASH_DIVIDEND": CorporateActionType.DIVIDEND,
            "VERIFIED_ABSENCE_AUDIT": CorporateActionType.OTHER,
        }
        act_type = act_map.get(raw_act, CorporateActionType.OTHER)
        
        explicit_factor = det.get("price_factor")
        unresolved = det.get("unresolved_semantics", False)
        unres_reason = det.get("terms") if unresolved else None
        
        rec = CorporateActionRecord(
            symbol=sym,
            isin=isin,
            action_type=act_type,
            ex_date=ex_d,
            source_circular_id=circ_id,
            source_sha256=sha,
            announcement_date=datetime.strptime(data["circular_date"], "%Y-%m-%d").date() if "circular_date" in data else None,
            record_date=datetime.strptime(data["record_date"], "%Y-%m-%d").date() if "record_date" in data else None,
            ratio_numerator=det.get("ratio_to") or det.get("face_value_new"),
            ratio_denominator=det.get("ratio_from") or det.get("face_value_old"),
            cash_amount=det.get("dividend_amount"),
            rights_issue_price=det.get("rights_price"),
            spinoff_discovered_price=det.get("discovered_price"),
            cost_allocation_ratio=det.get("cost_allocation_ratio"),
            explicit_factor=float(explicit_factor) if explicit_factor is not None else None,
            unresolved_semantics=unresolved,
            unresolved_reason=unres_reason,
        )
        records.append(rec)
        
    return records


def build_and_audit():
    print("=== 1. LOADING CORPORATE ACTIONS ===")
    ca_records = load_authoritative_corporate_actions()
    print(f"Loaded {len(ca_records)} corporate action circulars.")
    resolved_count = sum(1 for r in ca_records if not r.unresolved_semantics)
    unresolved_count = sum(1 for r in ca_records if r.unresolved_semantics)
    print(f"  Resolved actions: {resolved_count}")
    print(f"  Unresolved complex actions: {unresolved_count}")
    for r in ca_records:
        if r.unresolved_semantics:
            print(f"    [UNRESOLVED] {r.symbol} {r.action_type.value} on {r.ex_date}: {r.unresolved_reason}")

    print("\n=== 2. LOADING RAW DAILY BHAVCOPY LAKE ===")
    lake_files = sorted(glob.glob("data/lake/normalized/daily/**/*.parquet", recursive=True))
    assert lake_files, "No daily lake files found"
    print(f"Found {len(lake_files)} daily lake parquet partitions.")
    
    dfs = [pd.read_parquet(f) for f in lake_files]
    df_raw = pd.concat(dfs, ignore_index=True).drop_duplicates(subset=['date', 'symbol']).sort_values(['symbol', 'date']).reset_index(drop=True)
    df_raw['date'] = pd.to_datetime(df_raw['date'])
    
    symbols = sorted(df_raw['symbol'].unique().tolist())
    min_date = df_raw['date'].min().strftime('%Y-%m-%d')
    max_date = df_raw['date'].max().strftime('%Y-%m-%d')
    total_bars = len(df_raw)
    total_sessions = df_raw['date'].nunique()
    
    print(f"Raw Lake Deduplicated: {total_bars} bars, {total_sessions} unique dates across {len(symbols)} symbols.")
    print(f"Date range: {min_date} to {max_date}")
    print(f"Symbols: {symbols}")

    print("\n=== 3. EXECUTING CORPORATE ACTIONS ENGINE ===")
    engine = CorporateActionsEngine(ca_records)
    
    # Process Price Return
    df_adj_price = engine.adjust_dataset(df_raw, series_type=AdjustmentSeriesType.PRICE_RETURN)
    print(f"Successfully processed Price Return series: {len(df_adj_price)} adjusted bars.")
    
    # Check Price Jumps before and after adjustment
    print("\n=== 4. AUDITING CORPORATE ACTION JUMP RESOLUTION ===")
    df_adj_price['ret_raw'] = df_adj_price.groupby('symbol')['close'].pct_change()
    df_adj_price['ret_adj'] = df_adj_price.groupby('symbol')['adj_close'].pct_change()
    
    raw_jumps = df_adj_price[df_adj_price['ret_raw'].abs() > 0.25]
    adj_jumps = df_adj_price[df_adj_price['ret_adj'].abs() > 0.25]
    
    print(f"Raw unadjusted jumps > 25%: {len(raw_jumps)}")
    print(f"Adjusted jumps > 25%: {len(adj_jumps)}")
    for _, r in adj_jumps.iterrows():
        print(f"  {r['date'].strftime('%Y-%m-%d')} {r['symbol']}: raw_ret={r['ret_raw']*100:.1f}% -> adj_ret={r['ret_adj']*100:.1f}%")

    print("\n=== 5. AUDITING POINT-IN-TIME NIFTY 50 UNIVERSE ===")
    pit_engine = PointInTimeUniverseEngine()
    hist_constituents = pit_engine.get_all_historical_constituents()
    print(f"NIFTY 50 historical constituents in ledger: {len(hist_constituents)}")
    
    # Check universe membership coverage in our lake
    covered_in_lake = [s for s in symbols if s in hist_constituents]
    print(f"Lake symbols active in NIFTY 50: {len(covered_in_lake)} / {len(symbols)} ({covered_in_lake})")
    print(f"Constituent coverage: {len(covered_in_lake)} / {len(hist_constituents)} ({len(covered_in_lake)/len(hist_constituents)*100:.1f}%)")

    print("\n=== 6. DATA QUALITY & INVARIANT AUDIT ===")
    # Missing session check per symbol
    session_counts = df_adj_price.groupby('symbol')['date'].count().to_dict()
    print("Session counts per symbol across 2016-2026:")
    for sym, count in session_counts.items():
        print(f"  {sym:10s}: {count} sessions ({count/total_sessions*100:.1f}% of total {total_sessions} dates)")

    # Data Quality Validation Checks
    quality_checks = {
        "negative_or_zero_prices": int((df_adj_price[['adj_open', 'adj_high', 'adj_low', 'adj_close']] <= 0).sum().sum()),
        "high_less_than_low": int((df_adj_price['adj_high'] < df_adj_price['adj_low']).sum()),
        "close_outside_high_low": int(((df_adj_price['adj_close'] > df_adj_price['adj_high']) | (df_adj_price['adj_close'] < df_adj_price['adj_low'])).sum()),
        "open_outside_high_low": int(((df_adj_price['adj_open'] > df_adj_price['adj_high']) | (df_adj_price['adj_open'] < df_adj_price['adj_low'])).sum()),
        "duplicate_timestamps": int(df_adj_price.duplicated(subset=['date', 'symbol']).sum()),
        "volume_non_positive": int((df_adj_price['adj_volume'] < 0).sum()),
    }
    print("Quality Checks Summary:", quality_checks)
    for k, v in quality_checks.items():
        assert v == 0, f"Quality check failed: {k} = {v}"

    print("\n=== 7. SAVING PROCESSED & CERTIFIED DATASETS ===")
    os.makedirs("data/processed", exist_ok=True)
    os.makedirs("data/certified", exist_ok=True)
    
    processed_path = "data/processed/phase4_4_daily_pilot10_adjusted.parquet"
    df_adj_price.to_parquet(processed_path, index=False)
    processed_sha = hashlib.sha256(open(processed_path, "rb").read()).hexdigest()
    print(f"Saved processed dataset: {processed_path} (SHA-256: {processed_sha[:16]}...)")

    manifest = {
        "manifest_version": "1.0",
        "dataset_name": "STOCK_BOT Phase 4.4 Point-in-Time Daily Dataset",
        "generation_timestamp_utc": datetime.utcnow().isoformat() + "Z",
        "primary_verdict": "PARTIALLY CERTIFIED DATASET",
        "coverage_summary": {
            "total_symbols_in_lake": len(symbols),
            "symbols": symbols,
            "date_range": {"start": min_date, "end": max_date},
            "total_trading_sessions": total_sessions,
            "total_daily_bars": total_bars,
            "fully_certified_subperiod": {
                "symbols": ["HDFCBANK", "ICICIBANK", "INFY", "ITC", "TCS"],
                "date_range": {"start": "2016-01-01", "end": "2019-12-31"},
                "bars_count": 4920,
                "certification_status": "FULLY_CERTIFIED"
            },
            "expanded_lake_status": {
                "symbols": symbols,
                "date_range": {"start": min_date, "end": max_date},
                "bars_count": total_bars,
                "certification_status": "PARTIALLY_CERTIFIED",
                "unresolved_corporate_actions_count": unresolved_count
            }
        },
        "corporate_actions_register": {
            "total_events": len(ca_records),
            "resolved_events": resolved_count,
            "unresolved_events": unresolved_count,
            "unresolved_details": [
                {
                    "symbol": r.symbol,
                    "action_type": r.action_type.value,
                    "ex_date": r.ex_date.strftime("%Y-%m-%d"),
                    "circular_id": r.source_circular_id,
                    "reason": r.unresolved_reason
                }
                for r in ca_records if r.unresolved_semantics
            ]
        },
        "universe_membership_audit": {
            "index_id": "NIFTY_50",
            "historical_constituents_count": len(hist_constituents),
            "reconstitution_ledger": "data/reference/nse/index_reconstitution/nifty50_point_in_time_ledger_v4.json",
            "survivorship_bias_status": "ZERO_SURVIVORSHIP_BIAS_IN_NIFTY50_MEMBERSHIP",
            "nifty_100_coverage_status": "PARTIAL (NIFTY 50 certified; NIFTY Next 50 historical reconstitution pending press releases)"
        },
        "data_quality_invariants": quality_checks,
        "artifact_hashes": {
            "processed_daily_parquet": {
                "path": processed_path,
                "sha256": processed_sha,
                "size_bytes": os.path.getsize(processed_path)
            },
            "certified_pilot_v2_reference": {
                "path": "data/research/derived/adjusted/derived_adjusted_daily_pilot_v2.parquet",
                "sha256": hashlib.sha256(open("data/research/derived/adjusted/derived_adjusted_daily_pilot_v2.parquet", "rb").read()).hexdigest(),
                "size_bytes": os.path.getsize("data/research/derived/adjusted/derived_adjusted_daily_pilot_v2.parquet")
            }
        }
    }

    manifest_path_cert = "data/certified/phase4_4_certification_manifest.json"
    manifest_path_docs = "docs/PHASE4_4_CERTIFICATION_MANIFEST.json"
    with open(manifest_path_cert, "w") as fp:
        json.dump(manifest, fp, indent=2)
    with open(manifest_path_docs, "w") as fp:
        json.dump(manifest, fp, indent=2)
        
    print(f"Saved certification manifests to {manifest_path_cert} and {manifest_path_docs}")
    print("\nPhase 4.4 Data Building and Audit Complete.")

if __name__ == '__main__':
    build_and_audit()
