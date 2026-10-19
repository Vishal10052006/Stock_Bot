"""Unit and regression tests for candidate runner output namespace support (Phase 11.2A).

Verifies safe output namespace configuration, validation rules, directory containment,
fail-closed collision checks, baseline preservation, and early execution boundaries
without invoking the backtest engine, loading parquet data, or running simulations.
"""

from __future__ import annotations

from pathlib import Path
import pytest

from backtesting.metrics import BacktestMetrics
from scripts.trading.run_resized_candidate_backtest import (
    CandidateOutputPaths,
    DEFAULT_DATA_DIR,
    FROZEN_BASELINE_FILENAMES,
    build_candidate_performance_dict,
    compute_drawdown_pct,
    resolve_candidate_output_paths,
    validate_output_suffix,
    verify_output_paths_unoccupied,
)


def test_no_suffix_preserves_default_output_names(tmp_path: Path):
    """Test 1: Omitting output suffix preserves established default filenames."""
    paths = resolve_candidate_output_paths(suffix=None, base_dir=tmp_path)
    assert paths.report_json.name == "baseline_trend_v1_resized_development_run_report.json"
    assert paths.audit_md.name == "baseline_trend_v1_resized_development_audit.md"
    assert paths.comparison_md.name == "phase11_2a_resizing_comparison.md"
    assert paths.report_json.parent == tmp_path
    assert paths.audit_md.parent == tmp_path
    assert paths.comparison_md.parent == tmp_path


def test_valid_suffix_generates_consistent_names(tmp_path: Path):
    """Test 2: A valid suffix generates unique, consistent names for every output artifact."""
    suffix = "run_20261016_v2"
    paths = resolve_candidate_output_paths(suffix=suffix, base_dir=tmp_path)
    assert paths.report_json.name == f"baseline_trend_v1_resized_development_run_report_{suffix}.json"
    assert paths.audit_md.name == f"baseline_trend_v1_resized_development_audit_{suffix}.md"
    assert paths.comparison_md.name == f"phase11_2a_resizing_comparison_{suffix}.md"
    # Verify all outputs share the exact same namespace
    assert suffix in paths.report_json.name
    assert suffix in paths.audit_md.name
    assert suffix in paths.comparison_md.name


def test_existing_target_report_causes_fail_closed_abort(tmp_path: Path):
    """Test 3: Existing primary target report file triggers fail-closed FileExistsError."""
    paths = resolve_candidate_output_paths(suffix="run_col", base_dir=tmp_path)
    # Simulate existing primary JSON report
    paths.report_json.write_text("{}", encoding="utf-8")

    with pytest.raises(FileExistsError) as exc_info:
        verify_output_paths_unoccupied(paths)
    assert "Fail-closed collision" in str(exc_info.value)
    assert str(paths.report_json) in str(exc_info.value)


def test_secondary_output_collision_causes_abort(tmp_path: Path):
    """Test 4: Collision in secondary outputs (audit MD or comparison MD) causes immediate abort."""
    paths = resolve_candidate_output_paths(suffix="run_sec", base_dir=tmp_path)

    # Collision in audit MD alone
    paths.audit_md.write_text("# Existing Audit", encoding="utf-8")
    with pytest.raises(FileExistsError) as exc_info:
        verify_output_paths_unoccupied(paths)
    assert "Fail-closed collision" in str(exc_info.value)
    assert str(paths.audit_md) in str(exc_info.value)

    # Remove audit MD, create comparison MD collision
    paths.audit_md.unlink()
    paths.comparison_md.write_text("# Existing Comparison", encoding="utf-8")
    with pytest.raises(FileExistsError) as exc_info2:
        verify_output_paths_unoccupied(paths)
    assert "Fail-closed collision" in str(exc_info2.value)
    assert str(paths.comparison_md) in str(exc_info2.value)


@pytest.mark.parametrize(
    "invalid_suffix, expected_err",
    [
        ("", "cannot be empty"),
        ("../escape", "Path traversal"),
        ("subdir/test", "Path traversal"),
        ("..\\win_escape", "Path traversal"),
        ("/abs/path", "Path traversal"),
        ("suffix with spaces", "Invalid output suffix"),
        ("suffix$special", "Invalid output suffix"),
        ("suffix;rm", "Invalid output suffix"),
        ("a" * 65, "exceeds maximum length"),
    ],
)
def test_invalid_suffixes_rejected(invalid_suffix: str, expected_err: str):
    """Test 5: Traversal, path separators, absolute paths, empty values, and non-alphanumerics rejected."""
    with pytest.raises(ValueError) as exc_info:
        validate_output_suffix(invalid_suffix)
    assert expected_err in str(exc_info.value)


def test_all_resolved_outputs_remain_in_designated_directory(tmp_path: Path):
    """Test 6: All resolved paths strictly remain inside designated root directory."""
    paths = resolve_candidate_output_paths(suffix="valid_test_123", base_dir=tmp_path)
    assert paths.report_json.parent.resolve() == tmp_path.resolve()
    assert paths.audit_md.parent.resolve() == tmp_path.resolve()
    assert paths.comparison_md.parent.resolve() == tmp_path.resolve()


def test_frozen_baseline_paths_cannot_be_selected(tmp_path: Path):
    """Test 7: Frozen baseline filenames cannot be selected or overwritten."""
    for baseline_name in FROZEN_BASELINE_FILENAMES:
        # None of the generated paths should match baseline names
        paths = resolve_candidate_output_paths(suffix="test", base_dir=tmp_path)
        assert paths.report_json.name != baseline_name
        assert paths.audit_md.name != baseline_name
        assert paths.comparison_md.name != baseline_name


