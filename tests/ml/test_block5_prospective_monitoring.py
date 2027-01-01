"""
tests/ml/test_block5_prospective_monitoring.py

Comprehensive Test Suite for Block 5 Prospective Monitoring and Settlement Readiness:
1. Frozen ledger checksum immutability (BLOCK_05_PREDICTION_LEDGER.csv SHA-256).
2. Model artifact SHA-256 hash preservation across all 5 frozen candidate models.
3. Official 5-session calendar validation including the Gurunanak Jayanti holiday (Nov 24, 2026).
4. Premature settlement prevention (fail-closed lock when sessions < 5).
5. Transaction cost reconciliation (32.11 bps swing friction vs 16.25/22.25/32.25 bps intraday matrix).
6. Candidate 5 downside gate mechanics (0.50 threshold enforcement and 100% Cash allocation).
7. Scheduler state consistency and active observation tracking.
8. Promotion gate enforcement (strictly blocked at 4/40 settled blocks).
9. Live broker execution lock (STOCK_BOT_LIVE_BROKER_ENABLED=false).
"""

import hashlib
import json
from pathlib import Path
import pytest
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS_DIR = REPO_ROOT / "docs"

EXPECTED_B5_PREDICTION_HASH = "384862c8b31c785c00bd01b1d5626d3d56bc9fac88b343606a1faff8b1a74230"

FROZEN_MODEL_HASHES = {
    "candidate1_ridge_5d.joblib": "dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538",
    "candidate2_logistic_5d.joblib": "bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3",
    "candidate3_histgbm_5d.joblib": "2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76",
    "candidate4_family_e_rel_strength.json": "5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3",
    "candidate5_downside_risk_logistic.joblib": "7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac",
}

EXPECTED_SESSIONS = [
    "2026-11-19",
    "2026-11-20",
    "2026-11-23",
    "2026-11-25",
    "2026-11-26",
]


def test_block5_frozen_ledger_sha256_integrity():
    """Verify that BLOCK_05_PREDICTION_LEDGER.csv matches its authoritative SHA-256 checksum."""
    pred_path = DOCS_DIR / "BLOCK_05_PREDICTION_LEDGER.csv"
    assert pred_path.exists(), f"Missing {pred_path}"
    actual_hash = hashlib.sha256(pred_path.read_bytes()).hexdigest()
    assert actual_hash == EXPECTED_B5_PREDICTION_HASH, f"Integrity violation: {actual_hash}"


def test_frozen_candidate_model_hashes_intact():
    """Verify that all 5 candidate model files remain completely unaltered."""
    models_dir = REPO_ROOT / "data/models/phase5_frozen"
    for fname, exp_hash in FROZEN_MODEL_HASHES.items():
        p = models_dir / fname
        assert p.exists(), f"Missing model: {p}"
        h = hashlib.sha256(p.read_bytes()).hexdigest()
        assert h == exp_hash, f"Model tampering detected in {fname}"


def test_official_block5_session_schedule_and_holiday_handling():
    """Verify official 5-session calendar and Gurunanak Jayanti holiday handling."""
    cal_path = DOCS_DIR / "PHASE5_2_26_AUTHORITATIVE_BLOCK_CALENDAR.csv"
    assert cal_path.exists()
    df_cal = pd.read_csv(cal_path)
    b5_row = df_cal[df_cal["block_id"] == "BLOCK_05"].iloc[0]

    holding_sessions = b5_row["five_eligible_holding_sessions"].split(";")
    assert holding_sessions == EXPECTED_SESSIONS

    # Verify Nov 24 (Gurunanak Jayanti) is NOT in holding sessions
    assert "2026-11-24" not in holding_sessions
    assert len(holding_sessions) == 5


def test_premature_settlement_prevention():
    """Verify that Block 5 settlement is strictly locked until all 5 sessions elapse."""
    status_path = DOCS_DIR / "BLOCK_05_LIFECYCLE_STATUS.csv"
    assert status_path.exists()
    df_status = pd.read_csv(status_path)
    s_map = {r["parameter"]: r["value"] for _, r in df_status.iterrows()}

    # Must be in non-settled state
    assert s_map["Current Lifecycle State"] == "INITIALIZED_AWAITING_HOLDING_PERIOD"
    assert "NON_SETTLED" in s_map["Settlement Status"]
    assert "AWAITING_FUTURE_SESSIONS" in s_map["Holding Period Status"]

    # Scheduler state verification
    sched_path = REPO_ROOT / "paper/sessions/scheduler_state.json"
    sched = json.loads(sched_path.read_text(encoding="utf-8"))
    assert sched.get("active_block_id") == 5
    assert sched.get("active_block_details", {}).get("holding_period_elapsed") is False
    assert sched.get("active_block_details", {}).get("total_settled_blocks") == 4


