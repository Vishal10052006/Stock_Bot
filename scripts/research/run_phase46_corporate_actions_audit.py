#!/usr/bin/env python3
"""Runner script for Phase 46: Corporate-Action Evidence Acquisition, Event Reconciliation & Adjustment-Semantics Audit."""
import json
import logging
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from research.data.corporate_actions_inventory import (
    Nifty50CorporateActionsInventoryEngine,
    REPORT_V46_PATH,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("run_phase46")


def main() -> int:
    logger.info("Initializing Phase 46 Corporate Action Inventory and Audit Engine...")
    engine = Nifty50CorporateActionsInventoryEngine()
    report = engine.run_phase46_audit()

    logger.info("Phase 46 Corporate Action Audit Completed successfully.")
    inv_sum = report["inventory_summary"]
    logger.info("Inventory items: %d total (Validated: %d, Unresolved: %d)",
                inv_sum["total_inventory_items_count"],
                inv_sum["validated_events_count"],
                inv_sum["unresolved_events_count"])

    m_audit = report["manifest_provenance_audit"]
    logger.info("Manifest circulars verified on disk: %d (All verified: %s)",
                m_audit["total_records_count"],
                m_audit["all_records_verified_on_disk"])

    logger.info("High-priority cases audited: %d", len(report["high_priority_case_audits"]))
    for case in report["high_priority_case_audits"]:
        logger.info(" - %s (%s): Certified = %s [%s]",
                    case["case_id"],
                    case["symbol"],
                    case["is_adjustment_certified"],
                    case["source_verification_status"])

    gate = report["research_gate_protection"]
    logger.info("Research gate status: %s (Clearance Authorized: %s)",
                gate["gate_status"],
                gate["gate_clearance_authorized"])

    print(f"\nPhase 46 report successfully generated at: {REPORT_V46_PATH}")
    print(f"Research Gate Enforcement: {gate['enforcement_action']} ({gate['gate_status']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())

