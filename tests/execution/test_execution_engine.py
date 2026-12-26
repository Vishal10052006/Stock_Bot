"""Execution Engine validation suite.

These tests cover the broker-neutral execution contract, authorization
boundary, state transitions, idempotency, partial fills, cancellation,
reconciliation, and fail-closed live readiness.
"""

from __future__ import annotations

import pandas as pd
import pytest

from execution.engine import (
    ComplianceViolationError,
    ExecutionEngine,
    OrderRequest,
    OrderSide,
    OrderStateMachine,
    OrderStatus,
    OrderType,
    OrderSnapshot,
)
from execution.adapters.paper import PaperAdapterConfig, PaperBrokerAdapter
from execution.trading_execution import (
    ExecutionAuthorization,
    ExecutionAuthorizationStatus,
)
from trading.strategy.models import StrategyDirection


TS = pd.Timestamp("2026-09-24T10:00:00+05:30")


def authorization(
    direction: StrategyDirection = StrategyDirection.LONG,
    quantity: float = 100.0,
) -> ExecutionAuthorization:
    """Create an explicitly risk-approved authorization for isolated tests."""
    return ExecutionAuthorization(
        timestamp=TS,
        symbol="ITC",
        direction=direction,
        status=ExecutionAuthorizationStatus.AUTHORIZED,
        reason="test approval",
        risk_version="RISK-v1.0",
        approved_quantity=quantity,
        approved_notional=quantity * 100.0,
        risk_decision_id="risk-test-001",
    )


def order_request() -> OrderRequest:
    """Create one deterministic marketable-limit order request."""
    auth = authorization()
    return ExecutionEngine.from_authorization(
        auth,
        decision_id="decision-test-001",
    )


def test_order_request_is_risk_sized_exactly():
    request = order_request()

    assert request.quantity == 100.0
    assert request.side is OrderSide.BUY
    assert request.order_type is OrderType.LIMIT
    assert request.limit_price is not None and request.limit_price > 0
    assert request.authorization is not None


def test_plain_market_order_raises_compliance_violation_by_default():
    adapter = PaperBrokerAdapter()
    engine = ExecutionEngine(adapter)
    auth = authorization()
    market_request = ExecutionEngine.from_authorization(
        auth,
        decision_id="market-blocked-001",
        order_type=OrderType.MARKET,
    )

    with pytest.raises(ComplianceViolationError, match="Plain MARKET orders are forbidden"):
        engine.submit(market_request)


def test_unapproved_authorization_cannot_create_order():
    auth = ExecutionAuthorization(
        timestamp=TS,
        symbol="ITC",
        direction=StrategyDirection.LONG,
        status=ExecutionAuthorizationStatus.BLOCKED,
        reason="blocked",
        risk_version="RISK-v1.0",
    )

    with pytest.raises(ValueError, match="requires AUTHORIZED"):
        ExecutionEngine.from_authorization(
            auth,
            decision_id="blocked-decision",
        )


def test_execution_requires_exact_risk_quantity():
    adapter = PaperBrokerAdapter()
    engine = ExecutionEngine(adapter)
    auth = authorization(quantity=100.0)
    request = ExecutionEngine.from_authorization(
        auth,
        decision_id="decision-exact-size",
    )

    with pytest.raises(ValueError, match="exactly equal"):
        bad_request = OrderRequest(
            client_order_id=request.client_order_id,
            decision_id=request.decision_id,
            symbol=request.symbol,
            side=request.side,
            quantity=101.0,
            authorization=auth,
        )
        engine.validate(bad_request)


def test_order_submission_is_idempotent():
    adapter = PaperBrokerAdapter()
    engine = ExecutionEngine(adapter)
    request = order_request()

    first = engine.submit(request)
    second = engine.submit(request)

    assert first.snapshot.broker_order_id == second.snapshot.broker_order_id
    assert len(engine.journal) == 1


