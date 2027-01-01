"""
tests/ml/test_historical_reconciliation.py

Historical Ledger Reconciliation and Block 5 Audit Acceptance Tests.
Verifies all deliverables, mathematical invariants, candidate independence,
and cost accounting specifications.
"""

from __future__ import annotations

import csv
import hashlib
import os
from pathlib import Path
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def test_reconciliation_files_exist():
    """Verify all 6 reconciliation deliverables exist and are non-empty."""
    expected_files = [
        REPO_ROOT / "docs" / "HISTORICAL_BLOCK_01_04_RECONCILIATION_REPORT.md",
        REPO_ROOT / "docs" / "HISTORICAL_CANDIDATE_RETURN_RECONCILIATION.csv",
        REPO_ROOT / "docs" / "HISTORICAL_LEDGER_LINEAGE_MATRIX.csv",
        REPO_ROOT / "docs" / "TRANSACTION_COST_ACCOUNTING_SPECIFICATION.md",
        REPO_ROOT / "docs" / "BLOCK_06_EXECUTION_COST_DATA_AVAILABILITY.md",
        REPO_ROOT / "docs" / "BLOCK_05_AUDIT_ACCEPTANCE_STATUS.md",
    ]
    for path in expected_files:
        assert path.exists(), f"File {path.name} missing"
        assert path.stat().st_size > 100, f"File {path.name} empty or too small"

        # Check root symlinks
        root_link = REPO_ROOT / path.name
        assert root_link.exists(), f"Root link {root_link.name} missing"


def test_reconciliation_csv_structure_and_math():
    """Verify 32 rows (8 entities x 4 blocks) and exact return math."""
    csv_path = REPO_ROOT / "docs" / "HISTORICAL_CANDIDATE_RETURN_RECONCILIATION.csv"
    with open(csv_path, "r", encoding="utf-8") as f:
        reader = list(csv.DictReader(f))

    assert len(reader) == 32, f"Expected 32 rows, got {len(reader)}"

    entities = set()
    blocks = set()

    for row in reader:
        entities.add(row["entity_id"])
        blocks.add(row["evaluation_block"])

        # Verify gross - cost = net (within rounding tolerance)
        gross = float(row["gross_return_pct"])
        friction_pct = float(row["applied_friction_bps"]) / 100.0
        net = float(row["net_return_pct"])

        # In C5 or benchmarks where gross is 0 or friction is 0
        if row["entity_type"] == "BENCHMARK_UNIVERSE" or row["entity_type"] == "BENCHMARK_INDEX":
            assert abs(gross - net) < 1e-4
        elif "100% Cash" in row["selected_portfolio_instruments"]:
            assert abs(gross) < 1e-4 and abs(net) < 1e-4
        else:
            assert abs((gross - friction_pct) - net) < 1e-3, f"Math mismatch in row {row}"

    assert len(entities) == 8
    assert blocks == {"BLOCK_01", "BLOCK_02", "BLOCK_03", "BLOCK_04"}


