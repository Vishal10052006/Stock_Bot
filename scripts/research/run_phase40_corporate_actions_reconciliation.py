#!/usr/bin/env python3
"""Runner script for Phase 40: Official Corporate-Action Acquisition & Reconciliation."""
import json
import logging
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from research.data.corporate_actions_reconciliation import Phase40CorporateActionReconciliationEngine

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("run_phase40")


def main() -> int:
    logger.info("Initializing Phase 40 Corporate Actions Reconciliation Engine...")
    engine = Phase40CorporateActionReconciliationEngine()
    report = engine.run_phase40_audit()

    logger.info("Phase 40 Audit Completed successfully.")
    logger.info("Report metadata: %s", report["report_metadata"])
    logger.info("Official records count: %d", report["official_corporate_actions_inventory"]["total_ingested_official_records"])
    logger.info("Derived dataset: %s", report["derived_adjusted_dataset_audit"])
    logger.info("Research gate status: %s", report["research_gate"]["gate_status"])
    logger.info("Final Verdict: %s", report["final_verdict"])

    report_path = REPO_ROOT / "data" / "research" / "phase40_corporate_actions_report.json"
    print(f"\nPhase 40 report generated at: {report_path}")
    print(f"Final Verdict: {report['final_verdict']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
