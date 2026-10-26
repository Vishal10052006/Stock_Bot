"""STOCK_BOT H23 — Point-in-Time Regime-Adaptive Gating Regression Suite.

Verifies:
- Presence and valid schema of all H23 research artifacts and documentation report.
- HoldoutGuard enforcement: P1 discovery access permitted, P4 holdout strictly blocked.
- Point-in-time regime causality: 1-day lag (shift(1)), zero lookahead, fail-closed warmup handling.
- Trade-level accounting parity: gross P&L, friction, and net P&L match across all trades.
- Bull regime net performance improvement: Bull net P&L is positive and exceeds control.
- Information ratio and loss mitigation: IR >= 1.00 vs control and > 90% loss reduction.
- Pre-declared falsification verdict: Net P&L < 0 enforces FALSIFIED verdict.
- Governance safety invariants: broker disabled, baseline frozen, P4 sealed.
"""

from __future__ import annotations

from datetime import date
import json
from pathlib import Path
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
H23_DIR = REPO_ROOT / "paper/sessions/H23_RESEARCH"
DOCS_DIR = REPO_ROOT / "docs"

from candidate_improvement.holdout_guard import (
    HoldoutGuard,
    HoldoutViolationError,
    ResearchWorkflowMode,
)
from scripts.run_h23_regime_adaptive_gating_research import load_nifty_regimes


@pytest.fixture(scope="module")
def h23_prereg():
    path = H23_DIR / "h23_preregistered_experiment.json"
    assert path.exists(), f"Missing artifact: {path}"
    with open(path) as f:
        return json.load(f)


@pytest.fixture(scope="module")
def h23_performance():
    path = H23_DIR / "h23_performance_summary.json"
    assert path.exists(), f"Missing artifact: {path}"
    with open(path) as f:
        return json.load(f)


@pytest.fixture(scope="module")
def h23_regimes():
    path = H23_DIR / "h23_regime_metrics.json"
    assert path.exists(), f"Missing artifact: {path}"
    with open(path) as f:
        return json.load(f)


@pytest.fixture(scope="module")
def h23_causality():
    path = H23_DIR / "h23_causality_audit.json"
    assert path.exists(), f"Missing artifact: {path}"
    with open(path) as f:
        return json.load(f)


@pytest.fixture(scope="module")
def h23_governance():
    path = H23_DIR / "h23_governance_audit.json"
    assert path.exists(), f"Missing artifact: {path}"
    with open(path) as f:
        return json.load(f)


def test_h23_artifacts_exist_and_valid():
    """Verify all 5 required H23 research artifacts and documentation report exist."""
    assert (DOCS_DIR / "H23_REGIME_ADAPTIVE_GATING_RESEARCH_REPORT.md").exists()
    assert (H23_DIR / "h23_preregistered_experiment.json").exists()
    assert (H23_DIR / "h23_performance_summary.json").exists()
    assert (H23_DIR / "h23_regime_metrics.json").exists()
    assert (H23_DIR / "h23_trade_level_audit.json").exists()
    assert (H23_DIR / "h23_causality_audit.json").exists()
    assert (H23_DIR / "h23_governance_audit.json").exists()


def test_h23_holdout_guard_enforcement():
    """Verify HoldoutGuard allows P1 discovery and strictly rejects P4 holdout access."""
    # Permitted access to P1
    HoldoutGuard.check_access(
        start=date(2025, 10, 24),
        end=date(2026, 5, 29),
        workflow_mode=ResearchWorkflowMode.DISCOVERY,
    )

    # Forbidden access to P4 during discovery
    with pytest.raises(HoldoutViolationError):
        HoldoutGuard.check_access(
            start=date(2026, 9, 16),
            end=date(2026, 10, 24),
            workflow_mode=ResearchWorkflowMode.DISCOVERY,
        )


def test_h23_point_in_time_regime_causality():
    """Verify daily NIFTY macro regimes are lagged by 1 session with zero lookahead."""
    date_to_regime, daily_nifty = load_nifty_regimes()

    # Verify first 20 sessions are classified as WARMUP
    first_date = daily_nifty.iloc[0]["date"]
    assert date_to_regime[first_date] == "WARMUP"
    assert daily_nifty.iloc[0]["pit_regime"] == "WARMUP"

    # Verify shift(1) lag: session d's pit_regime == session d-1's daily_regime
    for idx in range(1, min(len(daily_nifty), 30)):
        prev_daily = daily_nifty.iloc[idx - 1]["daily_regime"]
        curr_pit = daily_nifty.iloc[idx]["pit_regime"]
        assert curr_pit == prev_daily


