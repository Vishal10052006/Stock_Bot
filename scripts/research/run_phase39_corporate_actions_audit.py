#!/usr/bin/env python3
"""Runner script for Phase 39: Corporate-Action Source Audit & Adjustment Model."""
import json
import logging
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from research.data.corporate_actions_model import Phase39CorporateActionAuditEngine

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("run_phase39")


def main() -> int:
    logger.info("Initializing Phase 39 Corporate Actions Audit Engine...")
    engine = Phase39CorporateActionAuditEngine()
    report = engine.run_phase39_audit()

    logger.info("Phase 39 Audit Completed successfully.")
    logger.info("Report metadata: %s", report["report_metadata"])
    logger.info("Current lake fields audit: %s", report["current_lake_fields_audit"])
    logger.info("Research gate status: %s", report["research_gate"]["gate_status"])
    logger.info("Final Verdict: %s", report["final_verdict"])

    report_path = REPO_ROOT / "data" / "research" / "phase39_corporate_actions_report.json"
    print(f"\nPhase 39 report generated at: {report_path}")
    print(f"Final Verdict: {report['final_verdict']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