def test_paper_order_is_filled_and_journaled():
    adapter = PaperBrokerAdapter(
        price_provider=lambda _order: 200.0,
    )
    engine = ExecutionEngine(adapter)
    result = engine.submit(order_request())

    assert result.accepted
    assert result.filled
    assert result.snapshot.filled_quantity == 100.0
    assert result.snapshot.average_fill_price is not None
    assert len(engine.fills(order_request().client_order_id)) == 1


def test_partial_fill_is_preserved():
    adapter = PaperBrokerAdapter(
        config=PaperAdapterConfig(
            partial_fill_ratio=0.4,
            slippage_bps=0.0,
            fee_bps=0.0,
        )
    )
    engine = ExecutionEngine(adapter)
    result = engine.submit(order_request())

    assert result.snapshot.status is OrderStatus.PARTIALLY_FILLED
    assert result.snapshot.filled_quantity == 40.0


@pytest.mark.parametrize(
    "terminal_status",
    [
        OrderStatus.FILLED,
        OrderStatus.CANCELLED,
        OrderStatus.EXPIRED,
        OrderStatus.REJECTED_BROKER,
        OrderStatus.FAILED,
    ],
)
def test_terminal_broker_states_can_become_unknown_on_refresh_loss(
    terminal_status: OrderStatus,
):
    assert OrderStateMachine.transition(
        terminal_status,
        OrderStatus.UNKNOWN,
    ) is OrderStatus.UNKNOWN


def test_refresh_marks_missing_broker_state_unknown():
    adapter = PaperBrokerAdapter()
    engine = ExecutionEngine(adapter)
    request = order_request()
    engine.submit(request)
    adapter._orders.pop(request.client_order_id)

    refreshed = engine.refresh(request.client_order_id)

    assert refreshed.status is OrderStatus.UNKNOWN


def test_cancel_persists_broker_state():
    adapter = PaperBrokerAdapter(
        config=PaperAdapterConfig(partial_fill_ratio=0.5)
    )
    engine = ExecutionEngine(adapter)
    request = order_request()
    engine.submit(request)

    cancelled = engine.cancel(request.client_order_id)

    assert cancelled.status is OrderStatus.CANCELLED


def test_position_reconciliation_detects_match_and_mismatch():
    adapter = PaperBrokerAdapter(
        config=PaperAdapterConfig(
            slippage_bps=0.0,
            fee_bps=0.0,
        )
    )
    engine = ExecutionEngine(adapter)
    request = order_request()
    engine.submit(request)

    broker_positions = adapter.positions()

    assert engine.reconcile_positions(broker_positions)

    altered = tuple(
        type(position)(
            symbol=position.symbol,
            quantity=position.quantity + 1.0,
            average_price=position.average_price,
        )
        for position in broker_positions
    )

    assert not engine.reconcile_positions(altered)


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (OrderStatus.CREATED, OrderStatus.VALIDATED),
        (OrderStatus.VALIDATED, OrderStatus.SUBMITTING),
        (OrderStatus.SUBMITTING, OrderStatus.SUBMITTED),
        (OrderStatus.SUBMITTED, OrderStatus.ACKNOWLEDGED),
        (OrderStatus.ACKNOWLEDGED, OrderStatus.PARTIALLY_FILLED),
        (OrderStatus.PARTIALLY_FILLED, OrderStatus.FILLED),
        (OrderStatus.OPEN, OrderStatus.CANCEL_PENDING),
        (OrderStatus.CANCEL_PENDING, OrderStatus.CANCELLED),
    ],
)
def test_valid_order_state_transitions(current: OrderStatus, target: OrderStatus):
    assert OrderStateMachine.transition(current, target) is target


def test_invalid_order_state_transition_rejected():
    with pytest.raises(ValueError, match="invalid order transition"):
        OrderStateMachine.transition(
            OrderStatus.FILLED,
            OrderStatus.SUBMITTED,
        )