def test_path_checks_before_dataset_loading(monkeypatch, tmp_path: Path):
    """Test 8: Preflight collision check aborts before attempting dataset read or engine run."""
    from scripts.trading.run_resized_candidate_backtest import main

    # Create dummy colliding file
    colliding_file = tmp_path / "baseline_trend_v1_resized_development_run_report_collision_test.json"
    colliding_file.write_text("{}", encoding="utf-8")

    # Monkeypatch DEFAULT_DATA_DIR to tmp_path
    monkeypatch.setattr(
        "scripts.trading.run_resized_candidate_backtest.DEFAULT_DATA_DIR",
        tmp_path,
    )

    # If pd.read_parquet is called, fail the test
    def fail_on_read(*args, **kwargs):
        pytest.fail("pd.read_parquet was called before collision check aborted!")

    monkeypatch.setattr("pandas.read_parquet", fail_on_read)

    with pytest.raises(FileExistsError) as exc_info:
        main(["--output-suffix", "collision_test"])
    assert "Fail-closed collision" in str(exc_info.value)


def test_all_output_paths_use_same_namespace(tmp_path: Path):
    """Test 9: JSON report, audit MD, and comparison scorecard share identical suffix."""
    suffix = "namespace_consistency_check"
    paths = resolve_candidate_output_paths(suffix=suffix, base_dir=tmp_path)
    expected_suffixes = [
        f"_{suffix}.json",
        f"_{suffix}.md",
        f"_{suffix}.md",
    ]
    assert paths.report_json.name.endswith(expected_suffixes[0])
    assert paths.audit_md.name.endswith(expected_suffixes[1])
    assert paths.comparison_md.name.endswith(expected_suffixes[2])


def test_mocked_report_assembly_uses_repaired_backtest_metrics():
    """Verify report assembly correctly handles BacktestMetrics without maximum_drawdown_pct attribute."""
    mock_metrics = BacktestMetrics(
        trade_count=50,
        winning_trades=25,
        losing_trades=25,
        gross_pnl=500.0,
        net_pnl=-1200.0,
        total_fees=800.0,
        total_slippage=900.0,
        win_rate=0.50,
        average_win=100.0,
        average_loss=-100.0,
        profit_factor=1.0,
        expectancy=-24.0,
        maximum_drawdown=8500.0,
        sharpe_ratio=-0.1,
        sortino_ratio=-0.15,
        exposure_minutes=2400.0,
        turnover=500000.0,
    )

    perf = build_candidate_performance_dict(
        metrics=mock_metrics,
        starting_equity=100_000.0,
        completed_trades=50,
    )

    assert "maximum_drawdown_pct" in perf
    assert perf["maximum_drawdown_pct"] == pytest.approx(8.5)
    assert perf["win_rate_pct"] == pytest.approx(50.0)
    assert perf["net_pnl"] == -1200.0
    assert perf["profit_factor"] == 1.0


def test_candidate_audit_setup_uses_valid_in_scope_candidate_risk():
    """Verify scripts/trading/run_resized_candidate_backtest.py references valid in-scope risk config.

    Catches undefined or incorrectly scoped risk configurations in the audit setup block
    (e.g., NameError on 'risk_config' vs 'candidate_risk').
    """
    import ast
    from backtesting.engine import BacktestResult
    from trading.risk.aggregate_audit import audit_aggregate_portfolio_invariants
    from trading.risk.engine import make_resized_candidate_risk_config

    script_path = Path(__file__).resolve().parent.parent.parent / "scripts" / "trading" / "run_resized_candidate_backtest.py"
    source = script_path.read_text(encoding="utf-8")
    tree = ast.parse(source)

    # 1. AST check: verify 'risk_config' is not referenced as a free variable / Name node anywhere
    name_nodes = [node.id for node in ast.walk(tree) if isinstance(node, ast.Name)]
    assert "risk_config" not in name_nodes, (
        "Found undefined reference to 'risk_config' in candidate backtest runner. "
        "Candidate runner must use in-scope 'candidate_risk'."
    )

    # 2. Locate audit_aggregate_portfolio_invariants call in AST and check risk_per_trade keyword
    call_nodes = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and (
            (isinstance(node.func, ast.Name) and node.func.id == "audit_aggregate_portfolio_invariants")
            or (isinstance(node.func, ast.Attribute) and node.func.attr == "audit_aggregate_portfolio_invariants")
        )
    ]
    assert len(call_nodes) == 1, f"Expected exactly 1 audit_aggregate_portfolio_invariants call, found {len(call_nodes)}"
    audit_call = call_nodes[0]
    risk_keywords = [kw for kw in audit_call.keywords if kw.arg == "risk_per_trade"]
    assert len(risk_keywords) == 1, "Expected risk_per_trade keyword in audit call"
    kw_value = risk_keywords[0].value
    assert isinstance(kw_value, ast.Attribute), "risk_per_trade value must be an attribute lookup"
    assert isinstance(kw_value.value, ast.Name) and kw_value.value.id == "candidate_risk", (
        f"risk_per_trade must be accessed from 'candidate_risk', got '{ast.unparse(kw_value)}'"
    )
    assert kw_value.attr == "risk_per_trade"

    # 3. Functional check: invoke audit_aggregate_portfolio_invariants with candidate_risk.risk_per_trade
    candidate_risk = make_resized_candidate_risk_config()
    mock_result = BacktestResult(
        steps=[],
        outcomes=[],
        cancellations=[],
    )
    audit_res = audit_aggregate_portfolio_invariants(
        mock_result,
        max_gross_exposure_limit=75000.0,
        max_open_positions_limit=3,
        max_trades_per_day_limit=5,
        risk_per_trade=candidate_risk.risk_per_trade,
    )
    assert audit_res.passed is True
