"""Synthetic end-to-end report generation preflight test (Phase 11.2A Safeguard 7).

Exercises report JSON serialization, Markdown audit trail, comparison scorecard,
and criteria evaluation using mocked metrics and decision records WITHOUT invoking
the backtest simulation engine or reading full historical parquet data.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import json

import pytest

from backtesting.metrics import BacktestMetrics
from scripts.trading.run_resized_candidate_backtest import (
    build_candidate_performance_dict,
    compute_drawdown_pct,
)


@pytest.fixture
def mock_candidate_metrics() -> BacktestMetrics:
    return BacktestMetrics(
        trade_count=180,
        winning_trades=85,
        losing_trades=95,
        gross_pnl=1200.50,
        net_pnl=-7500.25,
        total_fees=3100.20,
        total_slippage=5600.55,
        win_rate=85 / 180,
        average_win=620.40,
        average_loss=-410.15,
        profit_factor=1.15,
        expectancy=-41.67,
        maximum_drawdown=11200.0,
        sharpe_ratio=-0.22,
        sortino_ratio=-0.31,
        exposure_minutes=5400.0,
        turnover=1850000.0,
    )


@pytest.fixture
def mock_baseline_report() -> dict[str, object]:
    return {
        "task_id": "BASELINE_DEVELOPMENT_BACKTEST",
        "performance_metrics": {
            "net_pnl": -10914.811131979983,
            "gross_pnl": -910.53,
            "profit_factor": 0.6591869962916916,
            "maximum_drawdown": 14624.06,
            "maximum_drawdown_pct": 14.62406,
            "trade_count": 146,
            "winning_trades": 65,
            "losing_trades": 81,
            "win_rate_pct": 44.52054794520548,
            "average_win": 542.11,
            "average_loss": -445.67,
            "expectancy": -74.76,
            "total_slippage": 7145.91,
            "total_fees": 2858.37,
            "turnover": 1429185.0,
        },
        "decision_and_risk_counts": {
            "orders_executed": 123,
            "completed_trades": 146,
            "risk_approvals": 123,
            "risk_rejection_reasons": {
                "Maximum gross exposure would be exceeded.": 12963,
                "Maximum open positions would be exceeded.": 1235,
            },
        },
    }


def test_mocked_end_to_end_report_assembly(
    mock_candidate_metrics: BacktestMetrics,
    mock_baseline_report: dict[str, object],
):
    """Test full pipeline of report dictionary assembly, serialization, and markdown formatting."""
    starting_equity = 100_000.0
    completed_trades = 180
    total_steps = 630719
    authorized_count = 160
    candidate_signals = 450
    risk_approvals = 160
    risk_rejections = 14000
    resized_decisions_count = 55
    unresized_approved_count = 105
    gross_exposure_violations = 0
    stop_risk_violations = 0
    quantity_expansion_violations = 0

    rejection_reasons = {
        "Maximum gross exposure would be exceeded.": 8500,
        "Maximum open positions would be exceeded.": 1100,
    }

    # 1. Performance metrics assembly
    cand_perf = build_candidate_performance_dict(
        metrics=mock_candidate_metrics,
        starting_equity=starting_equity,
        completed_trades=completed_trades,
    )
    cand_max_dd_pct = float(cand_perf["maximum_drawdown_pct"])
    cand_win_rate_pct = float(cand_perf["win_rate_pct"])

    # 2. Baseline comparison calculations
    base_metrics: dict[str, object] = mock_baseline_report["performance_metrics"]  # type: ignore
    base_decisions: dict[str, object] = mock_baseline_report["decision_and_risk_counts"]  # type: ignore
    base_gross_rejections = base_decisions["risk_rejection_reasons"].get("Maximum gross exposure would be exceeded.", 0)  # type: ignore
    cand_gross_rejections = rejection_reasons.get("Maximum gross exposure would be exceeded.", 0)
    rejection_reduction_count = base_gross_rejections - cand_gross_rejections
    rejection_reduction_pct = (rejection_reduction_count / base_gross_rejections * 100.0) if base_gross_rejections > 0 else 0.0

    # 3. Acceptance criteria evaluation
    c1_passed = mock_candidate_metrics.net_pnl > float(base_metrics["net_pnl"])
    c2_passed = mock_candidate_metrics.profit_factor > float(base_metrics["profit_factor"])
    c3_passed = mock_candidate_metrics.maximum_drawdown <= 15000.0 and cand_max_dd_pct <= 15.0
    c4_passed = rejection_reduction_count > 0 and rejection_reduction_pct > 10.0
    c5_passed = (gross_exposure_violations == 0)
    c6_passed = (stop_risk_violations == 0) and (quantity_expansion_violations == 0)

    all_criteria_met = all([c1_passed, c2_passed, c3_passed, c4_passed, c5_passed, c6_passed])
    verdict = (
        "CANDIDATE PASSES PRE-REGISTERED DEVELOPMENT CRITERIA"
        if all_criteria_met
        else "CANDIDATE FAILS PRE-REGISTERED DEVELOPMENT CRITERIA"
    )

    # 4. Final JSON report payload
    report = {
        "schema_version": "1.0",
        "task_id": "PHASE_11_2A_RESIZED_CANDIDATE_BACKTEST",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "execution_status": "COMPLETED",
        "execution_mode": "DETERMINISTIC_OFFLINE_SIMULATION",
        "verdict": verdict,
        "preflight_and_safety_audit": {
            "dataset_sha256": "26d668d125fdd7b76c706e231d506c825249067e8d1e4403dba20d9d7eb7a0f3",
            "expected_dataset_sha256": "26d668d125fdd7b76c706e231d506c825249067e8d1e4403dba20d9d7eb7a0f3",
            "baseline_risk_fingerprint": "9f79b7728d6e1341087b9fe99c9864b14a791902a8d137e2ae1fc355332c3797",
            "candidate_risk_fingerprint": "8ea3d54ef9cfbe54aa8c87772222e81d4704e1da07ff0157e3a2087c4da7f473",
            "kill_switch_active": True,
            "live_broker_execution_locked": True,
            "execution_parity": True,
        },
        "dataset_boundaries": {
            "period": "DEVELOPMENT_ONLY",
            "start_ist": "2025-10-15T09:15:00+05:30",
            "end_ist": "2026-06-30T15:30:00+05:30",
            "total_rows": total_steps,
            "symbols_count": 62,
            "symbols": ["RELIANCE", "TCS"],
            "validation_excluded": True,
            "oos_quarantine_excluded": True,
        },
        "candidate_configuration": {
            "strategy_id": "baseline_trend_v1_resized",
            "strategy_version": "STRAT-v1.1-RESIZED-CANDIDATE",
            "risk_version": "RISK-v1.1-RESIZED-CANDIDATE",
            "allow_resize": True,
            "starting_equity": starting_equity,
            "target_reward_risk": 1.50,
            "partial_exit_fraction": 0.50,
            "quantity_step": 1.0,
            "max_holding_minutes": 60.0,
            "slippage_bps": 5.0,
            "fee_bps": 2.0,
            "broker_execution_locked": True,
        },
        "performance_metrics": cand_perf,
        "decision_and_risk_counts": {
            "total_step_rows": total_steps,
            "candidate_signals_total": candidate_signals,
            "risk_evaluations_total": total_steps,
            "risk_approvals": risk_approvals,
            "risk_rejections": risk_rejections,
            "orders_executed": authorized_count,
            "completed_trades": completed_trades,
            "resized_approvals_count": resized_decisions_count,
            "unresized_approvals_count": unresized_approved_count,
            "risk_rejection_reasons": rejection_reasons,
        },
        "acceptance_criteria_evaluation": {
            "criterion_1_net_pnl_improved": {
                "passed": c1_passed,
                "candidate": mock_candidate_metrics.net_pnl,
                "baseline": base_metrics["net_pnl"],
            },
            "criterion_2_profit_factor_improved": {
                "passed": c2_passed,
                "candidate": mock_candidate_metrics.profit_factor,
                "baseline": base_metrics["profit_factor"],
            },
            "criterion_3_drawdown_bounded": {
                "passed": c3_passed,
                "candidate_max_dd": mock_candidate_metrics.maximum_drawdown,
                "candidate_max_dd_pct": cand_max_dd_pct,
                "limit_inr": 15000.0,
                "limit_pct": 15.0,
            },
            "criterion_4_rejection_reduction": {
                "passed": c4_passed,
                "candidate_gross_rejections": cand_gross_rejections,
                "baseline_gross_rejections": base_gross_rejections,
                "reduction_count": rejection_reduction_count,
                "reduction_pct": rejection_reduction_pct,
                "additional_approvals": risk_approvals - int(base_decisions["risk_approvals"]),
                "additional_orders": authorized_count - int(base_decisions["orders_executed"]),
            },
            "criterion_5_gross_exposure_invariants": {
                "passed": c5_passed,
                "violations_count": gross_exposure_violations,
            },
            "criterion_6_stop_risk_invariants": {
                "passed": c6_passed,
                "violations_count": stop_risk_violations + quantity_expansion_violations,
            },
        },
        "performance_timing": {
            "replay_duration_seconds": 120.5,
            "rows_per_second": total_steps / 120.5,
            "total_runtime_seconds": 122.0,
        },
    }

    # Verify JSON serialization without error
    serialized = json.dumps(report, indent=2)
    deserialized = json.loads(serialized)
    assert deserialized["execution_status"] == "COMPLETED"
    assert deserialized["performance_metrics"]["maximum_drawdown_pct"] == pytest.approx(11.2)
    assert deserialized["performance_metrics"]["win_rate_pct"] == pytest.approx((85 / 180) * 100.0)

    # 5. Audit markdown generation
    audit_md = f"""# Phase 11.2A Candidate Resizing Audit Trail
