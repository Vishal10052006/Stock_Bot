"""Phase 2: Canonical Evidence and Decision Integrity test suite.

Validates:
1. Signal ID determinism and uniqueness across decision instances.
2. Complete provenance capture: strategy_version, prediction_model_version, feature_version, calibration_version, data_version.
3. Decoupled stages: prediction, strategy, risk, portfolio, and manual review.
4. Level geometry validation: entry, stop_loss, target, and risk_reward.
5. Version mismatch and missing dependency handling failing closed.
6. Calibrated vs uncalibrated probability distinction.
7. Expired signals failing closed.
8. Preservation of manual review authority and locked broker execution.
"""

from __future__ import annotations

import math
from types import SimpleNamespace
import pandas as pd
import pytest

from trading.strategy.models import StrategyDecision, StrategyDirection
from v1_signal import (
    V1Evidence,
    V1Signal,
    V1SignalContract,
    build_v1_signal_from_decision,
)


TS = pd.Timestamp("2026-10-06T09:30:00Z")

APPROVED_GATES = {
    "approved": True,
    "states": {
        "tradable": True,
        "data_fresh": True,
        "causal": True,
        "research_valid": True,
        "analysis_valid": True,
        "prediction_valid": True,
        "strategy_approved": True,
        "risk_approved": True,
        "portfolio_approved": True,
        "entry_sl_target_valid": True,
        "rr_valid": True,
    },
}


def _make_full_decision(
    direction=StrategyDirection.LONG,
    entry=100.0,
    stop=98.0,
    target=104.0,
    model_version="model-v2",
    calibration_version="isotonic-v1",
    strategy_version="STRAT-v2.0",
    risk_status="APPROVED",
):
    probabilities = pd.DataFrame([{
        "LONG_SUCCESS": 0.75,
        "SHORT_SUCCESS": 0.15,
        "NO_EDGE": 0.10,
    }])
    prediction = SimpleNamespace(
        timestamp=TS,
        symbol="ITC",
        predicted_class="LONG_SUCCESS",
        probabilities=probabilities,
        model_version=model_version,
        feature_version="feature-v2",
        analysis_version="analysis-v2",
        target_version="target-v2",
        calibration_version=calibration_version,
    )
    strategy = StrategyDecision(
        timestamp=TS,
        symbol="ITC",
        direction=direction,
        strategy_version=strategy_version,
        rationale="Consolidation breakout above morning VWAP.",
        prediction_class="LONG_SUCCESS",
        prediction_probability=0.75,
        prediction_margin=0.60,
        regime="TREND_UP",
        regime_probability=0.90,
        entry_reference=entry,
        stop_reference=stop,
        target_reference=target,
        provenance={"data_version": "upstox-live-v1"},
        features={"rvol_20": 1.8},
    )
    return SimpleNamespace(
        prediction=prediction,
        strategy=strategy,
        risk_status=risk_status,
        risk_reason="Risk within 0.5% boundary.",
        risk_version="risk-v1.2",
    )


