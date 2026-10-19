#!/usr/bin/env python3
"""Runner script for Phase 51: Historical Dividend Gap Recovery & Temporal Validation Hardening."""
import json
import logging
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from research.data.dividend_gap_recovery import (
    Nifty50DividendGapRecoveryEngine,
    REPORT_V51_PATH,
    EVENT_AUDIT_V51_PATH,
    UNRESOLVED_WORKLIST_V51_PATH,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("run_phase51")


def main() -> int:
    logger.info("Initializing Phase 51 Dividend Gap Recovery & Hardened Validation Engine...")
    engine = Nifty50DividendGapRecoveryEngine()

    logger.info("Executing Phase 51 Recovery, Reconciliation, and Temporal Validation...")
    report = engine.run_phase51()

    logger.info("Phase 51 Completed successfully.")
    metrics = report["phase51_recomputed_metrics"]
    logger.info("Recomputed Phase 51 Metrics:")
    logger.info("  Total Candidate Events:           %d", metrics["total_candidate_events"])
    logger.info("  Unique Economic Event IDs:        %d", metrics["unique_economic_event_ids"])
    logger.info("  Verified Primary Source Count:    %d", metrics["verified_primary_source_count"])
    logger.info("  Historical Source Gaps:           %d", metrics["historical_source_gaps"])
    logger.info("  Prospective Unconfirmed:          %d", metrics["prospective_unconfirmed_candidates"])
    logger.info("  Conflicting Primary Evidence:     %d", metrics["conflicting_primary_evidence_count"])
    logger.info("  Invalid or Unsupported Evidence:  %d", metrics["invalid_or_unsupported_evidence_count"])
    logger.info("  Documented Unresolved Count:      %d", metrics["documented_unresolved_count"])
    logger.info("  Physical Source Documents:        %d", metrics["physical_source_documents"])
    logger.info("  Unique SHA-256 Checksums:         %d", metrics["unique_sha256_checksums"])
    logger.info("  Total Discrepancies:              %d", metrics["discrepancies_total"])
    logger.info("  Resolved Discrepancies:           %d", metrics["discrepancies_resolved"])

    temp = report["temporal_validation_metrics"]
    logger.info("Temporal Validation Metrics:")
    logger.info("  Temporal Valid Events:            %d / %d", temp["temporal_valid_events"], metrics["total_candidate_events"])
    logger.info("  Same-Day Ex/Record Events (T+1):  %d", temp["same_day_ex_rec_settlement_events"])
    logger.info("  Omitted Payment Date Events:      %d", temp["omitted_payment_date_events"])

    gate = report["governance_and_research_gate"]
    logger.info("Governance & Research Gate:")
    logger.info("  LIVE_LOCKED:                      %s", gate["live_locked"])
    logger.info("  Kill Switch Active:               %s", gate["kill_switch_active"])
    logger.info("  Live Broker Orders:               %d", gate["live_broker_orders_submitted"])
    logger.info("  Production Model SHA-256:         %s", gate["production_model_sha256"])
    logger.info("  Research Gate Clearance:          %s (%s)", gate["research_gate_clearance"], gate["research_gate_status"])

    logger.info("Output Artifacts:")
    logger.info("  Completion Report:   %s", REPORT_V51_PATH)
    logger.info("  Event Evidence Audit: %s", EVENT_AUDIT_V51_PATH)
    logger.info("  Unresolved Worklist: %s", UNRESOLVED_WORKLIST_V51_PATH)

    return 0


if __name__ == "__main__":
    sys.exit(main())

