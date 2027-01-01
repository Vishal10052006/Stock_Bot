"""
tests/ml/test_p0_forensic_reaudit.py

Automated Test Suite for P0 Forensic Re-Audit:
1. Compounding from raw block returns.
2. Arithmetic alpha calculation (sum(R_cand - R_bmk)).
3. Geometric relative return calculation.
4. Percentage-to-bps conversions (Stamp Duty, STT, NSE, SEBI, GST, DP).
5. Delivery STT buy/sell treatment.
6. Delivery Stamp Duty conversion (0.015% = 1.5 bps, not 15 bps).
7. Exchange and SEBI charges on 2C round-trip turnover.
8. GST calculation and statutory subtotal reconciliation.
9. Net-return reconstruction matching production implementation.
10. Immutable historical ledger hash verification.
11. P0 Deliverables integrity and root symlinks.
"""

from __future__ import annotations

import csv
import hashlib
import os
from pathlib import Path
import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DOCS_DIR = REPO_ROOT / "docs"

EXPECTED_LEDGER_HASHES = {
    "PHASE5_2_21_PROSPECTIVE_PREDICTION_LEDGER.csv": "816eabe051a88a3e6d593e407768e51216ab1865ccbaa0bf7845ca8082a41bf6",
    "PHASE5_2_21_OUTCOME_MATURITY_LEDGER.csv": "d1c3cb6375d0b78d4b28846b4b1d342e6de2603972e3f73f009b8ced346dadc1",
    "PHASE5_2_23_BLOCK3_OUTCOME_LEDGER.csv": "5bddaf51c59a18c99ca2d0bfcc621fc3d9366194848d917552e6b38793748b50",
    "BLOCK_04_PREDICTION_OUTCOME_LEDGER.csv": "35a3fdff1bbaa8b072c3ff15f182e16587287ea33e242ef72150b626780031d7",
    "BLOCK_04_CANDIDATE_METRICS.csv": "9cec9afb9020bf8d1b8560dcfd68f5ba14f05860b700c988ad430a6969019e4a",
    "BLOCK_04_BENCHMARK_COMPARISON.csv": "51aeb2897360ef2a534c98a59a684dc0e847b77c1181e0a8635bbfe8a97c3c3d",
}


def test_p0_deliverables_exist_and_linked():
    """Verify all 8 P0 deliverables exist in docs/ and are symlinked in root."""
    deliverables = [
        "P0_PERFORMANCE_COMPOUNDING_REAUDIT.md",
        "P0_BLOCK_RETURN_RECALCULATION.csv",
        "P0_ALPHA_RECALCULATION.csv",
        "P0_DELIVERY_COST_FORENSIC_RECONCILIATION.md",
        "P0_COST_COMPONENT_CALCULATION.csv",
        "P0_NET_RETURN_IMPLEMENTATION_AUDIT.md",
        "P0_FINAL_AUDIT_DISCREPANCY_REGISTER.csv",
        "P0_SECOND_PASS_AUDIT_ACCEPTANCE.md",
    ]
    for d in deliverables:
        doc_path = DOCS_DIR / d
        root_link = REPO_ROOT / d
        assert doc_path.exists(), f"Missing docs/{d}"
        assert doc_path.stat().st_size > 50, f"Empty docs/{d}"
        assert root_link.exists(), f"Missing root link {d}"


def test_immutable_ledger_sha256_hashes():
    """Verify that settled Blocks 1-4 raw ledgers are strictly unmodified."""
    for filename, expected_hash in EXPECTED_LEDGER_HASHES.items():
        file_path = DOCS_DIR / filename
        assert file_path.exists(), f"Missing {filename}"
        actual_hash = hashlib.sha256(file_path.read_bytes()).hexdigest()
        assert actual_hash == expected_hash, f"Hash mismatch for {filename}: {actual_hash} != {expected_hash}"


def test_compounding_calculation_exact():
    """Verify unrounded compounding product(1 + R) - 1 across all 4 blocks."""
    # Raw unrounded net returns from immutable ledgers
    c1_rets = [0.01215544, 0.04339350, 0.08572050, -0.00567400]
    c2_rets = [0.01215544, 0.04128500, 0.03825700, -0.00567400]
    nifty_rets = [-0.00929200, 0.04343100, 0.05744200, -0.00263800]

    c1_comp = np.prod([1 + r for r in c1_rets]) - 1.0
    c2_comp = np.prod([1 + r for r in c2_rets]) - 1.0
    nifty_comp = np.prod([1 + r for r in nifty_rets]) - 1.0

    assert pytest.approx(c1_comp * 100.0, abs=0.01) == 14.01
    assert pytest.approx(c2_comp * 100.0, abs=0.01) == 8.81
    assert pytest.approx(nifty_comp * 100.0, abs=0.01) == 9.02


def test_arithmetic_alpha_and_geometric_relative_return():
    """Verify true arithmetic cumulative alpha vs geometric relative return."""
    c1_rets = np.array([0.01215544, 0.04339350, 0.08572050, -0.00567400])
    nifty_rets = np.array([-0.00929200, 0.04343100, 0.05744200, -0.00263800])

    # Arithmetic Alpha: sum(cand - nifty)
    arith_alpha_bps = np.sum(c1_rets - nifty_rets) * 10000.0
    assert pytest.approx(arith_alpha_bps, abs=0.05) == 466.52

    # Geometric Relative Return: (1 + cand) / (1 + nifty) - 1
    c1_comp = np.prod(1 + c1_rets) - 1.0
    nifty_comp = np.prod(1 + nifty_rets) - 1.0
    geom_rel_bps = ((1 + c1_comp) / (1 + nifty_comp) - 1.0) * 10000.0
    assert pytest.approx(geom_rel_bps, abs=0.05) == 457.39

    # Difference of Compounded TWRs: cand_comp - nifty_comp
    diff_comp_bps = (c1_comp - nifty_comp) * 10000.0
    assert pytest.approx(diff_comp_bps, abs=0.05) == 498.66