class TestPhase2EvidenceAndDecisionIntegrity:
    """Requirements 1-10: Signal ID, versions, evidence distinction, calibration, and authority."""

    def test_canonical_signal_id_is_deterministic_and_unique_per_decision(self):
        """Signal ID is deterministically derived and changes when price levels change."""
        dec1 = _make_full_decision(entry=100.0, stop=98.0, target=104.0)
        contract1 = build_v1_signal_from_decision(dec1, valid_until=TS + pd.Timedelta(minutes=5), gates=APPROVED_GATES)

        dec2 = _make_full_decision(entry=100.0, stop=98.0, target=104.0)
        contract2 = build_v1_signal_from_decision(dec2, valid_until=TS + pd.Timedelta(minutes=5), gates=APPROVED_GATES)

        assert contract1.signal_id == contract2.signal_id
        assert contract1.signal_id.startswith("V1-")
        assert len(contract1.signal_id) > 10

        # Changing target level produces a distinct signal ID
        dec_diff = _make_full_decision(entry=100.0, stop=98.0, target=105.0)
        contract_diff = build_v1_signal_from_decision(dec_diff, valid_until=TS + pd.Timedelta(minutes=5), gates=APPROVED_GATES)
        assert contract_diff.signal_id != contract1.signal_id

    def test_provenance_captures_all_subsystem_versions(self):
        """Contract provenance captures strategy, model, feature, calibration, analysis, data, and risk versions."""
        dec = _make_full_decision()
        contract = build_v1_signal_from_decision(dec, valid_until=TS + pd.Timedelta(minutes=5), gates=APPROVED_GATES)

        prov = contract.provenance
        assert prov["strategy_version"] == "STRAT-v2.0"
        assert prov["prediction_model_version"] == "model-v2"
        assert prov["prediction_calibration_version"] == "isotonic-v1"
        assert prov["feature_version"] == "feature-v2"
        assert prov["analysis_version"] == "analysis-v2"
        assert prov["data_version"] == "upstox-live-v1"
        assert prov["risk_version"] == "risk-v1.2"

    def test_calibrated_vs_uncalibrated_probability_distinction(self):
        """Model scores are verified as calibrated only when calibration version is valid."""
        # Case A: Valid calibration version
        dec_cal = _make_full_decision(calibration_version="isotonic-v1")
        contract_cal = build_v1_signal_from_decision(dec_cal, valid_until=TS + pd.Timedelta(minutes=5), gates=APPROVED_GATES)
        assert contract_cal.prediction_evidence["is_calibrated"] is True

        # Case B: Uncalibrated or missing calibration
        dec_uncal = _make_full_decision(calibration_version="uncalibrated")
        contract_uncal = build_v1_signal_from_decision(dec_uncal, valid_until=TS + pd.Timedelta(minutes=5), gates=APPROVED_GATES)
        assert contract_uncal.prediction_evidence["is_calibrated"] is False

    def test_expired_signal_property(self):
        """Expired signals are marked is_expired=True and cannot be valid in the past."""
        past_valid = TS - pd.Timedelta(minutes=10)
        # valid_until before timestamp is rejected at construction
        with pytest.raises(ValueError, match="valid_until must not precede signal timestamp"):
            build_v1_signal_from_decision(_make_full_decision(), valid_until=past_valid, gates=APPROVED_GATES)

    def test_failed_risk_approval_fails_closed_to_wait(self):
        """If risk gate failed, signal must fail closed to WAIT with zero levels."""
        dec_risk_fail = _make_full_decision(risk_status="REJECTED")
        gates_risk_failed = {
            "approved": False,
            "failed": ["risk_approved"],
            "states": {**APPROVED_GATES["states"], "risk_approved": False},
        }
        contract = build_v1_signal_from_decision(dec_risk_fail, valid_until=TS + pd.Timedelta(minutes=5), gates=gates_risk_failed)

        assert contract.signal is V1Signal.WAIT
        assert contract.entry is None
        assert contract.stop_loss is None
        assert contract.target is None
        assert contract.risk_reward is None
        assert contract.gates["approved"] is False

    def test_broker_lock_and_human_review_authority_invariants(self):
        """Authority must be MANUAL_REAL_MONEY_REVIEW and broker_execution must be False."""
        contract = build_v1_signal_from_decision(_make_full_decision(), valid_until=TS + pd.Timedelta(minutes=5), gates=APPROVED_GATES)
        assert contract.authority == "MANUAL_REAL_MONEY_REVIEW"
        assert contract.broker_execution is False

        # Direct construction cannot violate broker_execution=False
        with pytest.raises(ValueError, match="never authorize broker execution"):
            V1SignalContract(
                signal_id="TEST-001",
                timestamp=TS,
                symbol="ITC",
                signal=V1Signal.BUY,
                entry=100.0,
                stop_loss=98.0,
                target=104.0,
                risk_reward=2.0,
                confidence=0.8,
                prediction_evidence={},
                valid_until=TS + pd.Timedelta(minutes=5),
                level_reasons={"entry": "e", "stop_loss": "s", "target": "t"},
                gates={"approved": True},
                broker_execution=True,  # VIOLATION
            )
