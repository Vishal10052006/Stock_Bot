"""STOCK_BOT H22 — Dynamic Volatility Trailing Stop Regression Suite.

Verifies:
- Presence and valid schema of all H22 research artifacts.
- HoldoutGuard enforcement: P1 discovery access permitted, P4 holdout strictly blocked.
- Trade-level accounting parity: gross P&L, friction, and net P&L match across all trades.
- Holding duration expansion: average holding time increases by >= 50% relative to control.
- Causal monotonic ratchet: trailing stops tighten and never loosen.
- Pre-declared falsification verdict: Net Profit Factor < 1.15 and Net P&L < 0 enforce FALSIFIED.
- Ablation verification: 60m holding cap severely degrades trailing stop efficacy.
"""

from __future__ import annotations

from datetime import date
import json
from pathlib import Path
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
H22_DIR = REPO_ROOT / "paper/sessions/H22_RESEARCH"
DOCS_DIR = REPO_ROOT / "docs"

from candidate_improvement.holdout_guard import (
    HoldoutGuard,
    HoldoutViolationError,
    ResearchWorkflowMode,
)


@pytest.fixture(scope="module")
def h22_prereg():
    path = H22_DIR / "h22_preregistered_experiment.json"
    assert path.exists(), f"Missing artifact: {path}"
    with open(path) as f:
        return json.load(f)


@pytest.fixture(scope="module")
def h22_performance():
    path = H22_DIR / "h22_performance_summary.json"
    assert path.exists(), f"Missing artifact: {path}"
    with open(path) as f:
        return json.load(f)


@pytest.fixture(scope="module")
def h22_causality():
    path = H22_DIR / "h22_causality_audit.json"
    assert path.exists(), f"Missing artifact: {path}"
    with open(path) as f:
        return json.load(f)


@pytest.fixture(scope="module")
def h22_governance():
    path = H22_DIR / "h22_governance_audit.json"
    assert path.exists(), f"Missing artifact: {path}"
    with open(path) as f:
        return json.load(f)


def test_h22_artifacts_exist_and_valid():
    """Verify all 5 required H22 research artifacts and documentation report exist."""
    assert (DOCS_DIR / "H22_DYNAMIC_TRAILING_STOP_RESEARCH_REPORT.md").exists()
    assert (H22_DIR / "h22_preregistered_experiment.json").exists()
    assert (H22_DIR / "h22_performance_summary.json").exists()
    assert (H22_DIR / "h22_trade_level_audit.json").exists()
    assert (H22_DIR / "h22_causality_audit.json").exists()
    assert (H22_DIR / "h22_governance_audit.json").exists()


def test_h22_holdout_guard_enforcement():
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


def test_h22_trade_level_accounting_parity(h22_performance):
    """Verify trade-level parity and cost consistency across all evaluated configurations."""
    trade_path = H22_DIR / "h22_trade_level_audit.json"
    assert trade_path.exists()
    with open(trade_path) as f:
        trades = json.load(f)

    from collections import defaultdict
    grouped = defaultdict(list)
    for t in trades:
        grouped[t["configuration_id"]].append(t)

    for cid, rep in h22_performance.items():
        tr_list = grouped[cid]
        assert len(tr_list) == rep["executed_trades_count"]

        gross_sum = sum(t["gross_pnl"] for t in tr_list)
        fric_sum = sum(t["total_friction"] for t in tr_list)
        net_sum = sum(t["net_pnl"] for t in tr_list)

        assert abs(gross_sum - rep["gross_pnl"]) < 1e-4
        assert abs(fric_sum - rep["total_friction"]) < 1e-4
        assert abs(net_sum - rep["net_pnl"]) < 1e-4


def test_h22_holding_duration_expansion(h22_performance):
    """Verify holding duration increased by >= 50% over control in V1, V2, and V3."""
    ctrl_dur = h22_performance["RESIZED_CONTROL"]["average_holding_minutes"]
    assert abs(ctrl_dur - 44.27) < 0.5

    v1_dur = h22_performance["H22_V1_TRAIL_2_5_ATR"]["average_holding_minutes"]
    assert v1_dur >= ctrl_dur * 1.5
    assert v1_dur > 90.0

    v2_dur = h22_performance["H22_V2_TRAIL_2_0_ATR"]["average_holding_minutes"]
    assert v2_dur >= ctrl_dur * 1.5
    assert v2_dur > 80.0

    v3_dur = h22_performance["H22_V3_TRAIL_3_0_ATR"]["average_holding_minutes"]
    assert v3_dur >= ctrl_dur * 1.5
    assert v3_dur > 100.0


def test_h22_causality_and_monotonicity(h22_causality):
    """Verify causality audit confirms zero lookahead and monotonic trailing ratchet."""
    assert h22_causality["p1_sessions_count"] == 146
    assert h22_causality["p1_total_rows"] == 109100
    assert h22_causality["trailing_stop_monotonic_ratchet"]["loosen_forbidden"] is True
    assert "precedence" in h22_causality["dual_trigger_precedence"]


def test_h22_predeclared_falsification_verdict(h22_performance, h22_prereg):
    """Verify pre-registered decision rules enforce FALSIFIED verdict on all candidate variants."""
    v1 = h22_performance["H22_V1_TRAIL_2_5_ATR"]
    falsify_thresh = h22_prereg["decision_criteria"]["falsification_threshold"]["net_profit_factor_max"]

    assert v1["net_profit_factor"] < falsify_thresh
    assert v1["net_pnl"] < 0
    assert v1["verdict"] == "FALSIFIED"

    # Sensitivity variants also falsified
    assert h22_performance["H22_V2_TRAIL_2_0_ATR"]["verdict"] == "FALSIFIED"
    assert h22_performance["H22_V3_TRAIL_3_0_ATR"]["verdict"] == "FALSIFIED"
    assert h22_performance["H22_V4_TRAIL_2_5_ATR_FIXED_60M"]["verdict"] == "FALSIFIED"


def test_h22_ablation_horizon_impact(h22_performance):
    """Verify ablation V4 with 60m cap collapsed gross P&L relative to extended horizon V1."""
    v1_gross = h22_performance["H22_V1_TRAIL_2_5_ATR"]["gross_pnl"]
    v4_gross = h22_performance["H22_V4_TRAIL_2_5_ATR_FIXED_60M"]["gross_pnl"]
    assert v1_gross > v4_gross * 1.8
    assert h22_performance["H22_V4_TRAIL_2_5_ATR_FIXED_60M"]["average_holding_minutes"] < 50.0


def test_h22_governance_safety_invariants(h22_governance):
    """Verify governance invariants: broker disabled, baseline frozen, P4 sealed, no advancement."""
    assert h22_governance["broker_enabled"] is False
    assert h22_governance["operational_mode"] == "OBSERVATION_ONLY"
    assert h22_governance["production_baseline_frozen"] is True
    assert h22_governance["holdout_stewardship"]["status"] == "SEALED_PRISTINE"
    assert h22_governance["formal_decision"]["advancement_permitted"] is False
    assert h22_governance["formal_decision"]["primary_variant_verdict"] == "FALSIFIED"

