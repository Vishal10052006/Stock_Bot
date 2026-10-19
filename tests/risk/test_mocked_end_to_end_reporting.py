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


def test_deterministic_mocked_audit_and_artifact_generation(
    tmp_path: Path,
    mock_candidate_metrics: BacktestMetrics,
    mock_baseline_report: dict[str, object],
):
    """Test 2: Complete reporting pipeline with mocked backtest result, invariant audit, and artifact generation."""
    from backtesting.engine import BacktestResult
    from scripts.trading.run_resized_candidate_backtest import (
        CandidateOutputPaths,
        render_candidate_audit_markdown,
        render_candidate_comparison_markdown,
        write_candidate_reporting_artifacts,
    )
    from trading.risk.aggregate_audit import audit_aggregate_portfolio_invariants
    from trading.risk.engine import make_resized_candidate_risk_config

    candidate_risk = make_resized_candidate_risk_config()
    output_paths = CandidateOutputPaths(
        report_json=tmp_path / "candidate_report.json",
        audit_md=tmp_path / "candidate_audit.md",
        comparison_md=tmp_path / "candidate_comparison.md",
    )

    mock_result = BacktestResult(
        steps=[],
        outcomes=[],
        cancellations=[],
    )

    # 1. Audit execution using in-scope candidate_risk.risk_per_trade
    aggregate_audit = audit_aggregate_portfolio_invariants(
        mock_result,
        max_gross_exposure_limit=75000.0,
        max_open_positions_limit=3,
        max_trades_per_day_limit=5,
        risk_per_trade=candidate_risk.risk_per_trade,
    )
    assert aggregate_audit.passed is True

    # 2. Performance metrics assembly
    starting_equity = 100_000.0
    completed_trades = 180
    cand_perf = build_candidate_performance_dict(
        metrics=mock_candidate_metrics,
        starting_equity=starting_equity,
        completed_trades=completed_trades,
    )
    cand_max_dd_pct = float(cand_perf["maximum_drawdown_pct"])
    cand_win_rate_pct = float(cand_perf["win_rate_pct"])

    # 3. Baseline comparison
    base_metrics = mock_baseline_report["performance_metrics"]  # type: ignore
    base_decisions = mock_baseline_report["decision_and_risk_counts"]  # type: ignore
    base_gross_rejections = base_decisions["risk_rejection_reasons"].get("Maximum gross exposure would be exceeded.", 0)  # type: ignore
    cand_gross_rejections = 8500
    rejection_reduction_count = base_gross_rejections - cand_gross_rejections
    rejection_reduction_pct = (rejection_reduction_count / base_gross_rejections * 100.0)

    c1_passed = mock_candidate_metrics.net_pnl > float(base_metrics["net_pnl"])
    c2_passed = mock_candidate_metrics.profit_factor > float(base_metrics["profit_factor"])
    c3_passed = mock_candidate_metrics.maximum_drawdown <= 15000.0 and cand_max_dd_pct <= 15.0
    c4_passed = rejection_reduction_count > 0 and rejection_reduction_pct > 10.0
    c5_passed = (
        aggregate_audit.gross_exposure_violations == 0
        and aggregate_audit.single_order_exposure_violations == 0
        and aggregate_audit.position_count_violations == 0
        and aggregate_audit.daily_trade_violations == 0
    )
    c6_passed = aggregate_audit.stop_risk_violations == 0

    total_c5_violations = (
        aggregate_audit.gross_exposure_violations
        + aggregate_audit.single_order_exposure_violations
        + aggregate_audit.position_count_violations
        + aggregate_audit.daily_trade_violations
    )
    total_c6_violations = aggregate_audit.stop_risk_violations

    all_criteria_met = all([c1_passed, c2_passed, c3_passed, c4_passed, c5_passed, c6_passed])
    verdict = (
        "CANDIDATE PASSES PRE-REGISTERED DEVELOPMENT CRITERIA"
        if all_criteria_met
        else "CANDIDATE FAILS PRE-REGISTERED DEVELOPMENT CRITERIA"
    )

    report_payload = {
        "schema_version": "1.0",
        "task_id": "PHASE_11_2A_RESIZED_CANDIDATE_BACKTEST",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "execution_status": "COMPLETED",
        "verdict": verdict,
        "performance_metrics": cand_perf,
        "acceptance_criteria_evaluation": {
            "criterion_1_net_pnl_improved": {"passed": c1_passed},
            "criterion_2_profit_factor_improved": {"passed": c2_passed},
            "criterion_3_drawdown_bounded": {"passed": c3_passed},
            "criterion_4_rejection_reduction": {"passed": c4_passed},
            "criterion_5_gross_exposure_invariants": {
                "passed": c5_passed,
                "violations_count": total_c5_violations,
            },
            "criterion_6_stop_risk_invariants": {
                "passed": c6_passed,
                "violations_count": total_c6_violations,
            },
        },
    }

    audit_md = render_candidate_audit_markdown(
        report=report_payload,
        verdict=verdict,
        strategy_id="STRAT-v1.1-RESIZED-CANDIDATE",
        strategy_version="1.1",
        risk_version=candidate_risk.risk_version,
        output_suffix="test_run",
        total_steps=5000,
        authorized_count=160,
        base_orders_executed=int(base_decisions["orders_executed"]),
        completed_trades=completed_trades,
        base_completed_trades=int(base_decisions["completed_trades"]),
        resized_decisions_count=55,
        unresized_approved_count=105,
        cand_gross_rejections=cand_gross_rejections,
        base_gross_rejections=base_gross_rejections,
        rejection_reduction_pct=rejection_reduction_pct,
        gross_exposure_violations=aggregate_audit.gross_exposure_violations,
        single_order_exposure_violations=aggregate_audit.single_order_exposure_violations,
        position_count_violations=aggregate_audit.position_count_violations,
        daily_trade_violations=aggregate_audit.daily_trade_violations,
        stop_risk_violations=aggregate_audit.stop_risk_violations,
        quantity_expansion_violations=0,
        resizing_audit_records=[],
    )

    comparison_md = render_candidate_comparison_markdown(
        output_suffix="test_run",
        verdict=verdict,
        base_metrics=base_metrics,
        cand_perf=cand_perf,
        base_decisions=base_decisions,
        cand_max_dd_pct=cand_max_dd_pct,
        cand_win_rate_pct=cand_win_rate_pct,
        completed_trades=completed_trades,
        authorized_count=160,
        cand_gross_rejections=cand_gross_rejections,
        base_gross_rejections=base_gross_rejections,
        rejection_reduction_pct=rejection_reduction_pct,
        rejection_reduction_count=rejection_reduction_count,
        c1_passed=c1_passed,
        c2_passed=c2_passed,
        c3_passed=c3_passed,
        c4_passed=c4_passed,
        c5_passed=c5_passed,
        c6_passed=c6_passed,
        total_c5_violations=total_c5_violations,
        total_c6_violations=total_c6_violations,
    )

    # 4. Write all 3 artifacts via fail-safe transaction writer
    write_candidate_reporting_artifacts(
        output_paths=output_paths,
        report=report_payload,
        audit_md=audit_md,
        comparison_md=comparison_md,
    )

    # 5. Verify all 3 files exist and are valid
    assert output_paths.report_json.exists()
    assert output_paths.audit_md.exists()
    assert output_paths.comparison_md.exists()

    saved_report = json.loads(output_paths.report_json.read_text(encoding="utf-8"))
    assert saved_report["verdict"] == "CANDIDATE PASSES PRE-REGISTERED DEVELOPMENT CRITERIA"
    assert saved_report["acceptance_criteria_evaluation"]["criterion_5_gross_exposure_invariants"]["violations_count"] == 0

    saved_audit = output_paths.audit_md.read_text(encoding="utf-8")
    assert "Aggregate Gross Exposure Violations (> ₹75,000): 0" in saved_audit
    assert "Max Open Position Violations (> 3): 0" in saved_audit

    saved_comparison = output_paths.comparison_md.read_text(encoding="utf-8")
    assert "PASS" in saved_comparison
    assert "CANDIDATE PASSES PRE-REGISTERED DEVELOPMENT CRITERIA" in saved_comparison


