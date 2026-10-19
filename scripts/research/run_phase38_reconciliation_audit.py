#!/usr/bin/env python3
"""Runner script for Phase 38: Final Historical Data Reconciliation & Readiness Audit."""
import json
import logging
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from research.data.phase38_reconciliation_audit import Phase38ReconciliationAuditEngine

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("run_phase38")


def main() -> int:
    logger.info("Initializing Phase 38 Reconciliation and Readiness Audit Engine...")
    engine = Phase38ReconciliationAuditEngine()
    report = engine.run_full_reconciliation()

    logger.info("Phase 38 Audit Completed successfully.")
    logger.info("Report metadata: %s", report["report_metadata"])
    logger.info("Session accounting: %s", report["session_accounting_reconciliation"])
    logger.info("Research gate status: %s", report["research_gate"]["status"])
    logger.info("Final Verdict: %s", report["final_verdict"])

    report_path = REPO_ROOT / "data" / "research" / "phase38_reconciliation_report.json"
    print(f"\nPhase 38 report generated at: {report_path}")
    print(f"Final Verdict: {report['final_verdict']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
