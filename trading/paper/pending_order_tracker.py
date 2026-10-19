"""Deterministic Paper Pending-Order Tracker and Limit-Touch Fill Evaluator (SB-PAPER-01.3.6.1).

Consumes confirmed, admitted setups from ShortlistPaperController, evaluates them
against causal, completed, incremental 5-minute candles from MultiSymbolCandleIngestionEngine,
enforces mutually exclusive limit-touch, gap-fill, target-gap cancellation, and stop-breach rules,
verifies risk-budget sizing and pre-fill exposure gates, and persists POSITION_OPENED durably
via PaperJournalWriter before creating active positions in PaperExitEngine.

Guarantees:
- Ingestion-only & Paper execution: Zero broker order submission (broker_execution = False).
- Pure causal gating: candle.timestamp > setup.admitted_at and candle.end_timestamp <= setup.valid_until.
- Strict bootstrap exclusion: Bootstrap candles (is_bootstrap=True) never trigger fills.
- Missing is_bootstrap in legacy records defaults conservatively to True (ineligible).
- Risk-budget position sizing: Reuses calculate_position_size and RiskConfig.
- Atomic durability: POSITION_OPENED persisted with fsync before in-memory position registration.
- Crash consistency: Idempotent recovery from journal replay prevents duplicate fills.
- Deterministic multi-symbol processing: Lexicographical symbol sort and chronological candle order.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
import math
from typing import Any, Callable, Mapping, Sequence

import pandas as pd

from paper.runtime import PaperOrder, PaperOrderStatus
from trading.paper.candle_ingestion import IngestedCandle, CandleIngestionBatchResult
from trading.paper.exit_engine import PaperExitEngine, PaperPosition
from trading.paper.paper_journal import (
    CorruptJournalRecordError,
    IncompatibleSessionError,
    JournalEventType,
    JournalIOError,
    PaperJournalReader,
    PaperJournalWriter,
)
from trading.paper.shortlist_controller import AcceptedCandidate
from trading.risk.daily_limits import DailyRiskState, daily_loss_limit_reached
from trading.risk.engine import RiskConfig
from trading.risk.position_sizing import calculate_position_size
from trading.strategy.models import StrategyDirection
from v1_signal.contracts import V1SetupStatus, V1Signal


class OrderLifecycleState(str, Enum):
    """Lifecycle states for a pending order / setup."""

    WAITING_TRIGGER = "WAITING_TRIGGER"
    FILLED = "FILLED"
    EXPIRED = "EXPIRED"
    INVALIDATED = "INVALIDATED"


def _parse_iso_tz_aware(ts_val: Any, field_name: str) -> datetime:
    """Parse ISO timestamp ensuring timezone awareness and UTC normalization."""
    if isinstance(ts_val, datetime):
        dt = ts_val
    elif isinstance(ts_val, str):
        try:
            dt = datetime.fromisoformat(ts_val)
        except ValueError as exc:
            raise CorruptJournalRecordError(f"Field '{field_name}' invalid ISO timestamp: {ts_val!r}") from exc
    else:
        raise CorruptJournalRecordError(f"Field '{field_name}' must be ISO timestamp string, got {type(ts_val).__name__}")

    if dt.tzinfo is None:
        raise CorruptJournalRecordError(f"Field '{field_name}' must be timezone-aware, got naive {ts_val!r}")
    return dt.astimezone(timezone.utc)


@dataclass(frozen=True, slots=True)
class PendingOrderTrackerConfig:
    """Configuration for pending-order tracking and limit-touch evaluation."""

    fee_bps: float = 5.0
    slippage_bps: float = 2.0
    initial_equity: float = 100_000.0
    strategy_version: str = "STRAT-v1.0"
    model_version: str = "v1.0"
    risk_version: str = "RISK-v1.0"


@dataclass(frozen=True, slots=True)
class OrderEvaluationResult:
    """Evaluation outcome for a single pending setup against a candle."""

    setup_id: str
    symbol: str
    previous_state: OrderLifecycleState
    new_state: OrderLifecycleState
    reason: str
    fill_price: float | None = None
    requested_price: float | None = None
    quantity: float | None = None
    fees: float | None = None
    slippage_cost: float | None = None
    trade_id: str | None = None
    candle_timestamp: datetime | None = None


@dataclass(frozen=True, slots=True)
class OrderEvaluationBatchResult:
    """Result of an evaluation cycle across multi-symbol pending setups and candles."""

    evaluation_time: datetime
    evaluations: tuple[OrderEvaluationResult, ...] = ()
    filled_count: int = 0
    expired_count: int = 0
    invalidated_count: int = 0
    errors: tuple[str, ...] = ()

    @property
    def has_fills(self) -> bool:
        return self.filled_count > 0


class PendingOrderTracker:
    """Tracks admitted setups and evaluates deterministic limit-touch fills against candles."""

    def __init__(
        self,
        config: PendingOrderTrackerConfig | None = None,
        *,
        exit_engine: PaperExitEngine | None = None,
        journal: PaperJournalWriter | None = None,
        risk_config: RiskConfig | None = None,
        clock: Callable[[], datetime] | None = None,
        available_equity_provider: Callable[[], float] | None = None,
    ) -> None:
        self.config = config or PendingOrderTrackerConfig()
        self.exit_engine = exit_engine or PaperExitEngine(
            fee_bps=self.config.fee_bps,
            slippage_bps=self.config.slippage_bps,
        )
        self._journal = journal
        self.risk_config = risk_config or RiskConfig()
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._available_equity_provider = available_equity_provider

        # In-memory lifecycle registries
        self._pending_setups: dict[str, AcceptedCandidate] = {}
        self._filled_setup_ids: set[str] = set()
        self._expired_setup_ids: set[str] = set()
        self._invalidated_setup_ids: set[str] = set()
        self._processed_setup_ids: set[str] = set()
        self._evaluated_candles: set[tuple[str, str]] = set()
        self._is_finalized: bool = False

        if self._journal is not None:
            if self._journal.is_poisoned:
                raise JournalIOError(
                    f"Session '{self._journal.session_id}' writer is poisoned; cannot initialize order tracker"
                )
            if self._journal.is_finalized:
                raise IncompatibleSessionError(
                    f"Session '{self._journal.session_id}' is finalized; cannot initialize order tracker"
                )
            if self._journal.last_seq > 0:
                self._recover_from_journal()

    @property
    def is_finalized(self) -> bool:
        return self._is_finalized or (self._journal is not None and self._journal.is_finalized)

    @property
    def pending_setups(self) -> tuple[AcceptedCandidate, ...]:
        """All active pending candidates waiting for entry touch."""
        return tuple(self._pending_setups.values())

    @property
    def pending_count(self) -> int:
        return len(self._pending_setups)

    @property
    def filled_setup_ids(self) -> frozenset[str]:
        return frozenset(self._filled_setup_ids)

    @property
    def expired_setup_ids(self) -> frozenset[str]:
        return frozenset(self._expired_setup_ids)

    @property
    def invalidated_setup_ids(self) -> frozenset[str]:
        return frozenset(self._invalidated_setup_ids)

    @property
    def evaluated_candles(self) -> frozenset[tuple[str, str]]:
        """All (symbol, candle_timestamp_iso) tuples whose order evaluation completed durably."""
        return frozenset(self._evaluated_candles)

    def is_candle_evaluated(self, symbol: str, candle_timestamp: datetime | str) -> bool:
        """Check if order evaluation has completed durably for the given symbol and candle timestamp."""
        sym = str(symbol).strip().upper()
        ts_str = candle_timestamp.isoformat() if isinstance(candle_timestamp, datetime) else str(candle_timestamp).strip()
        return (sym, ts_str) in self._evaluated_candles

    def _record_candle_evaluated(
        self,
        symbol: str,
        candle_timestamp: datetime,
        *,
        setups_evaluated: int = 0,
        eval_time: datetime | None = None,
    ) -> None:
        """Durably persist candle evaluation completion event."""
        sym = str(symbol).strip().upper()
        c_ts_str = candle_timestamp.isoformat()
        ts = eval_time or self._now()

        if self._journal is not None:
            if self._journal.is_poisoned:
                raise JournalIOError("Journal writer is poisoned")
            payload = {
                "symbol": sym,
                "candle_timestamp": c_ts_str,
                "setups_evaluated": int(setups_evaluated),
                "evaluated_at": ts.isoformat(),
            }
            self._journal.append(JournalEventType.CANDLE_EVALUATED, payload, timestamp=ts)

        self._evaluated_candles.add((sym, c_ts_str))

    def is_pending(self, setup_id: str) -> bool:
        return str(setup_id).strip() in self._pending_setups

    def is_filled(self, setup_id: str) -> bool:
        return str(setup_id).strip() in self._filled_setup_ids

    def is_expired(self, setup_id: str) -> bool:
        return str(setup_id).strip() in self._expired_setup_ids

    def is_invalidated(self, setup_id: str) -> bool:
        return str(setup_id).strip() in self._invalidated_setup_ids

    def _now(self) -> datetime:
        clock_val = self._clock()
        if clock_val.tzinfo is None:
            raise ValueError(
                f"Authoritative clock must return timezone-aware datetime, got naive {clock_val!r}"
            )
        return clock_val.astimezone(timezone.utc)

    def get_available_equity(self) -> float:
        """Derive current available equity for risk-based position sizing."""
        if self._available_equity_provider is not None:
            return float(self._available_equity_provider())

        # Derived from initial equity plus realized P&L minus open gross exposure
        realized = sum(float(o.net_pnl) for o in self.exit_engine.completed_outcomes)
        open_positions = self.exit_engine.all_open_positions()
        exposure = sum(p.fill_price * p.quantity for p in open_positions)
        entry_fees = sum(p.entry_fees for p in open_positions)
        current_equity = self.config.initial_equity + realized - entry_fees
        return max(0.0, current_equity - exposure)

    def get_current_equity(self) -> float:
        """Derive total session equity."""
        realized = sum(float(o.net_pnl) for o in self.exit_engine.completed_outcomes)
        open_positions = self.exit_engine.all_open_positions()
        entry_fees = sum(p.entry_fees for p in open_positions)
        return self.config.initial_equity + realized - entry_fees

    def get_gross_exposure(self) -> float:
        """Total active gross exposure in cash currency."""
        return sum(p.fill_price * p.quantity for p in self.exit_engine.all_open_positions())

    def register_candidate(self, candidate: AcceptedCandidate) -> bool:
        """Register an admitted candidate into the pending-order tracker.

        Returns True if admitted into pending; False if already processed or terminal.
        """
        if self.is_finalized:
            raise IncompatibleSessionError("Cannot register candidate on finalized session")

        sid = candidate.setup_id
        if sid in self._processed_setup_ids:
            return False

        now = self._now()
        if now > candidate.valid_until:
            # Overdue at registration time; cannot become pending
            self._processed_setup_ids.add(sid)
            self._expired_setup_ids.add(sid)
            return False

        self._processed_setup_ids.add(sid)
        self._pending_setups[sid] = candidate
        return True

    def register_candidates(self, candidates: Sequence[AcceptedCandidate]) -> int:
        """Register multiple admitted candidates, returning count admitted into pending."""
        count = 0
        for cand in candidates:
            if self.register_candidate(cand):
                count += 1
        return count

    def expire_setup(
        self,
        setup_id: str,
        *,
        reason: str = "Validity deadline elapsed",
        timestamp: datetime | None = None,
    ) -> bool:
        """Durably expire a pending setup."""
        if self.is_finalized:
            raise IncompatibleSessionError("Cannot expire setup on finalized session")

        sid = str(setup_id).strip()
        if sid not in self._pending_setups:
            return False

        cand = self._pending_setups[sid]
        ts = timestamp or self._now()

        if self._journal is not None:
            if self._journal.is_poisoned:
                raise JournalIOError("Journal writer is poisoned")
            payload = {
                "setup_id": sid,
                "symbol": cand.symbol,
                "reason": reason,
                "expired_at": ts.isoformat(),
            }
            self._journal.append(JournalEventType.SETUP_EXPIRED, payload, timestamp=ts)

        del self._pending_setups[sid]
        self._expired_setup_ids.add(sid)
        return True

    def invalidate_setup(
        self,
        setup_id: str,
        *,
        reason: str = "Invalidated",
        timestamp: datetime | None = None,
    ) -> bool:
        """Durably invalidate a pending setup."""
        if self.is_finalized:
            raise IncompatibleSessionError("Cannot invalidate setup on finalized session")

        sid = str(setup_id).strip()
        if sid not in self._pending_setups:
            return False

        cand = self._pending_setups[sid]
        ts = timestamp or self._now()

        if self._journal is not None:
            if self._journal.is_poisoned:
                raise JournalIOError("Journal writer is poisoned")
            payload = {
                "setup_id": sid,
                "symbol": cand.symbol,
                "reason": reason,
                "invalidated_at": ts.isoformat(),
            }
            self._journal.append(JournalEventType.SETUP_INVALIDATED, payload, timestamp=ts)

        del self._pending_setups[sid]
        self._invalidated_setup_ids.add(sid)
        return True

    def _recover_from_journal(self) -> None:
        """Reconstruct pending, terminal, position, and evaluated candle state from journal events,
        and deterministically replay any ingested candles whose evaluation was not completed prior to restart."""
        if self._journal is None:
            return

        events = PaperJournalReader.read_events(
            self._journal.path,
            expected_session_id=self._journal.session_id,
        )

        ingested_candles: list[IngestedCandle] = []

        for e in events:
            ev_type = e.event_type
            payload = e.payload

            if ev_type is JournalEventType.SETUP_ADMITTED:
                sid = str(payload["setup_id"]).strip()
                self._processed_setup_ids.add(sid)
                from trading.paper.snapshot_adapter import PaperEntryIntent
                intent = PaperEntryIntent(
                    setup_id=sid,
                    symbol=str(payload["symbol"]).strip().upper(),
                    direction=V1Signal(str(payload["direction"]).strip().upper()),
                    entry_price=float(payload["entry_price"]),
                    stop_loss=float(payload["stop_loss"]),
                    target=float(payload["target"]),
                    risk_reward=float(payload["risk_reward"]),
                    valid_until=_parse_iso_tz_aware(payload["valid_until"], "valid_until"),
                    status=str(payload["status"]),
                    snapshot_timestamp=_parse_iso_tz_aware(payload["snapshot_timestamp"], "snapshot_timestamp")
                    if payload.get("snapshot_timestamp")
                    else e.timestamp,
                    score=float(payload["score"]) if payload.get("score") is not None else None,
                    broker_execution=False,
                )
                self._pending_setups[sid] = AcceptedCandidate(intent=intent, processed_at=e.timestamp)

            elif ev_type is JournalEventType.SETUP_EXPIRED:
                sid = str(payload["setup_id"]).strip()
                if sid in self._pending_setups:
                    del self._pending_setups[sid]
                self._expired_setup_ids.add(sid)
                self._processed_setup_ids.add(sid)

            elif ev_type is JournalEventType.SETUP_INVALIDATED:
                sid = str(payload["setup_id"]).strip()
                if sid in self._pending_setups:
                    del self._pending_setups[sid]
                self._invalidated_setup_ids.add(sid)
                self._processed_setup_ids.add(sid)

            elif ev_type is JournalEventType.POSITION_OPENED:
                sid = str(payload["setup_id"]).strip()
                sym = str(payload["symbol"]).strip().upper()
                if sid in self._pending_setups:
                    del self._pending_setups[sid]
                self._filled_setup_ids.add(sid)
                self._processed_setup_ids.add(sid)

                # Reconstruct PaperPosition in ExitEngine if not already open
                if not self.exit_engine.has_open_position(sym):
                    dir_val = str(payload["direction"]).strip().upper()
                    st_dir = StrategyDirection.LONG if dir_val in ("BUY", "LONG") else StrategyDirection.SHORT
                    order = PaperOrder(
                        timestamp=pd.Timestamp(payload["entry_time"]),
                        symbol=sym,
                        direction=st_dir,
                        requested_price=float(payload["requested_price"]),
                        fill_price=float(payload["fill_price"]),
                        quantity=float(payload["quantity"]),
                        status=PaperOrderStatus.FILLED,
                        fees=float(payload.get("entry_fees", 0.0)),
                        slippage_cost=float(payload.get("entry_slippage_cost", 0.0)),
                        reason=sid,
                    )
                    self.exit_engine.open_position(
                        order,
                        stop_price=float(payload["stop_price"]),
                        target_price=float(payload["target_price"]),
                        trade_id=str(payload["trade_id"]),
                        strategy_version=self.config.strategy_version,
                        model_version=self.config.model_version,
                        risk_version=self.config.risk_version,
                    )

            elif ev_type is JournalEventType.POSITION_CLOSED:
                sym = str(payload["symbol"]).strip().upper()
                pos = self.exit_engine.get_open_position(sym)
                if pos is not None and pos.trade_id == str(payload["trade_id"]):
                    from trading.paper.exit_engine import ExitReason
                    exit_reason_str = str(payload.get("exit_reason", "MANUAL")).strip().upper()
                    exit_reason = getattr(ExitReason, exit_reason_str, ExitReason.MANUAL)
                    outcome = self.exit_engine._close_position(
                        pos,
                        exit_time=pd.Timestamp(payload["exit_time"]),
                        exit_price=float(payload["exit_price"]),
                        reason=exit_reason,
                    )
                    del self.exit_engine._open_positions[sym]
                    self.exit_engine._completed_outcomes.append(outcome)
                    self.exit_engine._exit_reasons[pos.trade_id] = exit_reason

            elif ev_type is JournalEventType.CANDLE_INGESTED:
                c_ts = _parse_iso_tz_aware(payload["timestamp"], "timestamp")
                tf_min = 5
                tf_delta = timedelta(minutes=tf_min)
                is_boot = bool(payload.get("is_bootstrap", True))
                candle = IngestedCandle(
                    symbol=str(payload["symbol"]).strip().upper(),
                    timestamp=c_ts,
                    end_timestamp=c_ts + tf_delta,
                    open=float(payload["open"]),
                    high=float(payload["high"]),
                    low=float(payload["low"]),
                    close=float(payload["close"]),
                    volume=float(payload["volume"]),
                    timeframe_minutes=tf_min,
                    gap_seconds=0.0,
                    is_bootstrap=is_boot,
                )
                ingested_candles.append(candle)

            elif ev_type is JournalEventType.CANDLE_EVALUATED:
                sym = str(payload["symbol"]).strip().upper()
                c_ts = _parse_iso_tz_aware(payload["candle_timestamp"], "candle_timestamp")
                self._evaluated_candles.add((sym, c_ts.isoformat()))

            elif ev_type is JournalEventType.SESSION_FINALIZE:
                self._is_finalized = True

        # Identify ingested candles whose evaluation is not durably complete
        unevaluated_candles = [
            c for c in ingested_candles
            if (c.symbol, c.timestamp.isoformat()) not in self._evaluated_candles
        ]

        if not self._is_finalized and unevaluated_candles:
            # Deterministic sorting: symbol alphabetically, candle timestamp chronologically
            unevaluated_candles.sort(key=lambda c: (c.symbol, c.timestamp))

            for c in unevaluated_candles:
                if c.is_bootstrap:
                    # Bootstrap candles never trigger entries; durably mark evaluated
                    self._record_candle_evaluated(
                        c.symbol,
                        c.timestamp,
                        setups_evaluated=0,
                        eval_time=c.end_timestamp,
                    )
                    continue

                # Process exits on candle c for any position that was open before c
                if self.exit_engine.has_open_position(c.symbol):
                    pos = self.exit_engine.get_open_position(c.symbol)
                    if pos is not None and pos.entry_time <= c.timestamp:
                        trade_id = pos.trade_id
                        closed_outcomes = self.exit_engine.process_candle(c)
                        if closed_outcomes and self._journal is not None:
                            outcome = closed_outcomes[0]
                            exit_reason = self.exit_engine.exit_reasons.get(trade_id, ExitReason.MANUAL)
                            payload = {
                                "trade_id": trade_id,
                                "symbol": outcome.symbol,
                                "direction": outcome.direction.value,
                                "entry_time": outcome.entry_time.isoformat(),
                                "exit_time": outcome.exit_time.isoformat(),
                                "entry_price": outcome.entry_price,
                                "exit_price": outcome.exit_price,
                                "quantity": outcome.quantity,
                                "gross_pnl": outcome.gross_pnl,
                                "fees": outcome.fees,
                                "slippage_cost": outcome.slippage_cost,
                                "net_pnl": outcome.net_pnl,
                                "holding_minutes": outcome.holding_minutes,
                                "exit_reason": exit_reason.value if hasattr(exit_reason, "value") else str(exit_reason),
                                "mae": outcome.mae,
                                "mfe": outcome.mfe,
                            }
                            self._journal.append(
                                JournalEventType.POSITION_CLOSED,
                                payload,
                                timestamp=c.end_timestamp,
                            )

                # Find pending setups for this symbol, sorted by (processed_at, setup_id)
                symbol_setups = [
                    cand for cand in self._pending_setups.values()
                    if cand.symbol == c.symbol
                ]
                symbol_setups.sort(key=lambda cand: (cand.processed_at, cand.setup_id))

                for setup in symbol_setups:
                    sid = setup.setup_id
                    if sid not in self._pending_setups:
                        continue

                    # Causal check: candle bucket start must be strictly later than setup admission
                    if c.timestamp <= setup.processed_at:
                        continue

                    # Validity boundary check: candle completion must not exceed valid_until
                    if c.end_timestamp > setup.valid_until:
                        self.expire_setup(
                            sid,
                            reason="Validity deadline elapsed (candle end exceeds deadline)",
                            timestamp=c.end_timestamp,
                        )
                        continue

                    self._evaluate_setup_against_candle(setup, c, c.end_timestamp)

                # Durably record evaluation completed for this replayed candle
                self._record_candle_evaluated(
                    c.symbol,
                    c.timestamp,
                    setups_evaluated=len(symbol_setups),
                    eval_time=c.end_timestamp,
                )

        # Post-recovery expiry sweep
        now = self._now()
        for sid, cand in list(self._pending_setups.items()):
            if now > cand.valid_until:
                self.expire_setup(sid, reason="Validity deadline elapsed prior to recovery", timestamp=now)

    def evaluate_batch(
        self,
        candle_batch_or_map: CandleIngestionBatchResult | Mapping[str, Sequence[IngestedCandle]],
    ) -> OrderEvaluationBatchResult:
        """Evaluate multi-symbol incremental candles against active pending setups deterministically.

        Processes symbols lexicographically, candles chronologically, and setups by (admitted_at, setup_id).
        """
        if self.is_finalized:
            raise IncompatibleSessionError("Cannot evaluate orders on finalized session")

        now = self._now()
        evaluations: list[OrderEvaluationResult] = []
        filled_count = 0
        expired_count = 0
        invalidated_count = 0
        errors: list[str] = []

        # 1. Sweep active pending setups against authoritative clock deadline first
        for sid, cand in list(self._pending_setups.items()):
            if now > cand.valid_until:
                self.expire_setup(sid, reason="Validity deadline elapsed", timestamp=now)
                evaluations.append(
                    OrderEvaluationResult(
                        setup_id=sid,
                        symbol=cand.symbol,
                        previous_state=OrderLifecycleState.WAITING_TRIGGER,
                        new_state=OrderLifecycleState.EXPIRED,
                        reason="Validity deadline elapsed",
                        candle_timestamp=now,
                    )
                )
                expired_count += 1

        # 2. Extract per-symbol candles
        candle_map: dict[str, Sequence[IngestedCandle]] = {}
        if isinstance(candle_batch_or_map, CandleIngestionBatchResult):
            for sym, s_res in candle_batch_or_map.symbol_results.items():
                if s_res.success:
                    candle_map[sym] = s_res.incremental_candles
                else:
                    errors.append(f"Symbol '{sym}' failed ingestion; skipped order evaluation")
        elif isinstance(candle_batch_or_map, Mapping):
            for sym, seq in candle_batch_or_map.items():
                candle_map[str(sym).strip().upper()] = [c for c in seq if not c.is_bootstrap]
        else:
            raise TypeError(f"Invalid candle batch type: {type(candle_batch_or_map).__name__}")

        # 3. Deterministic symbol processing: sorted lexicographically
        sorted_symbols = sorted(candle_map.keys())

        for sym in sorted_symbols:
            candles = candle_map[sym]
            if not candles:
                continue

            # Sort candles chronologically
            sorted_candles = sorted(candles, key=lambda c: c.timestamp)

            # Evaluate each incremental candle
            for c in sorted_candles:
                # Never evaluate bootstrap candles
                if c.is_bootstrap:
                    self._record_candle_evaluated(sym, c.timestamp, setups_evaluated=0, eval_time=now)
                    continue

                # Find pending setups for this symbol, sorted by (admitted_at, setup_id)
                symbol_setups = [
                    cand for cand in self._pending_setups.values()
                    if cand.symbol == sym
                ]
                symbol_setups.sort(key=lambda cand: (cand.processed_at, cand.setup_id))

                for setup in symbol_setups:
                    sid = setup.setup_id
                    if sid not in self._pending_setups:
                        continue  # Already filled or terminated earlier in this loop

                    # Causal check: candle bucket start must be strictly later than setup admission
                    if c.timestamp <= setup.processed_at:
                        continue

                    # Validity boundary check: candle completion must not exceed valid_until
                    if c.end_timestamp > setup.valid_until:
                        self.expire_setup(sid, reason="Validity deadline elapsed (candle end exceeds deadline)", timestamp=c.end_timestamp)
                        evaluations.append(
                            OrderEvaluationResult(
                                setup_id=sid,
                                symbol=sym,
                                previous_state=OrderLifecycleState.WAITING_TRIGGER,
                                new_state=OrderLifecycleState.EXPIRED,
                                reason="Validity deadline elapsed (candle end exceeds deadline)",
                                candle_timestamp=c.timestamp,
                            )
                        )
                        expired_count += 1
                        continue

                    # Evaluate entry matrix against candle OHLC
                    res = self._evaluate_setup_against_candle(setup, c, now)
                    if res is not None:
                        evaluations.append(res)
                        if res.new_state is OrderLifecycleState.FILLED:
                            filled_count += 1
                        elif res.new_state is OrderLifecycleState.EXPIRED:
                            expired_count += 1
                        elif res.new_state is OrderLifecycleState.INVALIDATED:
                            invalidated_count += 1

                # Record candle evaluation completed durably
                self._record_candle_evaluated(
                    sym,
                    c.timestamp,
                    setups_evaluated=len(symbol_setups),
                    eval_time=now,
                )

        return OrderEvaluationBatchResult(
            evaluation_time=now,
            evaluations=tuple(evaluations),
            filled_count=filled_count,
            expired_count=expired_count,
            invalidated_count=invalidated_count,
            errors=tuple(errors),
        )

    def _evaluate_setup_against_candle(
        self,
        setup: AcceptedCandidate,
        candle: IngestedCandle,
        eval_time: datetime,
    ) -> OrderEvaluationResult | None:
        """Evaluate a single pending setup against an incremental completed candle."""
        sid = setup.setup_id
        sym = setup.symbol
        o, h, l, c = candle.open, candle.high, candle.low, candle.close
        e = setup.entry_price
        sl = setup.stop_loss
        t = setup.target
        is_buy = setup.direction.is_buy

        # ======================================================================
        # 1. Mutually Exclusive Decision Matrix
        # ======================================================================
        should_fill = False
        base_fill_price = 0.0

        if is_buy:
            # BUY setup: SL < E < T
            if o >= t:
                # BUY-01: Gapped beyond target -> INVALIDATED (price-condition invalidation)
                self.invalidate_setup(sid, reason="TARGET_GAP_CANCELLED", timestamp=candle.end_timestamp)
                return OrderEvaluationResult(
                    setup_id=sid,
                    symbol=sym,
                    previous_state=OrderLifecycleState.WAITING_TRIGGER,
                    new_state=OrderLifecycleState.INVALIDATED,
                    reason="TARGET_GAP_CANCELLED",
                    candle_timestamp=candle.timestamp,
                )
            elif l <= sl:
                # Breached stop
                if h >= e:
                    # BUY-02: Simultaneous touch -> conservative invalidation
                    reason = "Simultaneous entry and stop breach"
                else:
                    # BUY-03: Stop breached before entry
                    reason = "Stop loss breached before entry"
                self.invalidate_setup(sid, reason=reason, timestamp=candle.end_timestamp)
                return OrderEvaluationResult(
                    setup_id=sid,
                    symbol=sym,
                    previous_state=OrderLifecycleState.WAITING_TRIGGER,
                    new_state=OrderLifecycleState.INVALIDATED,
                    reason=reason,
                    candle_timestamp=candle.timestamp,
                )
            elif o < e <= h:
                # BUY-04: Normal limit-touch
                should_fill = True
                base_fill_price = e
            elif e <= o < t:
                # BUY-05: Gap through entry
                should_fill = True
                base_fill_price = o
            else:
                # BUY-06: No touch (h < e and l > sl)
                return None

        else:
            # SHORT setup: T < E < SL
            if o <= t:
                # SHORT-01: Gapped beyond target -> INVALIDATED (price-condition invalidation)
                self.invalidate_setup(sid, reason="TARGET_GAP_CANCELLED", timestamp=candle.end_timestamp)
                return OrderEvaluationResult(
                    setup_id=sid,
                    symbol=sym,
                    previous_state=OrderLifecycleState.WAITING_TRIGGER,
                    new_state=OrderLifecycleState.INVALIDATED,
                    reason="TARGET_GAP_CANCELLED",
                    candle_timestamp=candle.timestamp,
                )
            elif h >= sl:
                # Breached stop
                if l <= e:
                    # SHORT-02: Simultaneous touch -> conservative invalidation
                    reason = "Simultaneous entry and stop breach"
                else:
                    # SHORT-03: Stop breached before entry
                    reason = "Stop loss breached before entry"
                self.invalidate_setup(sid, reason=reason, timestamp=candle.end_timestamp)
                return OrderEvaluationResult(
                    setup_id=sid,
                    symbol=sym,
                    previous_state=OrderLifecycleState.WAITING_TRIGGER,
                    new_state=OrderLifecycleState.INVALIDATED,
                    reason=reason,
                    candle_timestamp=candle.timestamp,
                )
            elif l <= e < o:
                # SHORT-04: Normal limit-touch
                should_fill = True
                base_fill_price = e
            elif t < o <= e:
                # SHORT-05: Gap through entry
                should_fill = True
                base_fill_price = o
            else:
                # SHORT-06: No touch (l > e and h < sl)
                return None

        if not should_fill:
            return None

        # ======================================================================
        # 2. Risk Gates & Sizing Validation
        # ======================================================================
        # Gate A: Symbol isolation (one position per symbol)
        if self.exit_engine.has_open_position(sym):
            return None  # Blocked by active position on same symbol; remains pending

        # Gate B: Concurrency gate (max open positions)
        if len(self.exit_engine.all_open_positions()) >= self.risk_config.max_open_positions:
            return None  # Max positions reached; remains pending

        # Gate C: Daily loss limit gate
        current_equity = self.get_current_equity()
        realized_pnl = sum(float(outcome.net_pnl) for outcome in self.exit_engine.completed_outcomes)
        # Daily loss limit gate (strictly realized P&L per frozen contract; unrealized P&L is excluded)
        daily_state = DailyRiskState(
            day_start_equity=self.config.initial_equity,
            realized_pnl=realized_pnl,
            unrealized_pnl=0.0,
            open_positions=len(self.exit_engine.all_open_positions()),
        )
        if daily_loss_limit_reached(state=daily_state, max_daily_loss=self.risk_config.max_daily_loss):
            # Risk shutdown: invalidate pending order
            self.invalidate_setup(sid, reason="Daily loss limit reached", timestamp=candle.end_timestamp)
            return OrderEvaluationResult(
                setup_id=sid,
                symbol=sym,
                previous_state=OrderLifecycleState.WAITING_TRIGGER,
                new_state=OrderLifecycleState.INVALIDATED,
                reason="Daily loss limit reached",
                candle_timestamp=candle.timestamp,
            )

        # Gate D: Position Sizing via calculate_position_size
        stop_distance = abs(e - sl)
        if not math.isfinite(stop_distance) or stop_distance <= 0:
            self.invalidate_setup(sid, reason="Invalid stop distance", timestamp=candle.end_timestamp)
            return OrderEvaluationResult(
                setup_id=sid,
                symbol=sym,
                previous_state=OrderLifecycleState.WAITING_TRIGGER,
                new_state=OrderLifecycleState.INVALIDATED,
                reason="Invalid stop distance",
                candle_timestamp=candle.timestamp,
            )

        # Step D.1: Intrinsic sizing check on total session equity
        # Only stop distances that cannot produce 1 share with 100% unencumbered equity are intrinsically invalid.
        if current_equity <= 0:
            return None  # Session equity depleted; remains pending

        intrinsic_sizing = calculate_position_size(
            available_equity=current_equity,
            risk_per_trade=self.risk_config.risk_per_trade,
            stop_distance=stop_distance,
            quantity_step=self.risk_config.quantity_step,
        )
        if intrinsic_sizing.quantity < 1.0:
            # Stop distance intrinsically too wide for total risk budget; permanently invalidate
            reason = f"Insufficient risk budget for stop distance (quantity {intrinsic_sizing.quantity:.2f} < 1)"
            self.invalidate_setup(sid, reason=reason, timestamp=candle.end_timestamp)
            return OrderEvaluationResult(
                setup_id=sid,
                symbol=sym,
                previous_state=OrderLifecycleState.WAITING_TRIGGER,
                new_state=OrderLifecycleState.INVALIDATED,
                reason=reason,
                candle_timestamp=candle.timestamp,
            )

        # Step D.2: Temporary cash/exposure constraint check
        available_equity = self.get_available_equity()
        if available_equity <= 0:
            return None  # Capital temporarily tied up in other positions; remains pending

        sizing = calculate_position_size(
            available_equity=available_equity,
            risk_per_trade=self.risk_config.risk_per_trade,
            stop_distance=stop_distance,
            quantity_step=self.risk_config.quantity_step,
        )

        quantity = sizing.quantity
        if quantity < 1.0:
            # Temporary cash/exposure block: remains pending until existing positions release capital
            return None

        # Gate E: Gross exposure cap
        new_notional = base_fill_price * quantity
        current_exposure = self.get_gross_exposure()
        if (current_exposure + new_notional) / current_equity > self.risk_config.max_gross_exposure:
            return None  # Gross exposure cap exceeded; remains pending

        # ======================================================================
        # 3. Execution Costs & Fill Calculation
        # ======================================================================
        fee_rate = self.config.fee_bps / 10_000.0
        slip_rate = self.config.slippage_bps / 10_000.0

        if is_buy:
            actual_fill_price = base_fill_price * (1.0 + slip_rate)
            entry_slippage_cost = (actual_fill_price - base_fill_price) * quantity
        else:
            actual_fill_price = base_fill_price * (1.0 - slip_rate)
            entry_slippage_cost = (base_fill_price - actual_fill_price) * quantity

        entry_fees = actual_fill_price * quantity * fee_rate

        trade_id = f"TRADE-{sym}-{sid}-{candle.end_timestamp.strftime('%Y%m%d%H%M%S')}"

        # ======================================================================
        # 4. Write-Ahead Persistence (fsync before memory mutation)
        # ======================================================================
        if self._journal is not None:
            if self._journal.is_poisoned:
                raise JournalIOError("Journal writer is poisoned")
            payload = {
                "trade_id": trade_id,
                "setup_id": sid,
                "symbol": sym,
                "direction": setup.direction.value,
                "entry_time": candle.end_timestamp.isoformat(),
                "fill_price": actual_fill_price,
                "requested_price": e,
                "quantity": quantity,
                "stop_price": sl,
                "target_price": t,
                "entry_fees": entry_fees,
                "entry_slippage_cost": entry_slippage_cost,
            }
            self._journal.append(JournalEventType.POSITION_OPENED, payload, timestamp=eval_time)

        # ======================================================================
        # 5. In-Memory State Mutation
        # ======================================================================
        del self._pending_setups[sid]
        self._filled_setup_ids.add(sid)

        st_dir = StrategyDirection.LONG if is_buy else StrategyDirection.SHORT
        order = PaperOrder(
            timestamp=pd.Timestamp(candle.end_timestamp),
            symbol=sym,
            direction=st_dir,
            requested_price=e,
            fill_price=actual_fill_price,
            quantity=quantity,
            status=PaperOrderStatus.FILLED,
            fees=entry_fees,
            slippage_cost=entry_slippage_cost,
            reason=sid,
        )

        self.exit_engine.open_position(
            order,
            stop_price=sl,
            target_price=t,
            trade_id=trade_id,
            strategy_version=self.config.strategy_version,
            model_version=self.config.model_version,
            risk_version=self.config.risk_version,
        )

        return OrderEvaluationResult(
            setup_id=sid,
            symbol=sym,
            previous_state=OrderLifecycleState.WAITING_TRIGGER,
            new_state=OrderLifecycleState.FILLED,
            reason="Limit touch condition satisfied",
            fill_price=actual_fill_price,
            requested_price=e,
            quantity=quantity,
            fees=entry_fees,
            slippage_cost=entry_slippage_cost,
            trade_id=trade_id,
            candle_timestamp=candle.timestamp,
        )


__all__ = [
    "OrderEvaluationBatchResult",
    "OrderEvaluationResult",
    "OrderLifecycleState",
    "PendingOrderTracker",
    "PendingOrderTrackerConfig",
]
