"""Comprehensive validation of Canonical V1 Signal Completeness (V1.1).

Validates:
1. Canonical contract schema and serialization round-trip with fingerprint stability.
2. BUY, SELL, and WAIT decisions with correct actionability and authority boundaries.
3. Valid and invalid entry/stop-loss/target combinations and level reasons.
4. Risk/Reward (R:R) calculation, exact directional geometry, and mismatch rejection.
5. Missing, stale, and contradictory evidence handling with explicit unavailable tracking.
6. Expired recommendations, strict valid_until > timestamp temporal bounds, and timezone awareness.
7. Causal timestamp validation and prevention of future-data leakage.
8. Strategy rejection, risk vetoes, portfolio vetoes, and hard-gate fail-closed behavior.
9. Prediction forecasts/probabilities not independently authorizing a trade.
10. Complete provenance and version lineage across all subsystems.
11. End-to-end pipeline integration via CanonicalLiveDecision.to_v1_signal_contract().
12. Dashboard server and manual review journal compatibility with canonical contract.
13. Strict safety invariants: broker execution locked and manual review authority immutable.
"""

from __future__ import annotations

from datetime import datetime, timezone
import math
from pathlib import Path
from types import SimpleNamespace
from typing import Mapping

import pandas as pd
import pytest

from journal.manual_review import (
    ManualOutcomeRecord,
    ManualOutcomeStatus,
    ManualReviewAction,
    ManualReviewJournal,
    ManualReviewStore,
)
from trading.strategy.models import StrategyDecision, StrategyDirection
from v1_signal.contracts import (
    ConfirmedSetup,
    V1Evidence,
    V1SetupStatus,
    V1Signal,
    V1SignalContract,
    build_v1_signal,
    build_v1_signal_from_decision,
)


TS = pd.Timestamp("2026-10-14T09:30:00Z")
VALID_UNTIL = TS + pd.Timedelta(minutes=5)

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
    "reasons": {},
    "failed": [],
}


def _make_sample_decision(
    direction: StrategyDirection = StrategyDirection.LONG,
    entry: float = 100.0,
    stop: float = 95.0,
    target: float = 110.0,
    prediction_prob: float = 0.85,
    risk_status: str = "APPROVED",
    risk_reason: str = "Risk within limits.",
):
    probabilities = pd.DataFrame([{
        "LONG_SUCCESS": prediction_prob,
        "SHORT_SUCCESS": round((1.0 - prediction_prob) / 2.0, 6),
        "NO_EDGE": round(1.0 - prediction_prob - round((1.0 - prediction_prob) / 2.0, 6), 6),
    }])
    prediction = SimpleNamespace(
        timestamp=TS,
        symbol="RELIANCE",
        predicted_class="LONG_SUCCESS",
        probabilities=probabilities,
        model_version="phase9-model-v1",
        feature_version="feat-v1.0",
        calibration_version="isotonic-v1",
        analysis_version="analysis-v1",
        target_version="target-v1",
    )
    strategy = StrategyDecision(
        timestamp=TS,
        symbol="RELIANCE",
        direction=direction,
        strategy_version="STRAT-v1.0",
        rationale="VWAP continuation breakout.",
        prediction_class="LONG_SUCCESS",
        prediction_probability=prediction_prob,
        prediction_margin=0.75,
        regime="TREND_UP",
        regime_probability=0.90,
        entry_reference=entry,
        stop_reference=stop,
        target_reference=target,
        provenance={"data_version": "upstox-live-v1"},
        features={"rvol_20": 1.6},
    )
    return SimpleNamespace(
        prediction=prediction,
        strategy=strategy,
        risk_status=risk_status,
        risk_reason=risk_reason,
        risk_version="risk-v1.0",
        manual_execution_status="MANUAL_BUY_SELL_REQUIRED" if risk_status == "APPROVED" else None,
    )