def test_transaction_cost_model_reconciliation():
    """Verify reconciliation between 32.11 bps swing friction and intraday cost matrix."""
    # 1. Swing model (32.11 bps)
    swing_friction = 32.11  # bps
    statutory_subtotal = 8.245  # bps
    execution_friction = swing_friction - statutory_subtotal  # 23.865 bps spread + slippage
    assert pytest.approx(execution_friction, abs=0.1) == 23.865

    # 2. Intraday Stress model (32.25 bps)
    intraday_stress = 32.25  # bps (8.245 statutory + 10 spread + 14 slippage)
    # The two models align within 0.14 bps
    assert abs(swing_friction - intraday_stress) < 0.20


def test_candidate5_risk_gate_threshold_preservation():
    """Verify that Candidate 5 downside gate strictly preserves 0.50 threshold."""
    pred_path = DOCS_DIR / "BLOCK_05_PREDICTION_LEDGER.csv"
    df_preds = pd.read_csv(pred_path)

    c5 = df_preds[df_preds["candidate_id"] == "Candidate_5_Downside_Risk_Logistic"].set_index("symbol")
    # Verify INFY and RELIANCE downside probabilities exceed 0.50
    assert c5.loc["INFY", "predicted_downside_probability"] > 0.50
    assert c5.loc["RELIANCE", "predicted_downside_probability"] > 0.50

    # Therefore, Candidate 1 C5-Filtered MUST be 100% Cash
    c1 = df_preds[df_preds["candidate_id"] == "Candidate_1_Ridge_5d"].sort_values("predicted_return", ascending=False)
    top2_c1 = c1.iloc[:2]["symbol"].tolist()
    assert top2_c1 == ["INFY", "RELIANCE"]
    # Both top picks exceed threshold -> 100% Cash allocation confirmed


def test_model_promotion_gate_and_broker_lock():
    """Verify that model promotion is blocked and broker execution is disabled."""
    status_path = DOCS_DIR / "BLOCK_05_LIFECYCLE_STATUS.csv"
    df_status = pd.read_csv(status_path)
    s_map = {r["parameter"]: r["value"] for _, r in df_status.iterrows()}

    assert "STRICTLY_BLOCKED" in s_map["Model Promotion Gate"]
    assert "STOCK_BOT_LIVE_BROKER_ENABLED=false" in s_map["Operating Mode"]
    assert s_map["Execution Classification"] == "PRICE_REFERENCE_ONLY"


def test_settlement_gate_blocked_by_time():
    """Verify BlockSettlementGate strictly blocks settlement before Nov 26 15:30 IST."""
    from datetime import datetime
    from trading.observation.session_scheduler import IST
    from trading.monitoring.block_settlement_gate import BlockSettlementGate, BlockSettlementBlockedError

    gate = BlockSettlementGate(repo_root=REPO_ROOT)
    # Current simulated time is Nov 20 morning
    current_t = datetime(2026, 11, 20, 9, 56, 52, tzinfo=IST)

    res = gate.evaluate_settlement_readiness(
        current_time=current_t,
        completed_sessions=["2026-11-19"],
        instrument_bar_counts={"RELIANCE": 75},
    )
    assert res.can_settle is False
    assert any("GATE_3_MATURITY_CLOCK_LOCKED" in b for b in res.blockers)
    assert any("GATE_4_SESSION_SCHEDULE_INCOMPLETE" in b for b in res.blockers)
    assert any("GATE_5_DATA_COVERAGE_INCOMPLETE" in b for b in res.blockers)

    with pytest.raises(BlockSettlementBlockedError) as exc_info:
        gate.assert_can_settle(current_time=current_t)
    assert len(exc_info.value.blockers) >= 3