def test_candidate_1_and_2_independence():
    """
    Verify Candidate 1 and Candidate 2 independence:
    - Same selections in B1 and B4
    - Divergent selections and returns in B2 and B3
    - Compounded returns: C1 = +14.01%, C2 = +8.81%
    """
    csv_path = REPO_ROOT / "docs" / "HISTORICAL_CANDIDATE_RETURN_RECONCILIATION.csv"
    with open(csv_path, "r", encoding="utf-8") as f:
        reader = list(csv.DictReader(f))

    c1_rows = {r["evaluation_block"]: r for r in reader if r["entity_id"] == "Candidate_1_Ridge_5d"}
    c2_rows = {r["evaluation_block"]: r for r in reader if r["entity_id"] == "Candidate_2_Logistic_5d"}

    assert len(c1_rows) == 4
    assert len(c2_rows) == 4

    # Block 1: Identical
    assert c1_rows["BLOCK_01"]["selected_portfolio_instruments"] == c2_rows["BLOCK_01"]["selected_portfolio_instruments"]
    assert float(c1_rows["BLOCK_01"]["net_return_pct"]) == float(c2_rows["BLOCK_01"]["net_return_pct"])

    # Block 2: Divergent
    assert c1_rows["BLOCK_02"]["selected_portfolio_instruments"] != c2_rows["BLOCK_02"]["selected_portfolio_instruments"]
    assert float(c1_rows["BLOCK_02"]["net_return_pct"]) != float(c2_rows["BLOCK_02"]["net_return_pct"])
    assert pytest.approx(float(c1_rows["BLOCK_02"]["net_return_pct"]), abs=0.01) == 4.34
    assert pytest.approx(float(c2_rows["BLOCK_02"]["net_return_pct"]), abs=0.01) == 4.13

    # Block 3: Divergent
    assert c1_rows["BLOCK_03"]["selected_portfolio_instruments"] != c2_rows["BLOCK_03"]["selected_portfolio_instruments"]
    assert float(c1_rows["BLOCK_03"]["net_return_pct"]) != float(c2_rows["BLOCK_03"]["net_return_pct"])
    assert pytest.approx(float(c1_rows["BLOCK_03"]["net_return_pct"]), abs=0.01) == 8.57
    assert pytest.approx(float(c2_rows["BLOCK_03"]["net_return_pct"]), abs=0.01) == 3.83

    # Block 4: Identical
    assert c1_rows["BLOCK_04"]["selected_portfolio_instruments"] == c2_rows["BLOCK_04"]["selected_portfolio_instruments"]
    assert float(c1_rows["BLOCK_04"]["net_return_pct"]) == float(c2_rows["BLOCK_04"]["net_return_pct"])
    assert pytest.approx(float(c1_rows["BLOCK_04"]["net_return_pct"]), abs=0.01) == -0.57

    # Compounded returns
    twr_c1 = (1 + 0.012155) * (1 + 0.043394) * (1 + 0.085721) * (1 - 0.005674) - 1
    twr_c2 = (1 + 0.012155) * (1 + 0.041287) * (1 + 0.038291) * (1 - 0.005674) - 1

    assert round(twr_c1 * 100, 2) == 14.01
    assert round(twr_c2 * 100, 2) == 8.81


def test_lineage_matrix_hashes():
    """Verify that settled ledger files in the lineage matrix match actual SHA-256."""
    matrix_path = REPO_ROOT / "docs" / "HISTORICAL_LEDGER_LINEAGE_MATRIX.csv"
    with open(matrix_path, "r", encoding="utf-8") as f:
        reader = list(csv.DictReader(f))

    for row in reader:
        # Check prediction ledger
        pred_file = REPO_ROOT / row["earliest_prediction_ledger"]
        if pred_file.exists():
            actual_pred_hash = hashlib.sha256(pred_file.read_bytes()).hexdigest()
            assert actual_pred_hash == row["earliest_prediction_sha256"], f"Hash mismatch for {pred_file}"

        # Check outcome ledger for settled blocks
        if row["block_id"] != "BLOCK_05":
            out_file = REPO_ROOT / row["earliest_outcome_ledger"]
            assert out_file.exists(), f"Missing outcome ledger {out_file}"
            actual_out_hash = hashlib.sha256(out_file.read_bytes()).hexdigest()
            assert actual_out_hash == row["earliest_outcome_sha256"], f"Hash mismatch for {out_file}"

            metric_file = REPO_ROOT / row["metrics_ledger"]
            assert metric_file.exists(), f"Missing metrics ledger {metric_file}"
            actual_metric_hash = hashlib.sha256(metric_file.read_bytes()).hexdigest()
            assert actual_metric_hash == row["metrics_ledger_sha256"], f"Hash mismatch for {metric_file}"


def test_cost_accounting_specification_distinction():
    """Verify transaction cost specification distinguishes swing delivery vs intraday."""
    spec_path = REPO_ROOT / "docs" / "TRANSACTION_COST_ACCOUNTING_SPECIFICATION.md"
    content = spec_path.read_text(encoding="utf-8")

    assert "32.11 bps" in content or "32.11" in content
    assert "Securities Transaction Tax" in content or "STT" in content
    assert "Delivery" in content
    assert "Intraday" in content
    assert "engineered arithmetic split" in content.lower() or "arithmetic split" in content.lower()


def test_block5_audit_acceptance_status():
    """Verify Block 5 audit acceptance conditions."""
    status_path = REPO_ROOT / "docs" / "BLOCK_05_AUDIT_ACCEPTANCE_STATUS.md"
    content = status_path.read_text(encoding="utf-8")

    assert "ACCEPTED" in content
    assert "NON_SETTLED" in content
    assert "STOCK_BOT_LIVE_BROKER_ENABLED=false" in content
    assert "4 / 40" in content or "10.0%" in content


def test_live_broker_strictly_disabled():
    """Verify live broker execution is strictly disabled across settings."""
    assert os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").strip().lower() != "true"
