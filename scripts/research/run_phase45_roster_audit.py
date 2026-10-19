#!/usr/bin/env python3
"""Runner script for Phase 45: 2024–2026 NIFTY 50 Reconstitution Evidence Completion & Final Roster Audit."""
import json
import logging
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from research.data.final_roster_audit import (
    Nifty50FinalRosterAuditEngine,
    REPORT_V4_PATH,
    LEDGER_V4_PATH,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("run_phase45")


def main() -> int:
    logger.info("Initializing Phase 45 NIFTY 50 Final Roster Audit Engine...")
    engine = Nifty50FinalRosterAuditEngine()
    report = engine.run_phase45_final_roster_audit()

    logger.info("Phase 45 Final Roster Audit Completed successfully.")
    v4_sum = report["ledger_v4_summary"]
    logger.info("Ledger V4 intervals: %d, unique symbols: %d, unique isins: %d",
                v4_sum["total_intervals_count"],
                v4_sum["unique_symbols_count"],
                v4_sum["unique_isins_count"])

    recon = report["session_discrepancy_reconciliation"]
    logger.info("Session Discrepancy Reconciliation: %s (Phase 44: %d -> Authoritative: %d)",
                recon["discrepancy_id"],
                recon["reported_phase44_count"],
                recon["authoritative_worklist_count"])

    cert = report["daily_roster_certification_summary"]
    logger.info("Certified Complete Exchange Sessions: %d / %d (%.2f%%)",
                cert["certified_complete_exchange_sessions"],
                cert["total_exchange_sessions_assessed"],
                cert["exchange_sessions_certification_pct"])
    logger.info("Certified Complete Calendar Days: %d / %d (%.2f%%)",
                cert["certified_complete_calendar_days"],
                cert["total_calendar_days_assessed"],
                cert["calendar_days_certification_pct"])

    logger.info("Research gate status: %s (Clearance Authorized: %s)",
                report["research_gate_protection"]["gate_status"],
                report["research_gate_protection"]["gate_clearance_authorized"])

    print(f"\nPhase 45 report successfully generated at: {REPORT_V4_PATH}")
    print(f"Ledger V4 exported at: {LEDGER_V4_PATH}")
    print(f"Certification Outcome: {cert['certification_outcome']} across all {cert['total_exchange_sessions_assessed']} exchange sessions.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

