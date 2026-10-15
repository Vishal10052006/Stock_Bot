"""Deterministic tests for safe proportional position resizing candidate (Phase 11.2A).

Verifies the candidate risk configuration, proportional resizing under the existing
gross-exposure cap, preservation of baseline risk immutability, mathematical invariants,
and hard risk gate enforcement.
"""

from __future__ import annotations

import pandas as pd
import pytest

from trading.risk import (
    RiskAction,
    RiskAssessment,
    RiskConfig,
    RiskDecisionStatus,
    RiskEngine,
    RiskInput,
    RiskPositionContext,
    RiskPositionTransition,
    RiskReasonCode,
    make_resized_candidate_risk_config,
)
from trading.signals.models import CandidateDirection, TradeCandidate
from trading.strategy import make_resized_candidate_strategy_config

FROZEN_BASELINE_FINGERPRINT = (
    "9f79b7728d6e1341087b9fe99c9864b14a791902a8d137e2ae1fc355332c3797"
)

TIMESTAMP = pd.Timestamp("2026-09-22 10:25:00+05:30")


def make_candidate(
    direction: CandidateDirection = CandidateDirection.LONG,
    entry_price: float = 100.0,
    stop_price: float = 96.0,
    symbol: str = "RELIANCE",
) -> TradeCandidate:
    """Create a fixed causal candidate with deterministic entry and stop."""
    return TradeCandidate(
        timestamp=TIMESTAMP,
        symbol=symbol,
        direction=direction,
        entry_price=entry_price,
        stop_price=stop_price,
        policy_version="structure_atr_v1.0",
    )


def make_input(
    candidate: TradeCandidate | None = None,
    available_equity: float = 100_000.0,
    day_start_equity: float = 100_000.0,
    **overrides: object,
) -> RiskInput:
    """Create a deterministic risk input for a 100,000-equity account."""
    cand = candidate or make_candidate()
    values: dict[str, object] = {
        "timestamp": cand.timestamp,
        "symbol": cand.symbol,
        "candidate": cand,
        "available_equity": available_equity,
        "day_start_equity": day_start_equity,
    }
    values.update(overrides)
    return RiskInput(**values)


# -------------------------------------------------------------------------
# 1. Config Fingerprint & Baseline Preservation
# -------------------------------------------------------------------------


def test_baseline_risk_config_fingerprint_is_strictly_preserved() -> None:
    """Baseline RiskConfig defaults must match the frozen fingerprint."""
    baseline = RiskConfig()
    assert baseline.allow_resize is False
    assert baseline.risk_version == "RISK-v1.0"
    assert baseline.risk_per_trade == 0.005
    assert baseline.max_gross_exposure == 0.75
    assert baseline.max_daily_loss == 0.015
    assert baseline.max_trades_per_day == 5
    assert baseline.max_open_positions == 3
    assert baseline.fingerprint == FROZEN_BASELINE_FINGERPRINT


def test_resized_candidate_config_has_distinct_deterministic_fingerprint() -> None:
    """Candidate configuration enables allow_resize with a distinct fingerprint."""
    candidate = make_resized_candidate_risk_config()
    assert candidate.allow_resize is True
    assert candidate.risk_version == "RISK-v1.1-RESIZED-CANDIDATE"
    assert candidate.risk_per_trade == 0.005
    assert candidate.max_gross_exposure == 0.75
    assert candidate.fingerprint != FROZEN_BASELINE_FINGERPRINT
    # Verify deterministic reproducibility
    candidate_again = make_resized_candidate_risk_config()
    assert candidate.fingerprint == candidate_again.fingerprint


def test_resized_candidate_strategy_config_identity() -> None:
    """Strategy candidate factory creates identifiable candidate configuration."""
    strat_cfg = make_resized_candidate_strategy_config()
    assert strat_cfg.strategy_id == "baseline_trend_v1_resized"
    assert strat_cfg.strategy_version == "STRAT-v1.1-RESIZED-CANDIDATE"


# -------------------------------------------------------------------------
# 2. Baseline Rejection vs Candidate Safe Resizing
# -------------------------------------------------------------------------


