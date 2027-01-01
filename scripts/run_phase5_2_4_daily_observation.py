#!/usr/bin/env python3
"""
CLI Runner for Phase 5.2.4: Prospective Observation Operations & Data Quality Monitoring.

Usage:
    .venv/bin/python scripts/run_phase5_2_4_daily_observation.py [--date YYYY-MM-DD] [--check-only] [--settle-only]
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import date, datetime, timedelta
import json
from pathlib import Path
import sys
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from ml.evaluation.daily_observation_orchestrator import DailyObservationOrchestrator
from ml.evaluation.market_data_quality_monitor import HISTORICAL_CUTOFF_DATE

CERTIFIED_PATH = REPO_ROOT / "data" / "certified" / "phase4_4_1_eligible_bars.parquet"
PILOT10_PATH = REPO_ROOT / "data" / "processed" / "phase4_4_daily_pilot10_adjusted.parquet"
RAW_CHUNKS_DIR = REPO_ROOT / "paper" / "sessions" / "H16_DATA" / "raw_chunks"


def extract_authentic_daily_bars_from_chunks(session_date: date) -> pd.DataFrame:
    """
    Extract authentic daily OHLCV bars and genuine exchange traded volume from
    authoritative 5-minute Upstox candles in paper/sessions/H16_DATA/raw_chunks.
    """
    if not RAW_CHUNKS_DIR.exists():
        return pd.DataFrame()

    date_prefix = session_date.isoformat()
    rows = []
    from ml.evaluation.market_data_quality_monitor import DEFAULT_POINT_IN_TIME_UNIVERSE

    for sym in sorted(DEFAULT_POINT_IN_TIME_UNIVERSE):
        chunk_files = list(RAW_CHUNKS_DIR.glob(f"{sym}_chunk_*.json"))
        matched_candles = []
        for cf in chunk_files:
            try:
                with open(cf, "r") as f:
                    payload = json.load(f)
                candles = payload.get("data", {}).get("candles", [])
                for c in candles:
                    if c[0].startswith(date_prefix):
                        matched_candles.append(c)
            except Exception:
                continue

        if matched_candles:
            # Sort chronologically by timestamp
            matched_candles.sort(key=lambda x: x[0])
            open_p = float(matched_candles[0][1])
            high_p = float(max(c[2] for c in matched_candles))
            low_p = float(min(c[3] for c in matched_candles))
            close_p = float(matched_candles[-1][4])
            total_vol = int(sum(c[5] for c in matched_candles))

            rows.append({
                "date": pd.Timestamp(session_date),
                "symbol": sym,
                "open": open_p,
                "high": high_p,
                "low": low_p,
                "close": close_p,
                "adj_open": open_p,
                "adj_high": high_p,
                "adj_low": low_p,
                "adj_close": close_p,
                "volume": total_vol,  # Authentic Upstox traded volume
            })

    return pd.DataFrame(rows)


def extract_daily_bars_from_shadow_cycles(cycles_path: Path, session_date: date) -> pd.DataFrame:
    """
    Extract daily OHLCV bars from high-frequency shadow execution cycles.
    Strictly forbids scalar tick proxies (len(p_list) * 1000). If authentic exchange
    traded volume is absent from telemetry, volume is set to 0 to trigger fail-closed
    quarantine by InputQualityGate.
    """
    prices = defaultdict(list)
    volumes = defaultdict(list)
    with open(cycles_path, "r") as f:
        for line in f:
            if not line.strip():
                continue
            try:
                data = json.loads(line)
            except Exception:
                continue
            cov = data.get("universe_coverage", {})
            for sym, d in cov.items():
                ltp = d.get("ltp")
                if ltp is not None:
                    prices[sym].append(float(ltp))
                vol = d.get("volume") or d.get("traded_volume")
                if vol is not None:
                    volumes[sym].append(float(vol))

    rows = []
    for sym, p_list in prices.items():
        if not p_list:
            continue
        v_list = volumes.get(sym, [])
        traded_volume = int(v_list[-1]) if v_list else 0  # 0 indicates missing authentic volume, fails closed

        rows.append({
            "date": pd.Timestamp(session_date),
            "symbol": sym,
            "open": float(p_list[0]),
            "high": float(max(p_list)),
            "low": float(min(p_list)),
            "close": float(p_list[-1]),
            "adj_open": float(p_list[0]),
            "adj_high": float(max(p_list)),
            "adj_low": float(min(p_list)),
            "adj_close": float(p_list[-1]),
            "volume": traded_volume,  # Genuine volume if present; 0 if absent (triggers fail-closed gate)
        })
    return pd.DataFrame(rows)


def main():
    parser = argparse.ArgumentParser(
        description="Run Phase 5.2.4 prospective daily observation cycle."
    )
    parser.add_argument(
        "--date",
        type=str,
        default=None,
        help="Target session date (YYYY-MM-DD). Defaults to current date.",
    )
    parser.add_argument(
        "--session-file",
        type=str,
        default=None,
        help="Explicit path to daily market data parquet or shadow cycles.jsonl.",
    )
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Perform calendar, model integrity, and ledger audits without prediction generation.",
    )
    parser.add_argument(
        "--settle-only",
        action="store_true",
        help="Run five-session outcome settlement only.",
    )
    args = parser.parse_args()

    target_date_str = args.date or date.today().isoformat()
    try:
        target_date = date.fromisoformat(target_date_str)
    except ValueError:
        print(f"Error: Invalid date format: {target_date_str}. Must be YYYY-MM-DD.")
        sys.exit(1)

    print("=" * 80)
    print("STOCK_BOT — PHASE 5.2.4: PROSPECTIVE OBSERVATION ORCHESTRATOR")
    print(f"Target Session Date: {target_date.isoformat()}")
    print("Authority: OBSERVATION_ONLY | Live Broker: DISABLED")
    print("=" * 80)

    orchestrator = DailyObservationOrchestrator()

    # Preflight check-only mode
    if args.check_only:
        print("\n[Preflight] Checking calendar...")
        is_trading = orchestrator.calendar.is_trading_day(target_date)
        print(f"  NSE Trading Session: {'YES' if is_trading else 'NO (Weekend/Holiday)'}")

        print("\n[Preflight] Checking model integrity & SHA-256 hashes...")
        m_audit = orchestrator.model_monitor.audit_and_load_models()
        print(f"  Model Integrity Status: {m_audit.status}")
        for c in m_audit.verified_candidates:
            print(f"    ✓ {c}: Verified")
        for c, err in m_audit.failed_candidates.items():
            print(f"    ✗ {c}: {err}")

        print("\n[Preflight] Auditing ledgers...")
        l_audit = orchestrator.ledger_monitor.audit_ledgers(as_of_date=target_date)
        print(f"  Ledger Integrity Status: {l_audit.status}")
        print(f"  Predictions on file: {l_audit.total_predictions}")
        print(f"  Outcomes on file: {l_audit.total_outcomes}")
        print(f"  Pending outcomes: {l_audit.pending_outcomes_count}")
        print(f"  Eligible for 5d settlement: {l_audit.eligible_for_settlement_count}")
        print("=" * 80)
        sys.exit(0 if m_audit.is_valid and l_audit.is_valid else 1)

    # Load historical context data if available
    historical_df = None
    if PILOT10_PATH.exists():
        historical_df = pd.read_parquet(PILOT10_PATH)
    elif CERTIFIED_PATH.exists():
        historical_df = pd.read_parquet(CERTIFIED_PATH)

    # Ensure all previous post-cutoff trading days up to target_date are included in historical context
    if historical_df is not None and target_date > date(2026, 10, 16):
        cal = orchestrator.calendar
        inter_days = cal.get_trading_days(date(2026, 10, 16), target_date - timedelta(days=1))
        prior_chunks = []
        for iday in inter_days:
            p_df = extract_authentic_daily_bars_from_chunks(iday)
            if not p_df.empty:
                prior_chunks.append(p_df)
        if prior_chunks:
            historical_df = pd.concat([historical_df] + prior_chunks, ignore_index=True)

    # Session data: check explicit file, historical dataset, authentic chunks, or prospective shadow session feeds
    session_df = None
    if args.session_file:
        s_path = Path(args.session_file)
        if s_path.suffix == ".jsonl":
            session_df = extract_daily_bars_from_shadow_cycles(s_path, target_date)
        elif s_path.suffix == ".parquet":
            session_df = pd.read_parquet(s_path)
    elif historical_df is not None:
        sub = historical_df[historical_df["date"].astype(str).str[:10] == target_date_str]
        if not sub.empty:
            session_df = sub.copy()

    # If post-cutoff and session_df not yet found, check authentic Upstox raw chunks
    if session_df is None or session_df.empty:
        chunks_df = extract_authentic_daily_bars_from_chunks(target_date)
        if not chunks_df.empty:
            print(f"[Data Ingestion] Extracted authentic 10-stock daily OHLCV bars from raw Upstox chunks ({len(chunks_df)} symbols)")
            session_df = chunks_df

    # If still not found, check .stock_bot_runtime sessions
    if session_df is None or session_df.empty:
        compact_date = target_date_str.replace("-", "")
        runtime_dirs = list((REPO_ROOT / ".stock_bot_runtime" / "sessions").glob(f"*{compact_date}*"))
        for r_dir in runtime_dirs:
            cycles_file = r_dir / "cycles.jsonl"
            if cycles_file.exists():
                print(f"[Data Ingestion] Discovered runtime shadow session feed: {cycles_file}")
                session_df = extract_daily_bars_from_shadow_cycles(cycles_file, target_date)
                break

    # Run cycle
    summary = orchestrator.run_daily_cycle(
        session_date=target_date,
        session_df=session_df,
        historical_df=historical_df,
        force_settlement_only=args.settle_only,
    )

    print(f"\nCycle Execution Completed:")
    print(f"  Overall Status: {summary.overall_status}")
    print(f"  Market Data Status: {summary.market_data_status}")
    print(f"  Input Quality Gate Status: {summary.input_quality_status}")
    print(f"  Model Integrity Status: {summary.model_integrity_status}")
    print(f"  Predictions Generated: {sum(summary.predictions_generated.values())}")
    print(f"  Predictions Skipped (Idempotent): {summary.predictions_skipped_idempotent}")
    print(f"  Outcomes Settled Today: {summary.outcomes_settled_today}")
    print(f"  Pending Outcomes Remaining: {summary.pending_outcome_count}")
    print(f"  Ledger Integrity Status: {summary.ledger_integrity_status}")

    if summary.errors:
        print("\nErrors:")
        for err in summary.errors:
            print(f"  ✗ {err}")
    if summary.warnings:
        print("\nWarnings:")
        for w in summary.warnings:
            print(f"  ⚠ {w}")

    print("=" * 80)
    sys.exit(0 if summary.overall_status in ("HEALTHY", "DEGRADED", "NO_TRADING_SESSION") else 1)


if __name__ == "__main__":
    main()