def test_short_authorization_maps_to_sell():
    auth = authorization(
        direction=StrategyDirection.SHORT,
        quantity=25.0,
    )
    request = ExecutionEngine.from_authorization(
        auth,
        decision_id="short-decision",
    )

    assert request.side is OrderSide.SELL
    assert request.quantity == 25.0



def test_short_paper_execution_creates_signed_short_position():
    adapter = PaperBrokerAdapter(
        config=PaperAdapterConfig(
            slippage_bps=0.0,
            fee_bps=0.0,
        ),
        price_provider=lambda _order: 150.0,
    )
    engine = ExecutionEngine(adapter)
    auth = authorization(
        direction=StrategyDirection.SHORT,
        quantity=20.0,
    )
    request = ExecutionEngine.from_authorization(
        auth,
        decision_id="short-paper",
    )

    result = engine.submit(request)

    assert result.filled
    positions = adapter.positions()
    assert len(positions) == 1
    assert positions[0].symbol == "ITC"
    assert positions[0].quantity == -20.0
    assert positions[0].average_price == 150.0


def test_lifecycle_events_are_recorded_in_order():
    adapter = PaperBrokerAdapter()
    engine = ExecutionEngine(adapter)

    result = engine.submit(order_request())

    events = engine.events

    assert [event.to_status for event in events] == [
        OrderStatus.VALIDATED,
        OrderStatus.SUBMITTING,
        OrderStatus.FILLED,
    ]
    assert result.snapshot.status is OrderStatus.FILLED


def test_execution_persists_observed_latency_in_snapshot_and_metrics():
    adapter = PaperBrokerAdapter()
    engine = ExecutionEngine(adapter)
    result = engine.submit(order_request())

    assert result.latency_ms >= 0.0
    snapshot = engine.get_order(order_request().client_order_id)
    assert snapshot is not None
    assert snapshot.latency_ms == result.latency_ms
    assert engine.metrics().average_latency_ms == result.latency_ms


@pytest.mark.parametrize("latency", [float("nan"), float("inf"), -1.0])
def test_order_snapshot_rejects_invalid_latency(latency: float):
    with pytest.raises(ValueError, match="latency_ms"):
        OrderSnapshot(
            broker_order_id="PAPER-1",
            client_order_id="SB-latency",
            status=OrderStatus.FILLED,
            requested_quantity=1.0,
            filled_quantity=1.0,
            average_fill_price=100.0,
            latency_ms=latency,
        )


def test_execution_metrics_include_fills_and_fees():
    adapter = PaperBrokerAdapter(
        config=PaperAdapterConfig(
            slippage_bps=0.0,
            fee_bps=2.0,
        ),
        price_provider=lambda _order: 100.0,
    )
    engine = ExecutionEngine(adapter)

    engine.submit(order_request())
    metrics = engine.metrics()

    assert metrics.orders == 1
    assert metrics.filled_orders == 1
    assert metrics.requested_quantity == 100.0
    assert metrics.filled_quantity == 100.0
    assert metrics.fill_ratio == 1.0
    assert metrics.total_fees > 0.0


def test_unknown_recovery_resolves_from_authoritative_broker_state():
    class RecoveringAdapter(PaperBrokerAdapter):
        def __init__(self):
            super().__init__()
            self.fail_once = True

        def submit(self, order):
            if self.fail_once:
                self.fail_once = False
                raise ConnectionError("ack timeout")
            return super().submit(order)

    adapter = RecoveringAdapter()
    engine = ExecutionEngine(adapter)
    request = order_request()

    first = engine.submit(request)
    assert first.snapshot.status is OrderStatus.UNKNOWN
    assert len(adapter._orders) == 0

    # Recovery must query broker state and must not blindly resubmit.
    recovered = engine.recover_unknown(request.client_order_id)
    assert recovered.status is OrderStatus.UNKNOWN
    assert len(adapter._orders) == 0
    assert engine.unknown_orders() == (recovered,)


