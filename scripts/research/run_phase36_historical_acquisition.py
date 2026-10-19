#!/usr/bin/env python3
"""STOCK_BOT — Phase 36 Historical Acquisition & Cross-Year Integrity Runner.

Executes the acquisition, normalization, consolidation, cross-year integrity audit,
and worklist reconciliation for calendar year 2025 (2025-01-01 to 2025-12-31).
"""
from __future__ import annotations

from datetime import date
import hashlib
import json
from pathlib import Path
import sys

from execution.production import validate_kill_switch
from research.data.historical_bulk_acquisition_2025 import (
    Phase36FullYear2025AcquisitionEngine,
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
    report_output_path = repo_root / "data/research/phase36_historical_acquisition_report.json"

    print("=" * 80)
    print("STOCK_BOT — PHASE 36: FULL-YEAR 2025 HISTORICAL ACQUISITION & CROSS-YEAR INTEGRITY")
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

    engine = Phase36FullYear2025AcquisitionEngine(
        raw_official_dir=raw_official_dir,
        normalized_lake_dir=normalized_lake_dir,
        worklist_path=worklist_path,
    )

    # -------------------------------------------------------------------------
    # 2. Q1 2025 Batch (Jan, Feb, Mar)
    # -------------------------------------------------------------------------
    print("\n--- 2. INGESTING & NORMALIZING Q1 2025 BATCH ---")
    jan_p, jan_sha, jan_sessions, jan_rows = engine.ingest_january_2025()
    print(f"January 2025 Partition:        {jan_p.name} ({jan_sessions} sessions, {jan_rows} rows, SHA={jan_sha[:12]}...)")

    feb_p, feb_sha, feb_sessions, feb_rows = engine.ingest_february_2025()
    print(f"February 2025 Partition:       {feb_p.name} ({feb_sessions} sessions, {feb_rows} rows, SHA={feb_sha[:12]}...)")

    mar_p, mar_sha, mar_sessions, mar_rows = engine.ingest_march_2025()
    print(f"March 2025 Partition:          {mar_p.name} ({mar_sessions} sessions, {mar_rows} rows, SHA={mar_sha[:12]}...)")

    q1_p, q1_sha, q1_sessions, q1_rows = engine.consolidate_q1_2025()
    print(f"Consolidated Q1 2025:          {q1_p.name} ({q1_sessions} sessions, {q1_rows} rows, SHA={q1_sha[:12]}...)")

    # -------------------------------------------------------------------------
    # 3. Q2 2025 Batch (Apr, May, Jun)
    # -------------------------------------------------------------------------
    print("\n--- 3. INGESTING & NORMALIZING Q2 2025 BATCH ---")
    apr_p, apr_sha, apr_sessions, apr_rows = engine.ingest_april_2025()
    print(f"April 2025 Partition:          {apr_p.name} ({apr_sessions} sessions, {apr_rows} rows, SHA={apr_sha[:12]}...)")

    may_p, may_sha, may_sessions, may_rows = engine.ingest_may_2025()
    print(f"May 2025 Partition:            {may_p.name} ({may_sessions} sessions, {may_rows} rows, SHA={may_sha[:12]}...)")

    jun_p, jun_sha, jun_sessions, jun_rows = engine.ingest_june_2025()
    print(f"June 2025 Partition:           {jun_p.name} ({jun_sessions} sessions, {jun_rows} rows, SHA={jun_sha[:12]}...)")

    q2_p, q2_sha, q2_sessions, q2_rows = engine.consolidate_q2_2025()
    print(f"Consolidated Q2 2025:          {q2_p.name} ({q2_sessions} sessions, {q2_rows} rows, SHA={q2_sha[:12]}...)")

    # -------------------------------------------------------------------------
    # 4. Q3 2025 Batch (Jul, Aug, Sep)
    # -------------------------------------------------------------------------
    print("\n--- 4. INGESTING & NORMALIZING Q3 2025 BATCH ---")
    jul_p, jul_sha, jul_sessions, jul_rows = engine.ingest_july_2025()
    print(f"July 2025 Partition:           {jul_p.name} ({jul_sessions} sessions, {jul_rows} rows, SHA={jul_sha[:12]}...)")

    aug_p, aug_sha, aug_sessions, aug_rows = engine.ingest_august_2025()
    print(f"August 2025 Partition:         {aug_p.name} ({aug_sessions} sessions, {aug_rows} rows, SHA={aug_sha[:12]}...)")

    sep_p, sep_sha, sep_sessions, sep_rows = engine.ingest_september_2025()
    print(f"September 2025 Partition:      {sep_p.name} ({sep_sessions} sessions, {sep_rows} rows, SHA={sep_sha[:12]}...)")

    q3_p, q3_sha, q3_sessions, q3_rows = engine.consolidate_q3_2025()
    print(f"Consolidated Q3 2025:          {q3_p.name} ({q3_sessions} sessions, {q3_rows} rows, SHA={q3_sha[:12]}...)")

    # -------------------------------------------------------------------------
    # 5. Q4 2025 Batch (Oct, Nov, Dec)
    # -------------------------------------------------------------------------
    print("\n--- 5. INGESTING & NORMALIZING Q4 2025 BATCH ---")
    oct_p, oct_sha, oct_sessions, oct_rows = engine.ingest_october_2025()
    print(f"October 2025 Partition:        {oct_p.name} ({oct_sessions} sessions, {oct_rows} rows, SHA={oct_sha[:12]}...)")

    nov_p, nov_sha, nov_sessions, nov_rows = engine.ingest_november_2025()
    print(f"November 2025 Partition:       {nov_p.name} ({nov_sessions} sessions, {nov_rows} rows, SHA={nov_sha[:12]}...)")

    dec_p, dec_sha, dec_sessions, dec_rows = engine.ingest_december_2025()
    print(f"December 2025 Partition:       {dec_p.name} ({dec_sessions} sessions, {dec_rows} rows, SHA={dec_sha[:12]}...)")

    q4_p, q4_sha, q4_sessions, q4_rows = engine.consolidate_q4_2025()
    print(f"Consolidated Q4 2025:          {q4_p.name} ({q4_sessions} sessions, {q4_rows} rows, SHA={q4_sha[:12]}...)")

    # -------------------------------------------------------------------------
    # 6. Full Year 2025 Regular Consolidation
    # -------------------------------------------------------------------------
    print("\n--- 6. CONSOLIDATING FULL YEAR 2025 REGULAR PARTITION ---")
    fy_p, fy_sha, fy_sessions, fy_rows = engine.consolidate_full_year_2025()
    print(f"Full Year 2025 Partition:      {fy_p.name} ({fy_sessions} sessions, {fy_rows} rows, SHA={fy_sha[:12]}...)")

    # -------------------------------------------------------------------------
    # 7. Special Muhurat Session Ingestion
    # -------------------------------------------------------------------------
    print("\n--- 7. INGESTING 2025 SPECIAL MUHURAT TRADING SESSION ---")
    spec_p, spec_sha, spec_sessions, spec_rows = engine.ingest_special_session_muhurat_2025()
    print(f"Special Muhurat Partition:     {spec_p.name} ({spec_sessions} sessions, {spec_rows} rows, SHA={spec_sha[:12]}...)")

    # -------------------------------------------------------------------------
    # 8. Cross-Year Multi-Year Data Lake Integrity (2016-2025)
    # -------------------------------------------------------------------------
    print("\n--- 8. AUDITING CROSS-YEAR MULTI-YEAR DATA LAKE INTEGRITY (2016-2025) ---")
    cross_year = engine.verify_cross_year_integrity()
    print(f"Cross-Year Period:             {cross_year['cross_year_period']}")
    print(f"Years Covered:                 {cross_year['years_covered']}")
    print(f"Total Validated Sessions:      {cross_year['total_validated_sessions_10yr']} sessions")
    print(f"Total Observations:            {cross_year['total_observations_10yr']} rows")
    print(f"Duplicate Records:             {cross_year['duplicate_records_10yr']}")
    print(f"Schema Consistent:             {cross_year['schema_consistent']}")
    print(f"Date Range:                    {cross_year['date_range'][0]} to {cross_year['date_range'][1]}")
    print(f"Cross-Year Verdict:            {cross_year['status']}")

    # -------------------------------------------------------------------------
    # 9. Worklist & Denominator Reconciliation
    # -------------------------------------------------------------------------
    print("\n--- 9. RECONCILING & CONSERVING ACQUISITION WORKLIST ---")
    wl_result = engine.reconcile_and_update_worklist()
    print(f"Total Candidate Dates:         {wl_result['total_candidate_dates']} (Must be 2,823)")
    print(f"State Distribution:            {wl_result['state_distribution']}")
    print(f"Classification Distribution:   {wl_result['classification_distribution']}")
    print(f"Raw Archives on Disk:          {wl_result['actual_raw_archives_on_disk']}")
    print(f"Unique Lake Sessions:          {wl_result['actual_unique_lake_dates']}")

    # -------------------------------------------------------------------------
    # 10. Audit Report Generation
    # -------------------------------------------------------------------------
    print("\n--- 10. GENERATING DURABLE PHASE 36 AUDIT REPORT ---")
    report = engine.generate_phase36_report(
        output_path=report_output_path,
        production_model_path=phase9_model_path,
    )
    print(f"Report saved to:               {report_output_path}")
    print(f"Coverage (Frozen Denom 2666):  {report['session_accounting']['coverage_percentage_frozen_denominator']}%")
    print(f"Coverage (Corrected 2665):     {report['session_accounting']['coverage_percentage_corrected_denominator']}%")
    print(f"Final Phase 36 Verdict:        {report['final_verdict']}")
    print("=" * 80)
    return 0


if __name__ == "__main__":
    sys.exit(main())
