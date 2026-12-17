"""STOCK_BOT H24 — Spread-Aware High-Beta Instrument Selection Regression Suite.

Verifies:
- Presence and valid schema of all H24 research artifacts and documentation report.
- Data availability audit: genuine bid-ask quotes are 100% missing, proxy research declared.
- HoldoutGuard enforcement: P1 discovery access permitted, P4 holdout strictly blocked.
- Trade-level accounting parity: gross P&L, friction, and net P&L match across all trades.
- Breakeven friction rate verification: candidates fail to achieve statutory floor of 2.47 bps RT.
- Pre-declared falsification verdict: Net P&L < 0 and breakeven < 2.47 bps enforce FALSIFIED.
- Governance safety invariants: broker disabled, baseline frozen, P4 sealed.
"""

from __future__ import annotations

from datetime import date
import json
from pathlib import Path
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
H24_DIR = REPO_ROOT / "paper/sessions/H24_RESEARCH"
DOCS_DIR = REPO_ROOT / "docs"

from candidate_improvement.holdout_guard import (
    HoldoutGuard,
    HoldoutViolationError,
    ResearchWorkflowMode,
)


@pytest.fixture(scope="module")
def h24_prereg():
    path = H24_DIR / "h24_preregistered_experiment.json"
    assert path.exists(), f"Missing artifact: {path}"
    with open(path) as f:
        return json.load(f)


@pytest.fixture(scope="module")
def h24_data_audit():
    path = H24_DIR / "h24_data_availability_audit.json"
    assert path.exists(), f"Missing artifact: {path}"
    with open(path) as f:
        return json.load(f)


@pytest.fixture(scope="module")
def h24_performance():
    path = H24_DIR / "h24_performance_summary.json"
    assert path.exists(), f"Missing artifact: {path}"
    with open(path) as f:
        return json.load(f)


@pytest.fixture(scope="module")
def h24_instruments():
    path = H24_DIR / "h24_instrument_metrics.json"
    assert path.exists(), f"Missing artifact: {path}"
    with open(path) as f:
        return json.load(f)


@pytest.fixture(scope="module")
def h24_governance():
    path = H24_DIR / "h24_governance_audit.json"
    assert path.exists(), f"Missing artifact: {path}"
    with open(path) as f:
        return json.load(f)


def test_h24_artifacts_exist_and_valid():
    """Verify all 6 required H24 research artifacts and documentation report exist."""
    assert (DOCS_DIR / "H24_SPREAD_AWARE_UNIVERSE_RESEARCH_REPORT.md").exists()
    assert (H24_DIR / "h24_preregistered_experiment.json").exists()
    assert (H24_DIR / "h24_data_availability_audit.json").exists()
    assert (H24_DIR / "h24_performance_summary.json").exists()
    assert (H24_DIR / "h24_instrument_metrics.json").exists()
    assert (H24_DIR / "h24_trade_level_audit.json").exists()
    assert (H24_DIR / "h24_governance_audit.json").exists()


def test_h24_data_availability_audit(h24_data_audit):
    """Verify true bid-ask spreads are certified missing and proxy mode is declared."""
    assert h24_data_audit["genuine_bid_ask_quotes"]["status"] == "UNAVAILABLE"
    assert h24_data_audit["genuine_bid_ask_quotes"]["missingness_percentage"] == 100.0
    assert h24_data_audit["spread_aware_evaluation_mode"] == "PROXY_BASED_ONLY"
    assert "proxy_features_utilized" in h24_data_audit


def test_h24_holdout_guard_enforcement():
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


