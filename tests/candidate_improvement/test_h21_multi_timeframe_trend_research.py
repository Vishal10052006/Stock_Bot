"""STOCK_BOT H21 — Multi-Timeframe Trend Confirmation Regression Suite.

Verifies:
- Deterministic 15m and 60m aggregation logic.
- Completed-bar availability and no-lookahead point-in-time enforcement.
- Session boundaries and day-transition behavior.
- Trade-level accounting parity and friction calculation consistency.
- P1-only access and HoldoutGuard sealing of Partition 4.
- Pre-declared decision rule enforcement (FALSIFIED verdict).
"""

from __future__ import annotations

from datetime import date
import json
from pathlib import Path
import pytest
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
H21_DIR = REPO_ROOT / "paper/sessions/H21_RESEARCH"
DOCS_DIR = REPO_ROOT / "docs"

from candidate_improvement.holdout_guard import (
    HoldoutGuard,
    HoldoutViolationError,
    ResearchWorkflowMode,
    SEALED_HOLDOUT_PARTITION_ID,
    SEALED_HOLDOUT_START,
    SEALED_HOLDOUT_END,
)
from scripts.run_h21_multi_timeframe_trend_research import build_higher_timeframe_features


@pytest.fixture(scope="module")
def h21_prereg():
    path = H21_DIR / "h21_preregistered_experiment.json"
    assert path.exists(), f"Missing artifact: {path}"
    with open(path) as f:
        return json.load(f)


@pytest.fixture(scope="module")
def h21_performance():
    path = H21_DIR / "h21_performance_summary.json"
    assert path.exists(), f"Missing artifact: {path}"
    with open(path) as f:
        return json.load(f)


@pytest.fixture(scope="module")
def h21_causality():
    path = H21_DIR / "h21_causality_audit.json"
    assert path.exists(), f"Missing artifact: {path}"
    with open(path) as f:
        return json.load(f)


def test_h21_aggregation_and_bar_counts():
    """Verify deterministic 15m and 60m aggregation on P1 data."""
    df_15m, df_60m = build_higher_timeframe_features("RELIANCE")

    # 146 sessions in P1
    assert df_15m["date"].nunique() == 146
    assert df_60m["date"].nunique() == 146

    # 25 bars per session for 15m
    assert len(df_15m) == 146 * 25

    # 7 bars per session for 60m (6 full 60m bars + 1 residual 15m bar)
    assert len(df_60m) == 146 * 7

    # OHLC invariants
    assert (df_15m["high_15m"] >= df_15m["low_15m"]).all()
    assert (df_15m["high_15m"] >= df_15m["open_15m"]).all()
    assert (df_15m["high_15m"] >= df_15m["close_15m"]).all()
    assert (df_15m["low_15m"] <= df_15m["open_15m"]).all()
    assert (df_15m["low_15m"] <= df_15m["close_15m"]).all()


def test_h21_point_in_time_causality_and_no_lookahead():
    """Verify completion timestamp rules prevent intra-day future lookahead."""
    df_15m, df_60m = build_higher_timeframe_features("HDFCBANK")

    # Each 15m bar completes at end_ts + 5 minutes
    assert (df_15m["completion_ts"] == df_15m["end_ts_15m"] + pd.Timedelta(minutes=5)).all()
    assert (df_60m["completion_ts"] == df_60m["end_ts_60m"] + pd.Timedelta(minutes=5)).all()

    # First 15m bar of session 1 starts at 03:45 UTC (09:15 IST) and ends at 03:55 UTC (09:25 IST)
    # Completion is 04:00 UTC (09:30 IST)
    first_15m = df_15m.iloc[0]
    assert first_15m["start_ts_15m"].strftime("%H:%M") == "03:45"
    assert first_15m["end_ts_15m"].strftime("%H:%M") == "03:55"
    assert first_15m["completion_ts"].strftime("%H:%M") == "04:00"

    # First 60m bar ends at 04:40 UTC (10:10 IST) and completes at 04:45 UTC (10:15 IST)
    first_60m = df_60m.iloc[0]
    assert first_60m["start_ts_60m"].strftime("%H:%M") == "03:45"
    assert first_60m["end_ts_60m"].strftime("%H:%M") == "04:40"
    assert first_60m["completion_ts"].strftime("%H:%M") == "04:45"


def test_h21_holdout_guard_enforcement():
    """Verify HoldoutGuard permits P1 discovery and strictly rejects P4 access."""
    # Permitted access to P1
    HoldoutGuard.check_access(
        start=date(2025, 10, 24),
        end=date(2026, 5, 29),
        workflow_mode=ResearchWorkflowMode.DISCOVERY,
    )

    # Strictly forbidden access to P4 during discovery
    with pytest.raises(HoldoutViolationError):
        HoldoutGuard.check_access(
            start=date(2026, 9, 16),
            end=date(2026, 10, 24),
            workflow_mode=ResearchWorkflowMode.DISCOVERY,
        )


def test_h21_trade_level_accounting_parity(h21_performance):
    """Verify trade-level parity and cost consistency across all evaluated configurations."""
    trade_path = H21_DIR / "h21_trade_level_audit.json"
    assert trade_path.exists()
    with open(trade_path) as f:
        trades = json.load(f)

    from collections import defaultdict
    grouped = defaultdict(list)
    for t in trades:
        grouped[t["configuration_id"]].append(t)

    for cid, rep in h21_performance.items():
        tr_list = grouped[cid]
        assert len(tr_list) == rep["executed_trades_count"]

        gross_sum = sum(t["gross_pnl"] for t in tr_list)
        fric_sum = sum(t["total_friction"] for t in tr_list)
        net_sum = sum(t["net_pnl"] for t in tr_list)

        assert abs(gross_sum - rep["gross_pnl"]) < 1e-4
        assert abs(fric_sum - rep["total_friction"]) < 1e-4
        assert abs(net_sum - rep["net_pnl"]) < 1e-4


def test_h21_predeclared_falsification_verdict(h21_performance, h21_prereg):
    """Verify pre-declared decision rules correctly label the primary variant as FALSIFIED."""
    primary = h21_performance["H21_V1_PRICE_EMA20"]

    # Net expectancy is negative (-6.86 bps), well below +5.0 bps threshold
    assert primary["net_expectancy_bps"] <= h21_prereg["decision_criteria"]["falsification_threshold_bps"]
    assert primary["total_turnover"] > h21_prereg["decision_criteria"]["turnover_cap_failure_inr"]
    assert primary["net_pnl"] < 0
    assert primary["verdict"] == "FALSIFIED"

    # All candidate variants falsified
    assert h21_performance["H21_V2_DUAL_EMA_9_21"]["verdict"] == "FALSIFIED"
    assert h21_performance["H21_V3_EMA_20_50_STRUCTURE"]["verdict"] == "FALSIFIED"


def test_h21_deliverable_artifacts_presence():
    """Verify all H21 required report and JSON files are present."""
    assert (DOCS_DIR / "H21_MULTI_TIMEFRAME_TREND_RESEARCH_REPORT.md").exists()
    assert (H21_DIR / "h21_preregistered_experiment.json").exists()
    assert (H21_DIR / "h21_performance_summary.json").exists()
    assert (H21_DIR / "h21_trade_level_audit.json").exists()
    assert (H21_DIR / "h21_causality_audit.json").exists()
    assert (H21_DIR / "h21_governance_audit.json").exists()

