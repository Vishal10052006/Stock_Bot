#!/usr/bin/env python3
"""Runner script for Phase 41: Corporate-Action Coverage Completion & Official Source Verification."""
import json
import logging
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from research.data.corporate_actions_coverage import Phase41CorporateActionAuditEngine

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("run_phase41")


def main() -> int:
    logger.info("Initializing Phase 41 Corporate Actions Audit Engine...")
    engine = Phase41CorporateActionAuditEngine()
    report = engine.run_phase41_audit()

    logger.info("Phase 41 Audit Completed successfully.")
    logger.info("Report metadata: %s", report["report_metadata"])
    logger.info("Primary sources verified: %d", report["primary_source_verification"]["verified_sources_count"])
    logger.info("Derived pilot v2 dataset: %s (rows=%d, sha256=%s)",
                report["derived_v2_dataset"]["derived_v2_file"],
                report["derived_v2_dataset"]["derived_v2_rows"],
                report["derived_v2_dataset"]["derived_v2_sha256"])
    logger.info("Research gate status: %s", report["research_gate"]["gate_status"])
    logger.info("Final Verdict: %s", report["final_verdict"])

    report_path = REPO_ROOT / "data" / "research" / "phase41_corporate_actions_report.json"
    print(f"\nPhase 41 report generated at: {report_path}")
    print(f"Final Verdict: {report['final_verdict']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

