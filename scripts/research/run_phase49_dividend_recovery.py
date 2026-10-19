#!/usr/bin/env python3
"""Runner script for Phase 49: Historical Dividend Archive Recovery & Evidence Reconciliation."""
import json
import logging
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from research.data.dividend_recovery import (
    Nifty50DividendRecoveryEngine,
    REPORT_V49_PATH,
    WORKLIST_V49_PATH,
    DISCREPANCIES_REGISTER_PATH,
    HISTORICAL_LIMITATIONS_PATH,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("run_phase49")


def main() -> int:
    logger.info("Initializing Phase 49 Historical Dividend Recovery Engine...")
    engine = Nifty50DividendRecoveryEngine()

    logger.info("Executing Phase 49 recovery batches (Batch 3: FY18-19, Batch 4: FY16-17, Batch 5: FY20-24)...")
    engine.execute_recovery_batches()

    logger.info("Generating Phase 49 Audit Report...")
    report = engine.run_phase49_audit()

    logger.info("Phase 49 Dividend Recovery Completed.")
    logger.info("Completion State: %s", report["completion_state"])
    logger.info("Rationale: %s", report["completion_state_rationale"])

    # Baseline comparison
    comp = report["phase48_baseline_comparison"]
    logger.info("Phase 48 vs Phase 49 Comparison:")
    logger.info("  Verified Distributions:  %d -> %d (+%d)",
                comp["phase48_verified_distributions"],
                comp["phase49_verified_distributions"],
                comp["net_new_verified_distributions"])
    logger.info("  Unobtained Gaps:         %d -> %d (-%d)",
                comp["phase48_unobtained_distributions"],
                comp["phase49_unobtained_distributions"],
                comp["net_new_verified_distributions"])
    logger.info("  Physical Documents:      %d -> %d (+%d)",
                comp["phase48_physical_documents"],
                comp["phase49_physical_documents"],
                comp["net_new_physical_documents"])

    # Manifest provenance
    m_audit = report["manifest_provenance_audit"]
    logger.info("Physical primary filing documents on disk: %d (All verified: %s)",
                m_audit["total_primary_documents_count"],
                m_audit["all_documents_verified_on_disk"])

    # Bounded batches summary
    for b in report["bounded_recovery_batches"]:
        logger.info("Batch [%s]: attempted=%d, docs_acquired=%d, terms_verified=%d, checksums_ok=%s",
                    b["batch_id"], b["events_attempted_count"], b["new_primary_documents_count"],
                    b["events_terms_verified_count"], b["checksums_verified"])

    # Evidence coverage counts
    cov = report["evidence_coverage_counts"]
    logger.info("Evidence Coverage Counts:")
    logger.info("  1. Total catalog entries:                  %d", cov["total_catalog_entries"])
    logger.info("  2. Unique economic events:                 %d", cov["unique_economic_events"])
    logger.info("  3. Official primary sources acquired:      %d", cov["events_with_official_primary_sources_acquired"])
    logger.info("  4. Physical primary documents archived:    %d", cov["physical_primary_documents_archived"])
    logger.info("  5. Documents with verified checksums:      %d", cov["documents_with_verified_checksums"])
    logger.info("  6. Events with verified terms:             %d", cov["events_with_verified_terms"])
    logger.info("  7. Complete adjustment inputs:             %d", cov["events_with_complete_adjustment_inputs"])
    logger.info("  8. Validated methodology:                  %d", cov["events_with_independently_validated_adjustment_methodology"])
    logger.info("  9. Events still missing primary evidence:  %d", cov["events_still_missing_primary_evidence"])
    logger.info(" 10. Discrepancies resolved with evidence:   %d", cov["discrepancies_resolved_with_primary_evidence"])
    logger.info(" 11. Discrepancies documented unresolved:    %d", cov["discrepancies_documented_unresolved"])

    # Per symbol coverage
    logger.info("Per-Symbol Coverage Summary:")
    for sym, sc in report["per_symbol_coverage"].items():
        logger.info("  %-12s: %2d/%2d verified (%5.1f%%) - %s",
                    sym, sc["verified_primary_sources_count"], sc["total_catalog_distributions"],
                    sc["coverage_percentage"], sc["status"])

    # Per year coverage
    logger.info("Per-Year Coverage Summary:")
    for yr, yc in report["per_year_coverage"].items():
        logger.info("  %s: %2d/%2d verified (%5.1f%%)",
                    yr, yc["verified_primary_sources_count"], yc["total_distributions"],
                    yc["coverage_percentage"])

    # Research gate
    gate = report["research_gate_protection"]
    logger.info("Research Gate: %s (Authorized: %s, Action: %s)",
                gate["gate_status"], gate["gate_clearance_authorized"], gate["enforcement_action"])

    # Safety
    safety = report["safety_invariants"]
    logger.info("Safety Invariants: LIVE_LOCKED=%s, KillSwitch=%s, LiveOrders=%d, LTM_Modified=%s",
                safety["live_locked_enforced"], safety["kill_switch_active"],
                safety["live_broker_orders_submitted"], safety["long_term_memory_modified"])

    # Model
    model = report["production_model_verification"]
    logger.info("Production Model: Verified=%s, Expected=%s",
                model["verified"], model["expected_sha256"][:12] + "...")

    logger.info("Audit Report written to: %s", REPORT_V49_PATH)
    logger.info("Discrepancies Register written to: %s", DISCREPANCIES_REGISTER_PATH)
    logger.info("Limitations Register written to: %s", HISTORICAL_LIMITATIONS_PATH)
    logger.info("Acquisition Worklist written to: %s", WORKLIST_V49_PATH)

    return 0


if __name__ == "__main__":
    sys.exit(main())

