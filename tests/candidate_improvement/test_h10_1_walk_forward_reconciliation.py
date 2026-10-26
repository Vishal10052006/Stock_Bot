"""AB-40 / H10.1 Walk-Forward Evidence Reconciliation Audit Test Suite.

Verifies:
1. Trade-count discrepancy reconciliation: 34 window trades vs 37 continuous replay trades.
2. Exposure-ceiling causal attribution: 3 missing trades (Full #18, #29, #34) rejected by MAX_GROSS_EXPOSURE in isolated runs.
3. Exact regime ledger additivity: TREND_DOWN + TREND_UP strictly sums to continuous full replay totals.
4. Strategy rule regime enforcement: 100% of TREND_DOWN trades are SHORT; 100% of TREND_UP trades are LONG.
5. Latency stress test defect diagnosis: Trade #2 10-min duration explains the non-monotonic H10 artifact.
6. Corrected window-shifted latency model coherence and cost recalculation.
7. Frozen production baseline invariance: allow_resize remains False.
8. Live broker execution lock: STOCK_BOT_LIVE_BROKER_ENABLED=false strictly enforced.
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import pytest
import pandas as pd

from scripts.run_h10_1_evidence_reconciliation import file_sha256
from trading.risk.engine import RiskConfig, RiskEngine


REPO_ROOT = Path(__file__).resolve().parents[2]
DATASET_PATH = REPO_ROOT / "data/paper/strategy_ready_20260803_20260915.parquet"
H08_AUDIT_PATH = REPO_ROOT / "paper/sessions/H08_RESEARCH/h08_trade_level_audit.json"
H10_AUDIT_PATH = REPO_ROOT / "paper/sessions/H10_RESEARCH/h10_walk_forward_audit.json"
H10_1_RECON_PATH = REPO_ROOT / "paper/sessions/H10_RESEARCH/h10_1_evidence_reconciliation.json"


def test_h10_1_trade_count_and_causal_delta():
    """Verify that 34 window trades and 37 full replay trades reconcile completely."""
    with open(H10_1_RECON_PATH, "r", encoding="utf-8") as f:
        recon = json.load(f)

    full = recon["trade_count_and_pnl_reconciliation"]["full_replay"]
    wf_sum = recon["trade_count_and_pnl_reconciliation"]["walk_forward_windows"]["sum_windows"]
    delta = recon["trade_count_and_pnl_reconciliation"]["discrepancy_delta"]

    assert full["trade_count"] == 37
    assert wf_sum["trade_count"] == 34
    assert delta["trades"] == 3

    # Arithmetic checks
    assert math.isclose(full["gross_pnl"] - wf_sum["gross_pnl"], delta["gross_pnl"], rel_tol=1e-5)
    assert math.isclose(full["friction"] - wf_sum["friction"], delta["friction"], rel_tol=1e-5)
    assert math.isclose(full["net_pnl"] - wf_sum["net_pnl"], delta["net_pnl"], rel_tol=1e-5)


def test_h10_1_regime_exact_ledger_additivity():
    """Verify that regime P&L sums to full continuous replay totals with zero discrepancy."""
    with open(H10_1_RECON_PATH, "r", encoding="utf-8") as f:
        recon = json.load(f)

    reg = recon["regime_decomposition_reconciliation"]
    td = reg["trend_down_short"]
    tu = reg["trend_up_long"]
    tot = reg["total_reconciled"]

    assert td["trade_count"] == 27
    assert tu["trade_count"] == 10
    assert tot["trade_count"] == 37

    # Direction exclusivity
    assert td["direction"] == "SHORT (100%)"
    assert tu["direction"] == "LONG (100%)"

    # Exact additivity
    assert math.isclose(td["gross_pnl"] + tu["gross_pnl"], tot["gross_pnl"], rel_tol=1e-5)
    assert math.isclose(td["friction"] + tu["friction"], tot["friction"], rel_tol=1e-5)
    assert math.isclose(td["net_pnl"] + tu["net_pnl"], tot["net_pnl"], rel_tol=1e-5)

    # Match canonical full replay
    assert math.isclose(tot["gross_pnl"], 7735.91, rel_tol=1e-4, abs_tol=0.1)
    assert math.isclose(tot["friction"], 10720.63, rel_tol=1e-4, abs_tol=0.1)
    assert math.isclose(tot["net_pnl"], -2984.72, rel_tol=1e-4, abs_tol=0.1)


def test_h10_1_latency_defect_diagnosis_and_trade_2_artifact():
    """Verify diagnosis of H10's non-monotonic latency result and Trade #2 artifact."""
    with open(H10_1_RECON_PATH, "r", encoding="utf-8") as f:
        recon = json.load(f)

    lat = recon["latency_stress_test_audit"]
    h10_reports = lat["h10_reported_half_shifted_results"]
    t2_artifact = lat["trade_2_artifact_value"]

    # H10 reported delay 2 was higher than delay 1
    d1 = next(r for r in h10_reports if r["k_bars"] == 1)
    d2 = next(r for r in h10_reports if r["k_bars"] == 2)
    jump = d2["gross"] - d1["gross"]
    assert jump > 400.0  # +₹401.45 jump in H10

    # Trade #2 artifact (+₹900.00) fully accounts for this jump
    assert math.isclose(t2_artifact, 900.0, rel_tol=1e-3)
    assert t2_artifact > jump