def test_failed_aggregate_audit_marks_verdict_fail_and_reports_violations(
    tmp_path: Path,
    mock_candidate_metrics: BacktestMetrics,
    mock_baseline_report: dict[str, object],
):
    """Test 3: Failed aggregate audits produce FAIL verdict and clear violation counts without misleading success."""
    from scripts.trading.run_resized_candidate_backtest import (
        CandidateOutputPaths,
        render_candidate_audit_markdown,
        render_candidate_comparison_markdown,
        write_candidate_reporting_artifacts,
    )

    output_paths = CandidateOutputPaths(
        report_json=tmp_path / "failed_candidate_report.json",
        audit_md=tmp_path / "failed_candidate_audit.md",
        comparison_md=tmp_path / "failed_candidate_comparison.md",
    )

    base_metrics = mock_baseline_report["performance_metrics"]  # type: ignore
    base_decisions = mock_baseline_report["decision_and_risk_counts"]  # type: ignore

    cand_perf = build_candidate_performance_dict(
        metrics=mock_candidate_metrics,
        starting_equity=100_000.0,
        completed_trades=180,
    )

    # Simulate invariant violations: 2 gross exposure violations, 1 position count violation
    gross_exposure_violations = 2
    single_order_exposure_violations = 0
    position_count_violations = 1
    daily_trade_violations = 0
    stop_risk_violations = 0
    quantity_expansion_violations = 0

    c5_passed = (
        gross_exposure_violations == 0
        and single_order_exposure_violations == 0
        and position_count_violations == 0
        and daily_trade_violations == 0
    )
    assert c5_passed is False

    total_c5_violations = (
        gross_exposure_violations
        + single_order_exposure_violations
        + position_count_violations
        + daily_trade_violations
    )
    assert total_c5_violations == 3

    all_criteria_met = False
    verdict = (
        "CANDIDATE PASSES PRE-REGISTERED DEVELOPMENT CRITERIA"
        if all_criteria_met
        else "CANDIDATE FAILS PRE-REGISTERED DEVELOPMENT CRITERIA"
    )

    report_payload = {
        "execution_status": "COMPLETED",
        "verdict": verdict,
        "acceptance_criteria_evaluation": {
            "criterion_5_gross_exposure_invariants": {
                "passed": False,
                "violations_count": total_c5_violations,
                "aggregate_gross_exposure_violations": gross_exposure_violations,
                "position_count_violations": position_count_violations,
            },
        },
    }

    audit_md = render_candidate_audit_markdown(
        report=report_payload,
        verdict=verdict,
        strategy_id="STRAT-v1.1",
        strategy_version="1.1",
        risk_version="RISK-v1.1",
        output_suffix="failed_run",
        total_steps=1000,
        authorized_count=100,
        base_orders_executed=123,
        completed_trades=180,
        base_completed_trades=146,
        resized_decisions_count=20,
        unresized_approved_count=80,
        cand_gross_rejections=1000,
        base_gross_rejections=12963,
        rejection_reduction_pct=92.28,
        gross_exposure_violations=gross_exposure_violations,
        single_order_exposure_violations=single_order_exposure_violations,
        position_count_violations=position_count_violations,
        daily_trade_violations=daily_trade_violations,
        stop_risk_violations=stop_risk_violations,
        quantity_expansion_violations=quantity_expansion_violations,
        resizing_audit_records=[],
    )

    comparison_md = render_candidate_comparison_markdown(
        output_suffix="failed_run",
        verdict=verdict,
        base_metrics=base_metrics,
        cand_perf=cand_perf,
        base_decisions=base_decisions,
        cand_max_dd_pct=11.2,
        cand_win_rate_pct=47.2,
        completed_trades=180,
        authorized_count=100,
        cand_gross_rejections=1000,
        base_gross_rejections=12963,
        rejection_reduction_pct=92.28,
        rejection_reduction_count=11963,
        c1_passed=True,
        c2_passed=True,
        c3_passed=True,
        c4_passed=True,
        c5_passed=False,
        c6_passed=True,
        total_c5_violations=total_c5_violations,
        total_c6_violations=0,
    )

    write_candidate_reporting_artifacts(
        output_paths=output_paths,
        report=report_payload,
        audit_md=audit_md,
        comparison_md=comparison_md,
    )

    # Check that output artifacts explicitly declare FAIL and 3 violations
    saved_report = json.loads(output_paths.report_json.read_text(encoding="utf-8"))
    assert saved_report["verdict"] == "CANDIDATE FAILS PRE-REGISTERED DEVELOPMENT CRITERIA"
    assert saved_report["acceptance_criteria_evaluation"]["criterion_5_gross_exposure_invariants"]["violations_count"] == 3

    saved_comparison = output_paths.comparison_md.read_text(encoding="utf-8")
    assert "CANDIDATE FAILS PRE-REGISTERED DEVELOPMENT CRITERIA" in saved_comparison
    assert "5. **Zero Gross Exposure & Portfolio Invariant Violations:** FAIL (3 violations)" in saved_comparison

    saved_audit = output_paths.audit_md.read_text(encoding="utf-8")
    assert "Aggregate Gross Exposure Violations (> ₹75,000): 2" in saved_audit
    assert "Max Open Position Violations (> 3): 1" in saved_audit


