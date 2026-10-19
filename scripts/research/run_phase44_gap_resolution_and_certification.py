#!/usr/bin/env python3
"""Runner script for Phase 44: Historical Constituency Gap Resolution & Daily Roster Certification."""
import json
import logging
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from research.data.constituency_gap_resolution import Nifty50GapResolutionAndCertificationEngine

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("run_phase44")


def main() -> int:
    logger.info("Initializing Phase 44 NIFTY 50 Gap Resolution & Daily Roster Certification Engine...")
    engine = Nifty50GapResolutionAndCertificationEngine()
    report = engine.run_phase44_gap_resolution_and_certification()

    logger.info("Phase 44 Gap Resolution & Certification Completed successfully.")
    logger.info("Ledger V3 intervals: %d, unique symbols: %d, unique isins: %d",
                report["ledger_v3_summary"]["total_intervals_count"],
                report["ledger_v3_summary"]["unique_symbols_count"],
                report["ledger_v3_summary"]["unique_isins_count"])
    logger.info("Evidence gaps addressed: %d", len(report["evidence_gap_resolutions"]))
    cert = report["date_level_certification_summary"]
    logger.info("Certified Complete Exchange Sessions: %d / %d (%.2f%%)",
                cert["certified_exchange_sessions"],
                cert["total_exchange_sessions_assessed"],
                (cert["certified_exchange_sessions"] / cert["total_exchange_sessions_assessed"] * 100.0) if cert["total_exchange_sessions_assessed"] > 0 else 0)
    logger.info("Certified Complete Calendar Days: %d / %d (%.2f%%)",
                cert["certified_complete_calendar_days"],
                cert["total_calendar_days_assessed"],
                (cert["certified_complete_calendar_days"] / cert["total_calendar_days_assessed"] * 100.0))
    logger.info("Verified Complete Horizon: %s", cert["verified_complete_period"])
    logger.info("Uncertified Horizon: %s", cert["uncertified_period"])
    logger.info("Research gate status: %s", report["research_gate"]["gate_status"])
    logger.info("Final Verdict: %s", report["final_verdict"])

    report_path = REPO_ROOT / "data" / "research" / "phase44_gap_resolution_and_roster_certification_report.json"
    print(f"\nPhase 44 report generated at: {report_path}")
    print(f"Final Verdict: {report['final_verdict']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

