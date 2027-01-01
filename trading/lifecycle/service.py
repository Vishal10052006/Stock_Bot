"""Authoritative Trade Lifecycle Tracking, State Transition & Journaling Service.

Manages trade acceptance, independent lifecycle monitoring, price event detection
(stop loss, targets, gaps, ambiguous candles), automatic failure investigations,
and performance attribution metrics.

Strict Governance Invariants:
1. ACCEPT TRADE records user intent and tracks execution. It NEVER places automated broker orders.
2. LIVE BROKER REMAINS LOCKED (STOCK_BOT_LIVE_BROKER_ENABLED=false).
3. Immutable historical records: original recommendation geometry is never overwritten.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import threading
from typing import Any, Mapping, Sequence
from uuid import uuid4

from journal.user_trading.models import TradeOutcomeStatus, UserTradeRecord
from journal.user_trading.reconciliation import UserTradeReconciliationService
from trading.investigation.failure_analyzer import (
    FailureInvestigationReport,
    PostTradeFailureInvestigator,
)
from trading.investigation.target_analyzer import (
    PostTradeTargetInvestigator,
    TargetHitReport,
)
from trading.lifecycle.contracts import (
    AcceptedTradeRecord,
    LifecycleEvent,
    PartialFillOrExit,
    TradeLifecycleStatus,
    TradeOutcome,
)

logger = logging.getLogger(__name__)

DEFAULT_LIFECYCLE_STORAGE_DIR = Path(".stock_bot_runtime/journal/accepted_trades")


class TradeLifecycleService:
    """Thread-safe, persistent Trade Lifecycle & Performance Service."""

    def __init__(
        self,
        storage_dir: Path | str | None = None,
        investigator: PostTradeFailureInvestigator | None = None,
        target_investigator: PostTradeTargetInvestigator | None = None,
        reconciliation_service: UserTradeReconciliationService | None = None,
    ) -> None:
        self.storage_dir = Path(storage_dir or DEFAULT_LIFECYCLE_STORAGE_DIR)
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.journal_file = self.storage_dir / "accepted_trades.jsonl"
        if not self.journal_file.exists():
            self.journal_file.touch()

        self._lock = threading.RLock()
        self.investigator = investigator or PostTradeFailureInvestigator()
        self.target_investigator = target_investigator or PostTradeTargetInvestigator()
        self.reconciliation = reconciliation_service or UserTradeReconciliationService()

        # In-memory index of trades by trade_id
        self._trades: dict[str, AcceptedTradeRecord] = {}
        self._load_from_disk()

    def _load_from_disk(self) -> None:
        """Load all accepted trades into memory from the append-only journal file."""
        with self._lock:
            self._trades.clear()
            if not self.journal_file.exists():
                return
            with self.journal_file.open("r", encoding="utf-8") as f:
                for line in f:
                    clean = line.strip()
                    if not clean:
                        continue
                    try:
                        d = json.loads(clean)
                        t = self._deserialize_trade(d)
                        self._trades[t.trade_id] = t
                    except Exception as exc:
                        logger.warning("Error reading trade line: %s", exc)

    def _deserialize_trade(self, d: dict[str, Any]) -> AcceptedTradeRecord:
        """Convert a raw dictionary into an AcceptedTradeRecord."""
        events = tuple(
            LifecycleEvent(
                event_id=e["event_id"],
                timestamp=e["timestamp"],
                from_status=e["from_status"],
                to_status=e["to_status"],
                price=float(e["price"]),
                reason=e["reason"],
                metadata=e.get("metadata", {}),
            )
            for e in d.get("lifecycle_events", [])
        )
        partials = tuple(
            PartialFillOrExit(
                action=p["action"],
                quantity=float(p["quantity"]),
                price=float(p["price"]),
                timestamp=p["timestamp"],
                realized_pnl=float(p.get("realized_pnl", 0.0)),
            )
            for p in d.get("partial_exits", [])
        )
        return AcceptedTradeRecord(
            trade_id=d["trade_id"],
            symbol=d["symbol"].upper(),
            company_name=d.get("company_name", d["symbol"]),
            direction=d["direction"].upper(),
            original_decision_id=d.get("original_decision_id", f"DEC-{d['trade_id']}"),
            strategy_version=d.get("strategy_version", "v1.0"),
            prediction_reference=d.get("prediction_reference", "M4-PROB-0.55"),
            risk_reference=d.get("risk_reference", "M5-RISK-APPROVED"),
            recommended_entry=float(d.get("recommended_entry", 0.0)),
            actual_entry_price=float(d.get("actual_entry_price", 0.0)),
            stop_loss=float(d.get("stop_loss", 0.0)),
            target_1=float(d.get("target_1", 0.0)),
            target_2=float(d.get("target_2", 0.0)),
            target_3=float(d["target_3"]) if d.get("target_3") is not None else None,
            actual_quantity=float(d.get("actual_quantity", 1.0)),
            accepted_at=d.get("accepted_at", ""),
            executed_at=d.get("executed_at", ""),
            is_broker_executed=bool(d.get("is_broker_executed", False)),
            broker_name=d.get("broker_name", "Groww"),
            exchange=d.get("exchange", "NSE"),
            market_regime_at_entry=d.get("market_regime_at_entry", "TRENDING_SIDEWAYS"),
            market_data_provenance=d.get("market_data_provenance", {}),
            current_market_price=float(d.get("current_market_price", d.get("actual_entry_price", 0.0))),
            current_trade_status=TradeLifecycleStatus(d.get("current_trade_status", "ACCEPTED")),
            exit_price=float(d["exit_price"]) if d.get("exit_price") is not None else None,
            exit_timestamp=d.get("exit_timestamp"),
            realized_pnl=float(d.get("realized_pnl", 0.0)),
            brokerage_and_charges=float(d.get("brokerage_and_charges", 0.0)),
            net_pnl=float(d.get("net_pnl", 0.0)),
            outcome=TradeOutcome(d.get("outcome", "OPEN")),
            decision_fingerprint=d.get("decision_fingerprint", ""),
            holding_duration_minutes=float(d.get("holding_duration_minutes", 0.0)),
            stop_loss_distance_pts=float(d.get("stop_loss_distance_pts", 0.0)),
            stop_loss_distance_pct=float(d.get("stop_loss_distance_pct", 0.0)),
            target_distance_pts=float(d.get("target_distance_pts", 0.0)),
            target_distance_pct=float(d.get("target_distance_pct", 0.0)),
            target_progress_pct=float(d.get("target_progress_pct", 0.0)),
            unrealized_pnl=float(d.get("unrealized_pnl", 0.0)),
            ambiguous_candle_flag=bool(d.get("ambiguous_candle_flag", False)),
            lifecycle_events=events,
            partial_exits=partials,
            investigation_report=d.get("investigation_report"),
            target_hit_report=d.get("target_hit_report"),
            user_notes=d.get("user_notes", ""),
            live_broker_locked=True,
        )

    def _persist_all(self) -> None:
        """Atomic write of all in-memory trade records to disk."""
        tmp_file = self.storage_dir / "accepted_trades.jsonl.tmp"
        with tmp_file.open("w", encoding="utf-8") as f:
            for t in self._trades.values():
                f.write(json.dumps(t.to_dict()) + "\n")
        tmp_file.replace(self.journal_file)

    def accept_trade(
        self,
        setup_data: Mapping[str, Any],
        execution_details: Mapping[str, Any] | None = None,
    ) -> AcceptedTradeRecord:
        """Accept an eligible recommendation, creating an authoritative journal record."""
        now = datetime.now(timezone.utc)
        now_iso = now.isoformat()
        exec_details = dict(execution_details or {})

        symbol = str(setup_data.get("symbol", "")).strip().upper()
        if not symbol:
            raise ValueError("Symbol must be specified.")

        direction = str(setup_data.get("direction") or setup_data.get("signal") or "LONG").upper()
        if direction in ("BUY", "LONG"):
            norm_dir = "LONG"
        elif direction in ("SELL", "SHORT"):
            norm_dir = "SHORT"
        else:
            raise ValueError(f"Invalid or ineligible directional action: {direction}. Trade cannot be accepted.")

        # Validate setup status eligibility
        setup_status = str(setup_data.get("setup_status", "")).upper()
        if any(b in setup_status for b in ("WAITING", "NO_TRADE", "INVALID", "REJECT", "EXPIRED", "STAND_ASIDE")):
            raise ValueError(
                f"Trade setup for {symbol} is currently '{setup_status}'. Only confirmed, active setups may be accepted."
            )

        rec_entry = float(setup_data.get("entry") or setup_data.get("price") or 0.0)
        stop_loss = float(setup_data.get("stop_loss") or 0.0)
        target_1 = float(setup_data.get("target_1") or 0.0)
        target_2 = float(setup_data.get("target_2") or 0.0)
        target_3_val = setup_data.get("target_3")
        target_3 = float(target_3_val) if target_3_val is not None else None

        if rec_entry <= 0.0 or stop_loss <= 0.0 or target_1 <= 0.0:
            raise ValueError(
                f"Incomplete geometry for {symbol}: Entry ({rec_entry}), Stop Loss ({stop_loss}), and Target 1 ({target_1}) must all be positive."
            )

        # Execution parameters
        actual_entry = float(exec_details.get("actual_entry_price") or rec_entry)
        actual_qty = float(exec_details.get("quantity") or 1.0)
        actual_sl = float(exec_details.get("stop_loss") or stop_loss)
        actual_t1 = float(exec_details.get("target_1") or target_1)
        actual_t2 = float(exec_details.get("target_2") or target_2)
        is_broker_exec = bool(exec_details.get("is_broker_executed", False))
        broker_name = str(exec_details.get("broker_name", "Groww"))
        charges = float(exec_details.get("brokerage_and_charges", 20.0 if is_broker_exec else 0.0))
        user_notes = str(exec_details.get("user_notes", ""))
        exec_ts = str(exec_details.get("executed_at") or now_iso)

        trade_id = str(exec_details.get("trade_id") or f"TRD-{uuid4().hex[:8]}")
        company_name = str(setup_data.get("company_name") or f"{symbol} Ltd")

        initial_status = TradeLifecycleStatus.OPEN if is_broker_exec else TradeLifecycleStatus.ACCEPTED
        events = [
            LifecycleEvent(
                event_id=f"EVT-{uuid4().hex[:6]}",
                timestamp=now_iso,
                from_status="NONE",
                to_status=TradeLifecycleStatus.ACCEPTED.value,
                price=rec_entry,
                reason="Recommendation accepted by user.",
                metadata={"source": "MultiStockDecisionCenter"},
            )
        ]
        if is_broker_exec:
            events.append(
                LifecycleEvent(
                    event_id=f"EVT-{uuid4().hex[:6]}",
                    timestamp=exec_ts,
                    from_status=TradeLifecycleStatus.ACCEPTED.value,
                    to_status=TradeLifecycleStatus.OPEN.value,
                    price=actual_entry,
                    reason=f"User confirmed live execution on {broker_name}.",
                    metadata={"quantity": actual_qty, "broker": broker_name},
                )
            )

        # Initial metrics calculation
        current_price = actual_entry
        if norm_dir == "LONG":
            sl_dist = round(current_price - actual_sl, 2)
            tgt_dist = round(actual_t1 - current_price, 2)
        else:
            sl_dist = round(actual_sl - current_price, 2)
            tgt_dist = round(current_price - actual_t1, 2)

        sl_dist_pct = round((sl_dist / current_price) * 100.0, 2) if current_price > 0 else 0.0
        tgt_dist_pct = round((tgt_dist / current_price) * 100.0, 2) if current_price > 0 else 0.0

        record = AcceptedTradeRecord(
            trade_id=trade_id,
            symbol=symbol,
            company_name=company_name,
            direction=norm_dir,
            original_decision_id=str(setup_data.get("decision_id") or f"DEC-{symbol}-{now.strftime('%H%M%S')}"),
            strategy_version=str(setup_data.get("strategy_version", "v1.2-INTRADAY")),
            prediction_reference=str(setup_data.get("prediction_reference", "M4-PROB-0.55")),
            risk_reference=str(setup_data.get("risk_reference", "M5-RISK-APPROVED")),
            recommended_entry=rec_entry,
            actual_entry_price=actual_entry,
            stop_loss=actual_sl,
            target_1=actual_t1,
            target_2=actual_t2,
            target_3=target_3,
            actual_quantity=actual_qty,
            accepted_at=now_iso,
            executed_at=exec_ts,
            is_broker_executed=is_broker_exec,
            broker_name=broker_name,
            exchange="NSE",
            market_regime_at_entry=str(setup_data.get("market_regime", "TRENDING_SIDEWAYS")),
            market_data_provenance={
                "feed_status": setup_data.get("feed_status", "CONNECTED"),
                "candle_timestamp": setup_data.get("candle_timestamp", now_iso),
                "data_freshness": setup_data.get("data_freshness", "LIVE"),
            },
            current_market_price=current_price,
            current_trade_status=initial_status,
            holding_duration_minutes=0.0,
            stop_loss_distance_pts=sl_dist,
            stop_loss_distance_pct=sl_dist_pct,
            target_distance_pts=tgt_dist,
            target_distance_pct=tgt_dist_pct,
            target_progress_pct=0.0,
            unrealized_pnl=0.0,
            brokerage_and_charges=charges,
            lifecycle_events=tuple(events),
            target_hit_report=None,
            user_notes=user_notes,
            live_broker_locked=True,
        )

        with self._lock:
            self._trades[record.trade_id] = record
            self._persist_all()

        # Bridge with user trading reconciliation store
        try:
            user_rec = UserTradeRecord(
                trade_id=record.trade_id,
                symbol=record.symbol,
                direction="BUY" if record.direction == "LONG" else "SHORT",
                actual_entry_price=record.actual_entry_price,
                quantity=record.actual_quantity,
                entry_timestamp=record.executed_at or record.accepted_at,
                actual_stop_loss=record.stop_loss,
                actual_target=record.target_1,
                broker_name=record.broker_name,
                charges=record.brokerage_and_charges,
                outcome_status=TradeOutcomeStatus.OPEN,
                recommendation_id=record.original_decision_id,
                user_confirmed=record.is_broker_executed,
                confirmed_at=now_iso,
                user_notes=record.user_notes,
            )
            self.reconciliation.record_user_trade(user_rec)
        except Exception as exc:
            logger.warning("Error bridging to user trade reconciliation: %s", exc)

        return record

    def update_price_and_evaluate(
        self,
        symbol: str,
        current_price: float,
        *,
        high: float | None = None,
        low: float | None = None,
        timestamp: str | None = None,
        market_context_snapshot: Mapping[str, Any] | None = None,
    ) -> list[AcceptedTradeRecord]:
        """Update live quotes and evaluate SL/target breach for all open trades of this symbol."""
        now = datetime.now(timezone.utc)
        now_iso = timestamp or now.isoformat()
        sym_clean = symbol.strip().upper()
        updated_trades: list[AcceptedTradeRecord] = []

        with self._lock:
            for t in list(self._trades.values()):
                if t.symbol != sym_clean:
                    continue
                # Only monitor open or active trades
                if t.current_trade_status in (
                    TradeLifecycleStatus.STOP_LOSS_HIT,
                    TradeLifecycleStatus.CLOSED,
                    TradeLifecycleStatus.MANUALLY_EXITED,
                    TradeLifecycleStatus.EXPIRED,
                ):
                    continue

                # Outlier / cross-symbol quote guard: reject >35% single-tick price jumps
                ref_px = t.current_market_price if t.current_market_price > 0 else t.actual_entry_price
                if current_price <= 0 or (ref_px > 0 and abs(current_price - ref_px) / ref_px > 0.35):
                    logger.warning(
                        "Ignoring anomalous price %.2f for %s (ref %.2f, trade %s) to prevent cross-symbol SL corruption.",
                        current_price,
                        sym_clean,
                        ref_px,
                        t.trade_id,
                    )
                    continue

                # Compute holding duration and ignore historical/stale ticks older than trade entry
                try:
                    entry_dt = datetime.fromisoformat(t.executed_at or t.accepted_at)
                    now_dt = datetime.fromisoformat(now_iso)
                    if entry_dt.tzinfo is None:
                        entry_dt = entry_dt.replace(tzinfo=timezone.utc)
                    if now_dt.tzinfo is None:
                        now_dt = now_dt.replace(tzinfo=timezone.utc)
                    if now_dt < entry_dt:
                        continue
                    holding_mins = max(0.0, round((now_dt - entry_dt).total_seconds() / 60.0, 1))
                except Exception:
                    holding_mins = t.holding_duration_minutes

                # PnL calculation
                remaining_qty = t.actual_quantity - sum(p.quantity for p in t.partial_exits if p.action == "PARTIAL_EXIT")
                if t.direction == "LONG":
                    unrealized = round((current_price - t.actual_entry_price) * remaining_qty, 2)
                    sl_dist = round(current_price - t.stop_loss, 2)
                    tgt_dist = round(t.target_1 - current_price, 2)
                    # Target progress %
                    denom = max(0.05, t.target_1 - t.actual_entry_price)
                    progress = max(0.0, min(100.0, ((current_price - t.actual_entry_price) / denom) * 100.0))
                else:
                    unrealized = round((t.actual_entry_price - current_price) * remaining_qty, 2)
                    sl_dist = round(t.stop_loss - current_price, 2)
                    tgt_dist = round(current_price - t.target_1, 2)
                    denom = max(0.05, t.actual_entry_price - t.target_1)
                    progress = max(0.0, min(100.0, ((t.actual_entry_price - current_price) / denom) * 100.0))

                sl_dist_pct = round((sl_dist / current_price) * 100.0, 2) if current_price > 0 else 0.0
                tgt_dist_pct = round((tgt_dist / current_price) * 100.0, 2) if current_price > 0 else 0.0

                # Ambiguous Candle Evaluation
                is_ambiguous = False
                if high is not None and low is not None:
                    if t.direction == "LONG" and low <= t.stop_loss and high >= t.target_1:
                        is_ambiguous = True
                    elif t.direction == "SHORT" and high >= t.stop_loss and low <= t.target_1:
                        is_ambiguous = True

                events = list(t.lifecycle_events)
                new_status = t.current_trade_status
                exit_price = t.exit_price
                exit_ts = t.exit_timestamp
                realized_pnl = t.realized_pnl
                outcome = t.outcome
                investigation_rep = t.investigation_report
                target_rep = t.target_hit_report

                # 1. Stop Loss Hit Check
                sl_breached = False
                sl_breach_price = current_price

                if t.direction == "LONG":
                    if current_price <= t.stop_loss:
                        sl_breached = True
                        sl_breach_price = min(t.stop_loss, current_price)
                    elif low is not None and low <= t.stop_loss and not is_ambiguous:
                        sl_breached = True
                        sl_breach_price = min(t.stop_loss, low)
                else:
                    if current_price >= t.stop_loss:
                        sl_breached = True
                        sl_breach_price = max(t.stop_loss, current_price)
                    elif high is not None and high >= t.stop_loss and not is_ambiguous:
                        sl_breached = True
                        sl_breach_price = max(t.stop_loss, high)

                if sl_breached and not is_ambiguous:
                    new_status = TradeLifecycleStatus.STOP_LOSS_HIT
                    exit_price = sl_breach_price
                    exit_ts = now_iso
                    if t.direction == "LONG":
                        realized_pnl = round((exit_price - t.actual_entry_price) * remaining_qty, 2)
                    else:
                        realized_pnl = round((t.actual_entry_price - exit_price) * remaining_qty, 2)
                    net_pnl = round(realized_pnl - t.brokerage_and_charges, 2)
                    outcome = TradeOutcome.LOSS
                    unrealized = 0.0

                    events.append(
                        LifecycleEvent(
                            event_id=f"EVT-{uuid4().hex[:6]}",
                            timestamp=now_iso,
                            from_status=t.current_trade_status.value,
                            to_status=TradeLifecycleStatus.STOP_LOSS_HIT.value,
                            price=exit_price,
                            reason=f"Stop loss level ₹{t.stop_loss:.2f} breached at ₹{exit_price:.2f}.",
                            metadata={"gap_pts": abs(exit_price - t.stop_loss)},
                        )
                    )
                elif is_ambiguous:
                    events.append(
                        LifecycleEvent(
                            event_id=f"EVT-{uuid4().hex[:6]}",
                            timestamp=now_iso,
                            from_status=t.current_trade_status.value,
                            to_status=t.current_trade_status.value,
                            price=current_price,
                            reason="Ambiguous OHLC candle detected touching both SL and Target. Intrabar order unresolved.",
                            metadata={"high": high, "low": low, "sl": t.stop_loss, "t1": t.target_1},
                        )
                    )
                # 2. Target Hit Check
                elif t.direction == "LONG" and (current_price >= t.target_1 or (high is not None and high >= t.target_1)):
                    tgt_price = max(current_price, high or current_price)
                    if t.target_2 > 0 and tgt_price >= t.target_2:
                        target_status = TradeLifecycleStatus.TARGET_2_HIT
                    elif t.current_trade_status == TradeLifecycleStatus.TARGET_2_HIT:
                        target_status = TradeLifecycleStatus.TARGET_2_HIT
                    else:
                        target_status = TradeLifecycleStatus.TARGET_1_HIT

                    if new_status != target_status:
                        new_status = target_status
                        if target_status == TradeLifecycleStatus.TARGET_2_HIT or t.target_2 <= 0:
                            exit_price = tgt_price
                            exit_ts = now_iso
                            realized_pnl = round((exit_price - t.actual_entry_price) * remaining_qty, 2)
                            outcome = TradeOutcome.WIN
                            unrealized = 0.0
                        events.append(
                            LifecycleEvent(
                                event_id=f"EVT-{uuid4().hex[:6]}",
                                timestamp=now_iso,
                                from_status=t.current_trade_status.value,
                                to_status=target_status.value,
                                price=tgt_price,
                                reason=f"Target reached at ₹{tgt_price:.2f}.",
                            )
                        )
                elif t.direction == "SHORT" and (current_price <= t.target_1 or (low is not None and low <= t.target_1)):
                    tgt_price = min(current_price, low or current_price)
                    if t.target_2 > 0 and tgt_price <= t.target_2:
                        target_status = TradeLifecycleStatus.TARGET_2_HIT
                    elif t.current_trade_status == TradeLifecycleStatus.TARGET_2_HIT:
                        target_status = TradeLifecycleStatus.TARGET_2_HIT
                    else:
                        target_status = TradeLifecycleStatus.TARGET_1_HIT

                    if new_status != target_status:
                        new_status = target_status
                        if target_status == TradeLifecycleStatus.TARGET_2_HIT or t.target_2 <= 0:
                            exit_price = tgt_price
                            exit_ts = now_iso
                            realized_pnl = round((t.actual_entry_price - exit_price) * remaining_qty, 2)
                            outcome = TradeOutcome.WIN
                            unrealized = 0.0
                        events.append(
                            LifecycleEvent(
                                event_id=f"EVT-{uuid4().hex[:6]}",
                                timestamp=now_iso,
                                from_status=t.current_trade_status.value,
                                to_status=target_status.value,
                                price=tgt_price,
                                reason=f"Target reached at ₹{tgt_price:.2f}.",
                            )
                        )

                if realized_pnl != 0.0 or new_status in (
                    TradeLifecycleStatus.STOP_LOSS_HIT,
                    TradeLifecycleStatus.TARGET_2_HIT,
                    TradeLifecycleStatus.CLOSED,
                ):
                    net_pnl = round(realized_pnl - t.brokerage_and_charges, 2)
                else:
                    net_pnl = 0.0

                updated_trade = AcceptedTradeRecord(
                    trade_id=t.trade_id,
                    symbol=t.symbol,
                    company_name=t.company_name,
                    direction=t.direction,
                    original_decision_id=t.original_decision_id,
                    strategy_version=t.strategy_version,
                    prediction_reference=t.prediction_reference,
                    risk_reference=t.risk_reference,
                    recommended_entry=t.recommended_entry,
                    actual_entry_price=t.actual_entry_price,
                    stop_loss=t.stop_loss,
                    target_1=t.target_1,
                    target_2=t.target_2,
                    target_3=t.target_3,
                    actual_quantity=t.actual_quantity,
                    accepted_at=t.accepted_at,
                    executed_at=t.executed_at,
                    is_broker_executed=t.is_broker_executed,
                    broker_name=t.broker_name,
                    exchange=t.exchange,
                    market_regime_at_entry=t.market_regime_at_entry,
                    market_data_provenance=t.market_data_provenance,
                    current_market_price=current_price,
                    current_trade_status=new_status,
                    exit_price=exit_price,
                    exit_timestamp=exit_ts,
                    realized_pnl=realized_pnl,
                    brokerage_and_charges=t.brokerage_and_charges,
                    net_pnl=net_pnl,
                    outcome=outcome,
                    decision_fingerprint=t.decision_fingerprint,
                    holding_duration_minutes=holding_mins,
                    stop_loss_distance_pts=sl_dist,
                    stop_loss_distance_pct=sl_dist_pct,
                    target_distance_pts=tgt_dist,
                    target_distance_pct=tgt_dist_pct,
                    target_progress_pct=round(progress, 1),
                    unrealized_pnl=unrealized,
                    ambiguous_candle_flag=is_ambiguous,
                    lifecycle_events=tuple(events),
                    partial_exits=t.partial_exits,
                    investigation_report=investigation_rep,
                    target_hit_report=target_rep,
                    user_notes=t.user_notes,
                    live_broker_locked=True,
                )

                # 3. Automatic Trigger of Post-Trade Failure Investigation if STOP_LOSS_HIT
                if new_status == TradeLifecycleStatus.STOP_LOSS_HIT and not investigation_rep:
                    try:
                        rep = self.investigator.investigate(
                            updated_trade,
                            market_context_snapshot=market_context_snapshot,
                            as_of=now,
                        )
                        object.__setattr__(updated_trade, "investigation_report", rep.to_dict())
                    except Exception as exc:
                        logger.warning("Error running automated failure investigation: %s", exc)

                # 4. Automatic Trigger of Post-Trade Target Hit Intelligence if TARGET_HIT
                if new_status in (TradeLifecycleStatus.TARGET_1_HIT, TradeLifecycleStatus.TARGET_2_HIT) and not target_rep:
                    try:
                        rep_tgt = self.target_investigator.investigate(
                            updated_trade,
                            market_context_snapshot=market_context_snapshot,
                            as_of=now,
                        )
                        object.__setattr__(updated_trade, "target_hit_report", rep_tgt.to_dict())
                    except Exception as exc:
                        logger.warning("Error running automated target hit investigation: %s", exc)

                self._trades[t.trade_id] = updated_trade
                updated_trades.append(updated_trade)

            if updated_trades:
                self._persist_all()

        return updated_trades

    def manual_exit(
        self,
        trade_id: str,
        exit_price: float,
        *,
        timestamp: str | None = None,
        reason: str = "MANUAL_EXIT",
    ) -> AcceptedTradeRecord:
        """Manually close an open trade at user-specified exit price."""
        now = datetime.now(timezone.utc)
        now_iso = timestamp or now.isoformat()

        with self._lock:
            trade = self._trades.get(trade_id)
            if not trade:
                raise ValueError(f"Trade {trade_id} not found.")

            remaining_qty = trade.actual_quantity - sum(
                p.quantity for p in trade.partial_exits if p.action == "PARTIAL_EXIT"
            )
            if trade.direction == "LONG":
                realized = round((exit_price - trade.actual_entry_price) * remaining_qty, 2)
            else:
                realized = round((trade.actual_entry_price - exit_price) * remaining_qty, 2)

            net = round(realized - trade.brokerage_and_charges, 2)
            if net > 5.0:
                outcome = TradeOutcome.WIN
            elif net < -5.0:
                outcome = TradeOutcome.LOSS
            else:
                outcome = TradeOutcome.BREAKEVEN

            events = list(trade.lifecycle_events)
            events.append(
                LifecycleEvent(
                    event_id=f"EVT-{uuid4().hex[:6]}",
                    timestamp=now_iso,
                    from_status=trade.current_trade_status.value,
                    to_status=TradeLifecycleStatus.MANUALLY_EXITED.value,
                    price=exit_price,
                    reason=f"Manually exited by user: {reason}",
                )
            )

            updated = AcceptedTradeRecord(
                trade_id=trade.trade_id,
                symbol=trade.symbol,
                company_name=trade.company_name,
                direction=trade.direction,
                original_decision_id=trade.original_decision_id,
                strategy_version=trade.strategy_version,
                prediction_reference=trade.prediction_reference,
                risk_reference=trade.risk_reference,
                recommended_entry=trade.recommended_entry,
                actual_entry_price=trade.actual_entry_price,
                stop_loss=trade.stop_loss,
                target_1=trade.target_1,
                target_2=trade.target_2,
                target_3=trade.target_3,
                actual_quantity=trade.actual_quantity,
                accepted_at=trade.accepted_at,
                executed_at=trade.executed_at,
                is_broker_executed=trade.is_broker_executed,
                broker_name=trade.broker_name,
                exchange=trade.exchange,
                market_regime_at_entry=trade.market_regime_at_entry,
                market_data_provenance=trade.market_data_provenance,
                current_market_price=exit_price,
                current_trade_status=TradeLifecycleStatus.CLOSED,
                exit_price=exit_price,
                exit_timestamp=now_iso,
                realized_pnl=realized,
                brokerage_and_charges=trade.brokerage_and_charges,
                net_pnl=net,
                outcome=outcome,
                decision_fingerprint=trade.decision_fingerprint,
                holding_duration_minutes=trade.holding_duration_minutes,
                stop_loss_distance_pts=0.0,
                stop_loss_distance_pct=0.0,
                target_distance_pts=0.0,
                target_distance_pct=0.0,
                target_progress_pct=trade.target_progress_pct,
                unrealized_pnl=0.0,
                ambiguous_candle_flag=trade.ambiguous_candle_flag,
                lifecycle_events=tuple(events),
                partial_exits=trade.partial_exits,
                investigation_report=trade.investigation_report,
                target_hit_report=trade.target_hit_report,
                user_notes=trade.user_notes,
                live_broker_locked=True,
            )

            if outcome == TradeOutcome.LOSS and not updated.investigation_report:
                try:
                    rep = self.investigator.investigate(updated, as_of=now)
                    object.__setattr__(updated, "investigation_report", rep.to_dict())
                except Exception as exc:
                    logger.warning("Error running failure investigation for manual exit loss: %s", exc)

            if outcome == TradeOutcome.WIN and not updated.target_hit_report:
                try:
                    rep_tgt = self.target_investigator.investigate(updated, as_of=now)
                    object.__setattr__(updated, "target_hit_report", rep_tgt.to_dict())
                except Exception as exc:
                    logger.warning("Error running target hit intelligence for manual exit win: %s", exc)

            self._trades[trade.trade_id] = updated
            self._persist_all()
            return updated

    def run_investigation_for_trade(self, trade_id: str) -> dict[str, Any]:
        """Trigger on-demand failure investigation for a trade."""
        with self._lock:
            trade = self._trades.get(trade_id)
            if not trade:
                raise ValueError(f"Trade {trade_id} not found.")

            rep = self.investigator.investigate(trade)
            updated = AcceptedTradeRecord(
                trade_id=trade.trade_id,
                symbol=trade.symbol,
                company_name=trade.company_name,
                direction=trade.direction,
                original_decision_id=trade.original_decision_id,
                strategy_version=trade.strategy_version,
                prediction_reference=trade.prediction_reference,
                risk_reference=trade.risk_reference,
                recommended_entry=trade.recommended_entry,
                actual_entry_price=trade.actual_entry_price,
                stop_loss=trade.stop_loss,
                target_1=trade.target_1,
                target_2=trade.target_2,
                target_3=trade.target_3,
                actual_quantity=trade.actual_quantity,
                accepted_at=trade.accepted_at,
                executed_at=trade.executed_at,
                is_broker_executed=trade.is_broker_executed,
                broker_name=trade.broker_name,
                exchange=trade.exchange,
                market_regime_at_entry=trade.market_regime_at_entry,
                market_data_provenance=trade.market_data_provenance,
                current_market_price=trade.current_market_price,
                current_trade_status=trade.current_trade_status,
                exit_price=trade.exit_price,
                exit_timestamp=trade.exit_timestamp,
                realized_pnl=trade.realized_pnl,
                brokerage_and_charges=trade.brokerage_and_charges,
                net_pnl=trade.net_pnl,
                outcome=trade.outcome,
                decision_fingerprint=trade.decision_fingerprint,
                holding_duration_minutes=trade.holding_duration_minutes,
                stop_loss_distance_pts=trade.stop_loss_distance_pts,
                stop_loss_distance_pct=trade.stop_loss_distance_pct,
                target_distance_pts=trade.target_distance_pts,
                target_distance_pct=trade.target_distance_pct,
                target_progress_pct=trade.target_progress_pct,
                unrealized_pnl=trade.unrealized_pnl,
                ambiguous_candle_flag=trade.ambiguous_candle_flag,
                lifecycle_events=trade.lifecycle_events,
                partial_exits=trade.partial_exits,
                investigation_report=rep.to_dict(),
                target_hit_report=trade.target_hit_report,
                user_notes=trade.user_notes,
                live_broker_locked=True,
            )
            self._trades[trade.trade_id] = updated
            self._persist_all()
            return rep.to_dict()

    def run_target_investigation_for_trade(self, trade_id: str) -> dict[str, Any]:
        """Trigger on-demand target hit intelligence analysis for a trade."""
        with self._lock:
            trade = self._trades.get(trade_id)
            if not trade:
                raise ValueError(f"Trade {trade_id} not found.")

            rep = self.target_investigator.investigate(trade)
            updated = AcceptedTradeRecord(
                trade_id=trade.trade_id,
                symbol=trade.symbol,
                company_name=trade.company_name,
                direction=trade.direction,
                original_decision_id=trade.original_decision_id,
                strategy_version=trade.strategy_version,
                prediction_reference=trade.prediction_reference,
                risk_reference=trade.risk_reference,
                recommended_entry=trade.recommended_entry,
                actual_entry_price=trade.actual_entry_price,
                stop_loss=trade.stop_loss,
                target_1=trade.target_1,
                target_2=trade.target_2,
                target_3=trade.target_3,
                actual_quantity=trade.actual_quantity,
                accepted_at=trade.accepted_at,
                executed_at=trade.executed_at,
                is_broker_executed=trade.is_broker_executed,
                broker_name=trade.broker_name,
                exchange=trade.exchange,
                market_regime_at_entry=trade.market_regime_at_entry,
                market_data_provenance=trade.market_data_provenance,
                current_market_price=trade.current_market_price,
                current_trade_status=trade.current_trade_status,
                exit_price=trade.exit_price,
                exit_timestamp=trade.exit_timestamp,
                realized_pnl=trade.realized_pnl,
                brokerage_and_charges=trade.brokerage_and_charges,
                net_pnl=trade.net_pnl,
                outcome=trade.outcome,
                decision_fingerprint=trade.decision_fingerprint,
                holding_duration_minutes=trade.holding_duration_minutes,
                stop_loss_distance_pts=trade.stop_loss_distance_pts,
                stop_loss_distance_pct=trade.stop_loss_distance_pct,
                target_distance_pts=trade.target_distance_pts,
                target_distance_pct=trade.target_distance_pct,
                target_progress_pct=trade.target_progress_pct,
                unrealized_pnl=trade.unrealized_pnl,
                ambiguous_candle_flag=trade.ambiguous_candle_flag,
                lifecycle_events=trade.lifecycle_events,
                partial_exits=trade.partial_exits,
                investigation_report=trade.investigation_report,
                target_hit_report=rep.to_dict(),
                user_notes=trade.user_notes,
                live_broker_locked=True,
            )
            self._trades[trade.trade_id] = updated
            self._persist_all()
            return rep.to_dict()

    def get_closed_trades(self) -> list[AcceptedTradeRecord]:
        """Retrieve all closed or historically completed trades."""
        with self._lock:
            return [
                t
                for t in self._trades.values()
                if t.current_trade_status
                in (
                    TradeLifecycleStatus.CLOSED,
                    TradeLifecycleStatus.STOP_LOSS_HIT,
                    TradeLifecycleStatus.MANUALLY_EXITED,
                    TradeLifecycleStatus.TARGET_2_HIT,
                    TradeLifecycleStatus.EXPIRED,
                )
                or t.exit_price is not None
            ]

    def get_all_trades(self) -> list[AcceptedTradeRecord]:
        """Retrieve all recorded trades (active and closed)."""
        with self._lock:
            return list(self._trades.values())

    def get_trade_by_id(self, trade_id: str) -> AcceptedTradeRecord | None:
        """Retrieve trade by trade_id."""
        with self._lock:
            return self._trades.get(trade_id)

    def list_trades(
        self,
        symbol: str | None = None,
        status: str | None = None,
        outcome: str | None = None,
    ) -> list[AcceptedTradeRecord]:
        """List all recorded trades with optional filtering."""
        with self._lock:
            trades = list(self._trades.values())
            if symbol:
                s_up = symbol.strip().upper()
                trades = [t for t in trades if t.symbol == s_up]
            if status:
                st_up = status.strip().upper()
                trades = [t for t in trades if t.current_trade_status.value == st_up]
            if outcome:
                oc_up = outcome.strip().upper()
                trades = [t for t in trades if t.outcome.value == oc_up]
            return trades

    def get_active_trades(self) -> list[AcceptedTradeRecord]:
        """Retrieve all currently active / monitored trades."""
        with self._lock:
            return [
                t
                for t in self._trades.values()
                if t.current_trade_status
                in (
                    TradeLifecycleStatus.ACCEPTED,
                    TradeLifecycleStatus.OPEN,
                    TradeLifecycleStatus.PARTIALLY_CLOSED,
                    TradeLifecycleStatus.TARGET_1_HIT,
                )
            ]

    def get_performance_summary(self) -> dict[str, Any]:
        """Aggregate production-grade performance metrics across all recorded trades."""
        with self._lock:
            trades = list(self._trades.values())
            total = len(trades)
            closed_trades = [
                t
                for t in trades
                if t.current_trade_status
                in (
                    TradeLifecycleStatus.CLOSED,
                    TradeLifecycleStatus.STOP_LOSS_HIT,
                    TradeLifecycleStatus.MANUALLY_EXITED,
                )
            ]
            total_closed = len(closed_trades)

            wins = [t for t in closed_trades if t.outcome == TradeOutcome.WIN]
            losses = [t for t in closed_trades if t.outcome == TradeOutcome.LOSS]
            breakevens = [t for t in closed_trades if t.outcome == TradeOutcome.BREAKEVEN]

            gross_profit = sum(t.realized_pnl for t in wins)
            gross_loss = sum(abs(t.realized_pnl) for t in losses)
            net_pnl = sum(t.net_pnl for t in closed_trades)

            win_rate = (len(wins) / total_closed) if total_closed > 0 else 0.0
            profit_factor = (gross_profit / gross_loss) if gross_loss > 0 else (99.0 if gross_profit > 0 else 1.0)

            # R-Multiple calculation
            r_multiples = []
            for t in closed_trades:
                risk_pts = abs(t.actual_entry_price - t.stop_loss)
                if risk_pts > 0 and t.exit_price is not None:
                    gain_pts = (
                        (t.exit_price - t.actual_entry_price)
                        if t.direction == "LONG"
                        else (t.actual_entry_price - t.exit_price)
                    )
                    r_multiples.append(gain_pts / risk_pts)

            avg_r = (sum(r_multiples) / len(r_multiples)) if r_multiples else 0.0

            # Drawdown calculation
            running_peak = 0.0
            running_pnl = 0.0
            max_drawdown = 0.0
            for t in sorted(closed_trades, key=lambda x: x.exit_timestamp or x.accepted_at):
                running_pnl += t.net_pnl
                if running_pnl > running_peak:
                    running_peak = running_pnl
                dd = running_peak - running_pnl
                if dd > max_drawdown:
                    max_drawdown = dd

            # Breakdown by symbol
            symbol_breakdown: dict[str, dict[str, Any]] = {}
            for t in closed_trades:
                sb = symbol_breakdown.setdefault(t.symbol, {"trades": 0, "wins": 0, "net_pnl": 0.0})
                sb["trades"] += 1
                if t.outcome == TradeOutcome.WIN:
                    sb["wins"] += 1
                sb["net_pnl"] = round(sb["net_pnl"] + t.net_pnl, 2)

            return {
                "total_recorded_trades": total,
                "total_closed_trades": total_closed,
                "active_open_trades": total - total_closed,
                "winning_trades": len(wins),
                "losing_trades": len(losses),
                "breakeven_trades": len(breakevens),
                "win_rate": round(win_rate, 3),
                "profit_factor": round(profit_factor, 2),
                "gross_profit": round(gross_profit, 2),
                "gross_loss": round(gross_loss, 2),
                "net_pnl": round(net_pnl, 2),
                "max_drawdown": round(max_drawdown, 2),
                "average_r_multiple": round(avg_r, 2),
                "symbol_breakdown": symbol_breakdown,
                "live_broker_locked": True,
            }
