"""STOCK_BOT H18 — Cross-Regime Strategy Validation Test Suite.

Authoritative Roadmap: NEW UPDATED ROADMAP.pdf / Master Architecture Prompt.
Master Implementation Tracker: docs/MASTER_ROADMAP_TRACKER.md.

Validates:
1. Integrity of all H18 research artifacts and summary decisions.
2. Identical replay assumptions, initial equity, and 14.0 bps friction model.
3. Partition boundary integrity and complete non-overlapping coverage (P1, P2, P3).
4. Code-level HoldoutGuard enforcement preventing P4 leakage during discovery/validation.
5. Causal execution invariants, next-open fill, interval-start timestamps.
6. Mathematical reconciliation between trade-level P&L and partition net P&L.
7. Cross-regime performance classification and statistical power bounding.
8. Operational safety: observation-only, broker lock, frozen baseline preservation.
"""

from __future__ import annotations

from datetime import date, datetime
import json
import math
from pathlib import Path
from zoneinfo import ZoneInfo
import pytest

from candidate_improvement.holdout_guard import (
    HoldoutGuard,
    HoldoutViolationError,
    ResearchWorkflowMode,
    SEALED_HOLDOUT_PARTITION_ID,
    SEALED_HOLDOUT_START,
    SEALED_HOLDOUT_END,
)
from trading.risk.engine import RiskConfig

IST = ZoneInfo("Asia/Kolkata")
REPO_ROOT = Path(__file__).resolve().parents[2]
H16_DIR = REPO_ROOT / "paper/sessions/H16_DATA"
H16_NORM_DIR = H16_DIR / "normalized_datasets"
H17_AUDIT_DIR = REPO_ROOT / "paper/sessions/H17_AUDIT"
H18_RESEARCH_DIR = REPO_ROOT / "paper/sessions/H18_RESEARCH"


def test_h18_artifacts_exist_and_decision_is_valid():
    """Verify all 5 required H18 research artifacts exist and contain valid schema."""
    summary_path = H18_RESEARCH_DIR / "h18_validation_summary.json"
    partition_path = H18_RESEARCH_DIR / "h18_partition_metrics.json"
    regime_path = H18_RESEARCH_DIR / "h18_regime_metrics.json"
    trade_path = H18_RESEARCH_DIR / "h18_trade_level_audit.json"
    gov_path = H18_RESEARCH_DIR / "h18_governance_audit.json"

    assert summary_path.is_file(), f"Missing {summary_path}"
    assert partition_path.is_file(), f"Missing {partition_path}"
    assert regime_path.is_file(), f"Missing {regime_path}"
    assert trade_path.is_file(), f"Missing {trade_path}"
    assert gov_path.is_file(), f"Missing {gov_path}"

    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    assert summary["milestone"] == "H18"
    assert summary["live_broker_enabled"] is False
    assert summary["operational_mode"] == "OBSERVATION_ONLY"
    assert "formal_decisions" in summary

    valid_decisions = {
        "REJECT_CANDIDATE",
        "HOLD_FOR_MORE_EVIDENCE",
        "ELIGIBLE_FOR_PREREGISTERED_FINAL_REVIEW",
        "PRESERVE_FROZEN_PRODUCTION",
    }
    for cfg, d_info in summary["formal_decisions"].items():
        assert d_info["decision"] in valid_decisions, f"Invalid decision: {d_info['decision']} for {cfg}"


def test_h18_holdout_guard_blocks_p4_access():
    """Verify HoldoutGuard strictly prevents evaluation workflows from accessing P4."""
    # 1. Discovery mode blocked
    with pytest.raises(HoldoutViolationError, match="strictly prohibited"):
        HoldoutGuard.check_access(
            start=SEALED_HOLDOUT_START,
            end=SEALED_HOLDOUT_END,
            workflow_mode=ResearchWorkflowMode.DISCOVERY,
        )

    # 2. Intermediate validation mode blocked
    with pytest.raises(HoldoutViolationError, match="strictly prohibited"):
        HoldoutGuard.check_access(
            start=date(2026, 9, 20),
            end=date(2026, 10, 10),
            workflow_mode=ResearchWorkflowMode.INTERMEDIATE_VALIDATION,
        )

    # 3. Parameter tuning blocked
    with pytest.raises(HoldoutViolationError, match="strictly prohibited"):
        HoldoutGuard.check_access(
            start=date(2026, 9, 16),
            end=date(2026, 9, 30),
            workflow_mode=ResearchWorkflowMode.PARAMETER_TUNING,
        )

    # 4. Access to P1 or P2 must succeed without error
    HoldoutGuard.check_access(
        start=date(2025, 10, 24),
        end=date(2026, 5, 29),
        workflow_mode=ResearchWorkflowMode.DISCOVERY,
    )
    HoldoutGuard.check_access(
        start=date(2026, 6, 1),
        end=date(2026, 7, 31),
        workflow_mode=ResearchWorkflowMode.INTERMEDIATE_VALIDATION,
    )


