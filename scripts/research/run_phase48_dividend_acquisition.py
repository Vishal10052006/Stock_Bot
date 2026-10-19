#!/usr/bin/env python3
"""Runner script for Phase 48: Remaining Cash-Dividend Primary Evidence Acquisition & Coverage Closure."""
import json
import logging
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from research.data.dividend_acquisition import (
    Nifty50DividendAcquisitionEngine,
    REPORT_V48_PATH,
    ACQUISITION_WORKLIST_PATH,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("run_phase48")


def main() -> int:
    logger.info("Initializing Phase 48 Dividend Acquisition Engine...")
    engine = Nifty50DividendAcquisitionEngine()

    logger.info("Executing bounded acquisition batches (Batch 1: FY22-23, Batch 2: FY20-21)...")
    engine.execute_acquisition_batches()

    logger.info("Generating Phase 48 Audit Report...")
    report = engine.run_phase48_audit()

    logger.info("Phase 48 Dividend Acquisition Completed successfully.")
    logger.info("Completion State: %s", report["completion_state"])
    logger.info("Rationale: %s", report["completion_state_rationale"])

    # Manifest provenance
    m_audit = report["manifest_provenance_audit"]
    logger.info("Physical primary filing documents on disk: %d (All verified: %s)",
                m_audit["total_primary_documents_count"],
                m_audit["all_documents_verified_on_disk"])

    # Bounded batches summary
    for b in report["bounded_acquisition_batches"]:
        logger.info("Batch [%s]: attempted=%d, docs_acquired=%d, terms_verified=%d, checksums_ok=%s",
                    b["batch_id"], b["events_attempted_count"], b["new_primary_documents_count"],
                    b["events_terms_verified_count"], b["checksums_verified"])

    # Evidence coverage counts
    cov = report["evidence_coverage_counts"]
    logger.info("Evidence Coverage Counts:")
    logger.info("  1. Total catalog entries:               %d", cov["total_catalog_entries"])
    logger.info("  2. Unique economic events:              %d", cov["unique_economic_events"])
    logger.info("  3. Official primary sources acquired:   %d", cov["events_with_official_primary_sources_acquired"])
    logger.info("  4. Physical primary documents archived: %d", cov["physical_primary_documents_archived"])
    logger.info("  5. Documents with verified checksums:   %d", cov["documents_with_verified_checksums"])
    logger.info("  6. Events with verified terms:          %d", cov["events_with_verified_terms"])
    logger.info("  7. Complete adjustment inputs:          %d", cov["events_with_complete_adjustment_inputs"])
    logger.info("  8. Validated methodology:               %d", cov["events_with_independently_validated_adjustment_methodology"])
    logger.info("  9. Events still missing primary evidence: %d", cov["events_still_missing_primary_evidence"])
    logger.info(" 10. Discrepancies resolved with evidence: %d", cov["discrepancies_resolved_with_evidence"])

    # Research gate
    gate = report["research_gate_protection"]
    logger.info("Research gate status: %s (Clearance Authorized: %s)",
                gate["gate_status"],
                gate["gate_clearance_authorized"])
    logger.info("Gate enforcement action: %s", gate["enforcement_action"])

    # Invariants
    safety = report["safety_invariants"]
    logger.info("Safety invariants: LIVE_LOCKED=%s, KillSwitch=%s, LiveOrders=%d",
                safety["live_locked_enforced"],
                safety["kill_switch_active"],
                safety["live_broker_orders_submitted"])

    prod_model = report["production_model_verification"]
    logger.info("Production model SHA-256 verified: %s", prod_model["verified"])

    data_lake = report["data_lake_invariants"]
    logger.info("Data lake accounting: Worklist=%d, FrozenDenom=%d, AnnualPartitions=%d, DistinctDates=%d, RawArchives=%d, Muhurat=%d",
                data_lake["worklist_validated_sessions"],
                data_lake["frozen_phase25_denominator"],
                data_lake["consolidated_annual_partitions_sessions"],
                data_lake["distinct_dates_in_data_lake"],
                data_lake["raw_archives_on_disk"],
                data_lake["muhurat_sessions_segregated"])

    print(f"\nPhase 48 report successfully generated at: {REPORT_V48_PATH}")
    print(f"Acquisition Worklist generated at: {ACQUISITION_WORKLIST_PATH}")
    print(f"Research Gate Enforcement: {gate['enforcement_action']} ({gate['gate_status']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())

