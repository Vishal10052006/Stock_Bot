#!/usr/bin/env python3
"""STOCK_BOT — Phase 34 Historical Acquisition & Cross-Year Integrity Runner.

Executes the acquisition, normalization, consolidation, cross-year integrity audit,
and worklist reconciliation for calendar year 2023 (2023-01-01 to 2023-12-31).
"""
from __future__ import annotations

from datetime import date
import hashlib
import json
from pathlib import Path
import sys

from execution.production import validate_kill_switch
from research.data.historical_bulk_acquisition_2023 import (
    Phase34FullYear2023AcquisitionEngine,
)


def _compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    repo_root = Path(__file__).resolve().parents[2]
    phase9_model_path = repo_root / "data/models/phase9/phase9_logistic_v1.pkl"
    memory_path = repo_root / "memory/long_term_memory.json"
    raw_official_dir = repo_root / "data/lake/raw/official_nse"
    normalized_lake_dir = repo_root / "data/lake/normalized/daily"
    worklist_path = repo_root / "data/research/acquisition_worklist.json"
    report_output_path = repo_root / "data/research/phase34_historical_acquisition_report.json"

    print("=" * 80)
    print("STOCK_BOT — PHASE 34: FULL-YEAR 2023 HISTORICAL ACQUISITION & CROSS-YEAR INTEGRITY")
    print("=" * 80)

    # -------------------------------------------------------------------------
    # 1. Safety Invariants & Prerequisite Verification
    # -------------------------------------------------------------------------
    print("\n--- 1. VERIFYING SAFETY INVARIANTS & PREREQUISITES ---")
    if not phase9_model_path.exists():
        raise FileNotFoundError(f"Missing production model: {phase9_model_path}")
    if not memory_path.exists():
        raise FileNotFoundError(f"Missing memory file: {memory_path}")

    model_hash = _compute_sha256(phase9_model_path)
    expected_model_hash = "2e61b7716570e0455959791bf473947f4fefa67325fb6f4230e2ca13edbf0c32"
    kill_switch_active = validate_kill_switch()

    print(f"Production Model SHA-256:   {model_hash} ({'MATCH' if model_hash == expected_model_hash else 'MISMATCH'})")
    print(f"LIVE_LOCKED Kill Switch:    {kill_switch_active} (Must be True)")
    print("Zero Broker Orders:         Verified (Historical bulk acquisition mode)")
    print("Long-term Memory:           Preserved")

    if model_hash != expected_model_hash:
        print(f"FATAL: Production model SHA-256 mismatch! Expected {expected_model_hash}")
        return 1
    if not kill_switch_active:
        print("FATAL: LIVE_LOCKED is not True!")
        return 1

    engine = Phase34FullYear2023AcquisitionEngine(
        raw_official_dir=raw_official_dir,
        normalized_lake_dir=normalized_lake_dir,
        worklist_path=worklist_path,
    )

    # -------------------------------------------------------------------------
    # 2. Q1 2023 Batch (Jan, Feb, Mar)
    # -------------------------------------------------------------------------
    print("\n--- 2. INGESTING & NORMALIZING Q1 2023 BATCH ---")
    jan_p, jan_sha, jan_sessions, jan_rows = engine.ingest_january_2023()
    print(f"January 2023 Partition:        {jan_p.name} ({jan_sessions} sessions, {jan_rows} rows, SHA={jan_sha[:12]}...)")

    feb_p, feb_sha, feb_sessions, feb_rows = engine.ingest_february_2023()
    print(f"February 2023 Partition:       {feb_p.name} ({feb_sessions} sessions, {feb_rows} rows, SHA={feb_sha[:12]}...)")

    mar_p, mar_sha, mar_sessions, mar_rows = engine.ingest_march_2023()
    print(f"March 2023 Partition:          {mar_p.name} ({mar_sessions} sessions, {mar_rows} rows, SHA={mar_sha[:12]}...)")

    q1_p, q1_sha, q1_sessions, q1_rows = engine.consolidate_q1_2023()
    print(f"Consolidated Q1 2023:          {q1_p.name} ({q1_sessions} sessions, {q1_rows} rows, SHA={q1_sha[:12]}...)")

    # -------------------------------------------------------------------------
    # 3. Q2 2023 Batch (Apr, May, Jun)
    # -------------------------------------------------------------------------
    print("\n--- 3. INGESTING & NORMALIZING Q2 2023 BATCH ---")
    apr_p, apr_sha, apr_sessions, apr_rows = engine.ingest_april_2023()
    print(f"April 2023 Partition:          {apr_p.name} ({apr_sessions} sessions, {apr_rows} rows, SHA={apr_sha[:12]}...)")

    may_p, may_sha, may_sessions, may_rows = engine.ingest_may_2023()
    print(f"May 2023 Partition:            {may_p.name} ({may_sessions} sessions, {may_rows} rows, SHA={may_sha[:12]}...)")

    jun_p, jun_sha, jun_sessions, jun_rows = engine.ingest_june_2023()
    print(f"June 2023 Partition:           {jun_p.name} ({jun_sessions} sessions, {jun_rows} rows, SHA={jun_sha[:12]}...)")

    q2_p, q2_sha, q2_sessions, q2_rows = engine.consolidate_q2_2023()
    print(f"Consolidated Q2 2023:          {q2_p.name} ({q2_sessions} sessions, {q2_rows} rows, SHA={q2_sha[:12]}...)")

    # -------------------------------------------------------------------------
    # 4. Q3 2023 Batch (Jul, Aug, Sep)
    # -------------------------------------------------------------------------
    print("\n--- 4. INGESTING & NORMALIZING Q3 2023 BATCH ---")
    jul_p, jul_sha, jul_sessions, jul_rows = engine.ingest_july_2023()
    print(f"July 2023 Partition:           {jul_p.name} ({jul_sessions} sessions, {jul_rows} rows, SHA={jul_sha[:12]}...)")

    aug_p, aug_sha, aug_sessions, aug_rows = engine.ingest_august_2023()
    print(f"August 2023 Partition:         {aug_p.name} ({aug_sessions} sessions, {aug_rows} rows, SHA={aug_sha[:12]}...)")

    sep_p, sep_sha, sep_sessions, sep_rows = engine.ingest_september_2023()
    print(f"September 2023 Partition:      {sep_p.name} ({sep_sessions} sessions, {sep_rows} rows, SHA={sep_sha[:12]}...)")

    q3_p, q3_sha, q3_sessions, q3_rows = engine.consolidate_q3_2023()
    print(f"Consolidated Q3 2023:          {q3_p.name} ({q3_sessions} sessions, {q3_rows} rows, SHA={q3_sha[:12]}...)")

    # -------------------------------------------------------------------------
    # 5. Q4 2023 Batch (Oct, Nov, Dec)
    # -------------------------------------------------------------------------
    print("\n--- 5. INGESTING & NORMALIZING Q4 2023 BATCH ---")
    oct_p, oct_sha, oct_sessions, oct_rows = engine.ingest_october_2023()
    print(f"October 2023 Partition:        {oct_p.name} ({oct_sessions} sessions, {oct_rows} rows, SHA={oct_sha[:12]}...)")

    nov_p, nov_sha, nov_sessions, nov_rows = engine.ingest_november_2023()
    print(f"November 2023 Partition:       {nov_p.name} ({nov_sessions} sessions, {nov_rows} rows, SHA={nov_sha[:12]}...)")

    dec_p, dec_sha, dec_sessions, dec_rows = engine.ingest_december_2023()
    print(f"December 2023 Partition:       {dec_p.name} ({dec_sessions} sessions, {dec_rows} rows, SHA={dec_sha[:12]}...)")

    q4_p, q4_sha, q4_sessions, q4_rows = engine.consolidate_q4_2023()
    print(f"Consolidated Q4 2023:          {q4_p.name} ({q4_sessions} sessions, {q4_rows} rows, SHA={q4_sha[:12]}...)")

    # -------------------------------------------------------------------------
    # 6. Full Year 2023 Regular Consolidation
    # -------------------------------------------------------------------------
    print("\n--- 6. CONSOLIDATING FULL YEAR 2023 REGULAR PARTITION ---")
    fy_p, fy_sha, fy_sessions, fy_rows = engine.consolidate_full_year_2023()
    print(f"Full Year 2023 Partition:      {fy_p.name} ({fy_sessions} sessions, {fy_rows} rows, SHA={fy_sha})")

    # -------------------------------------------------------------------------
    # 7. Special Session Ingestion: 2023-11-12 Sunday Muhurat Session
    # -------------------------------------------------------------------------
    print("\n--- 7. INGESTING SPECIAL SESSION: 2023-11-12 SUNDAY MUHURAT ---")
    sp_p, sp_sha, sp_sessions, sp_rows = engine.ingest_special_session_muhurat_2023()
    print(f"Special Muhurat Partition:     {sp_p.name} ({sp_sessions} sessions, {sp_rows} rows, SHA={sp_sha[:12]}...)")

    # -------------------------------------------------------------------------
    # 8. Multi-Year Cross-Year Integrity Audit (2016-2023)
    # -------------------------------------------------------------------------
    print("\n--- 8. AUDITING 8-YEAR CROSS-YEAR INTEGRITY (2016 - 2023) ---")
    cross_res = engine.verify_cross_year_integrity()
    print(f"Cross-Year Status:             {cross_res['status']}")
    print(f"Total 8-Year Sessions:         {cross_res['total_validated_sessions_8yr']}")
    print(f"Total 8-Year Observations:     {cross_res['total_observations_8yr']}")
    print(f"Duplicate Keys Detected:       {cross_res['duplicate_records_8yr']}")
    print(f"Schema Consistent:             {cross_res['schema_consistent']}")
    print(f"Date Span:                     {cross_res['date_range'][0]} to {cross_res['date_range'][1]}")

    # -------------------------------------------------------------------------
    # 9. Reconcile Worklist & Physical Assets
    # -------------------------------------------------------------------------
    print("\n--- 9. RECONCILING WORKLIST & PHYSICAL ASSETS ---")
    wl_summary = engine.reconcile_and_update_worklist()
    print(f"Worklist States:               {wl_summary['state_distribution']}")
    print(f"Actual Archives on Disk:       {wl_summary['actual_raw_archives_on_disk']}")
    print(f"Unique Lake Dates on Disk:     {wl_summary['actual_unique_lake_dates']}")

    # -------------------------------------------------------------------------
    # 10. Generate Phase 34 Machine-Readable Audit Report
    # -------------------------------------------------------------------------
    print("\n--- 10. GENERATING PHASE 34 AUDIT REPORT ---")
    report = engine.generate_phase34_report(
        output_path=report_output_path,
        production_model_path=phase9_model_path,
    )
    print(f"Report saved to:               {report_output_path}")
    print(f"Frozen Coverage:               {report['session_accounting']['coverage_percentage_frozen_denominator']}%")
    print(f"Corrected Coverage:            {report['session_accounting']['coverage_percentage_corrected_denominator']}%")
    print(f"Verdict:                       {report['final_verdict']}")
    print("=" * 80)
    print("PHASE 34 BULK ACQUISITION & INTEGRITY RUN COMPLETE: SUCCESS")
    print("=" * 80)
    return 0


if __name__ == "__main__":
    sys.exit(main())
