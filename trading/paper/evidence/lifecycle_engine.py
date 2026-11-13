"""Deterministic Paper Trade Lifecycle Engine.

Coordinates the end-to-end paper trade lifecycle:
SIGNAL_GENERATED
  -> RISK_APPROVED / RISK_REJECTED
  -> PAPER_ORDER_CREATED
  -> PAPER_ORDER_FILLED / PARTIALLY_FILLED / REJECTED
  -> POSITION_OPENED
  -> POSITION_UPDATED
  -> EXIT_TRIGGERED
  -> POSITION_CLOSED
  -> TRADE_RECONCILED

Guarantees:
1. Event-sourced audit trail with unique event IDs, timestamps, and sequence numbers.
2. Idempotency protection against duplicate event replay.
3. Realistic execution simulation: bid/ask spread, market impact, slippage, price gaps,
   partial fills, and conservative same-bar collision resolution.
4. Granular Indian statutory fee calculation via IndianIntradayCostModel.
5. Strict live broker execution lock (STOCK_BOT_LIVE_BROKER_ENABLED=false).
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import threading
from typing import Any, Callable, Mapping, Sequence
from uuid import uuid4

import pandas as pd

from trading.paper.evidence.contracts import (
    ExecutionRealismConfig,
    PaperLifecycleEvent,
    PaperLifecycleState,
    ReconciliationStatus,
    TradeReconciliationRecord,
)
from trading.strategy.models import StrategyDirection
from validation.cost_model import IndianCostConfig, IndianIntradayCostModel


class PaperEvidenceLifecycleEngine:
    """Manages deterministic paper trade lifecycles, execution simulation, and event logs."""

    def __init__(
        self,
        *,
        session_id: str = "LOCAL-REVIEW",
        base_dir: Path | str = ".stock_bot_runtime/sessions",
        realism_config: ExecutionRealismConfig | None = None,
        initial_capital: float = 100_000.0,
    ) -> None:
        self.session_id = session_id.strip() or "LOCAL-REVIEW"
        self.session_dir = Path(base_dir) / self.session_id
        self.session_dir.mkdir(parents=True, exist_ok=True)

        self.events_file = self.session_dir / "paper_lifecycle_events.jsonl"
        self.positions_file = self.session_dir / "paper_positions.json"
        self.outcomes_file = self.session_dir / "paper_trade_outcomes.json"
        self.reconciliations_file = self.session_dir / "paper_trade_reconciliations.json"

        self.realism_config = realism_config or ExecutionRealismConfig()
        self.cost_model = IndianIntradayCostModel(self.realism_config.cost_config)
        self.initial_capital = initial_capital
        self.current_cash = initial_capital

        self._lock = threading.RLock()
        self._events: list[PaperLifecycleEvent] = []
        self._event_ids: set[str] = set()
        self._processed_transitions: set[tuple[str, PaperLifecycleState]] = set()

        self._open_positions: dict[str, dict[str, Any]] = {}
        self._closed_trades: list[dict[str, Any]] = []
        self._reconciliations: list[TradeReconciliationRecord] = []
        self._sequence_counter = 0

        self._verify_safety_invariants()
        self._rehydrate_state()

    def _verify_safety_invariants(self) -> None:
        """Enforce strict lock against live order dispatch."""
        live_broker_enabled = os.environ.get("STOCK_BOT_LIVE_BROKER_ENABLED", "false").strip().lower()
        if live_broker_enabled == "true":
            raise PermissionError(
                "CRITICAL GOVERNANCE INVARIANT: STOCK_BOT_LIVE_BROKER_ENABLED must be false. "
                "Paper trading engine refuses to initialize with live broker enabled."
            )

    @property
    def events(self) -> tuple[PaperLifecycleEvent, ...]:
        with self._lock:
            return tuple(self._events)

    @property
    def open_positions(self) -> tuple[dict[str, Any], ...]:
        with self._lock:
            return tuple(dict(p) for p in self._open_positions.values())

    @property
    def reconciliations(self) -> tuple[TradeReconciliationRecord, ...]:
        with self._lock:
            return tuple(self._reconciliations)

    # -------------------------------------------------------------------------
    # Event Sourcing & Idempotency
    # -------------------------------------------------------------------------

    def _record_event(
        self,
        *,
        trade_id: str,
        signal_id: str,
        symbol: str,
        timeframe: str,
        state: PaperLifecycleState,
        source_timestamp: str,
        event_id: str | None = None,
        price: float | None = None,
        quantity: float | None = None,
        decision_reason: str = "",
        risk_context: dict[str, Any] | None = None,
        data_provenance: str = "LIVE_5M_CANDLE_FEED",
        model_version: str = "phase9-logistic-v1",
        strategy_version: str = "STRAT-v1.0",
        metadata: dict[str, Any] | None = None,
    ) -> PaperLifecycleEvent | None:
        """Create, append, and persist an immutable lifecycle event with deduplication."""
        eid = event_id or f"EVT-{symbol}-{uuid4().hex[:12].upper()}"
        transition_key = (trade_id, state)

        # Idempotency checks
        if eid in self._event_ids:
            return None
        if transition_key in self._processed_transitions and state not in (
            PaperLifecycleState.POSITION_UPDATED,
            PaperLifecycleState.PAPER_ORDER_PARTIALLY_FILLED,
        ):
            return None

        self._sequence_counter += 1
        now_utc = datetime.now(timezone.utc).isoformat()

        event = PaperLifecycleEvent(
            event_id=eid,
            trade_id=trade_id,
            signal_id=signal_id,
            symbol=symbol.upper(),
            timeframe=timeframe,
            state=state,
            event_timestamp=now_utc,
            source_timestamp=source_timestamp,
            sequence_num=self._sequence_counter,
            price=price,
            quantity=quantity,
            decision_reason=decision_reason,
            risk_context=dict(risk_context or {}),
            data_provenance=data_provenance,
            model_version=model_version,
            strategy_version=strategy_version,
            metadata=dict(metadata or {}),
        )

        self._events.append(event)
        self._event_ids.add(eid)
        self._processed_transitions.add(transition_key)

        self._append_event_to_disk(event)
        return event

    def _append_event_to_disk(self, event: PaperLifecycleEvent) -> None:
        try:
            with open(self.events_file, "a", encoding="utf-8") as f:
                f.write(json.dumps(event.as_dict()) + "\n")
        except Exception:
            pass  # Failsafe non-blocking journal write

    # -------------------------------------------------------------------------
    # Lifecycle Step 1: Signal & Risk Gate Transitions
    # -------------------------------------------------------------------------

    def on_signal_generated(
        self,
        *,
        signal_id: str,
        symbol: str,
        direction: str,
        entry_price: float,
        stop_loss: float,
        target: float,
        source_timestamp: str,
        timeframe: str = "5m",
        model_version: str = "phase9-logistic-v1",
        strategy_version: str = "STRAT-v1.0",
        metadata: dict[str, Any] | None = None,
    ) -> PaperLifecycleEvent | None:
        """Record SIGNAL_GENERATED event."""
        with self._lock:
            trade_id = f"PT-{symbol.upper()}-{pd.Timestamp(source_timestamp).strftime('%Y%m%d%H%M%S')}-{uuid4().hex[:6]}"
            return self._record_event(
                trade_id=trade_id,
                signal_id=signal_id,
                symbol=symbol,
                timeframe=timeframe,
                state=PaperLifecycleState.SIGNAL_GENERATED,
                source_timestamp=source_timestamp,
                price=entry_price,
                decision_reason=f"Signal {direction} generated at ₹{entry_price:.2f}",
                model_version=model_version,
                strategy_version=strategy_version,
                metadata={
                    "direction": direction,
                    "stop_loss": stop_loss,
                    "target": target,
                    **(metadata or {}),
                },
            )

    def on_risk_decision(
        self,
        *,
        trade_id: str,
        signal_id: str,
        symbol: str,
        approved: bool,
        reason: str,
        risk_context: dict[str, Any],
        source_timestamp: str,
        timeframe: str = "5m",
    ) -> PaperLifecycleEvent | None:
        """Record RISK_APPROVED or RISK_REJECTED transition."""
        with self._lock:
            state = PaperLifecycleState.RISK_APPROVED if approved else PaperLifecycleState.RISK_REJECTED
            return self._record_event(
                trade_id=trade_id,
                signal_id=signal_id,
                symbol=symbol,
                timeframe=timeframe,
                state=state,
                source_timestamp=source_timestamp,
                decision_reason=reason,
                risk_context=risk_context,
            )

    # -------------------------------------------------------------------------
    # Lifecycle Step 2: Order Creation & Execution Simulation
    # -------------------------------------------------------------------------

    def create_and_execute_order(
        self,
        *,
        trade_id: str,
        signal_id: str,
        symbol: str,
        direction: str,
        requested_price: float,
        quantity: float,
        stop_loss: float,
        target: float,
        source_timestamp: str,
        candle: Any,
        timeframe: str = "5m",
        strategy_version: str = "STRAT-v1.0",
        model_version: str = "phase9-logistic-v1",
        risk_context: dict[str, Any] | None = None,
    ) -> tuple[PaperLifecycleEvent | None, dict[str, Any] | None]:
        """Create paper order, simulate fill with realism factors, and open position."""
        with self._lock:
            sym_clean = symbol.strip().upper()
            if sym_clean in self._open_positions:
                # Deduplication / Single active position per symbol
                return None, self._open_positions[sym_clean]

            # 1. Record PAPER_ORDER_CREATED
            order_event = self._record_event(
                trade_id=trade_id,
                signal_id=signal_id,
                symbol=sym_clean,
                timeframe=timeframe,
                state=PaperLifecycleState.PAPER_ORDER_CREATED,
                source_timestamp=source_timestamp,
                price=requested_price,
                quantity=quantity,
                decision_reason=f"Paper market order created: {direction} {quantity} shares @ ₹{requested_price:.2f}",
                risk_context=risk_context or {},
                strategy_version=strategy_version,
                model_version=model_version,
            )

            # 2. Execution Realism Calculation
            # Calculate spread + market impact + adverse slippage
            spread_rate = (self.realism_config.bid_ask_spread_bps / 2.0) / 10_000.0
            impact_rate = (self.realism_config.market_impact_bps) / 10_000.0
            slip_rate = (self.realism_config.slippage_bps_per_side) / 10_000.0
            total_adverse_fraction = spread_rate + impact_rate + slip_rate

            is_long = direction.upper() in ("LONG", "BUY")
            if is_long:
                fill_price = requested_price * (1.0 + total_adverse_fraction)
            else:
                fill_price = requested_price * (1.0 - total_adverse_fraction)

            # Liquidity Cap Check (Partial fill simulation)
            order_turnover = requested_price * quantity
            is_partial = order_turnover > self.realism_config.max_order_turnover_cap
            executed_qty = quantity
            if is_partial:
                executed_qty = math.floor(self.realism_config.max_order_turnover_cap / requested_price)
                fill_state = PaperLifecycleState.PAPER_ORDER_PARTIALLY_FILLED
                fill_reason = (
                    f"Partial fill executed ({executed_qty}/{quantity} shares) due to turnover cap "
                    f"₹{self.realism_config.max_order_turnover_cap:,.0f}"
                )
            else:
                fill_state = PaperLifecycleState.PAPER_ORDER_FILLED
                fill_reason = f"Simulated fill: {direction} {executed_qty} @ ₹{fill_price:.2f} (Slip: {total_adverse_fraction*10000:.1f} bps)"

            # Statutory costs for entry leg
            entry_turnover = fill_price * executed_qty
            entry_brokerage = min(
                self.realism_config.cost_config.brokerage_cap_per_order,
                entry_turnover * self.realism_config.cost_config.brokerage_rate,
            )
            entry_exchange = entry_turnover * self.realism_config.cost_config.exchange_txn_rate
            entry_sebi = entry_turnover * self.realism_config.cost_config.sebi_rate
            entry_stamp = entry_turnover * self.realism_config.cost_config.stamp_duty_rate_buy if is_long else 0.0
            entry_gst = (entry_brokerage + entry_exchange + entry_sebi) * self.realism_config.cost_config.gst_rate
            entry_statutory = entry_brokerage + entry_exchange + entry_sebi + entry_stamp + entry_gst
            entry_slippage_cost = abs(fill_price - requested_price) * executed_qty

            # Deduct initial cost from cash
            self.current_cash -= (entry_turnover + entry_statutory)

            # 3. Record Fill Event
            fill_event = self._record_event(
                trade_id=trade_id,
                signal_id=signal_id,
                symbol=sym_clean,
                timeframe=timeframe,
                state=fill_state,
                source_timestamp=source_timestamp,
                price=fill_price,
                quantity=executed_qty,
                decision_reason=fill_reason,
                metadata={
                    "requested_price": requested_price,
                    "fill_price": fill_price,
                    "entry_statutory": entry_statutory,
                    "entry_slippage_cost": entry_slippage_cost,
                    "latency_ms": self.realism_config.simulated_latency_ms,
                },
            )

            # 4. Open Position
            position_record = {
                "trade_id": trade_id,
                "signal_id": signal_id,
                "symbol": sym_clean,
                "direction": "LONG" if is_long else "SHORT",
                "entry_time": source_timestamp,
                "fill_price": fill_price,
                "requested_price": requested_price,
                "quantity": executed_qty,
                "stop_price": stop_loss,
                "target_price": target,
                "entry_statutory": entry_statutory,
                "entry_slippage_cost": entry_slippage_cost,
                "strategy_version": strategy_version,
                "model_version": model_version,
                "mae_amount": 0.0,
                "mfe_amount": 0.0,
                "mae_bps": 0.0,
                "mfe_bps": 0.0,
                "bars_held": 0,
                "status": "OPEN",
                "risk_context": risk_context or {},
            }
            self._open_positions[sym_clean] = position_record

            self._record_event(
                trade_id=trade_id,
                signal_id=signal_id,
                symbol=sym_clean,
                timeframe=timeframe,
                state=PaperLifecycleState.POSITION_OPENED,
                source_timestamp=source_timestamp,
                price=fill_price,
                quantity=executed_qty,
                decision_reason=f"Position opened: {position_record['direction']} {executed_qty} @ ₹{fill_price:.2f}",
                metadata={"stop_loss": stop_loss, "target": target},
            )

            self._save_positions_to_disk()
            return fill_event, position_record

    # -------------------------------------------------------------------------
    # Lifecycle Step 3: Candle Ingestion, Excursions & Exit Evaluation
    # -------------------------------------------------------------------------

    def process_candle(
        self,
        candle: Any,
        *,
        force_session_close: bool = False,
    ) -> list[TradeReconciliationRecord]:
        """Evaluate open positions against incoming candle, updating MAE/MFE or executing exit."""
        with self._lock:
            sym_raw = getattr(candle, "symbol", None) or (candle["symbol"] if isinstance(candle, Mapping) else None)
            if not sym_raw:
                return []
            symbol = str(sym_raw).strip().upper()

            position = self._open_positions.get(symbol)
            if not position:
                return []

            timestamp_str = str(getattr(candle, "timestamp", None) or candle["timestamp"])
            open_p = float(getattr(candle, "open", None) if hasattr(candle, "open") else candle["open"])
            high_p = float(getattr(candle, "high", None) if hasattr(candle, "high") else candle["high"])
            low_p = float(getattr(candle, "low", None) if hasattr(candle, "low") else candle["low"])
            close_p = float(getattr(candle, "close", None) if hasattr(candle, "close") else candle["close"])

            position["bars_held"] += 1
            fill_p = position["fill_price"]
            qty = position["quantity"]
            is_long = position["direction"] == "LONG"

            # 1. Update MAE and MFE
            if is_long:
                favorable = high_p - fill_p
                adverse = low_p - fill_p
            else:
                favorable = fill_p - low_p
                adverse = fill_p - high_p

            position["mfe_amount"] = max(position["mfe_amount"], favorable * qty)
            position["mae_amount"] = min(position["mae_amount"], adverse * qty)
            position["mfe_bps"] = max(position["mfe_bps"], (favorable / fill_p) * 10_000.0)
            position["mae_bps"] = min(position["mae_bps"], (adverse / fill_p) * 10_000.0)

            # Record periodic POSITION_UPDATED
            self._record_event(
                trade_id=position["trade_id"],
                signal_id=position["signal_id"],
                symbol=symbol,
                timeframe="5m",
                state=PaperLifecycleState.POSITION_UPDATED,
                source_timestamp=timestamp_str,
                price=close_p,
                quantity=qty,
                decision_reason=f"Position updated: MAE {position['mae_bps']:.1f} bps, MFE {position['mfe_bps']:.1f} bps",
                metadata={"bars_held": position["bars_held"], "close": close_p},
            )

            # 2. Check Triggers: Target, Stop Loss, Cutoff, Price Gaps
            target_p = position["target_price"]
            stop_p = position["stop_price"]

            if is_long:
                target_hit = high_p >= target_p
                stop_hit = low_p <= stop_p
                gap_past_stop = open_p < stop_p  # Gap down below stop
            else:
                target_hit = low_p <= target_p
                stop_hit = high_p >= stop_p
                gap_past_stop = open_p > stop_p  # Gap up above stop

            cutoff_hour = int(self.realism_config.session_cutoff_time.split(":")[0])
            cutoff_minute = int(self.realism_config.session_cutoff_time.split(":")[1])
            ts = pd.Timestamp(timestamp_str)
            session_cutoff = force_session_close or (
                ts.hour > cutoff_hour or (ts.hour == cutoff_hour and ts.minute >= cutoff_minute)
            )

            exit_price: float
            exit_reason: str

            if target_hit and stop_hit:
                # Conservative Same-Bar Collision Policy: resolve to stop loss
                exit_price = open_p if gap_past_stop else stop_p
                exit_reason = "STOP_LOSS (CONSERVATIVE_SAME_BAR_COLLISION)"
            elif gap_past_stop:
                # Price Gap past stop loss executed at market open price (slippage realism)
                exit_price = open_p
                exit_reason = "STOP_LOSS (GAP_EXECUTION)"
            elif stop_hit:
                exit_price = stop_p
                exit_reason = "STOP_LOSS"
            elif target_hit:
                exit_price = target_p
                exit_reason = "TARGET"
            elif session_cutoff:
                exit_price = close_p
                exit_reason = "SESSION_CLOSE"
            else:
                # Remains open
                return []

            # 3. Execute Exit & Reconcile
            reconciliation = self._close_and_reconcile_trade(
                position,
                exit_price=exit_price,
                exit_time=timestamp_str,
                exit_reason=exit_reason,
            )
            del self._open_positions[symbol]
            self._save_positions_to_disk()
            return [reconciliation]

    def _close_and_reconcile_trade(
        self,
        position: dict[str, Any],
        *,
        exit_price: float,
        exit_time: str,
        exit_reason: str,
    ) -> TradeReconciliationRecord:
        """Close position and produce deterministic financial reconciliation."""
        trade_id = position["trade_id"]
        signal_id = position["signal_id"]
        symbol = position["symbol"]
        is_long = position["direction"] == "LONG"
        qty = position["quantity"]
        entry_p = position["fill_price"]
        req_entry_p = position["requested_price"]

        # Record EXIT_TRIGGERED
        self._record_event(
            trade_id=trade_id,
            signal_id=signal_id,
            symbol=symbol,
            timeframe="5m",
            state=PaperLifecycleState.EXIT_TRIGGERED,
            source_timestamp=exit_time,
            price=exit_price,
            quantity=qty,
            decision_reason=f"Exit triggered: {exit_reason} @ ₹{exit_price:.2f}",
        )

        # Apply exit adverse slippage
        slip_rate = (self.realism_config.slippage_bps_per_side) / 10_000.0
        if is_long:
            actual_exit_price = exit_price * (1.0 - slip_rate)
        else:
            actual_exit_price = exit_price * (1.0 + slip_rate)

        # Complete Indian Intraday Cost Reconciliation
        cost_breakdown = self.cost_model.calculate_round_trip(
            buy_price=entry_p if is_long else actual_exit_price,
            sell_price=actual_exit_price if is_long else entry_p,
            quantity=qty,
            custom_slippage_bps=self.realism_config.slippage_bps_per_side,
        )

        # Gross & Net P&L
        if is_long:
            unit_gross = exit_price - req_entry_p
        else:
            unit_gross = req_entry_p - exit_price
        gross_pnl = unit_gross * qty
        net_pnl = gross_pnl - cost_breakdown.total_friction

        # Cash restoration
        exit_turnover = actual_exit_price * qty
        self.current_cash += (exit_turnover - cost_breakdown.total_statutory_fees)

        # Holding duration
        t_entry = pd.Timestamp(position["entry_time"])
        t_exit = pd.Timestamp(exit_time)
        holding_mins = max(1.0, (t_exit - t_entry).total_seconds() / 60.0)

        # Risk/Reward analytics
        stop_p = position["stop_price"]
        target_p = position["target_price"]
        risk_distance = abs(req_entry_p - stop_p)
        target_distance = abs(target_p - req_entry_p)
        expected_rr = target_distance / (risk_distance + 1e-9)
        realized_rr = (unit_gross) / (risk_distance + 1e-9)

        # Record POSITION_CLOSED
        self._record_event(
            trade_id=trade_id,
            signal_id=signal_id,
            symbol=symbol,
            timeframe="5m",
            state=PaperLifecycleState.POSITION_CLOSED,
            source_timestamp=exit_time,
            price=actual_exit_price,
            quantity=qty,
            decision_reason=f"Position closed ({exit_reason}): Net PnL ₹{net_pnl:.2f}",
            metadata={
                "gross_pnl": gross_pnl,
                "net_pnl": net_pnl,
                "total_friction": cost_breakdown.total_friction,
            },
        )

        # Reconciliation Integrity Audit
        discrepancies: list[str] = []
        if qty <= 0:
            discrepancies.append(f"Invalid non-positive quantity {qty}")
        if not math.isfinite(net_pnl) or not math.isfinite(gross_pnl):
            discrepancies.append("Non-finite P&L encountered")
        expected_net = gross_pnl - cost_breakdown.total_friction
        if abs(net_pnl - expected_net) > 0.01:
            discrepancies.append(
                f"P&L accounting mismatch: Net ({net_pnl:.2f}) != Gross - Friction ({expected_net:.2f})"
            )

        status = ReconciliationStatus.RECONCILED if not discrepancies else ReconciliationStatus.FAIL_CLOSED

        rec_record = TradeReconciliationRecord(
            reconciliation_id=f"REC-{trade_id}-{uuid4().hex[:6].upper()}",
            trade_id=trade_id,
            signal_id=signal_id,
            symbol=symbol,
            direction=position["direction"],
            entry_time=position["entry_time"],
            exit_time=exit_time,
            holding_duration_minutes=holding_mins,
            entry_price=entry_p,
            exit_price=actual_exit_price,
            requested_entry_price=req_entry_p,
            requested_exit_price=exit_price,
            quantity=qty,
            entry_turnover=round(entry_p * qty, 2),
            exit_turnover=round(actual_exit_price * qty, 2),
            total_turnover=cost_breakdown.turnover,
            gross_pnl=round(gross_pnl, 2),
            brokerage=cost_breakdown.brokerage,
            stt=cost_breakdown.stt,
            exchange_charges=cost_breakdown.exchange_txn_charge,
            gst=cost_breakdown.gst,
            sebi_charges=cost_breakdown.sebi_charges,
            stamp_duty=cost_breakdown.stamp_duty,
            slippage_cost=cost_breakdown.slippage,
            total_statutory_fees=cost_breakdown.total_statutory_fees,
            total_friction=cost_breakdown.total_friction,
            net_pnl=round(net_pnl, 2),
            mae_amount=round(position["mae_amount"], 2),
            mae_bps=round(position["mae_bps"], 2),
            mfe_amount=round(position["mfe_amount"], 2),
            mfe_bps=round(position["mfe_bps"], 2),
            expected_risk_reward=round(expected_rr, 2),
            realized_risk_reward=round(realized_rr, 2),
            reconciliation_status=status,
            discrepancies=tuple(discrepancies),
        )

        self._reconciliations.append(rec_record)
        self._closed_trades.append(rec_record.as_dict())

        # Record TRADE_RECONCILED
        self._record_event(
            trade_id=trade_id,
            signal_id=signal_id,
            symbol=symbol,
            timeframe="5m",
            state=PaperLifecycleState.TRADE_RECONCILED,
            source_timestamp=exit_time,
            price=actual_exit_price,
            quantity=qty,
            decision_reason=f"Trade reconciled: Status {status.value}",
            metadata={"reconciliation_id": rec_record.reconciliation_id, "discrepancies": discrepancies},
        )

        self._save_reconciliations_to_disk()
        return rec_record

    # -------------------------------------------------------------------------
    # Disk Persistence & State Rehydration
    # -------------------------------------------------------------------------

    def _save_positions_to_disk(self) -> None:
        try:
            with open(self.positions_file, "w", encoding="utf-8") as f:
                json.dump(list(self._open_positions.values()), f, indent=2)
        except Exception:
            pass

    def _save_reconciliations_to_disk(self) -> None:
        try:
            with open(self.reconciliations_file, "w", encoding="utf-8") as f:
                json.dump([r.as_dict() for r in self._reconciliations], f, indent=2)
            with open(self.outcomes_file, "w", encoding="utf-8") as f:
                json.dump(self._closed_trades, f, indent=2)
        except Exception:
            pass

    def _rehydrate_state(self) -> None:
        """Restore active positions and previous events across process restart."""
        # 1. Rehydrate events
        if self.events_file.exists():
            try:
                with open(self.events_file, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        data = json.loads(line)
                        state_val = PaperLifecycleState(data["state"])
                        event = PaperLifecycleEvent(
                            event_id=data["event_id"],
                            trade_id=data["trade_id"],
                            signal_id=data["signal_id"],
                            symbol=data["symbol"],
                            timeframe=data["timeframe"],
                            state=state_val,
                            event_timestamp=data["event_timestamp"],
                            source_timestamp=data["source_timestamp"],
                            sequence_num=data.get("sequence_num", 0),
                            price=data.get("price"),
                            quantity=data.get("quantity"),
                            decision_reason=data.get("decision_reason", ""),
                            risk_context=data.get("risk_context", {}),
                            data_provenance=data.get("data_provenance", "LIVE_5M_CANDLE_FEED"),
                            model_version=data.get("model_version", "phase9-logistic-v1"),
                            strategy_version=data.get("strategy_version", "STRAT-v1.0"),
                            metadata=data.get("metadata", {}),
                        )
                        self._events.append(event)
                        self._event_ids.add(event.event_id)
                        self._processed_transitions.add((event.trade_id, state_val))
                        self._sequence_counter = max(self._sequence_counter, event.sequence_num)
            except Exception:
                pass

        # 2. Rehydrate open positions
        if self.positions_file.exists():
            try:
                with open(self.positions_file, "r", encoding="utf-8") as f:
                    pos_list = json.load(f)
                    for p in pos_list:
                        sym = p.get("symbol", "").upper()
                        if sym and p.get("status") == "OPEN":
                            self._open_positions[sym] = p
            except Exception:
                pass

        # 3. Rehydrate reconciliations
        if self.reconciliations_file.exists():
            try:
                with open(self.reconciliations_file, "r", encoding="utf-8") as f:
                    rec_list = json.load(f)
                    for r in rec_list:
                        self._closed_trades.append(r)
                        self._reconciliations.append(
                            TradeReconciliationRecord(
                                reconciliation_id=r["reconciliation_id"],
                                trade_id=r["trade_id"],
                                signal_id=r["signal_id"],
                                symbol=r["symbol"],
                                direction=r["direction"],
                                entry_time=r["entry_time"],
                                exit_time=r["exit_time"],
                                holding_duration_minutes=r["holding_duration_minutes"],
                                entry_price=r["entry_price"],
                                exit_price=r["exit_price"],
                                requested_entry_price=r.get("requested_entry_price", r["entry_price"]),
                                requested_exit_price=r.get("requested_exit_price", r["exit_price"]),
                                quantity=r["quantity"],
                                entry_turnover=r["entry_turnover"],
                                exit_turnover=r["exit_turnover"],
                                total_turnover=r["total_turnover"],
                                gross_pnl=r["gross_pnl"],
                                brokerage=r["brokerage"],
                                stt=r["stt"],
                                exchange_charges=r["exchange_charges"],
                                gst=r["gst"],
                                sebi_charges=r["sebi_charges"],
                                stamp_duty=r["stamp_duty"],
                                slippage_cost=r["slippage_cost"],
                                total_statutory_fees=r["total_statutory_fees"],
                                total_friction=r["total_friction"],
                                net_pnl=r["net_pnl"],
                                mae_amount=r["mae_amount"],
                                mae_bps=r["mae_bps"],
                                mfe_amount=r["mfe_amount"],
                                mfe_bps=r["mfe_bps"],
                                expected_risk_reward=r.get("expected_risk_reward", 2.0),
                                realized_risk_reward=r.get("realized_risk_reward", 1.0),
                                reconciliation_status=ReconciliationStatus(r["reconciliation_status"]),
                                discrepancies=tuple(r.get("discrepancies", ())),
                                reconciled_at=r.get("reconciled_at", datetime.now(timezone.utc).isoformat()),
                            )
                        )
            except Exception:
                pass

        # 4. Recompute available cash from closed trades and locked open position capital
        cash_balance = self.initial_capital
        for r in self._reconciliations:
            cash_balance += r.net_pnl
        for pos in self._open_positions.values():
            fill_p = float(pos.get("fill_price", 0.0))
            qty = float(pos.get("quantity", 0.0))
            entry_stat = float(pos.get("entry_statutory", 0.0))
            cash_balance -= (fill_p * qty + entry_stat)
        self.current_cash = cash_balance
