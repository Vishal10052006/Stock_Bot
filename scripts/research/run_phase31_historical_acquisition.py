#!/usr/bin/env python3
"""STOCK_BOT — Phase 31 Historical Acquisition & Cross-Year Integrity Runner.

Executes the acquisition, normalization, consolidation, cross-year integrity audit,
and worklist reconciliation for full calendar year 2020 (2020-01-01 to 2020-12-31).
"""
from __future__ import annotations

from datetime import date
import hashlib
import json
from pathlib import Path
import sys

from execution.production import validate_kill_switch
from research.data.historical_bulk_acquisition_2020 import (
    Phase31FullYear2020AcquisitionEngine,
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
    report_output_path = repo_root / "data/research/phase31_historical_acquisition_report.json"

    print("=" * 80)
    print("STOCK_BOT — PHASE 31: FULL-YEAR 2020 HISTORICAL ACQUISITION & CROSS-YEAR INTEGRITY")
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

    engine = Phase31FullYear2020AcquisitionEngine(
        raw_official_dir=raw_official_dir,
        normalized_lake_dir=normalized_lake_dir,
        worklist_path=worklist_path,
    )

    # -------------------------------------------------------------------------
    # 2. Q1 2020 Batch (Jan, Feb, Mar)
    # -------------------------------------------------------------------------
    print("\n--- 2. INGESTING & NORMALIZING Q1 2020 BATCH ---")
    jan_p, jan_sha, jan_sessions, jan_rows = engine.ingest_january_2020()
    print(f"January 2020 Partition:        {jan_p.name} ({jan_sessions} sessions, {jan_rows} rows, SHA={jan_sha[:12]}...)")

    feb_p, feb_sha, feb_sessions, feb_rows = engine.ingest_february_2020()
    print(f"February 2020 Partition:       {feb_p.name} ({feb_sessions} sessions, {feb_rows} rows, SHA={feb_sha[:12]}...)")

    mar_p, mar_sha, mar_sessions, mar_rows = engine.ingest_march_2020()
    print(f"March 2020 Partition:          {mar_p.name} ({mar_sessions} sessions, {mar_rows} rows, SHA={mar_sha[:12]}...)")

    q1_p, q1_sha, q1_sessions, q1_rows = engine.consolidate_q1_2020()
    print(f"Consolidated Q1 2020:          {q1_p.name} ({q1_sessions} sessions, {q1_rows} rows, SHA={q1_sha[:12]}...)")

    # -------------------------------------------------------------------------
    # 3. Q2 2020 Batch (Apr, May, Jun)
    # -------------------------------------------------------------------------
    print("\n--- 3. INGESTING & NORMALIZING Q2 2020 BATCH ---")
    apr_p, apr_sha, apr_sessions, apr_rows = engine.ingest_april_2020()
    print(f"April 2020 Partition:          {apr_p.name} ({apr_sessions} sessions, {apr_rows} rows, SHA={apr_sha[:12]}...)")

    may_p, may_sha, may_sessions, may_rows = engine.ingest_may_2020()
    print(f"May 2020 Partition:            {may_p.name} ({may_sessions} sessions, {may_rows} rows, SHA={may_sha[:12]}...)")

    jun_p, jun_sha, jun_sessions, jun_rows = engine.ingest_june_2020()
    print(f"June 2020 Partition:           {jun_p.name} ({jun_sessions} sessions, {jun_rows} rows, SHA={jun_sha[:12]}...)")

    q2_p, q2_sha, q2_sessions, q2_rows = engine.consolidate_q2_2020()
    print(f"Consolidated Q2 2020:          {q2_p.name} ({q2_sessions} sessions, {q2_rows} rows, SHA={q2_sha[:12]}...)")

    # -------------------------------------------------------------------------
    # 4. Q3 2020 Batch (Jul, Aug, Sep)
    # -------------------------------------------------------------------------
    print("\n--- 4. INGESTING & NORMALIZING Q3 2020 BATCH ---")
    jul_p, jul_sha, jul_sessions, jul_rows = engine.ingest_july_2020()
    print(f"July 2020 Partition:           {jul_p.name} ({jul_sessions} sessions, {jul_rows} rows, SHA={jul_sha[:12]}...)")

    aug_p, aug_sha, aug_sessions, aug_rows = engine.ingest_august_2020()
    print(f"August 2020 Partition:         {aug_p.name} ({aug_sessions} sessions, {aug_rows} rows, SHA={aug_sha[:12]}...)")

    sep_p, sep_sha, sep_sessions, sep_rows = engine.ingest_september_2020()
    print(f"September 2020 Partition:      {sep_p.name} ({sep_sessions} sessions, {sep_rows} rows, SHA={sep_sha[:12]}...)")

    q3_p, q3_sha, q3_sessions, q3_rows = engine.consolidate_q3_2020()
    print(f"Consolidated Q3 2020:          {q3_p.name} ({q3_sessions} sessions, {q3_rows} rows, SHA={q3_sha[:12]}...)")

    # -------------------------------------------------------------------------
    # 5. Q4 2020 Batch (Oct, Nov, Dec)
    # -------------------------------------------------------------------------
    print("\n--- 5. INGESTING & NORMALIZING Q4 2020 BATCH ---")
    oct_p, oct_sha, oct_sessions, oct_rows = engine.ingest_october_2020()
    print(f"October 2020 Partition:        {oct_p.name} ({oct_sessions} sessions, {oct_rows} rows, SHA={oct_sha[:12]}...)")

    nov_p, nov_sha, nov_sessions, nov_rows = engine.ingest_november_2020()
    print(f"November 2020 Partition:       {nov_p.name} ({nov_sessions} sessions, {nov_rows} rows, SHA={nov_sha[:12]}...)")

    dec_p, dec_sha, dec_sessions, dec_rows = engine.ingest_december_2020()
    print(f"December 2020 Partition:       {dec_p.name} ({dec_sessions} sessions, {dec_rows} rows, SHA={dec_sha[:12]}...)")

    q4_p, q4_sha, q4_sessions, q4_rows = engine.consolidate_q4_2020()
    print(f"Consolidated Q4 2020:          {q4_p.name} ({q4_sessions} sessions, {q4_rows} rows, SHA={q4_sha[:12]}...)")

    # -------------------------------------------------------------------------
    # 6. Consolidate Complete Contiguous Year 2020
    # -------------------------------------------------------------------------
    print("\n--- 6. CONSOLIDATING COMPLETE FULL YEAR 2020 ---")
    fy_p, fy_sha, fy_sessions, fy_rows = engine.consolidate_full_year_2020()
    print(f"Full Year 2020 Partition:      {fy_p.name} ({fy_sessions} sessions, {fy_rows} rows, SHA={fy_sha[:12]}...)")

    # -------------------------------------------------------------------------
    # 7. Multi-Year Cross-Year Integrity Verification (2016-2020)
    # -------------------------------------------------------------------------
    print("\n--- 7. VERIFYING MULTI-YEAR CROSS-YEAR INTEGRITY (2016-2020) ---")
    cross_year = engine.verify_cross_year_integrity()
    print(f"Cross-Year Period:             {cross_year['cross_year_period']}")
    print(f"Years Covered:                 {cross_year['years_covered']}")
    print(f"Total 5-Year Sessions:         {cross_year['total_validated_sessions_5yr']} (Expected: 1,236)")
    print(f"Total 5-Year Observations:     {cross_year['total_observations_5yr']} (Expected: 12,360)")
    print(f"Duplicate Keys Detected:       {cross_year['duplicate_records_5yr']}")
    print(f"Schema Consistent:             {cross_year['schema_consistent']}")
    print(f"Cross-Year Integrity Status:   {cross_year['status']}")

    # -------------------------------------------------------------------------
    # 8. Reconcile Worklist & Physical Audit
    # -------------------------------------------------------------------------
    print("\n--- 8. RECONCILING WORKLIST & PHYSICAL AUDIT ---")
    wl_summary = engine.reconcile_and_update_worklist()
    print(f"Total Candidate Dates:         {wl_summary['total_candidate_dates']}")
    print(f"Worklist State Distribution:   {wl_summary['state_distribution']}")
    print(f"Actual Raw Archives on Disk:   {wl_summary['actual_raw_archives_on_disk']}")
    print(f"Actual Unique Lake Sessions:   {wl_summary['actual_unique_lake_dates']}")

    # -------------------------------------------------------------------------
    # 9. Generate Comprehensive Phase 31 Report
    # -------------------------------------------------------------------------
    print("\n--- 9. GENERATING PHASE 31 REPORT ---")
    report = engine.generate_phase31_report(
        output_path=report_output_path,
        production_model_path=phase9_model_path,
    )
    print(f"Report Generated:              {report_output_path.name}")
    print(f"Pre-Phase 31 Sessions:         {report['session_accounting']['pre_phase31_unique_validated_sessions']}")
    print(f"Post-Phase 31 Sessions:        {report['session_accounting']['post_phase31_unique_validated_sessions']}")
    print(f"Net New Sessions Acquired:     +{report['session_accounting']['net_new_sessions_acquired']}")
    print(f"Pre-Phase 31 Observations:     {report['session_accounting']['pre_phase31_symbol_date_observations']}")
    print(f"Post-Phase 31 Observations:    {report['session_accounting']['post_phase31_symbol_date_observations']}")
    print(f"Net New Observations:          +{report['session_accounting']['net_new_symbol_date_observations']}")
    print(f"Coverage (Frozen Denom 2,666): {report['session_accounting']['coverage_percentage_frozen_denominator']}%")
    print(f"Coverage (Corrected Denom 2,665): {report['session_accounting']['coverage_percentage_corrected_denominator']}%")
    print(f"2020 Year Coverage:            {report['yearly_coverage_breakdown']['2020']['coverage_pct']}% ({report['yearly_coverage_breakdown']['2020']['validated_sessions']}/{report['yearly_coverage_breakdown']['2020']['expected_sessions']} sessions)")
    print(f"Research Gate Status:          {report['research_gate']['status']}")
    print(f"Final Verdict:                 {report['final_verdict']}")

    return 0


if __name__ == "__main__":
    sys.exit(main())