def test_artifact_writing_exception_cleans_up_partial_files(tmp_path: Path):
    """Test 4: Exceptions during artifact writing clean up partially written files without leaving corrupted artifacts."""
    from scripts.trading.run_resized_candidate_backtest import (
        CandidateOutputPaths,
        write_candidate_reporting_artifacts,
    )

    output_paths = CandidateOutputPaths(
        report_json=tmp_path / "test_partial_report.json",
        audit_md=tmp_path / "test_partial_audit.md",
        comparison_md=tmp_path / "test_partial_comparison.md",
    )

    report = {"status": "TEST"}
    audit_md = "# Audit"
    comparison_md = "# Comparison"

    # Make comparison_md unwritable by creating a directory at its target path
    output_paths.comparison_md.mkdir()

    with pytest.raises(RuntimeError) as exc_info:
        write_candidate_reporting_artifacts(
            output_paths=output_paths,
            report=report,
            audit_md=audit_md,
            comparison_md=comparison_md,
        )

    assert "Failed writing candidate artifacts" in str(exc_info.value)

    # Verify that report_json and audit_md were cleaned up and do NOT exist
    assert not output_paths.report_json.exists(), "report_json must be cleaned up on failure"
    assert not output_paths.audit_md.exists(), "audit_md must be cleaned up on failure"


