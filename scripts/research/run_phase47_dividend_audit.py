#!/usr/bin/env python3
"""Runner script for Phase 47: Cash-Dividend Primary Evidence Acquisition & Price/Total-Return Certification Readiness."""
import json
import logging
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from research.data.dividend_audit import (
    Nifty50DividendAuditEngine,
    REPORT_V47_PATH,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("run_phase47")


def main() -> int:
    logger.info("Initializing Phase 47 Dividend Audit Engine...")
    engine = Nifty50DividendAuditEngine()
    report = engine.run_phase47_audit()

    logger.info("Phase 47 Dividend Audit Completed successfully.")
    
    # Manifest provenance
    m_audit = report["manifest_provenance_audit"]
    logger.info("Primary source filings on disk: %d (All verified: %s)",
                m_audit["total_primary_filings_count"],
                m_audit["all_filings_verified_on_disk"])

    # Ledger summary
    l_sum = report["dividend_ledger_summary"]
    breakdown = l_sum["breakdown"]
    logger.info("Dividend distributions catalog: %d total (Interim: %d, Final: %d, Special: %d)",
                l_sum["total_distributions_count"],
                breakdown["interim_dividends_count"],
                breakdown["ordinary_final_dividends_count"],
                breakdown["special_dividends_count"])

    # Evidence coverage counts
    cov = l_sum["evidence_coverage_counts"]
    logger.info("Evidence Coverage Counts:")
    logger.info("  1. Catalog entries:                   %d", cov["catalog_entries_count"])
    logger.info("  2. Unique economic events:            %d", cov["unique_economic_events_count"])
    logger.info("  3. Primary source artifacts acquired: %d", cov["primary_source_artifacts_acquired"])
    logger.info("  4. Verified source checksums:         %d", cov["verified_source_checksums"])
    logger.info("  5. Verified event terms:              %d", cov["verified_event_terms"])
    logger.info("  6. Complete adjustment inputs:        %d", cov["complete_adjustment_inputs"])
    logger.info("  7. Validated methodology:             %d", cov["adjustment_methodology_validated"])
    logger.info("  8. Unobtained primary sources:        %d", cov["unobtained_primary_sources_count"])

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

    print(f"\nPhase 47 report successfully generated at: {REPORT_V47_PATH}")
    print(f"Research Gate Enforcement: {gate['enforcement_action']} ({gate['gate_status']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())