def test_h24_trade_level_accounting_parity(h24_performance):
    """Verify trade-level parity and cost consistency across all evaluated configurations."""
    trade_path = H24_DIR / "h24_trade_level_audit.json"
    assert trade_path.exists()
    with open(trade_path) as f:
        trades = json.load(f)

    from collections import defaultdict
    grouped = defaultdict(list)
    for t in trades:
        grouped[t["configuration_id"]].append(t)

    for cid, rep in h24_performance.items():
        tr_list = grouped[cid]
        assert len(tr_list) == rep["executed_trades_count"]

        gross_sum = sum(t["gross_pnl"] for t in tr_list)
        fric_sum = sum(t["total_friction"] for t in tr_list)
        net_sum = sum(t["net_pnl"] for t in tr_list)

        assert abs(gross_sum - rep["gross_pnl"]) < 1e-4
        assert abs(fric_sum - rep["total_friction"]) < 1e-4
        assert abs(net_sum - rep["net_pnl"]) < 1e-4


def test_h24_breakeven_friction_below_floor(h24_performance):
    """Verify candidates fail to achieve statutory floor of 2.47 bps RT."""
    statutory_floor = 2.47
    for cid in [
        "H24_V1_VOL_RVOL_EXPANSION",
        "H24_V2_TOP5_TRAILING_BETA",
        "H24_V3_TOP5_TRAILING_VOLATILITY",
        "H24_V4_ATR_EXPANSION_ONLY",
        "H24_V5_BETA_GE_1_0",
    ]:
        rep = h24_performance[cid]
        assert rep["breakeven_friction_bps"] < statutory_floor
        assert rep["net_pnl"] < 0
        assert rep["net_expectancy_bps"] < 0


def test_h24_predeclared_falsification_verdict(h24_performance, h24_prereg):
    """Verify pre-registered decision rules enforce FALSIFIED verdict across candidate variants."""
    v1 = h24_performance["H24_V1_VOL_RVOL_EXPANSION"]
    assert v1["breakeven_friction_bps"] < h24_prereg["decision_criteria"]["falsification_threshold"]["breakeven_friction_bps_max"]
    assert v1["net_pnl"] < 0
    assert v1["verdict"] == "FALSIFIED"

    # Sensitivity variants also falsified
    assert h24_performance["H24_V2_TOP5_TRAILING_BETA"]["verdict"] == "FALSIFIED"
    assert h24_performance["H24_V3_TOP5_TRAILING_VOLATILITY"]["verdict"] == "FALSIFIED"
    assert h24_performance["H24_V4_ATR_EXPANSION_ONLY"]["verdict"] == "FALSIFIED"
    assert h24_performance["H24_V5_BETA_GE_1_0"]["verdict"] == "FALSIFIED"


def test_h24_instrument_metrics_consistency(h24_instruments, h24_performance):
    """Verify instrument-level metrics sum exactly to configuration totals."""
    for cid in ["RESIZED_CONTROL", "H24_V1_VOL_RVOL_EXPANSION"]:
        inst_dict = h24_instruments[cid]
        perf = h24_performance[cid]

        tot_trades = sum(d["trades_count"] for d in inst_dict.values())
        tot_gross = sum(d["gross_pnl"] for d in inst_dict.values())
        tot_net = sum(d["net_pnl"] for d in inst_dict.values())
        tot_fric = sum(d["total_friction"] for d in inst_dict.values())

        assert tot_trades == perf["executed_trades_count"]
        assert abs(tot_gross - perf["gross_pnl"]) < 1e-4
        assert abs(tot_net - perf["net_pnl"]) < 1e-4
        assert abs(tot_fric - perf["total_friction"]) < 1e-4


def test_h24_governance_safety_invariants(h24_governance):
    """Verify governance invariants: broker disabled, baseline frozen, P4 sealed, advancement not permitted."""
    assert h24_governance["broker_enabled"] is False
    assert h24_governance["operational_mode"] == "OBSERVATION_ONLY"
    assert h24_governance["production_baseline_frozen"] is True
    assert h24_governance["holdout_stewardship"]["status"] == "SEALED_PRISTINE"
    assert h24_governance["formal_decision"]["advancement_permitted"] is False
    assert h24_governance["formal_decision"]["primary_variant_verdict"] == "FALSIFIED"