def test_unknown_recovery_accepts_late_broker_ack_without_duplicate_submit():
    class LateAckAdapter(PaperBrokerAdapter):
        def submit(self, order):
            snapshot = super().submit(order)
            raise ConnectionError("ack lost after broker accepted order")

    adapter = LateAckAdapter()
    engine = ExecutionEngine(adapter)
    request = order_request()

    first = engine.submit(request)
    assert first.snapshot.status is OrderStatus.UNKNOWN
    assert len(adapter._orders) == 1

    recovered = engine.recover_unknown(request.client_order_id)
    assert recovered.status is OrderStatus.FILLED
    assert len(adapter._orders) == 1
    assert engine.get_order(request.client_order_id) is recovered


def test_exit_order_cannot_exceed_current_position():
    adapter = PaperBrokerAdapter(
        config=PaperAdapterConfig(slippage_bps=0.0, fee_bps=0.0),
        price_provider=lambda _order: 100.0,
    )
    engine = ExecutionEngine(adapter)

    entry = engine.submit(order_request())
    assert entry.filled
    position = adapter.positions()[0]

    exit_auth = authorization(
        direction=StrategyDirection.SHORT,
        quantity=100.0,
    )
    exit_request = ExecutionEngine.from_exit_authorization(
        exit_auth,
        decision_id="exit-decision",
        position=position,
    )

    assert exit_request.purpose == "EXIT"
    assert exit_request.side is OrderSide.SELL
    assert exit_request.quantity == position.quantity

    with pytest.raises(ValueError, match="exceed"):
        ExecutionEngine.from_exit_authorization(
            exit_auth,
            decision_id="exit-too-large",
            position=position,
            quantity=101.0,
        )


def test_exit_order_is_idempotent_and_closes_position():
    adapter = PaperBrokerAdapter(
        config=PaperAdapterConfig(slippage_bps=0.0, fee_bps=0.0),
        price_provider=lambda _order: 100.0,
    )
    engine = ExecutionEngine(adapter)

    engine.submit(order_request())
    position = adapter.positions()[0]
    exit_auth = authorization(
        direction=StrategyDirection.SHORT,
        quantity=position.quantity,
    )
    request = ExecutionEngine.from_exit_authorization(
        exit_auth,
        decision_id="exit-idempotent",
        position=position,
    )

    first = engine.submit(request)
    second = engine.submit(request)

    assert first.filled
    assert second.snapshot.broker_order_id == first.snapshot.broker_order_id
    assert adapter.positions() == ()


def test_execution_events_preserve_decision_and_intent_lineage():
    engine = ExecutionEngine(PaperBrokerAdapter())
    request = order_request()
    result = engine.submit(request)

    assert result.request.purpose == "ENTRY"
    assert engine.events[-1].decision_id == request.decision_id
    assert engine.events[-1].purpose == "ENTRY"

    position = engine.adapter.positions()[0]
    exit_auth = authorization(
        direction=StrategyDirection.SHORT,
        quantity=position.quantity,
    )
    exit_request = ExecutionEngine.from_exit_authorization(
        exit_auth,
        decision_id="lineage-exit",
        position=position,
    )
    engine.submit(exit_request)

    exit_events = tuple(
        event for event in engine.events
        if event.client_order_id == exit_request.client_order_id
    )
    assert exit_events
    assert all(event.decision_id == "lineage-exit" for event in exit_events)
    assert all(event.purpose == "EXIT" for event in exit_events)


@pytest.mark.parametrize("quantity", [float("nan"), float("inf"), float("-inf")])
def test_order_request_rejects_non_finite_quantity(quantity: float) -> None:
    """Reject non-finite quantities before they can reach a broker."""
    auth = authorization()
    with pytest.raises(ValueError, match="positive and finite"):
        OrderRequest(
            client_order_id="SB-nonfinite",
            decision_id="nonfinite",
            symbol="ITC",
            side=OrderSide.BUY,
            quantity=quantity,
            authorization=auth,
        )


