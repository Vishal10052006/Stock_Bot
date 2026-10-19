#!/usr/bin/env python3
"""Runner script for Phase 43: Full Historical NIFTY 50 Constituency Reconstruction."""
import json
import logging
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from research.data.nifty50_constituency_reconstruction import Nifty50FullConstituencyReconstructor

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("run_phase43")


def main() -> int:
    logger.info("Initializing Phase 43 NIFTY 50 Full Historical Constituency Reconstructor...")
    reconstructor = Nifty50FullConstituencyReconstructor()
    report = reconstructor.run_phase43_reconstruction()

    logger.info("Phase 43 Reconstruction Completed successfully.")
    logger.info("Ledger V2 intervals: %d, unique symbols: %d, unique isins: %d",
                report["ledger_v2_summary"]["total_intervals_count"],
                report["ledger_v2_summary"]["unique_symbols_count"],
                report["ledger_v2_summary"]["unique_isins_count"])
    logger.info("Reconstitution events: %d", report["source_evidence_summary"]["reconstitution_events_count"])
    logger.info("Conflicts resolved: %d, gaps identified: %d",
                len(report["evidence_conflicts_and_resolutions"]),
                len(report["evidence_gaps_identified"]))
    logger.info("Research gate status: %s", report["research_gate"]["gate_status"])
    logger.info("Final Verdict: %s", report["final_verdict"])

    report_path = REPO_ROOT / "data" / "research" / "phase43_constituency_reconstruction_report.json"
    print(f"\nPhase 43 report generated at: {report_path}")
    print(f"Final Verdict: {report['final_verdict']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

