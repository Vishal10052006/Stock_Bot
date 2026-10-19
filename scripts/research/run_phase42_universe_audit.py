#!/usr/bin/env python3
"""Runner script for Phase 42: Point-in-Time Universe Reconstruction & Lineage Audit."""
import json
import logging
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from research.data.universe_reconstruction import Nifty50CoverageAndIntegrityAuditor

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("run_phase42")


def main() -> int:
    logger.info("Initializing Phase 42 NIFTY 50 Universe & Lineage Auditor...")
    auditor = Nifty50CoverageAndIntegrityAuditor()
    report = auditor.run_phase42_audit()

    logger.info("Phase 42 Audit Completed successfully.")
    logger.info("Report metadata: %s", report["report_metadata"])
    logger.info("Ledger intervals: %d, events: %d",
                report["point_in_time_ledger_summary"]["intervals_count"],
                report["point_in_time_ledger_summary"]["events_count"])
    logger.info("Research gate status: %s", report["research_gate"]["gate_status"])
    logger.info("Final Verdict: %s", report["final_verdict"])

    report_path = REPO_ROOT / "data" / "research" / "phase42_universe_reconstruction_report.json"
    print(f"\nPhase 42 report generated at: {report_path}")
    print(f"Final Verdict: {report['final_verdict']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