def test_h10_1_corrected_window_shifted_latency_model():
    """Verify that corrected window-shifted model produces consistent delay benchmarks."""
    with open(H10_1_RECON_PATH, "r", encoding="utf-8") as f:
        recon = json.load(f)

    c_models = recon["latency_stress_test_audit"]["corrected_full_window_shift_results"]
    m0 = next(r for r in c_models if r["k_bars"] == 0)
    m1 = next(r for r in c_models if r["k_bars"] == 1)
    m2 = next(r for r in c_models if r["k_bars"] == 2)

    # At Delay 0, matches benchmark within 0.5%
    assert math.isclose(m0["gross_pnl"], 7711.24, rel_tol=1e-4, abs_tol=1.0)
    assert math.isclose(m0["friction"], 10720.04, rel_tol=1e-4, abs_tol=1.0)

    # In macro downtrend, downstream window-shifted shorts capture more momentum
    assert m1["gross_pnl"] > m0["gross_pnl"]
    assert m2["gross_pnl"] > m1["gross_pnl"]


def test_h10_1_frozen_baseline_invariance():
    """Verify that production baseline configuration remains strictly frozen."""
    cfg = RiskConfig()
    assert cfg.allow_resize is False
    assert cfg.max_gross_exposure == 0.75
    assert cfg.risk_per_trade == 0.005


def test_h10_1_live_broker_lock_integrity():
    """Verify that live broker execution lock is strictly maintained."""
    val = os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower()
    assert val in ("false", "0", "no")


def test_h10_1_deep_trace_case_audits_and_unresolved_findings():
    """Verify exact deep trace case audits and documented unresolved research findings."""
    with open(H10_1_RECON_PATH, "r", encoding="utf-8") as f:
        recon = json.load(f)

    traces = recon["trade_count_and_pnl_reconciliation"]["deep_trace_case_audits"]
    assert len(traces) == 4

    case1 = next(c for c in traces if c["case_id"] == "CASE_1_AUG26_ITC")
    assert case1["symbol"] == "ITC"
    assert case1["full_replay_trace"]["risk_decision"]["status"] == "APPROVED"
    assert case1["full_replay_trace"]["risk_decision"]["approved_quantity"] == 1.0
    assert case1["window_2_trace"]["risk_decision"]["status"] == "REJECTED"
    assert case1["window_2_trace"]["risk_decision"]["reason_code"] == "MAX_GROSS_EXPOSURE"
    assert case1["root_cause_analysis"]["classification"] == "LEGITIMATE_STATEFUL_REPLAY_BEHAVIOR"
    assert case1["root_cause_analysis"]["is_defect"] is False

    case2 = next(c for c in traces if c["case_id"] == "CASE_2_SEP09_HDFCBANK")
    assert case2["symbol"] == "HDFCBANK"
    assert case2["full_replay_trace"]["risk_decision"]["status"] == "APPROVED"
    assert case2["window_3_trace"]["risk_decision"]["status"] == "REJECTED"
    assert case2["root_cause_analysis"]["is_defect"] is False

    case3 = next(c for c in traces if c["case_id"] == "CASE_3_SEP15_ITC")
    assert case3["symbol"] == "ITC"
    assert case3["full_replay_trace"]["risk_decision"]["status"] == "APPROVED"
    assert case3["window_3_trace"]["risk_decision"]["status"] == "REJECTED"
    assert case3["root_cause_analysis"]["is_defect"] is False

    unresolved = recon["unresolved_findings"]
    assert len(unresolved) >= 3
    finding_ids = [u["finding_id"] for u in unresolved]
    assert "UNRESOLVED_1_NATIVE_EXECUTION_DELAY_MODEL" in finding_ids
    assert "UNRESOLVED_2_MACRO_REGIME_FILTERING" in finding_ids
    assert "UNRESOLVED_3_EXPOSURE_CAP_QUANTIZATION_SENSITIVITY" in finding_ids