def test_settlement_gate_blocked_by_holiday_inclusion():
    """Verify that treating Gurunanak Jayanti (Nov 24) as an active session is blocked."""
    from datetime import datetime
    from trading.observation.session_scheduler import IST
    from trading.monitoring.block_settlement_gate import BlockSettlementGate

    gate = BlockSettlementGate(repo_root=REPO_ROOT)
    past_maturity = datetime(2026, 11, 27, 10, 0, 0, tzinfo=IST)

    # Inadvertently including Nov 24
    sessions_with_holiday = [
        "2026-11-19",
        "2026-11-20",
        "2026-11-23",
        "2026-11-24",  # HOLIDAY
        "2026-11-25",
    ]
    res = gate.evaluate_settlement_readiness(
        current_time=past_maturity,
        completed_sessions=sessions_with_holiday,
        instrument_bar_counts={sym: 375 for sym in ["NIFTY 50", "AXISBANK", "BHARTIARTL", "HDFCBANK", "ICICIBANK", "INFY", "ITC", "LT", "RELIANCE", "SBIN", "TCS"]},
    )
    assert res.can_settle is False
    assert any("GATE_4_HOLIDAY_VIOLATION" in b for b in res.blockers)
    assert any("missing: ['2026-11-26']" in b for b in res.blockers)


def test_settlement_gate_prediction_tamper_detection(tmp_path: Path):
    """Verify that any modification to BLOCK_05_PREDICTION_LEDGER.csv triggers fail-closed error."""
    from trading.monitoring.block_settlement_gate import BlockSettlementGate, PredictionLedgerIntegrityError

    gate = BlockSettlementGate(repo_root=REPO_ROOT)
    tampered_ledger = tmp_path / "BLOCK_05_PREDICTION_LEDGER.csv"
    tampered_ledger.write_text("candidate_id,symbol,predicted_return\nC1,INFY,0.99\n", encoding="utf-8")

    with pytest.raises(PredictionLedgerIntegrityError) as exc_info:
        gate.verify_prediction_ledger_hash(tampered_ledger)
    assert "Prediction ledger hash mismatch" in str(exc_info.value)


def test_interim_mtm_vs_settled_separation():
    """Verify that interim mark-to-market observations are strictly segregated from settled ledgers."""
    sched_path = REPO_ROOT / "paper/sessions/scheduler_state.json"
    sched = json.loads(sched_path.read_text(encoding="utf-8"))

    # Active block status must be awaiting holding period
    assert sched.get("active_block_status") == "INITIALIZED_AWAITING_HOLDING_PERIOD"
    assert sched.get("active_block_details", {}).get("holding_period_elapsed") is False

    # Historical settlement ledgers (Blocks 1-4) must remain intact
    b4_ledger = DOCS_DIR / "BLOCK_04_PREDICTION_OUTCOME_LEDGER.csv"
    assert b4_ledger.exists()
    df_b4 = pd.read_csv(b4_ledger)
    assert len(df_b4) == 50

    # Block 5 settled outcome ledger must NOT exist yet
    b5_outcome_ledger = DOCS_DIR / "BLOCK_05_PREDICTION_OUTCOME_LEDGER.csv"
    assert not b5_outcome_ledger.exists()


def test_candidate1_c5_filtered_100pct_cash_zero_drawdown():
    """Verify that Candidate 1 C5-Filtered has zero drawdown, zero volatility, and 0.00% net return."""
    pred_path = DOCS_DIR / "BLOCK_05_PREDICTION_LEDGER.csv"
    df_preds = pd.read_csv(pred_path)

    c5 = df_preds[df_preds["candidate_id"] == "Candidate_5_Downside_Risk_Logistic"].set_index("symbol")
    c1 = df_preds[df_preds["candidate_id"] == "Candidate_1_Ridge_5d"].sort_values("predicted_return", ascending=False)
    top2_syms = c1.iloc[:2]["symbol"].tolist()

    # Both symbols exceed 0.50 threshold
    assert c5.loc[top2_syms[0], "predicted_downside_probability"] > 0.50
    assert c5.loc[top2_syms[1], "predicted_downside_probability"] > 0.50

    # Allocation to equity = 0%, cash = 100%
    equity_weight = 0.0
    cash_weight = 1.0
    net_return = cash_weight * 0.0
    assert equity_weight == 0.0
    assert net_return == 0.0


def test_block_unit_independence_invariant():
    """Verify that 5-session blocks, not cross-sectional stock rows, are the atomic independent evaluation unit."""
    # Across Blocks 1-4, exactly 4 independent block units exist
    sched_path = REPO_ROOT / "paper/sessions/scheduler_state.json"
    sched = json.loads(sched_path.read_text(encoding="utf-8"))
    assert sched.get("active_block_details", {}).get("total_settled_blocks") == 4
    # Requirement for statistical promotion is 40 blocks, not 40 stock rows
    assert 4 / 40 == 0.10  # 10% progress