def test_baseline_rejects_when_gross_exposure_cap_exceeded() -> None:
    """With allow_resize=False, any breach of 75% gross exposure cap is rejected."""
    # Available equity = 100,000 => limit = 75,000.
    # Current gross = 62,600.
    # Entry = 100, Stop = 96, Distance = 4. Risk budget = 500 => Sizing qty = 125.
    # Proposed value = 12,500. Gross after = 75,100 > 75,000.
    baseline_engine = RiskEngine(RiskConfig(allow_resize=False))
    assessment = baseline_engine.evaluate(make_input(gross_exposure=62_600.0))

    assert assessment.decision.status is RiskDecisionStatus.REJECTED
    assert assessment.decision.reason_code is RiskReasonCode.MAX_GROSS_EXPOSURE
    assert assessment.decision.action is RiskAction.REJECT
    assert assessment.position_size == 125.0
    assert assessment.requested_position_size == 125.0
    assert assessment.gross_exposure_after == 75_100.0
    assert assessment.gross_exposure_limit == 75_000.0
    assert assessment.effective_risk == 500.0


def test_candidate_safely_resizes_when_gross_exposure_cap_exceeded() -> None:
    """With allow_resize=True, position is resized proportionally under the cap."""
    # Available equity = 100,000 => limit = 75,000.
    # Current gross = 62,600 => Remaining exposure = 12,400.
    # Entry = 100 => Max qty for exposure = floor(12,400 / 100) = 124.
    # Sizing qty was 125. Resized to 124.
    candidate_engine = RiskEngine(make_resized_candidate_risk_config())
    assessment = candidate_engine.evaluate(make_input(gross_exposure=62_600.0))

    assert assessment.decision.status is RiskDecisionStatus.APPROVED
    assert assessment.decision.action is RiskAction.RESIZE
    assert assessment.decision.reason_code is RiskReasonCode.RESIZED
    assert assessment.decision.resized is True
    assert assessment.position_size == 124.0
    assert assessment.requested_position_size == 125.0
    assert assessment.gross_exposure_after == 75_000.0
    assert assessment.gross_exposure_after <= 75_000.0
    # Stop distance is 4.0; effective risk = 124 * 4.0 = 496.0 <= 500.0 (risk budget)
    assert assessment.effective_risk == 496.0
    assert assessment.effective_risk <= assessment.risk_budget


def test_candidate_without_exposure_breach_does_not_resize() -> None:
    """When the candidate fits within the cap, it is approved at full size."""
    # Current gross = 50,000. Proposed value = 12,500. Gross after = 62,500 <= 75,000.
    candidate_engine = RiskEngine(make_resized_candidate_risk_config())
    assessment = candidate_engine.evaluate(make_input(gross_exposure=50_000.0))

    assert assessment.decision.status is RiskDecisionStatus.APPROVED
    assert assessment.decision.action is RiskAction.APPROVE
    assert assessment.decision.reason_code is RiskReasonCode.APPROVED
    assert assessment.decision.resized is False
    assert assessment.position_size == 125.0
    assert assessment.requested_position_size == 125.0
    assert assessment.gross_exposure_after == 62_500.0
    assert assessment.effective_risk == 500.0


# -------------------------------------------------------------------------
# 3. Mathematical Invariants & Boundary Cases
# -------------------------------------------------------------------------


def test_resizing_strictly_reduces_quantity_and_never_increases() -> None:
    """Resized quantity <= requested quantity invariant."""
    candidate_engine = RiskEngine(make_resized_candidate_risk_config())
    # Partial exposure: remaining is 5,000 => 50 shares
    assessment = candidate_engine.evaluate(make_input(gross_exposure=70_000.0))

    assert assessment.decision.status is RiskDecisionStatus.APPROVED
    assert assessment.position_size == 50.0
    assert assessment.requested_position_size == 125.0
    assert assessment.position_size < assessment.requested_position_size
    assert assessment.effective_risk == 200.0  # 50 * 4.0
    assert assessment.effective_risk < assessment.risk_budget


def test_zero_remaining_capacity_rejects_candidate() -> None:
    """When current gross exposure already equals or exceeds limit, reject."""
    candidate_engine = RiskEngine(make_resized_candidate_risk_config())
    assessment = candidate_engine.evaluate(make_input(gross_exposure=75_000.0))

    assert assessment.decision.status is RiskDecisionStatus.REJECTED
    assert assessment.decision.action is RiskAction.REJECT
    assert assessment.decision.reason_code is RiskReasonCode.MAX_GROSS_EXPOSURE
    assert assessment.position_size == 125.0
    assert assessment.gross_exposure_limit == 75_000.0