class TestCanonicalV1Completeness:
    """Comprehensive test suite for V1.1 Canonical Signal Completeness."""

    # 1. Canonical contract schema and serialization
    def test_canonical_contract_schema_and_serialization_roundtrip(self) -> None:
        dec = _make_sample_decision()
        future_valid_until = pd.Timestamp.now(tz="UTC") + pd.Timedelta(hours=2)
        contract = build_v1_signal_from_decision(
            dec,
            valid_until=future_valid_until,
            gates=APPROVED_GATES,
            rejected_candidates=({"symbol": "TCS", "reason": "Cutoff passed"},),
        )
        assert contract.signal == V1Signal.BUY
        assert contract.symbol == "RELIANCE"
        assert contract.entry == 100.0
        assert contract.stop_loss == 95.0
        assert contract.target == 110.0
        assert contract.risk_reward == 2.0
        assert contract.confidence == 0.85
        assert contract.authority == "MANUAL_REAL_MONEY_REVIEW"
        assert contract.broker_execution is False
        assert contract.is_actionable is True
        assert contract.is_fresh is True
        assert contract.is_expired is False

        # Serialization to dict
        data = contract.as_dict()
        assert data["signal"] == "BUY"
        assert data["fingerprint"] is not None
        assert len(data["fingerprint"]) == 64
        assert "evidence_view" in data
        assert "rejected_candidates" in data
        assert len(data["rejected_candidates"]) == 1
        assert data["rejected_candidates"][0]["symbol"] == "TCS"

        # Deserialization from dict
        rehydrated = V1SignalContract.from_dict(data)
        assert rehydrated.signal == contract.signal
        assert rehydrated.symbol == contract.symbol
        assert rehydrated.entry == contract.entry
        assert rehydrated.stop_loss == contract.stop_loss
        assert rehydrated.target == contract.target
        assert rehydrated.risk_reward == contract.risk_reward
        assert rehydrated.as_dict()["fingerprint"] == data["fingerprint"]

    # 2. BUY, SELL, and WAIT decisions
    def test_buy_sell_and_wait_decisions(self) -> None:
        # BUY
        buy_contract = build_v1_signal_from_decision(
            _make_sample_decision(direction=StrategyDirection.LONG, entry=100.0, stop=95.0, target=110.0),
            valid_until=VALID_UNTIL,
            gates=APPROVED_GATES,
        )
        assert buy_contract.signal is V1Signal.BUY
        assert buy_contract.is_actionable is True
        assert buy_contract.entry == 100.0

        # SELL / SHORT
        sell_contract = build_v1_signal_from_decision(
            _make_sample_decision(direction=StrategyDirection.SHORT, entry=100.0, stop=105.0, target=90.0),
            valid_until=VALID_UNTIL,
            gates=APPROVED_GATES,
        )
        assert sell_contract.signal is V1Signal.SELL
        assert sell_contract.is_actionable is True
        assert sell_contract.entry == 100.0
        assert sell_contract.stop_loss == 105.0
        assert sell_contract.target == 90.0
        assert sell_contract.risk_reward == 2.0

        # WAIT - zero trade levels enforced
        wait_contract = build_v1_signal_from_decision(
            _make_sample_decision(direction=StrategyDirection.NO_TRADE),
            valid_until=VALID_UNTIL,
            gates=APPROVED_GATES,
        )
        assert wait_contract.signal is V1Signal.WAIT
        assert wait_contract.is_actionable is False
        assert wait_contract.entry is None
        assert wait_contract.stop_loss is None
        assert wait_contract.target is None
        assert wait_contract.risk_reward is None
        assert len(wait_contract.wait_reasons) > 0

    # 3. Valid and invalid entry/stop-loss/target combinations
    def test_directional_level_validations(self) -> None:
        # BUY: stop_loss must be < entry < target
        with pytest.raises(ValueError, match="BUY V1 levels must satisfy stop_loss < entry < target"):
            V1SignalContract(
                signal_id="V1-INV-BUY",
                timestamp=TS,
                symbol="RELIANCE",
                signal=V1Signal.BUY,
                entry=100.0,
                stop_loss=102.0,  # Invalid: stop > entry
                target=110.0,
                risk_reward=5.0,
                confidence=0.8,
                prediction_evidence={},
                valid_until=VALID_UNTIL,
                level_reasons={"entry": "e", "stop_loss": "s", "target": "t"},
                gates={"approved": True},
            )

        # SELL: target must be < entry < stop_loss
        with pytest.raises(ValueError, match="SELL V1 levels must satisfy target < entry < stop_loss"):
            V1SignalContract(
                signal_id="V1-INV-SELL",
                timestamp=TS,
                symbol="RELIANCE",
                signal=V1Signal.SELL,
                entry=100.0,
                stop_loss=95.0,  # Invalid: stop < entry for short
                target=90.0,
                risk_reward=2.0,
                confidence=0.8,
                prediction_evidence={},
                valid_until=VALID_UNTIL,
                level_reasons={"entry": "e", "stop_loss": "s", "target": "t"},
                gates={"approved": True},
            )

        # Positive price requirement
        with pytest.raises(ValueError, match="entry must be positive and finite"):
            V1SignalContract(
                signal_id="V1-NEG",
                timestamp=TS,
                symbol="RELIANCE",
                signal=V1Signal.BUY,
                entry=-10.0,
                stop_loss=-20.0,
                target=10.0,
                risk_reward=2.0,
                confidence=0.8,
                prediction_evidence={},
                valid_until=VALID_UNTIL,
                level_reasons={"entry": "e", "stop_loss": "s", "target": "t"},
                gates={"approved": True},
            )

        # WAIT cannot have levels
        with pytest.raises(ValueError, match="WAIT signal must not expose actionable trade levels"):
            V1SignalContract(
                signal_id="V1-WAIT-LEVELS",
                timestamp=TS,
                symbol="RELIANCE",
                signal=V1Signal.WAIT,
                entry=100.0,
                stop_loss=None,
                target=None,
                risk_reward=None,
                confidence=0.5,
                prediction_evidence={},
                valid_until=VALID_UNTIL,
            )

    # 4. R:R calculation and validation
    def test_risk_reward_calculation_and_mismatch_rejection(self) -> None:
        # Entry=100, Stop=95 (Risk=5), Target=110 (Reward=10) => R:R = 2.0
        # Mismatched risk_reward = 1.5 must be rejected
        with pytest.raises(ValueError, match="risk_reward does not match Entry/Stop/Target geometry"):
            V1SignalContract(
                signal_id="V1-RR-MISMATCH",
                timestamp=TS,
                symbol="RELIANCE",
                signal=V1Signal.BUY,
                entry=100.0,
                stop_loss=95.0,
                target=110.0,
                risk_reward=1.5,
                confidence=0.8,
                prediction_evidence={},
                valid_until=VALID_UNTIL,
                level_reasons={"entry": "e", "stop_loss": "s", "target": "t"},
                gates={"approved": True},
            )

    # 5. Missing, stale, and contradictory evidence
    def test_missing_and_unavailable_evidence_explicitly_tracked(self) -> None:
        dec = _make_sample_decision()
        # Call without fundamental and sector context
        contract = build_v1_signal_from_decision(
            dec,
            valid_until=VALID_UNTIL,
            gates=APPROVED_GATES,
            fundamental_context=None,
            sector_context=None,
            market_context=None,
        )
        assert len(contract.unavailable_evidence) >= 2
        assert any("fundamental" in u for u in contract.unavailable_evidence)
        assert any("market_sector" in u for u in contract.unavailable_evidence)

    # 6. Expired recommendations and invalid timestamps
    def test_timestamp_validations_and_expiry(self) -> None:
        # valid_until <= timestamp is strictly rejected
        with pytest.raises(ValueError, match="valid_until must not precede signal timestamp and must be strictly later than signal timestamp"):
            V1SignalContract(
                signal_id="V1-TIME-EQUAL",
                timestamp=TS,
                symbol="RELIANCE",
                signal=V1Signal.WAIT,
                entry=None,
                stop_loss=None,
                target=None,
                risk_reward=None,
                confidence=None,
                prediction_evidence={},
                valid_until=TS,  # valid_until == timestamp rejected
            )

        with pytest.raises(ValueError, match="valid_until must not precede signal timestamp and must be strictly later than signal timestamp"):
            V1SignalContract(
                signal_id="V1-TIME-PAST",
                timestamp=TS,
                symbol="RELIANCE",
                signal=V1Signal.WAIT,
                entry=None,
                stop_loss=None,
                target=None,
                risk_reward=None,
                confidence=None,
                prediction_evidence={},
                valid_until=TS - pd.Timedelta(seconds=1),  # Past valid_until rejected
            )

        # Naive timestamp rejected
        with pytest.raises(ValueError, match="V1 timestamps must be timezone-aware"):
            V1SignalContract(
                signal_id="V1-NAIVE",
                timestamp=pd.Timestamp("2026-10-14 09:30:00"),
                symbol="RELIANCE",
                signal=V1Signal.WAIT,
                entry=None,
                stop_loss=None,
                target=None,
                risk_reward=None,
                confidence=None,
                prediction_evidence={},
                valid_until=VALID_UNTIL,
            )

    # 7. Causal timestamp validation and future-data leakage
    def test_future_evidence_leakage_rejected(self) -> None:
        future_item = V1Evidence(
            category="technical",
            source="test",
            timestamp=TS + pd.Timedelta(seconds=1),  # 1 second after decision
            status="SUPPORTING",
            reason="Future lookahead.",
        )
        with pytest.raises(ValueError, match="future V1 evidence rejected"):
            V1SignalContract(
                signal_id="V1-FUTURE",
                timestamp=TS,
                symbol="RELIANCE",
                signal=V1Signal.WAIT,
                entry=None,
                stop_loss=None,
                target=None,
                risk_reward=None,
                confidence=None,
                prediction_evidence={},
                valid_until=VALID_UNTIL,
                technical_evidence=(future_item,),
            )

    # 8. Strategy rejection, risk vetoes, and portfolio vetoes
    def test_strategy_and_risk_vetoes_fail_closed_to_wait(self) -> None:
        # Risk veto
        dec_risk_rejected = _make_sample_decision(risk_status="REJECTED_PORTFOLIO_EXPOSURE", risk_reason="Gross limit exceeded.")
        contract_risk_veto = build_v1_signal_from_decision(
            dec_risk_rejected,
            valid_until=VALID_UNTIL,
            gates=APPROVED_GATES,
        )
        assert contract_risk_veto.signal is V1Signal.WAIT
        assert contract_risk_veto.entry is None
        assert any("REJECTED" in r for r in contract_risk_veto.wait_reasons)

        # Hard gate failed: portfolio_approved is False
        gates_portfolio_fail = {
            "approved": False,
            "failed": ["portfolio_approved"],
            "states": {**APPROVED_GATES["states"], "portfolio_approved": False},
            "reasons": {"portfolio_approved": "Sector concentration exceeded."},
        }
        contract_port_veto = build_v1_signal_from_decision(
            _make_sample_decision(),
            valid_until=VALID_UNTIL,
            gates=gates_portfolio_fail,
        )
        assert contract_port_veto.signal is V1Signal.WAIT
        assert contract_port_veto.entry is None
        assert any("portfolio_approved" in r for r in contract_port_veto.wait_reasons)

    # 9. Prediction output not independently authorizing a trade
    def test_prediction_output_cannot_authorize_trade_without_strategy_and_gates(self) -> None:
        # 99.9% probability, but Strategy is NO_TRADE
        dec_no_edge = _make_sample_decision(
            direction=StrategyDirection.NO_TRADE,
            prediction_prob=0.999,
        )
        contract = build_v1_signal_from_decision(
            dec_no_edge,
            valid_until=VALID_UNTIL,
            gates=APPROVED_GATES,
        )
        assert contract.signal is V1Signal.WAIT
        assert contract.entry is None
        assert contract.confidence == 0.999  # Preserves observation truthfully
        assert contract.is_actionable is False

    # 10. Provenance and version lineage
    def test_provenance_and_version_lineage_captured(self) -> None:
        dec = _make_sample_decision()
        contract = build_v1_signal_from_decision(
            dec,
            valid_until=VALID_UNTIL,
            gates=APPROVED_GATES,
        )
        prov = contract.provenance
        assert prov["strategy_version"] == "STRAT-v1.0"
        assert prov["prediction_model_version"] == "phase9-model-v1"
        assert prov["feature_version"] == "feat-v1.0"
        assert prov["prediction_calibration_version"] == "isotonic-v1"
        assert prov["data_version"] == "upstox-live-v1"
        assert prov["risk_version"] == "risk-v1.0"

    # 11. End-to-end integration through CanonicalLiveDecision
    def test_canonical_live_decision_to_v1_signal_contract_integration(self) -> None:
        from trading.live.manual_decision import CanonicalLiveDecision

        dec = _make_sample_decision()
        live_dec = CanonicalLiveDecision(
            prediction=dec.prediction,
            strategy=dec.strategy,
            risk_status="APPROVED",
            risk_reason="Passed all risk boundaries.",
            manual_execution_status="MANUAL_BUY_SELL_REQUIRED",
            trade_id=None,
            v1_gate_report=SimpleNamespace(as_dict=lambda: APPROVED_GATES),
        )

        signal_contract = live_dec.to_v1_signal_contract()
        assert isinstance(signal_contract, V1SignalContract)
        assert signal_contract.signal is V1Signal.BUY
        assert signal_contract.entry == 100.0
        assert signal_contract.stop_loss == 95.0
        assert signal_contract.target == 110.0
        assert signal_contract.risk_reward == 2.0
        assert signal_contract.authority == "MANUAL_REAL_MONEY_REVIEW"
        assert signal_contract.broker_execution is False

    # 12. Dashboard compatibility with canonical contract
    def test_dashboard_server_and_journal_compatibility(self, tmp_path: Path) -> None:
        from dashboard.server import _signal_from_snapshot, record_review

        contract = build_v1_signal_from_decision(
            _make_sample_decision(),
            valid_until=pd.Timestamp.now(tz="UTC") + pd.Timedelta(hours=1),
            gates=APPROVED_GATES,
        )

        snapshot_path = tmp_path / "snapshot.json"
        snapshot_data = {
            "mode": "live_market_manual_review",
            "session": {"symbol": "RELIANCE"},
            "market": {"status": "LIVE_MARKET_OBSERVED", "price": 100.0, "is_live": True},
            "v1_signal": contract.as_dict(),
            "views": {
                "final_candidate": {
                    "status": "VALID_SETUP",
                    "selected": {"symbol": "RELIANCE"},
                    "selected_candidates": [{"symbol": "RELIANCE"}],
                },
                "v1_signals": {"RELIANCE": contract.as_dict()},
            },
        }
        import json
        snapshot_path.write_text(json.dumps(snapshot_data), encoding="utf-8")

        # Test server rehydration
        rehydrated = _signal_from_snapshot(snapshot_data, symbol="RELIANCE")
        assert rehydrated.signal == contract.signal
        assert rehydrated.symbol == "RELIANCE"
        assert rehydrated.as_dict()["fingerprint"] == contract.as_dict()["fingerprint"]

        # Test manual review recording
        journal = ManualReviewJournal(ManualReviewStore(tmp_path / "journal.jsonl"))
        result = record_review(
            snapshot_path=snapshot_path,
            journal=journal,
            action="ACCEPT",
            reviewed_at=datetime.now(timezone.utc),
            review_note="Verified setup.",
            symbol="RELIANCE",
        )
        assert result.action == ManualReviewAction.ACCEPT
        assert result.symbol == "RELIANCE"
        assert result.signal_id == contract.signal_id

    # 13. Safety invariants: broker execution locked & authority immutable
    def test_mandatory_broker_lock_and_authority_safety_invariants(self) -> None:
        contract = build_v1_signal_from_decision(
            _make_sample_decision(),
            valid_until=VALID_UNTIL,
            gates=APPROVED_GATES,
        )
        assert contract.broker_execution is False
        assert contract.authority == "MANUAL_REAL_MONEY_REVIEW"

        # Attempt to enable broker execution
        with pytest.raises(ValueError, match="V1 contract must never authorize broker execution"):
            V1SignalContract(
                signal_id="V1-ILLEGAL",
                timestamp=TS,
                symbol="RELIANCE",
                signal=V1Signal.BUY,
                entry=100.0,
                stop_loss=95.0,
                target=110.0,
                risk_reward=2.0,
                confidence=0.8,
                prediction_evidence={},
                valid_until=VALID_UNTIL,
                level_reasons={"entry": "e", "stop_loss": "s", "target": "t"},
                gates={"approved": True},
                broker_execution=True,  # Illegal
            )

        # Attempt to change authority
        with pytest.raises(ValueError, match="V1 signal authority must remain MANUAL_REAL_MONEY_REVIEW"):
            V1SignalContract(
                signal_id="V1-ILLEGAL-AUTH",
                timestamp=TS,
                symbol="RELIANCE",
                signal=V1Signal.BUY,
                entry=100.0,
                stop_loss=95.0,
                target=110.0,
                risk_reward=2.0,
                confidence=0.8,
                prediction_evidence={},
                valid_until=VALID_UNTIL,
                level_reasons={"entry": "e", "stop_loss": "s", "target": "t"},
                gates={"approved": True},
                authority="AUTOMATED_ALGO",  # Illegal
            )

    def test_signal_fingerprint_immutability_and_expiry_independence(self, monkeypatch) -> None:
        """Verify fingerprint is strictly immutable and identical before and after expiry."""
        now_dt = pd.Timestamp("2026-10-14T10:00:00Z")
        valid_until = pd.Timestamp("2026-10-14T10:05:00Z")

        # 1. Decision created before expiry
        monkeypatch.setattr(pd.Timestamp, "now", classmethod(lambda cls, tz=None: now_dt))
        contract = build_v1_signal_from_decision(
            _make_sample_decision(),
            valid_until=valid_until,
            gates=APPROVED_GATES,
        )

        assert contract.is_expired is False
        assert contract.is_fresh is True
        initial_fp = contract.fingerprint
        assert len(initial_fp) == 64
        dict_before = contract.as_dict()
        assert dict_before["fingerprint"] == initial_fp
        assert dict_before["is_expired"] is False

        # 2. Advance time past valid_until (wall-clock expiry)
        post_expiry_dt = pd.Timestamp("2026-10-14T10:10:00Z")
        monkeypatch.setattr(pd.Timestamp, "now", classmethod(lambda cls, tz=None: post_expiry_dt))

        assert contract.is_expired is True
        assert contract.is_fresh is False
        post_expiry_fp = contract.fingerprint
        dict_after = contract.as_dict()

        # The fingerprint must be byte-for-byte identical despite expiry state change
        assert post_expiry_fp == initial_fp
        assert dict_after["fingerprint"] == initial_fp
        assert dict_after["is_expired"] is True

        # 3. Rehydrated contract post-expiry must retain the exact same fingerprint
        rehydrated = V1SignalContract.from_dict(dict_after)
        assert rehydrated.is_expired is True
        assert rehydrated.fingerprint == initial_fp
        assert rehydrated.as_dict()["fingerprint"] == initial_fp