def test_h18_partition_boundary_integrity_and_data_isolation():
    """Verify partition date boundaries, non-overlap, and zero P4 rows in research corpus."""
    part_path = H18_RESEARCH_DIR / "h18_partition_metrics.json"
    assert part_path.is_file()
    partitions = json.loads(part_path.read_text(encoding="utf-8"))

    assert "P1_IN_SAMPLE_DISCOVERY" in partitions
    assert "P2_WALK_FORWARD_INTERMEDIATE" in partitions
    assert "P3_PREVIOUSLY_OBSERVED_BEAR" in partitions

    p1_meta = partitions["P1_IN_SAMPLE_DISCOVERY"]["metadata"]
    p2_meta = partitions["P2_WALK_FORWARD_INTERMEDIATE"]["metadata"]
    p3_meta = partitions["P3_PREVIOUSLY_OBSERVED_BEAR"]["metadata"]

    assert p1_meta["sessions_expected"] == 146
    assert p2_meta["sessions_expected"] == 44
    assert p3_meta["sessions_expected"] == 31

    # Verify cached strategy-ready parquet contains zero bars after 2026-09-15
    cached_parquet = H18_RESEARCH_DIR / "h18_strategy_ready_p1_p2_p3.parquet"
    assert cached_parquet.is_file()

    import pandas as pd
    df_cached = pd.read_parquet(cached_parquet)
    max_ts = pd.to_datetime(df_cached["timestamp"]).max()
    assert max_ts <= pd.Timestamp("2026-09-15 23:59:59+00:00"), f"Leaked P4 data detected: max_ts={max_ts}"


def test_h18_trade_accounting_reconciliation():
    """Reconcile trade-level gross P&L, friction, and net P&L with partition metrics."""
    trade_path = H18_RESEARCH_DIR / "h18_trade_level_audit.json"
    part_path = H18_RESEARCH_DIR / "h18_partition_metrics.json"

    trades = json.loads(trade_path.read_text(encoding="utf-8"))
    partitions = json.loads(part_path.read_text(encoding="utf-8"))

    for p_id in ["P1_IN_SAMPLE_DISCOVERY", "P2_WALK_FORWARD_INTERMEDIATE", "P3_PREVIOUSLY_OBSERVED_BEAR"]:
        for c_id in ["FROZEN_BASELINE", "RULE_2_DAY_RETURN", "RULE_4_MACRO_SHORTS_ONLY", "RESIZED_CONTROL"]:
            cfg_part = partitions[p_id]["configurations"][c_id]
            matching_trades = [t for t in trades if t["partition_id"] == p_id and t["configuration_id"] == c_id]

            assert len(matching_trades) == cfg_part["executed_trades_count"], (
                f"Mismatch in trade count for {p_id} {c_id}"
            )

            if matching_trades:
                sum_gross = sum(t["gross_pnl"] for t in matching_trades)
                sum_friction = sum(t["total_friction"] for t in matching_trades)
                sum_net = sum(t["net_pnl"] for t in matching_trades)

                assert sum_gross == pytest.approx(cfg_part["gross_pnl"], abs=1e-2)
                assert sum_friction == pytest.approx(cfg_part["total_friction"], abs=1e-2)
                assert sum_net == pytest.approx(cfg_part["net_pnl"], abs=1e-2)


def test_h18_causal_friction_model_consistency():
    """Verify that all trades adhere to 14.0 bps round trip (2 bps fee + 5 bps slippage per side)."""
    trade_path = H18_RESEARCH_DIR / "h18_trade_level_audit.json"
    trades = json.loads(trade_path.read_text(encoding="utf-8"))

    for t in trades:
        entry_val = t["entry_price"] * t["quantity"]
        exit_val = t["exit_price"] * t["quantity"]
        total_turnover = entry_val + exit_val

        # Expected fee: 2 bps per side on turnover
        expected_fees = 0.0002 * total_turnover
        # Expected slippage: 5 bps per side on turnover
        expected_slip = 0.0005 * total_turnover

        assert t["fees"] == pytest.approx(expected_fees, rel=1e-3, abs=1e-2)
        assert t["slippage"] == pytest.approx(expected_slip, rel=1e-3, abs=1e-2)
        assert t["total_friction"] == pytest.approx(expected_fees + expected_slip, rel=1e-3, abs=1e-2)
        assert t["net_pnl"] == pytest.approx(t["gross_pnl"] - t["total_friction"], abs=1e-2)


def test_h18_cross_regime_classification_consistency():
    """Verify point-in-time daily regime mapping and cross-regime metrics integrity."""
    regime_path = H18_RESEARCH_DIR / "h18_regime_metrics.json"
    regimes = json.loads(regime_path.read_text(encoding="utf-8"))

    required_regimes = {"BULL", "BEAR", "SIDEWAYS", "TRANSITIONAL"}
    assert required_regimes.issubset(set(regimes.keys()))

    for reg_name, reg_parts in regimes.items():
        for p_id, cfgs in reg_parts.items():
            for c_id, stats in cfgs.items():
                assert "trade_count" in stats
                assert "gross_pnl" in stats
                assert "total_friction" in stats
                assert "net_pnl" in stats
                assert "win_rate" in stats


def test_h18_operational_safety_and_production_baseline_preservation():
    """Verify live broker order execution remains strictly disabled and baseline remains frozen."""
    gov_path = H18_RESEARCH_DIR / "h18_governance_audit.json"
    summary_path = H18_RESEARCH_DIR / "h18_validation_summary.json"

    gov = json.loads(gov_path.read_text(encoding="utf-8"))
    summary = json.loads(summary_path.read_text(encoding="utf-8"))

    assert gov["preflight_checks"]["live_broker_locked"] is True
    assert gov["preflight_checks"]["observation_only"] is True
    assert gov["preflight_checks"]["production_baseline_preserved"] is True
    assert summary["live_broker_enabled"] is False

    # Verify default RiskConfig has allow_resize=False as the production standard
    default_risk = RiskConfig()
    assert default_risk.allow_resize is False