def test_insufficient_exposure_for_single_share_rejects() -> None:
    """When remaining exposure cannot even buy 1 share, floor to step gives 0 => reject."""
    # Remaining capacity = 75,000 - 74,950 = 50. Entry = 100.
    # 50 / 100 = 0.5 shares. Floor to step (1.0) = 0 shares.
    candidate_engine = RiskEngine(make_resized_candidate_risk_config())
    assessment = candidate_engine.evaluate(make_input(gross_exposure=74_950.0))

    assert assessment.decision.status is RiskDecisionStatus.REJECTED
    assert assessment.decision.action is RiskAction.REJECT
    assert assessment.decision.reason_code is RiskReasonCode.MAX_GROSS_EXPOSURE
    assert assessment.gross_exposure_limit == 75_000.0


def test_quantity_step_rounding_floors_down() -> None:
    """Non-integer exposure capacity rounds DOWN according to quantity_step."""
    # Equity = 100,000, limit = 75,000. Current = 65,000. Remaining = 10,000.
    # Entry = 133.0, Stop = 129.0 (dist = 4.0). Risk budget = 500 => Sizing = 125 shares.
    # Proposed = 125 * 133 = 16,625 > 10,000.
    # Max qty = floor(10,000 / 133.0, step=1.0) = floor(75.1879) = 75.0.
    cand = make_candidate(entry_price=133.0, stop_price=129.0)
    candidate_engine = RiskEngine(make_resized_candidate_risk_config())
    assessment = candidate_engine.evaluate(make_input(candidate=cand, gross_exposure=65_000.0))

    assert assessment.decision.status is RiskDecisionStatus.APPROVED
    assert assessment.decision.action is RiskAction.RESIZE
    assert assessment.position_size == 75.0
    assert assessment.gross_exposure_after == 65_000.0 + (75.0 * 133.0)
    assert assessment.gross_exposure_after <= 75_000.0
    assert assessment.effective_risk == 75.0 * 4.0  # 300.0 <= 500.0


# -------------------------------------------------------------------------
# 4. Hard Risk Gates Still Block Resized Candidates
# -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("field", "value", "expected_reason_code"),
    [
        ("kill_switch_active", True, RiskReasonCode.KILL_SWITCH_ACTIVE),
        ("liquidity_available", False, RiskReasonCode.LIQUIDITY_INSUFFICIENT),
        ("trades_today", 5, RiskReasonCode.MAX_TRADES_REACHED),
        ("realized_pnl", -1500.0, RiskReasonCode.DAILY_LOSS_LIMIT),
        ("open_positions", 3, RiskReasonCode.MAX_OPEN_POSITIONS),
        ("symbol_already_open", True, RiskReasonCode.DUPLICATE_SYMBOL),
        ("system_ready", False, RiskReasonCode.SYSTEM_NOT_READY),
    ],
)
def test_hard_risk_gates_block_resized_candidate(
    field: str,
    value: object,
    expected_reason_code: RiskReasonCode,
) -> None:
    """All hard risk limits take precedence over position resizing."""
    candidate_engine = RiskEngine(make_resized_candidate_risk_config())
    # Even with room to resize (gross_exposure = 62,600.0), hard limits must reject
    assessment = candidate_engine.evaluate(
        make_input(gross_exposure=62_600.0, **{field: value})
    )

    assert assessment.decision.status is RiskDecisionStatus.REJECTED
    assert assessment.decision.action is RiskAction.REJECT
    assert assessment.decision.reason_code is expected_reason_code


# -------------------------------------------------------------------------
# 5. Position Transitions with Resizing
# -------------------------------------------------------------------------


def test_reverse_transition_resizing_invariants() -> None:
    """Reverse transition resizing only scales the opening leg under the cap."""
    context = RiskPositionContext(
        transition=RiskPositionTransition.REVERSE,
        existing_quantity=10.0,
        projected_quantity=-125.0,
    )

    candidate_engine = RiskEngine(make_resized_candidate_risk_config())
    assessment = candidate_engine.evaluate(
        make_input(
            candidate=make_candidate(
                direction=CandidateDirection.SHORT,
                entry_price=100.0,
                stop_price=104.0,
            ),
            symbol_already_open=True,
            position_context=context,
            gross_exposure=74_000.0,
        )
    )

    assert assessment.decision.status is RiskDecisionStatus.APPROVED
    assert assessment.decision.action is RiskAction.RESIZE
    assert assessment.closing_quantity == 10.0
    assert assessment.opening_position_size == 10.0
    assert assessment.position_size == 20.0
    assert assessment.gross_exposure_after <= 75_000.0
    # Effective risk is taken on the opening size (10.0 * 4.0 = 40.0 <= 500.0)
    assert assessment.effective_risk == 40.0
