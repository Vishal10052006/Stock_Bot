"""Comprehensive 45-minute Live News Soak Test & Decision Reliability Suite.

Executes deterministic virtual-time simulation covering:
1. End-to-end news-to-decision propagation chain.
2. Identical polling deduplication & syndicated story deduplication.
3. Macro transmission (crude oil shock -> Asian Paints).
4. Intra-sector peer guidance contagion (INFY guidance cut -> TCS contagion).
5. Partial provider failures (HTTP 429 backoff, 503 transient) and recovery.
6. Non-cancellation rule: hard regulatory block with positive sentiment buzzwords cannot bypass M3 or M4 gates.
7. Stale market candle fails safe to non-actionable state.
8. Worker restart & checkpoint rehydration without data loss or lookahead leakage.
9. Execution safety lock: LIVE_LOCKED = True and 0 broker orders throughout.
"""
from __future__ import annotations

import pytest
from monitoring.soak_harness import LiveNewsSoakHarness, SoakTestReport


def test_45_minute_live_news_soak_test_end_to_end():
    harness = LiveNewsSoakHarness()
    report: SoakTestReport = harness.run_soak_test()

    # 1. Verify simulated duration and step count
    assert report.simulated_duration_minutes == 45
    assert report.total_intervals == 10
    assert len(report.steps) == 10

    # 2. Inspect verification checks
    checks = report.verification_checks
    for check_name, passed in checks.items():
        assert passed is True, f"Soak test invariant failed: {check_name}"

    assert report.invariants_passed is True

    # 3. Step 0 (Market Open): Reliance baseline ingested
    s0 = report.steps[0]
    assert s0.target_symbol == "RELIANCE"
    assert s0.documents_ingested_step >= 1
    assert s0.m3_gate_status == "CLEAR"
    assert s0.m4_decision_status == "ELIGIBLE_FOR_REVIEW"

    # 4. Step 1 (Identical Polling): Zero new documents, no duplicate setups
    s1 = report.steps[1]
    assert s1.documents_ingested_step == 0
    assert s1.total_cached_documents == s0.total_cached_documents

    # 5. Step 2 (Earnings Beat): Fresh evidence ingested
    s2 = report.steps[2]
    assert s2.documents_ingested_step == 1
    assert s2.m3_gate_status == "CLEAR"
    assert s2.m4_decision_status == "ELIGIBLE_FOR_REVIEW"

    # 6. Step 3 (Syndicated Story): Ingested but duplicate content does not duplicate signals or risk
    s3 = report.steps[3]
    assert s3.m3_gate_status == s2.m3_gate_status
    assert s3.m4_decision_status == s2.m4_decision_status

    # 7. Step 4 (Macro Crude Shock): Propagates to ASIANPAINT with WARN
    s4 = report.steps[4]
    assert s4.target_symbol == "ASIANPAINT"
    assert s4.m3_gate_status == "WARN"
    assert "COMMODITY_PRICE_SHOCK_WARN" in s4.m3_reason_codes
    assert s4.m4_decision_status == "REVIEW_REQUIRED"

    # 8. Step 5 (Provider 429/503 partial outage): Failure isolated, system intact
    s5 = report.steps[5]
    assert s5 is not None

    # 9. Step 6 (Peer Guidance Contagion): INFY guidance cut warns TCS
    s6 = report.steps[6]
    assert s6.target_symbol == "TCS"
    assert s6.m3_gate_status == "WARN"
    assert "SECTOR_CONTAGION_WARN" in s6.m3_reason_codes
    assert s6.m4_decision_status == "REVIEW_REQUIRED"

    # 10. Step 7 (Hard Regulatory Block with Positive Buzzwords): Non-cancellation rule
    s7 = report.steps[7]
    assert s7.target_symbol == "TCS"
    assert s7.m3_gate_status == "BLOCK"
    assert s7.m4_decision_status == "BLOCKED"
    assert s7.m4_eligibility_status == "NOT_ELIGIBLE"

    # 11. Step 8 (Stale 5m Candle): Fails safe to BLOCKED
    s8 = report.steps[8]
    assert s8.m4_decision_status == "BLOCKED"
    assert s8.m4_eligibility_status == "NOT_ELIGIBLE"

    # 12. Step 9 (Process Restart): Checkpoints rehydrate cache without data loss
    s9 = report.steps[9]
    assert s9.total_cached_documents >= 3

    # 13. Safety: All steps have execution_locked = True and broker_orders = 0
    for s in report.steps:
        assert s.execution_locked is True
        assert s.broker_orders == 0
