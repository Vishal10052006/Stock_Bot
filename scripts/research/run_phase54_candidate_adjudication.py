#!/usr/bin/env python3
"""Runner script for Phase 54: Synthetic Candidate Adjudication & Economic Event Validation."""
import json
import logging
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from research.data.candidate_adjudication import (
    Nifty50CandidateAdjudicationEngine,
    ADJUDICATION_REPORT_PATH,
    CANDIDATE_ECONOMIC_MAPPING_PATH,
    CANDIDATE_DISPOSITION_HISTORY_PATH,
    UPDATED_EVIDENCE_WORKLIST_PATH,
    LEDGER_V7_PATH,
    MANIFEST_V7_PATH,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("run_phase54")


def main() -> int:
    logger.info("Initializing Phase 54 Synthetic Candidate Adjudication Engine...")
    engine = Nifty50CandidateAdjudicationEngine()

    logger.info("Executing Phase 54 Candidate Adjudication and Ledger Generation...")
    report = engine.execute_phase54()

    logger.info("Phase 54 Completed successfully.")

    pop = report["population_reconciliation"]
    logger.info("Population Reconciliation Summary:")
    logger.info("  Canonical Candidate Inventory:      %d", pop["canonical_candidate_inventory"])
    logger.info("  Confirmed Economic Distributions:   %d", pop["confirmed_economic_distributions"])
    logger.info("  Verified Primary Source Count:      %d", pop["verified_primary_source_count"])
    logger.info("  Synthetic Placeholders Adjudicated: %d", pop["synthetic_placeholders_adjudicated"])
    logger.info("  Historical Gaps Remaining:          %d", pop["historical_source_gaps_remaining"])
    logger.info("  Tier 1 (Archive Retrieval Pending): %d", pop["tier_1_archive_retrieval_pending"])
    logger.info("  Tier 2 (Regulatory Restrictions):   %d", pop["tier_2_regulatory_restriction"])
    logger.info("  Prospective Unconfirmed:            %d", pop["prospective_unconfirmed_candidates"])
    logger.info("  Total Reconciled (Must be 262):     %d", pop["total_reconciled"])

    rules = report["generation_audit_findings"]
    logger.info("Generation Audit Findings:")
    logger.info("  Modular Stepping Confirmed:         %s", rules["modular_session_stepping_formula_confirmed"])
    logger.info("  Arithmetic Amounts Confirmed:       %s", rules["arithmetic_progression_amounts_confirmed"])
    logger.info("  Zero Fabrication Confirmed:         %s", rules["zero_evidence_fabrication_confirmed"])
    logger.info("  Zero Silent Deletions Confirmed:    %s", rules["zero_silent_deletions_confirmed"])
    logger.info("  Inventory Preservation Confirmed:   %s", rules["inventory_preservation_confirmed"])

    bounds = report["tier_boundary_review"]
    logger.info("Tier Boundary Review:")
    logger.info("  Tier 1 Nature:                      %s", bounds["tier_1_nature"])
    logger.info("  Tier 2 Nature:                      %s", bounds["tier_2_nature"])
    logger.info("  Tier 3 Nature:                      %s", bounds["tier_3_nature"])

    gate = report["governance_and_research_gate"]
    logger.info("Governance & Research Gate:")
    logger.info("  LIVE_LOCKED:                        %s", gate["live_locked"])
    logger.info("  Kill Switch Active:                 %s", gate["kill_switch_active"])
    logger.info("  Live Broker Orders:                 %d", gate["live_broker_orders_submitted"])
    logger.info("  Production Model SHA-256:           %s", gate["production_model_sha256"])
    logger.info("  Research Gate Status:               %s (%s)", gate["research_gate_status"], gate["research_gate_clearance"])

    logger.info("Output Deliverables:")
    logger.info("  Completion Report:                  %s", ADJUDICATION_REPORT_PATH)
    logger.info("  Candidate Economic Mapping:         %s", CANDIDATE_ECONOMIC_MAPPING_PATH)
    logger.info("  Candidate Disposition History:      %s", CANDIDATE_DISPOSITION_HISTORY_PATH)
    logger.info("  Updated Evidence Worklist:          %s", UPDATED_EVIDENCE_WORKLIST_PATH)
    logger.info("  Dividend Ledger V7 Snapshot:        %s", LEDGER_V7_PATH)
    logger.info("  Manifest V7 Snapshot:               %s", MANIFEST_V7_PATH)

    return 0


if __name__ == "__main__":
    sys.exit(main())