def test_reporting_handles_missing_or_sparse_baseline_fields(
    tmp_path: Path,
    mock_candidate_metrics: BacktestMetrics,
):
    """Test 5: Missing or empty baseline metrics/decisions safely resolve without KeyError."""
    from scripts.trading.run_resized_candidate_backtest import (
        CandidateOutputPaths,
        render_candidate_audit_markdown,
        render_candidate_comparison_markdown,
        write_candidate_reporting_artifacts,
    )

    # Sparse baseline report with missing optional fields
    sparse_baseline_report = {
        "performance_metrics": {
            "net_pnl": -5000.0,
            "profit_factor": 0.8,
            "maximum_drawdown": 8000.0,
            "maximum_drawdown_pct": 8.0,
            "win_rate_pct": 50.0,
        },
        "decision_and_risk_counts": {
            "completed_trades": 50,
            "orders_executed": 45,
            # 'risk_approvals' and 'risk_rejection_reasons' omitted
        },
    }

    output_paths = CandidateOutputPaths(
        report_json=tmp_path / "sparse_report.json",
        audit_md=tmp_path / "sparse_audit.md",
        comparison_md=tmp_path / "sparse_comparison.md",
    )

    cand_perf = build_candidate_performance_dict(
        metrics=mock_candidate_metrics,
        starting_equity=100_000.0,
        completed_trades=100,
    )

    base_metrics = sparse_baseline_report["performance_metrics"]
    base_decisions = sparse_baseline_report["decision_and_risk_counts"]
    base_gross_rejections = base_decisions.get("risk_rejection_reasons", {}).get("Maximum gross exposure would be exceeded.", 0)
    assert base_gross_rejections == 0

    audit_md = render_candidate_audit_markdown(
        report={"generated_at_utc": "2026-10-17T00:00:00Z"},
        verdict="CANDIDATE PASSES PRE-REGISTERED DEVELOPMENT CRITERIA",
        strategy_id="STRAT-v1.1",
        strategy_version="1.1",
        risk_version="RISK-v1.1",
        output_suffix="sparse",
        total_steps=500,
        authorized_count=40,
        base_orders_executed=int(base_decisions.get("orders_executed", 0)),
        completed_trades=100,
        base_completed_trades=int(base_decisions.get("completed_trades", 0)),
        resized_decisions_count=10,
        unresized_approved_count=30,
        cand_gross_rejections=0,
        base_gross_rejections=base_gross_rejections,
        rejection_reduction_pct=0.0,
        gross_exposure_violations=0,
        single_order_exposure_violations=0,
        position_count_violations=0,
        daily_trade_violations=0,
        stop_risk_violations=0,
        quantity_expansion_violations=0,
        resizing_audit_records=[],
    )

    comparison_md = render_candidate_comparison_markdown(
        output_suffix="sparse",
        verdict="CANDIDATE PASSES PRE-REGISTERED DEVELOPMENT CRITERIA",
        base_metrics=base_metrics,
        cand_perf=cand_perf,
        base_decisions=base_decisions,
        cand_max_dd_pct=11.2,
        cand_win_rate_pct=47.2,
        completed_trades=100,
        authorized_count=40,
        cand_gross_rejections=0,
        base_gross_rejections=0,
        rejection_reduction_pct=0.0,
        rejection_reduction_count=0,
        c1_passed=True,
        c2_passed=True,
        c3_passed=True,
        c4_passed=False,
        c5_passed=True,
        c6_passed=True,
        total_c5_violations=0,
        total_c6_violations=0,
    )

    write_candidate_reporting_artifacts(
        output_paths=output_paths,
        report={"status": "OK"},
        audit_md=audit_md,
        comparison_md=comparison_md,
    )

    assert output_paths.report_json.exists()
    assert output_paths.audit_md.exists()
    assert output_paths.comparison_md.exists()