Generated: {report['generated_at_utc']}
Verdict: {verdict}

## 1. Summary of Execution
- Candidate Strategy: {report['candidate_configuration']['strategy_id']}
- Orders Executed: {authorized_count}
- Completed Trade Outcomes: {completed_trades}
- Resized Approvals: {resized_decisions_count}
- Gross Exposure Rejections: {cand_gross_rejections} (Baseline: {base_gross_rejections}, Reduction: {rejection_reduction_pct:.2f}%)
"""
    assert "Phase 11.2A Candidate Resizing Audit Trail" in audit_md

    # 6. Comparison markdown generation
    comparison_md = f"""# Phase 11.2A Development Run Comparison
| Metric | Frozen Baseline | Resized Candidate | Delta |
| :--- | :--- | :--- | :--- |
| **Net P&L (₹)** | ₹{base_metrics['net_pnl']:,.2f} | ₹{cand_perf['net_pnl']:,.2f} | ₹{float(cand_perf['net_pnl']) - float(base_metrics['net_pnl']):+,.2f} |
| **Max Drawdown (%)** | {float(base_metrics['maximum_drawdown_pct']):.2f}% | {cand_max_dd_pct:.2f}% | {cand_max_dd_pct - float(base_metrics['maximum_drawdown_pct']):+.2f}% |
| **Win Rate** | {float(base_metrics['win_rate_pct']):.2f}% | {cand_win_rate_pct:.2f}% | {cand_win_rate_pct - float(base_metrics['win_rate_pct']):+.2f}% |
"""
    assert "₹-7,500.25" in comparison_md
    assert "11.20%" in comparison_md