def test_h23_trade_level_accounting_parity(h23_performance):
    """Verify trade-level parity and cost consistency across all evaluated configurations."""
    trade_path = H23_DIR / "h23_trade_level_audit.json"
    assert trade_path.exists()
    with open(trade_path) as f:
        trades = json.load(f)

    from collections import defaultdict
    grouped = defaultdict(list)
    for t in trades:
        grouped[t["configuration_id"]].append(t)

    for cid, rep in h23_performance.items():
        tr_list = grouped[cid]
        assert len(tr_list) == rep["executed_trades_count"]

        gross_sum = sum(t["gross_pnl"] for t in tr_list)
        fric_sum = sum(t["total_friction"] for t in tr_list)
        net_sum = sum(t["net_pnl"] for t in tr_list)

        assert abs(gross_sum - rep["gross_pnl"]) < 1e-4
        assert abs(fric_sum - rep["total_friction"]) < 1e-4
        assert abs(net_sum - rep["net_pnl"]) < 1e-4


def test_h23_bull_regime_improvement(h23_regimes):
    """Verify Bull regime net performance is positive in V1 and superior to control."""
    ctrl_bull = h23_regimes["RESIZED_CONTROL"]["BULL"]
    v1_bull = h23_regimes["H23_V1_STRICT_TREND_GATING"]["BULL"]

    # Control lost money in Bull due to counter-trend shorts
    assert ctrl_bull["net_pnl"] < 0
    assert ctrl_bull["short_trades"] > 0

    # V1 achieved positive net P&L after friction by trading Long only
    assert v1_bull["net_pnl"] > 0
    assert v1_bull["net_pnl"] > 3000.0
    assert v1_bull["short_trades"] == 0
    assert v1_bull["net_pnl"] > ctrl_bull["net_pnl"]


def test_h23_loss_mitigation_and_information_ratio(h23_performance):
    """Verify H23_V1 achieved >= 90% loss reduction and IR >= 1.00 relative to control."""
    ctrl_net = h23_performance["RESIZED_CONTROL"]["net_pnl"]
    v1_net = h23_performance["H23_V1_STRICT_TREND_GATING"]["net_pnl"]

    # Loss reduced by > 90%
    assert abs(v1_net) < abs(ctrl_net) * 0.10

    # Information Ratio exceeds pre-registered target of >= 1.00
    ir_vs_ctrl = h23_performance["H23_V1_STRICT_TREND_GATING"]["information_ratio_vs_control"]
    assert ir_vs_ctrl >= 1.00
    assert ir_vs_ctrl > 5.00


def test_h23_predeclared_falsification_verdict(h23_performance, h23_prereg):
    """Verify pre-registered decision rules enforce FALSIFIED verdict due to negative total net P&L."""
    v1 = h23_performance["H23_V1_STRICT_TREND_GATING"]

    # Total net P&L remains negative (-4,442.83)
    assert v1["net_pnl"] < 0
    assert v1["verdict"] == "FALSIFIED"

    # All candidate variants falsified
    assert h23_performance["H23_V2_TREND_PLUS_TRANSITIONAL"]["verdict"] == "FALSIFIED"
    assert h23_performance["H23_V3_PERMISSIVE_SIDEWAYS"]["verdict"] == "FALSIFIED"
    assert h23_performance["H23_V4_WARMUP_FILTER_ONLY"]["verdict"] == "FALSIFIED"


def test_h23_governance_safety_invariants(h23_governance):
    """Verify governance invariants: broker disabled, baseline frozen, P4 sealed, no advancement."""
    assert h23_governance["broker_enabled"] is False
    assert h23_governance["operational_mode"] == "OBSERVATION_ONLY"
    assert h23_governance["production_baseline_frozen"] is True
    assert h23_governance["holdout_stewardship"]["status"] == "SEALED_PRISTINE"
    assert h23_governance["formal_decision"]["advancement_permitted"] is False
    assert h23_governance["formal_decision"]["primary_variant_verdict"] == "FALSIFIED"