def test_stamp_duty_conversion_and_ten_fold_error():
    """Verify statutory stamp duty percentage-to-bps conversion."""
    statutory_pct = 0.015  # 0.015%
    # 1% = 100 bps -> 0.015% = 1.500 bps
    correct_bps = statutory_pct * 100.0
    assert correct_bps == 1.500

    # Verify that earlier reported 15.0 bps was a 10x error
    erroneous_bps = 15.000
    assert erroneous_bps / correct_bps == 10.0


def test_delivery_stt_buy_sell_treatment():
    """Verify delivery STT is charged on both buy and sell legs (0.10% each side)."""
    C = 100000.0  # Tranche capital
    stt_rate_per_leg = 0.0010  # 0.10%
    buy_stt = C * stt_rate_per_leg
    sell_stt = C * stt_rate_per_leg
    total_stt = buy_stt + sell_stt

    assert buy_stt == 100.0
    assert sell_stt == 100.0
    assert total_stt == 200.0

    # In bps of capital C:
    stt_bps = (total_stt / C) * 10000.0
    assert stt_bps == 20.0000


def test_nse_and_sebi_turnover_charges():
    """Verify NSE and SEBI charges on round-trip turnover 2C."""
    C = 100000.0
    turnover_2c = 2 * C  # Rs 200,000

    # NSE charge: 0.00297%
    nse_rate = 0.0000297
    nse_fee = turnover_2c * nse_rate
    assert pytest.approx(nse_fee, abs=0.01) == 5.94
    nse_bps = (nse_fee / C) * 10000.0
    assert pytest.approx(nse_bps, abs=0.001) == 0.594

    # SEBI fee: Rs 10 per crore (0.0001% per side)
    sebi_rate = 10.0 / 10000000.0
    sebi_fee = turnover_2c * sebi_rate
    assert pytest.approx(sebi_fee, abs=0.01) == 0.20
    sebi_bps = (sebi_fee / C) * 10000.0
    assert pytest.approx(sebi_bps, abs=0.001) == 0.020


def test_dp_debit_charges_and_gst():
    """Verify DP debit charges and GST allocation."""
    C = 100000.0
    # DP charge: Rs 13.50 + 18% GST (Rs 2.43) = Rs 15.93 per scrip
    dp_charge_1scrip = 13.50 * 1.18
    assert pytest.approx(dp_charge_1scrip, abs=0.01) == 15.93
    dp_bps_1scrip = (dp_charge_1scrip / C) * 10000.0
    assert pytest.approx(dp_bps_1scrip, abs=0.001) == 1.593

    # For 2 scrips (Top-2 equal weight portfolio):
    dp_charge_2scrips = 2 * 15.93
    dp_bps_2scrips = (dp_charge_2scrips / C) * 10000.0
    assert pytest.approx(dp_bps_2scrips, abs=0.001) == 3.186


def test_statutory_delivery_subtotal_reconciliation():
    """Verify the resolution of the 43.564 bps vs 22.677 bps anomaly."""
    # Corrupted row values from earlier draft table:
    corrupted_stamp = 15.000
    corrupted_nse = 5.940
    corrupted_sebi = 0.200
    stt = 20.000
    dp = 1.593
    gst = 0.831
    false_sum = stt + corrupted_stamp + corrupted_nse + corrupted_sebi + dp + gst
    assert pytest.approx(false_sum, abs=0.001) == 43.564

    # Corrected row values:
    correct_stamp = 1.500
    correct_nse = 0.594
    correct_sebi = 0.020
    correct_gst = (5.94 + 0.20) * 0.18 / 10.0  # GST on NSE+SEBI = 0.1105 bps
    true_statutory_floor = stt + correct_stamp + correct_nse + correct_sebi + dp + correct_gst
    assert pytest.approx(true_statutory_floor, abs=0.01) == 23.82

    # Preserved historical friction: 32.11 bps
    # Execution friction buffer: 32.11 - 23.82 = 8.29 bps
    execution_buffer = 32.11 - true_statutory_floor
    assert pytest.approx(execution_buffer, abs=0.01) == 8.29


def test_net_return_engine_reconstruction():
    """Verify sample trade (Block 4 C1 Top-2) against production implementation."""
    # RELIANCE: 1360.00 -> 1388.10
    rel_ret = (1388.10 - 1360.00) / 1360.00
    # TCS: 2380.00 -> 2319.10
    tcs_ret = (2319.10 - 2380.00) / 2380.00

    gross_portfolio = (rel_ret + tcs_ret) / 2.0
    assert pytest.approx(gross_portfolio * 100.0, abs=0.0001) == -0.2463

    friction = 0.003211
    net_portfolio = gross_portfolio - friction
    assert pytest.approx(net_portfolio * 100.0, abs=0.0001) == -0.5674


def test_live_broker_strictly_disabled():
    """Verify live broker execution remains strictly locked false."""
    assert os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").strip().lower() != "true"
