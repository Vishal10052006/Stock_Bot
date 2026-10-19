#!/usr/bin/env python3
"""Runner script for Phase 55: Tier 1 Candidate Validation & Legacy NSE Circular Recovery."""
import json
import logging
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from research.data.tier1_candidate_validation import (
    Nifty50Tier1ValidationEngine,
    REPORT_V55_PATH,
    UPDATED_TIER1_WORKLIST_PATH,
    TIER1_EVENT_AUDIT_PATH,
    CANDIDATE_TRANSITION_CROSSWALK_PATH,
    LEDGER_V8_PATH,
    MANIFEST_V8_PATH,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("run_phase55")


def main() -> int:
    logger.info("Initializing Phase 55 Tier 1 Candidate Validation Engine...")
    engine = Nifty50Tier1ValidationEngine()

    logger.info("Executing Phase 55 Tier 1 Investigation, Crosswalk, and Ledger Snapshot Generation...")
    report = engine.execute_phase55()

    logger.info("Phase 55 Completed successfully.")

    pop = report["population_reconciliation"]
    logger.info("Population Reconciliation Summary:")
    logger.info("  Canonical Candidate Inventory:      %d", pop["canonical_candidate_inventory"])
    logger.info("  Confirmed Economic Distributions:   %d", pop["confirmed_economic_distributions"])
    logger.info("  Verified Primary Source Count:      %d", pop["verified_primary_source_count"])
    logger.info("  Newly Verified in Phase 55:         %d", pop["newly_verified_in_phase55"])
    logger.info("  Tier 1 Candidates Audited:          %d", pop["tier_1_candidates_audited"])
    logger.info("    Contradicted by Authoritative:    %d", pop["tier_1_contradicted_by_authoritative_evidence"])
    logger.info("    Overlapping Known Events:         %d", pop["tier_1_overlapping_known_events"])
    logger.info("    Plausible Secondary Only:         %d", pop["tier_1_plausible_secondary_only"])
    logger.info("  Tier 2 Regulatory Restrictions:     %d", pop["tier_2_regulatory_restrictions_preserved"])
    logger.info("  Synthetic Placeholders Preserved:   %d", pop["synthetic_placeholders_preserved"])
    logger.info("  Prospective Unconfirmed Preserved:  %d", pop["prospective_unconfirmed_candidates_preserved"])
    logger.info("  Total Reconciled (Must be 262):     %d", pop["total_reconciled"])

    arch = report["legacy_archive_infrastructure_audit"]
    logger.info("Legacy Archive Infrastructure Audit:")
    logger.info("  Limitation ID:                      %s", arch["limitation_id"])
    logger.info("  Status:                             %s", arch["status"])
    logger.info("  Finding:                            %s", arch["finding"])

    bounds = report["tier_2_boundary_status"]
    logger.info("Tier 2 Boundary Status:")
    logger.info("  Tier 2 Count:                       %d", bounds["tier_2_count"])
    logger.info("  Status:                             %s", bounds["status"])
    logger.info("  Principle:                          %s", bounds["boundary_principle"])

    gate = report["governance_and_research_gate"]
    logger.info("Governance & Research Gate:")
    logger.info("  LIVE_LOCKED:                        %s", gate["live_locked"])
    logger.info("  Kill Switch Active:                 %s", gate["kill_switch_active"])
    logger.info("  Live Broker Orders:                 %d", gate["live_broker_orders_submitted"])
    logger.info("  Production Model SHA-256:           %s", gate["production_model_sha256"])
    logger.info("  Research Gate Status:               %s (%s)", gate["research_gate_status"], gate["research_gate_clearance"])

    logger.info("Output Deliverables:")
    logger.info("  Completion Report:                  %s", REPORT_V55_PATH)
    logger.info("  Tier 1 Event Evidence Audit:        %s", TIER1_EVENT_AUDIT_PATH)
    logger.info("  Candidate Transition Crosswalk:     %s", CANDIDATE_TRANSITION_CROSSWALK_PATH)
    logger.info("  Updated Tier 1 Worklist:            %s", UPDATED_TIER1_WORKLIST_PATH)
    logger.info("  Dividend Ledger V8 Snapshot:        %s", LEDGER_V8_PATH)
    logger.info("  Manifest V8 Snapshot:               %s", MANIFEST_V8_PATH)

    return 0


if __name__ == "__main__":
    sys.exit(main())

