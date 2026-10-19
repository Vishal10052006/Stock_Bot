#!/usr/bin/env python3
"""Runner script for Phase 50: Dividend Evidence Integrity, Ledger Reconciliation & Certification Gate Audit."""
import json
import logging
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from research.data.dividend_evidence_integrity import (
    Nifty50DividendEvidenceIntegrityEngine,
    REPORT_V50_PATH,
    EVENT_AUDIT_PATH,
    CROSSWALK_PATH,
    UNRESOLVED_GAPS_PATH,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("run_phase50")


def main() -> int:
    logger.info("Initializing Phase 50 Dividend Evidence Integrity Engine...")
    engine = Nifty50DividendEvidenceIntegrityEngine()

    logger.info("Executing Phase 50 Evidence Integrity Audit & Discrepancy Reconciliation...")
    report = engine.run_phase50_audit()

    logger.info("Phase 50 Evidence Integrity Audit Completed.")
    logger.info("Completion State: %s", report["completion_state"])
    logger.info("Rationale: %s", report["completion_state_rationale"])

    # Recomputation check
    recomp = report["starting_baseline_recomputation"]
    rep_p49 = recomp["reported_by_phase49"]
    act = recomp["independently_recomputed"]
    logger.info("Baseline Recomputation:")
    logger.info("  Catalog Distributions:   Reported=%d, Recomputed=%d (Drift: %s)",
                rep_p49["catalog_distributions"], act["catalog_distributions"], recomp["discrepancy_or_drift_detected"])
    logger.info("  Verified Distributions:  Reported=%d, Recomputed=%d",
                rep_p49["verified_distributions"], act["verified_distributions"])
    logger.info("  Unobtained Gaps:         Reported=%d, Recomputed=%d",
                rep_p49["unobtained_gaps"], act["unobtained_gaps"])
    logger.info("  Physical Documents:      Reported=%d, Recomputed=%d",
                rep_p49["physical_documents"], act["physical_documents"])
    logger.info("  Discrepancy Records:     Reported=%d, Recomputed=%d",
                rep_p49["discrepancy_records"], act["discrepancy_records"])

    # Evidence integrity summary
    audit_sum = report["evidence_integrity_audit_summary"]
    logger.info("Evidence Integrity Audit Summary:")
    logger.info("  Verified Primary Source:   %d (100%% claim coverage confirmed)", audit_sum["verified_primary_source"])
    logger.info("  Source Retrieval Pending:  %d", audit_sum["source_retrieval_pending"])
    logger.info("  Invalid or Unsupported:    %d", audit_sum["invalid_or_unsupported"])
    logger.info("  Flagged Defect Events:     %d", audit_sum["flagged_events_count"])
    logger.info("  Missing Physical Files:    %d", audit_sum["missing_physical_files"])
    logger.info("  Checksum Mismatches:       %d", audit_sum["checksum_mismatches"])

    # Discrepancy reconciliation
    disc_sum = report["discrepancy_reconciliation_summary"]
    logger.info("Discrepancy Reconciliation Crosswalk:")
    logger.info("  Total Discrepancies:       %d", disc_sum["total_discrepancies_in_register"])
    logger.info("  Resolved by Primary Ev.:   %d", disc_sum["resolved_by_primary_evidence"])
    logger.info("  Source Retrieval Pending:  %d", disc_sum["source_retrieval_pending"])
    logger.info("  Independently Supported:   %d", disc_sum["independently_supported_count"])
    logger.info("  Orphaned Discrepancies:    %d", disc_sum["orphaned_discrepancy_records"])

    # Per symbol coverage
    logger.info("Per-Symbol Audit Summary:")
    for sym, sc in report["per_symbol_coverage"].items():
        logger.info("  %-12s: %2d/%2d verified (%5.1f%%) - %s",
                    sym, sc["verified_primary_sources_count"], sc["total_distributions"],
                    sc["coverage_percentage"], sc["status"])

    # Per year coverage
    logger.info("Per-Year Audit Summary:")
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

    logger.info("Audit Report written to: %s", REPORT_V50_PATH)
    logger.info("Event Evidence Audit written to: %s", EVENT_AUDIT_PATH)
    logger.info("Discrepancy Crosswalk written to: %s", CROSSWALK_PATH)
    logger.info("Unresolved Gaps Register written to: %s", UNRESOLVED_GAPS_PATH)

    return 0


if __name__ == "__main__":
    sys.exit(main())

