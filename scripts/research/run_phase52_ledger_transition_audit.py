#!/usr/bin/env python3
"""Runner script for Phase 52: Targeted Evidence Adjudication & Ledger Transition Audit."""
import json
import logging
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from research.data.ledger_transition_audit import (
    Nifty50LedgerTransitionAuditor,
    REPORT_V52_PATH,
    EVENT_CROSSWALK_V52_PATH,
    RELIANCE_ADJUDICATION_V52_PATH,
    UNRESOLVED_WORKLIST_V52_PATH,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("run_phase52")


def main() -> int:
    logger.info("Initializing Phase 52 Ledger Transition Auditor & Reliance Adjudicator...")
    auditor = Nifty50LedgerTransitionAuditor()

    logger.info("Executing Phase 52 Audit...")
    report = auditor.execute_audit()

    logger.info("Phase 52 Audit completed successfully.")
    
    pop = report["population_integrity"]
    logger.info("Population Integrity:")
    logger.info("  Phase 50 Candidate Events:   %d", pop["phase50_candidate_events"])
    logger.info("  Phase 51 Candidate Events:   %d", pop["phase51_candidate_events"])
    logger.info("  Unique Event IDs:            %d", pop["unique_event_ids_count"])
    logger.info("  Silent Removals:             %d", pop["silent_removals_detected"])
    logger.info("  Silent Duplications:         %d", pop["silent_duplications_detected"])

    trans = report["transition_reconciliation"]
    logger.info("Transition Reconciliation:")
    logger.info("  Phase 50 Verified:           %d", trans["phase50_verified_count"])
    logger.info("  Phase 51 Verified:           %d", trans["phase51_verified_primary_source_count"])
    logger.info("  Promoted to Verified:        %d", trans["events_promoted_to_verified"])
    logger.info("  Maintained Verified:         %d", trans["events_maintained_verified"])
    logger.info("  Events Downgraded:           %d", trans["events_downgraded"])
    logger.info("  Historical Source Gaps:      %d", trans["phase51_historical_source_gaps_count"])
    logger.info("  Prospective Unconfirmed:     %d", trans["phase51_prospective_unconfirmed_count"])
    logger.info("  Events with Field Changes:   %d", trans["total_transitions_with_field_changes"])

    rel = report["reliance_event_adjudication"]
    logger.info("Reliance Event Adjudication (DIV_RELIANCE_20170608_INT_05):")
    logger.info("  Physical File Verified:      %s", rel["physical_file_verified"])
    logger.info("  Actual Computed SHA-256:     %s", rel["actual_sha256"])
    logger.info("  Manifest SHA-256:            %s", rel["manifest_sha256"])
    logger.info("  Prompt Cited SHA-256:        %s", rel["prompt_reported_sha256"])
    logger.info("  Authoritative Amount:        ₹%.2f (Candidate: ₹8.00)", rel["authoritative_amount"])
    logger.info("  Authoritative Type:          %s (Candidate: INTERIM)", rel["authoritative_type"])
    logger.info("  Prior Session Close:         ₹%.2f (Date: 2017-06-07)", rel["prior_session_close"])
    logger.info("  Proposed TR Factor:          %.6f (Arithmetic verified: %s)", rel["proposed_tr_factor"], rel["tr_factor_arithmetic_verified"])
    logger.info("  TR Factor Classification:    %s", rel["tr_factor_classification"])
    logger.info("  Adjudication Verdict:        %s", rel["adjudication_verdict"])

    disc = report["discrepancy_reconciliation"]
    logger.info("Discrepancy Reconciliation:")
    logger.info("  Total Discrepancies:         %d", disc["total_discrepancies"])
    logger.info("  Resolved by Primary Evidence: %d", disc["resolved_by_primary_evidence"])
    logger.info("  Source Retrieval Pending:    %d", disc["source_retrieval_pending"])

    gate = report["governance_and_research_gate"]
    logger.info("Governance & Research Gate:")
    logger.info("  LIVE_LOCKED:                 %s", gate["live_locked"])
    logger.info("  Kill Switch Active:          %s", gate["kill_switch_active"])
    logger.info("  Live Broker Orders:          %d", gate["live_broker_orders_submitted"])
    logger.info("  Production Model SHA-256:    %s", gate["production_model_sha256"])
    logger.info("  Research Gate Status:        %s (%s)", gate["research_gate_status"], gate["research_gate_clearance"])

    logger.info("Output Deliverables:")
    logger.info("  Completion Report:           %s", REPORT_V52_PATH)
    logger.info("  Event Crosswalk:             %s", EVENT_CROSSWALK_V52_PATH)
    logger.info("  Reliance Adjudication:       %s", RELIANCE_ADJUDICATION_V52_PATH)
    logger.info("  Unresolved Worklist:         %s", UNRESOLVED_WORKLIST_V52_PATH)

    return 0


if __name__ == "__main__":
    sys.exit(main())

