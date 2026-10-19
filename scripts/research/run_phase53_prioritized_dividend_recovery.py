#!/usr/bin/env python3
"""Runner script for Phase 53: Prioritized Historical Dividend Evidence Recovery & Provenance Completion."""
import json
import logging
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from research.data.prioritized_dividend_recovery import (
    Nifty50PrioritizedDividendRecoveryEngine,
    REPORT_V53_PATH,
    RANKED_WORKLIST_V53_PATH,
    EVENT_AUDIT_V53_PATH,
    DISCREPANCY_TRANSITION_V53_PATH,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("run_phase53")


def main() -> int:
    logger.info("Initializing Phase 53 Prioritized Dividend Recovery & Provenance Engine...")
    engine = Nifty50PrioritizedDividendRecoveryEngine()

    logger.info("Executing Phase 53 Prioritization, Provenance Audit, and Reconciliation...")
    report = engine.execute_phase53()

    logger.info("Phase 53 Completed successfully.")
    
    base = report["baseline_recomputation"]
    logger.info("Baseline Recomputation:")
    logger.info("  Total Candidates:            %d", base["recomputed_phase53_candidates"])
    logger.info("  Verified Distributions:      %d", base["recomputed_phase53_verified"])
    logger.info("  Historical Source Gaps:      %d", base["recomputed_phase53_gaps"])
    logger.info("  Prospective Unconfirmed:     %d", base["recomputed_phase53_prospective"])
    logger.info("  Discrepancy Records:         %d", base["recomputed_phase53_discrepancies"])
    logger.info("  Physical Documents:          %d", base["physical_documents"])

    ranking = report["gap_ranking_and_prioritization"]
    logger.info("Gap Ranking & Prioritization Summary:")
    logger.info("  Total Historical Gaps:       %d", ranking["total_gaps_ranked"])
    logger.info("  Tier 1 (Archive Retrieval):  %d", ranking["tier_1_archive_retrieval_pending"])
    logger.info("  Tier 2 (Regulatory Barrier): %d", ranking["tier_2_regulatory_restriction"])
    logger.info("  Tier 3 (Synthetic Grid):     %d", ranking["tier_3_synthetic_grid_interval"])
    top = ranking["top_ranked_event"]
    if top:
        logger.info("  Top Ranked Gap:              %s (%s on %s, Tier: %s, Score: %.3f)",
                    top["event_id"], top["symbol"], top["ex_date"], top["priority_tier"], top["evidence_availability_score"])

    prov = report["evidence_integrity_and_provenance"]
    logger.info("Evidence Integrity & Provenance:")
    logger.info("  Verified Maintained:         %d", prov["verified_events_maintained"])
    logger.info("  Newly Verified in Phase 53:  %d", prov["newly_verified_in_phase53"])
    logger.info("  Zero Fabrication Enforced:   %s", prov["zero_fabrication_confirmed"])
    logger.info("  Zero Inferred Dividends:     %s", prov["zero_inferred_dividends_confirmed"])

    gate = report["governance_and_research_gate"]
    logger.info("Governance & Research Gate:")
    logger.info("  LIVE_LOCKED:                 %s", gate["live_locked"])
    logger.info("  Kill Switch Active:          %s", gate["kill_switch_active"])
    logger.info("  Live Broker Orders:          %d", gate["live_broker_orders_submitted"])
    logger.info("  Production Model SHA-256:    %s", gate["production_model_sha256"])
    logger.info("  Research Gate Status:        %s (%s)", gate["research_gate_status"], gate["research_gate_clearance"])

    logger.info("Output Deliverables:")
    logger.info("  Completion Report:           %s", REPORT_V53_PATH)
    logger.info("  Ranked Acquisition Worklist: %s", RANKED_WORKLIST_V53_PATH)
    logger.info("  Event Evidence Audit:        %s", EVENT_AUDIT_V53_PATH)
    logger.info("  Discrepancy Transition:      %s", DISCREPANCY_TRANSITION_V53_PATH)

    return 0


if __name__ == "__main__":
    sys.exit(main())