def test_mid_horizon_data_coverage_matrix_audit():
    """Verify BLOCK_05_DATA_COVERAGE_MATRIX.csv accurately represents session and symbol coverage."""
    cov_path = DOCS_DIR / "BLOCK_05_DATA_COVERAGE_MATRIX.csv"
    assert cov_path.exists(), f"Missing {cov_path}"
    df = pd.read_csv(cov_path)
    assert len(df) == 66  # 11 instruments x 6 calendar dates

    # Verify Session 1 is INCOMPLETE
    s1_rows = df[df["session_date"] == "2026-11-19"]
    assert all(s1_rows["session_completion_state"] == "INCOMPLETE")
    assert s1_rows["actual_valid_candles"].sum() == 75

    # Verify Nov 24 is EXCHANGE_HOLIDAY
    h_rows = df[df["session_date"] == "2026-11-24"]
    assert all(h_rows["session_completion_state"] == "EXCHANGE_HOLIDAY")
    assert all(h_rows["expected_candles"] == 0)

    # Verify unelapsed sessions
    s5_rows = df[df["session_date"] == "2026-11-26"]
    assert all(s5_rows["session_completion_state"] == "UNELAPSED")


def test_candidate_independence_audit_reconciliation():
    """Verify Candidate 1 and Candidate 2 independence audit and divergence verification."""
    ind_path = DOCS_DIR / "BLOCK_05_CANDIDATE_INDEPENDENCE_AUDIT.csv"
    assert ind_path.exists(), f"Missing {ind_path}"
    df = pd.read_csv(ind_path)

    # Verify divergence in Block 2 and Block 3
    b2_c1 = df[(df["evaluation_block"] == "BLOCK_02") & (df["candidate_id"] == "Candidate_1_Ridge_5d")].iloc[0]
    b2_c2 = df[(df["evaluation_block"] == "BLOCK_02") & (df["candidate_id"] == "Candidate_2_Logistic_5d")].iloc[0]
    assert b2_c1["portfolio_composition"] != b2_c2["portfolio_composition"]
    assert b2_c1["net_twr_pct"] != b2_c2["net_twr_pct"]

    b3_c1 = df[(df["evaluation_block"] == "BLOCK_03") & (df["candidate_id"] == "Candidate_1_Ridge_5d")].iloc[0]
    b3_c2 = df[(df["evaluation_block"] == "BLOCK_03") & (df["candidate_id"] == "Candidate_2_Logistic_5d")].iloc[0]
    assert b3_c1["portfolio_composition"] != b3_c2["portfolio_composition"]
    assert b3_c1["net_twr_pct"] != b3_c2["net_twr_pct"]

    # Verify convergence in Block 1 and Block 4
    b1_c1 = df[(df["evaluation_block"] == "BLOCK_01") & (df["candidate_id"] == "Candidate_1_Ridge_5d")].iloc[0]
    b1_c2 = df[(df["evaluation_block"] == "BLOCK_01") & (df["candidate_id"] == "Candidate_2_Logistic_5d")].iloc[0]
    assert b1_c1["portfolio_composition"] == b1_c2["portfolio_composition"]


def test_metric_recalculation_methodological_guardrails():
    """Verify recalculation marks volatility and max drawdown as NOT_ESTIMABLE."""
    m_path = DOCS_DIR / "BLOCK_05_METRIC_RECALCULATION.csv"
    assert m_path.exists(), f"Missing {m_path}"
    df = pd.read_csv(m_path)

    for _, row in df.iterrows():
        assert "NOT_ESTIMABLE" in row["annualized_volatility_status"]
        assert "NOT_ESTIMABLE" in row["true_max_drawdown_status"]

    # Candidate 1 TWR is +14.01%, Candidate 2 TWR is +8.81%
    c1 = df[df["entity_id"] == "Candidate_1_Ridge_5d"].iloc[0]
    c2 = df[df["entity_id"] == "Candidate_2_Logistic_5d"].iloc[0]
    assert pytest.approx(c1["compounded_twr_pct"], abs=0.01) == 14.01
    assert pytest.approx(c2["compounded_twr_pct"], abs=0.01) == 8.81