@pytest.mark.parametrize("price", [float("nan"), float("inf"), float("-inf")])
def test_paper_adapter_rejects_non_finite_price(price: float) -> None:
    """Provider output must never inject NaN/Infinity into fills."""
    adapter = PaperBrokerAdapter(price_provider=lambda _order: price)
    engine = ExecutionEngine(adapter)
    result = engine.submit(order_request())
    assert result.snapshot.status is OrderStatus.UNKNOWN
    assert result.error is not None
    assert "positive and finite" in result.error


def test_unknown_refresh_preserves_persisted_latency():
    adapter = PaperBrokerAdapter()
    engine = ExecutionEngine(adapter)
    request = order_request()
    result = engine.submit(request)
    assert result.latency_ms >= 0.0

    adapter._orders.pop(request.client_order_id)
    refreshed = engine.refresh(request.client_order_id)

    assert refreshed.status is OrderStatus.UNKNOWN
    assert refreshed.latency_ms == result.latency_ms


def test_repeated_missing_broker_refresh_stays_unknown() -> None:
    """Repeated UNKNOWN refreshes are idempotent and do not create an invalid transition."""
    adapter = PaperBrokerAdapter()
    engine = ExecutionEngine(adapter)
    request = order_request()
    engine.submit(request)
    adapter._orders.pop(request.client_order_id)

    first = engine.refresh(request.client_order_id)
    second = engine.refresh(request.client_order_id)

    assert first.status is OrderStatus.UNKNOWN
    assert second.status is OrderStatus.UNKNOWN
    assert len(engine.journal) == 1


def test_partial_exit_reduces_signed_position_without_reversing():
    adapter = PaperBrokerAdapter(
        config=PaperAdapterConfig(slippage_bps=0.0, fee_bps=0.0),
        price_provider=lambda _order: 100.0,
    )
    engine = ExecutionEngine(adapter)

    entry_auth = authorization(
        direction=StrategyDirection.LONG,
        quantity=100.0,
    )
    entry = engine.submit(
        ExecutionEngine.from_authorization(
            entry_auth,
            decision_id="partial-exit-entry",
        )
    )
    assert entry.filled

    position = adapter.positions()[0]
    exit_auth = authorization(
        direction=StrategyDirection.SHORT,
        quantity=40.0,
    )
    exit = engine.submit(
        ExecutionEngine.from_exit_authorization(
            exit_auth,
            decision_id="partial-exit-long",
            position=position,
            quantity=40.0,
        )
    )

    assert exit.filled
    assert adapter.positions() == (
        type(position)(
            symbol="ITC",
            quantity=60.0,
            average_price=100.0,
        ),
    )


def test_partial_short_exit_reduces_signed_position_without_reversing():
    adapter = PaperBrokerAdapter(
        config=PaperAdapterConfig(slippage_bps=0.0, fee_bps=0.0),
        price_provider=lambda _order: 100.0,
    )
    engine = ExecutionEngine(adapter)

    entry_auth = authorization(
        direction=StrategyDirection.SHORT,
        quantity=100.0,
    )
    entry = engine.submit(
        ExecutionEngine.from_authorization(
            entry_auth,
            decision_id="partial-short-entry",
        )
    )
    assert entry.filled

    position = adapter.positions()[0]
    exit_auth = authorization(
        direction=StrategyDirection.LONG,
        quantity=30.0,
    )
    exit = engine.submit(
        ExecutionEngine.from_exit_authorization(
            exit_auth,
            decision_id="partial-short-exit",
            position=position,
            quantity=30.0,
        )
    )

    assert exit.filled
    assert adapter.positions() == (
        type(position)(
            symbol="ITC",
            quantity=-70.0,
            average_price=100.0,
        ),
    )
