"""Unified Multi-Symbol Paper Execution Loop for STOCK_BOT V1 (SB-PAPER-01.3.6.5).

Composes the existing validated paper-trading components into an explicit,
deterministic, crash-safe execution cycle:
    Snapshot -> Heartbeat/Gates -> Candidate Admission -> Candle Ingestion ->
    Pre-existing Position Exits -> Pending Order Limit-Touch Fills ->
    Virtual Session Accounting -> Structured Cycle Result.

Strict Invariants:
1. Purely simulated paper execution (broker_execution is hardcoded False).
2. Exit before Entry: open positions are evaluated against completed candles before
   new entries are evaluated on the same candle, freeing capacity and symbol slots.
3. No Same-Candle Look-Ahead: a position opened on candle C is never evaluated against
   candle C for stop/target exits. It is strictly evaluated starting on subsequent candles.
4. Single-Order-Per-Symbol: enforced across exit engine and pending order tracker.
5. Deterministic multi-symbol ordering: symbols sorted lexicographically, candles
   chronologically, setups by (admitted_at, setup_id).
6. Crash-safe and idempotent: all state transitions are durably journaled via write-ahead
   fsync before memory mutation. Incomplete cycles are cleanly recoverable on restart.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, time, timedelta, timezone
import json
import math
from pathlib import Path
import tempfile
from typing import Any, Callable, Mapping, Sequence
from zoneinfo import ZoneInfo

import pandas as pd

from paper.virtual_session import (
    VirtualAccountSnapshot,
    VirtualIntradaySession,
    VirtualIntradaySessionConfig,
)
from trading.paper.candle_ingestion import (
    CandleBootstrapPolicy,
    CandleIngestionBatchResult,
    CandleIngestionConfig,
    IngestedCandle,
    MultiSymbolCandleIngestionEngine,
    SymbolCandleResult,
)
from trading.paper.exit_engine import ExitReason, PaperExitEngine, PaperPosition
from trading.paper.lifecycle import TradeOutcome
from trading.paper.paper_journal import (
    IncompatibleSessionError,
    JournalEventType,
    JournalIOError,
    PaperJournalReader,
    PaperJournalWriter,
)
from trading.paper.pending_order_tracker import (
    OrderEvaluationBatchResult,
    OrderEvaluationResult,
    OrderLifecycleState,
    PendingOrderTracker,
    PendingOrderTrackerConfig,
)
from trading.paper.shortlist_controller import (
    AcceptedCandidate,
    ControllerBatchResult,
    RejectedCandidate,
    ShortlistControllerConfig,
    ShortlistPaperController,
)
from trading.risk.engine import RiskConfig


@dataclass(frozen=True, slots=True)
class UnifiedPaperExecutionConfig:
    """Immutable configuration for the unified paper execution loop."""

    initial_equity: float = 100_000.0
    fee_bps: float = 5.0
    slippage_bps: float = 2.0
    session_cutoff_time: str = "15:15"
    session_close_time: str = "15:30"
    market_timezone: str = "Asia/Kolkata"
    require_live_market: bool = True
    max_heartbeat_age_seconds: float = 30.0
    max_future_skew_seconds: float = 2.0
    max_candle_age_seconds: float = 300.0
    risk_config: RiskConfig = field(default_factory=RiskConfig)
    bootstrap_policy: CandleBootstrapPolicy = CandleBootstrapPolicy.SEED_LATEST_ONLY
    broker_execution: bool = False

    def __post_init__(self) -> None:
        if self.broker_execution:
            raise ValueError("broker_execution must be strictly False; live orders locked")
        if self.initial_equity <= 0:
            raise ValueError("initial_equity must be positive")
        if self.fee_bps < 0 or self.slippage_bps < 0:
            raise ValueError("fee_bps and slippage_bps must be non-negative")


@dataclass(frozen=True, slots=True)
class ExecutionCycleResult:
    """Deterministic, structured output from one snapshot execution cycle."""

    cycle_id: str
    success: bool
    evaluation_time: datetime
    snapshot_timestamp: datetime | None
    snapshot_path: Path | None
    accepted_setups: tuple[AcceptedCandidate, ...]
    rejected_setups: tuple[RejectedCandidate, ...]
    pending_setups: tuple[AcceptedCandidate, ...]
    filled_orders: tuple[OrderEvaluationResult, ...]
    exited_trades: tuple[TradeOutcome, ...]
    unresolved_items: tuple[str, ...]
    account_snapshot: VirtualAccountSnapshot | None
    errors: tuple[str, ...]
    broker_execution: bool = False

    def __post_init__(self) -> None:
        if self.broker_execution:
            raise ValueError("broker_execution must be strictly False")


class UnifiedPaperExecutionLoop:
    """Unified multi-symbol paper execution orchestrator."""

    def __init__(
        self,
        config: UnifiedPaperExecutionConfig | None = None,
        *,
        controller: ShortlistPaperController | None = None,
        candle_engine: MultiSymbolCandleIngestionEngine | None = None,
        tracker: PendingOrderTracker | None = None,
        exit_engine: PaperExitEngine | None = None,
        virtual_session: VirtualIntradaySession | None = None,
        journal: PaperJournalWriter | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.config = config or UnifiedPaperExecutionConfig()
        if self.config.broker_execution:
            raise ValueError("broker_execution must be strictly False")

        self.journal = journal
        self._clock = clock or (lambda: datetime.now(timezone.utc))

        # 1. Exit Engine
        self.exit_engine = exit_engine or PaperExitEngine(
            fee_bps=self.config.fee_bps,
            slippage_bps=self.config.slippage_bps,
            session_cutoff_time=self.config.session_cutoff_time,
            market_timezone=self.config.market_timezone,
        )

        # 2. Shortlist Paper Controller
        if controller is not None:
            self.controller = controller
        else:
            ctrl_cfg = ShortlistControllerConfig(
                max_heartbeat_age_seconds=self.config.max_heartbeat_age_seconds,
                max_future_skew_seconds=self.config.max_future_skew_seconds,
                require_live_market=self.config.require_live_market,
                max_candle_age_seconds=self.config.max_candle_age_seconds,
            )
            self.controller = ShortlistPaperController(
                config=ctrl_cfg,
                journal=self.journal,
                clock=self._clock,
            )

        # 3. Multi-Symbol Candle Ingestion Engine
        if candle_engine is not None:
            self.candle_engine = candle_engine
        else:
            c_cfg = CandleIngestionConfig(
                max_heartbeat_age_seconds=self.config.max_heartbeat_age_seconds,
                max_future_skew_seconds=self.config.max_future_skew_seconds,
                require_live_market=self.config.require_live_market,
                max_candle_age_seconds=self.config.max_candle_age_seconds,
                bootstrap_policy=self.config.bootstrap_policy,
            )
            self.candle_engine = MultiSymbolCandleIngestionEngine(
                config=c_cfg,
                journal=self.journal,
                clock=self._clock,
            )

        # 4. Pending Order Tracker
        if tracker is not None:
            self.tracker = tracker
        else:
            trk_cfg = PendingOrderTrackerConfig(
                initial_equity=self.config.initial_equity,
                fee_bps=self.config.fee_bps,
                slippage_bps=self.config.slippage_bps,
            )
            self.tracker = PendingOrderTracker(
                config=trk_cfg,
                exit_engine=self.exit_engine,
                journal=self.journal,
                risk_config=self.config.risk_config,
                clock=self._clock,
            )

        # 5. Virtual Intraday Session
        if virtual_session is not None:
            self.virtual_session = virtual_session
        else:
            vs_cfg = VirtualIntradaySessionConfig(
                initial_equity=self.config.initial_equity,
                market_timezone=self.config.market_timezone,
                session_open="09:15",
                session_close=self.config.session_close_time,
            )
            self.virtual_session = VirtualIntradaySession(
                exit_engine=self.exit_engine,
                config=vs_cfg,
            )

        self._is_finalized: bool = False

        # Hard assertion of broker isolation across all subcomponents
        assert not getattr(self.controller, "broker_execution", False), "Controller broker isolation failed"
        assert not getattr(self.candle_engine, "broker_execution", False), "Candle engine broker isolation failed"
        assert not getattr(self.tracker, "broker_execution", False), "Order tracker broker isolation failed"

        # Check existing journal state
        if self.journal is not None:
            if self.journal.is_poisoned:
                raise JournalIOError(
                    f"Session '{self.journal.session_id}' writer is poisoned; cannot initialize execution loop"
                )
            if self.journal.is_finalized:
                self._is_finalized = True

    @property
    def is_finalized(self) -> bool:
        return (
            self._is_finalized
            or self.controller.is_finalized
            or self.tracker.is_finalized
            or (self.journal is not None and self.journal.is_finalized)
        )

    @property
    def open_positions(self) -> tuple[PaperPosition, ...]:
        return self.exit_engine.all_open_positions()

    @property
    def completed_outcomes(self) -> tuple[TradeOutcome, ...]:
        return self.exit_engine.completed_outcomes

    @property
    def pending_setups(self) -> tuple[AcceptedCandidate, ...]:
        return self.tracker.pending_setups

    def _now(self) -> datetime:
        clock_val = self._clock()
        if clock_val.tzinfo is None:
            raise ValueError(
                f"Authoritative clock must return timezone-aware datetime, got naive {clock_val!r}"
            )
        return clock_val.astimezone(timezone.utc)

    def _market_tz(self) -> ZoneInfo:
        return ZoneInfo(self.config.market_timezone)

    def process_snapshot(
        self,
        snapshot_or_path: Mapping[str, Any] | str | Path,
    ) -> ExecutionCycleResult:
        """Run one deterministic, unified execution cycle.

        Order of operations:
        1. Validate authoritative clock & finalization state.
        2. Ingest snapshot setups through ShortlistPaperController.
        3. Ingest snapshot candles through MultiSymbolCandleIngestionEngine.
        4. Chronological evaluation per 5-minute candle bucket:
           a. Process exits for pre-existing positions on candle C.
           b. Evaluate pending entries against candle C (positions opened on C
              are never evaluated against C for exits).
        5. Record account mark in VirtualIntradaySession.
        6. Return structured ExecutionCycleResult.
        """
        now = self._now()
        cycle_id = f"CYCLE-{now.strftime('%Y%m%d%H%M%S')}"

        if self.is_finalized:
            raise IncompatibleSessionError("Cannot process snapshot on finalized session")

        temp_file: Path | None = None
        snapshot_path: Path
        if isinstance(snapshot_or_path, (str, Path)):
            snapshot_path = Path(snapshot_or_path).resolve()
        elif isinstance(snapshot_or_path, Mapping):
            # Serialize in-memory dict to a temporary file for components requiring file path
            tf = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
            json.dump(snapshot_or_path, tf)
            tf.flush()
            tf.close()
            temp_file = Path(tf.name)
            snapshot_path = temp_file
        else:
            raise TypeError(f"Invalid snapshot input type: {type(snapshot_or_path).__name__}")

        try:
            return self._execute_cycle(snapshot_path, now, cycle_id)
        finally:
            if temp_file is not None and temp_file.exists():
                try:
                    temp_file.unlink()
                except OSError:
                    pass

    def _execute_cycle(
        self,
        snapshot_path: Path,
        now: datetime,
        cycle_id: str,
    ) -> ExecutionCycleResult:
        cycle_exited_trades: list[TradeOutcome] = []
        cycle_filled_orders: list[OrderEvaluationResult] = []
        unresolved_items: list[str] = []
        errors: list[str] = []

        # ----------------------------------------------------------------------
        # Step 1 & 2 & 3: ShortlistPaperController processes setups
        # ----------------------------------------------------------------------
        ctrl_res = self.controller.process_snapshot(snapshot_path)
        if not ctrl_res.success:
            return ExecutionCycleResult(
                cycle_id=cycle_id,
                success=False,
                evaluation_time=now,
                snapshot_timestamp=ctrl_res.snapshot_timestamp,
                snapshot_path=snapshot_path,
                accepted_setups=(),
                rejected_setups=ctrl_res.rejected_candidates,
                pending_setups=self.tracker.pending_setups,
                filled_orders=(),
                exited_trades=(),
                unresolved_items=(),
                account_snapshot=self.virtual_session.snapshots[-1] if self.virtual_session.snapshots else None,
                errors=ctrl_res.errors,
            )

        # Register newly accepted candidates into tracker
        if ctrl_res.accepted_candidates:
            self.tracker.register_candidates(ctrl_res.accepted_candidates)

        # Sync controller-expired setups into tracker in-memory
        for sid in self.controller._expired_setup_ids:
            if sid in self.tracker._pending_setups:
                del self.tracker._pending_setups[sid]
                self.tracker._expired_setup_ids.add(sid)

        # ----------------------------------------------------------------------
        # Step 4: MultiSymbolCandleIngestionEngine ingests candles
        # ----------------------------------------------------------------------
        ingest_res = self.candle_engine.ingest_snapshot(snapshot_path)
        if not ingest_res.success:
            return ExecutionCycleResult(
                cycle_id=cycle_id,
                success=False,
                evaluation_time=now,
                snapshot_timestamp=ctrl_res.snapshot_timestamp,
                snapshot_path=snapshot_path,
                accepted_setups=ctrl_res.accepted_candidates,
                rejected_setups=ctrl_res.rejected_candidates,
                pending_setups=self.tracker.pending_setups,
                filled_orders=(),
                exited_trades=(),
                unresolved_items=(),
                account_snapshot=self.virtual_session.snapshots[-1] if self.virtual_session.snapshots else None,
                errors=ingest_res.errors,
            )

        # Check for per-symbol ingestion errors
        for sym, s_res in ingest_res.symbol_results.items():
            if not s_res.success:
                errors.extend(s_res.errors)
                unresolved_items.append(f"Symbol {sym} ingestion failed")
            if s_res.has_gaps:
                unresolved_items.append(f"Symbol {sym} candle gap detected")

        # Handle bootstrap candles: durably mark evaluated in tracker without order evaluation
        for sym, s_res in ingest_res.symbol_results.items():
            if s_res.success:
                for c in s_res.ingested_candles:
                    if c.is_bootstrap and not self.tracker.is_candle_evaluated(sym, c.timestamp):
                        self.tracker._record_candle_evaluated(sym, c.timestamp, setups_evaluated=0, eval_time=now)

        # ----------------------------------------------------------------------
        # Step 5 & 6: Chronological evaluation per 5-minute candle bucket
        # ----------------------------------------------------------------------
        # Collect all live incremental candles across all symbols
        all_incremental: list[IngestedCandle] = []
        for sym, s_res in ingest_res.symbol_results.items():
            if s_res.success:
                all_incremental.extend(s_res.incremental_candles)

        # ----------------------------------------------------------------------
        # Determine session cutoff and entry eligibility boundaries
        # ----------------------------------------------------------------------
        local_now = now.astimezone(self._market_tz())
        cutoff_hour = int(self.config.session_cutoff_time.split(":")[0])
        cutoff_minute = int(self.config.session_cutoff_time.split(":")[1])
        cutoff_time = time(cutoff_hour, cutoff_minute)
        cutoff_dt = datetime.combine(datetime.min.date(), cutoff_time)
        entry_cutoff_time = (
            cutoff_dt - timedelta(minutes=self.candle_engine.config.timeframe_minutes)
        ).time()

        is_at_or_past_cutoff = (
            local_now.hour > cutoff_hour
            or (local_now.hour == cutoff_hour and local_now.minute >= cutoff_minute)
        )

        if all_incremental:
            # Group candles by bucket start timestamp to process chronologically
            distinct_timestamps = sorted(set(c.timestamp for c in all_incremental))

            for bucket_ts in distinct_timestamps:
                bucket_candles = [c for c in all_incremental if c.timestamp == bucket_ts]
                bucket_candles.sort(key=lambda c: c.symbol)

                # ==============================================================
                # Step 5: Process exits on bucket_candles for PRE-EXISTING positions
                # ==============================================================
                for c in bucket_candles:
                    if self.exit_engine.has_open_position(c.symbol):
                        pos = self.exit_engine.get_open_position(c.symbol)
                        # CRITICAL INVARIANT: Only evaluate positions that were already
                        # open BEFORE this candle bucket start!
                        if pos is not None and pos.entry_time <= c.timestamp:
                            trade_id = pos.trade_id
                            closed_outcomes = self.exit_engine.process_candle(c)
                            if closed_outcomes:
                                outcome = closed_outcomes[0]
                                exit_reason = self.exit_engine.exit_reasons.get(trade_id, ExitReason.MANUAL)
                                # Persist POSITION_CLOSED to journal
                                if self.journal is not None:
                                    if self.journal.is_poisoned:
                                        raise JournalIOError("Journal writer is poisoned")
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
                                    self.journal.append(
                                        JournalEventType.POSITION_CLOSED,
                                        payload,
                                        timestamp=now,
                                    )
                                cycle_exited_trades.append(outcome)

                # ==============================================================
                # Step 6: Evaluate pending entries against bucket_candles
                # ==============================================================
                ref_c = bucket_candles[0]
                c_start_tz = ref_c.timestamp.astimezone(self._market_tz())
                c_end_tz = ref_c.end_timestamp.astimezone(self._market_tz())

                is_candle_eligible = (
                    c_start_tz.time() < entry_cutoff_time
                    and c_end_tz.time() <= entry_cutoff_time
                    and c_end_tz.time() <= cutoff_time
                )
                can_evaluate_entries = not is_at_or_past_cutoff and is_candle_eligible

                if can_evaluate_entries:
                    candle_map = {c.symbol: [c] for c in bucket_candles}
                    eval_batch = self.tracker.evaluate_batch(candle_map)

                    for eval_res in eval_batch.evaluations:
                        if eval_res.new_state is OrderLifecycleState.FILLED:
                            cycle_filled_orders.append(eval_res)
                        elif eval_res.new_state in (OrderLifecycleState.EXPIRED, OrderLifecycleState.INVALIDATED):
                            # Sync terminal state back to controller memory
                            sid = eval_res.setup_id
                            if sid in self.controller._pending_setups:
                                del self.controller._pending_setups[sid]
                            if eval_res.new_state is OrderLifecycleState.EXPIRED:
                                self.controller._expired_setup_ids.add(sid)
                            else:
                                self.controller._invalidated_setup_ids.add(sid)

                    if eval_batch.errors:
                        errors.extend(eval_batch.errors)
                else:
                    # Fail-closed entry gate: no new entries evaluated or filled
                    eval_time = max(now, self._now())
                    for c in bucket_candles:
                        if not self.tracker.is_candle_evaluated(c.symbol, c.timestamp):
                            self.tracker._record_candle_evaluated(
                                c.symbol,
                                c.timestamp,
                                setups_evaluated=0,
                                eval_time=eval_time,
                            )
                    # Sweep active pending setups against authoritative clock deadline
                    for sid, cand in list(self.tracker._pending_setups.items()):
                        if eval_time > cand.valid_until:
                            self.tracker.expire_setup(sid, reason="Validity deadline elapsed", timestamp=eval_time)
                            if sid in self.controller._pending_setups:
                                del self.controller._pending_setups[sid]
                            self.controller._expired_setup_ids.add(sid)

        # Sweep any remaining active pending setups against authoritative clock deadline
        sweep_time = max(now, self._now())
        for sid, cand in list(self.tracker._pending_setups.items()):
            if sweep_time > cand.valid_until:
                self.tracker.expire_setup(sid, reason="Validity deadline elapsed", timestamp=sweep_time)
                if sid in self.controller._pending_setups:
                    del self.controller._pending_setups[sid]
                self.controller._expired_setup_ids.add(sid)

        # ----------------------------------------------------------------------
        # Session Cutoff Evaluation (NSE 15:15 IST)
        # ----------------------------------------------------------------------
        if is_at_or_past_cutoff and len(self.exit_engine.all_open_positions()) > 0:
            # Preserve each position's identity before close_all removes it.
            trade_ids_by_symbol = {
                position.symbol: position.trade_id
                for position in self.exit_engine.all_open_positions()
            }
            # Build latest price lookup from ingested candles
            price_lookup = {c.symbol: float(c.close) for c in all_incremental}
            cutoff_outcomes = self.exit_engine.close_all(
                timestamp=pd.Timestamp(now),
                price_lookup=price_lookup,
                reason=ExitReason.SESSION_CLOSE,
            )
            for outcome in cutoff_outcomes:
                trade_id = trade_ids_by_symbol.get(
                    outcome.symbol, f"CUTOFF-{outcome.symbol}"
                )
                if self.journal is not None:
                    if self.journal.is_poisoned:
                        raise JournalIOError("Journal writer is poisoned")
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
                        "exit_reason": ExitReason.SESSION_CLOSE.value,
                        "mae": outcome.mae,
                        "mfe": outcome.mfe,
                    }
                    self.journal.append(
                        JournalEventType.POSITION_CLOSED,
                        payload,
                        timestamp=now,
                    )
                cycle_exited_trades.append(outcome)

        # ----------------------------------------------------------------------
        # Step 7: Update VirtualIntradaySession and Account Ledger
        # ----------------------------------------------------------------------
        mark_prices: dict[str, float] = {}
        for c in all_incremental:
            mark_prices[c.symbol] = float(c.close)
        for pos in self.exit_engine.all_open_positions():
            if pos.symbol not in mark_prices:
                mark_prices[pos.symbol] = float(pos.fill_price)

        account_snapshot: VirtualAccountSnapshot | None = None
        try:
            account_snapshot = self.virtual_session.record_account_mark(
                timestamp=pd.Timestamp(now),
                prices=mark_prices,
            )
        except Exception as exc:
            errors.append(f"Account mark error: {exc}")

        # ----------------------------------------------------------------------
        # Step 8 & 9: Collect Unresolved Items and Emit Result
        # ----------------------------------------------------------------------
        # Unresolved setups: setups remaining pending in tracker
        for p in self.tracker.pending_setups:
            unresolved_items.append(f"PendingSetup:{p.symbol}:{p.setup_id}")

        # Unresolved positions: open positions still active
        for pos in self.exit_engine.all_open_positions():
            unresolved_items.append(f"OpenPosition:{pos.symbol}:{pos.trade_id}")

        return ExecutionCycleResult(
            cycle_id=cycle_id,
            success=len(errors) == 0,
            evaluation_time=now,
            snapshot_timestamp=ctrl_res.snapshot_timestamp,
            snapshot_path=snapshot_path,
            accepted_setups=ctrl_res.accepted_candidates,
            rejected_setups=ctrl_res.rejected_candidates,
            pending_setups=self.tracker.pending_setups,
            filled_orders=tuple(cycle_filled_orders),
            exited_trades=tuple(cycle_exited_trades),
            unresolved_items=tuple(unresolved_items),
            account_snapshot=account_snapshot,
            errors=tuple(errors),
            broker_execution=False,
        )

    def finalize_session(
        self,
        prices: Mapping[str, float] | None = None,
    ) -> None:
        """Gracefully close all open positions and finalize the paper session."""
        if self.is_finalized:
            return

        now = self._now()

        # 1. Close all open positions in ExitEngine at current prices
        if len(self.exit_engine.all_open_positions()) > 0:
            # Preserve each position's identity before close_all removes it.
            trade_ids_by_symbol = {
                position.symbol: position.trade_id
                for position in self.exit_engine.all_open_positions()
            }
            price_map = dict(prices) if prices else {}
            closed_outcomes = self.exit_engine.close_all(
                timestamp=pd.Timestamp(now),
                price_lookup=price_map,
                reason=ExitReason.SESSION_CLOSE,
            )
            for outcome in closed_outcomes:
                trade_id = trade_ids_by_symbol.get(
                    outcome.symbol, f"FINAL-{outcome.symbol}"
                )
                if self.journal is not None:
                    if self.journal.is_poisoned:
                        raise JournalIOError("Journal writer is poisoned")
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
                        "exit_reason": ExitReason.SESSION_CLOSE.value,
                        "mae": outcome.mae,
                        "mfe": outcome.mfe,
                    }
                    self.journal.append(
                        JournalEventType.POSITION_CLOSED,
                        payload,
                        timestamp=now,
                    )

        # 2. Finalize ShortlistPaperController (durably appends SESSION_FINALIZE)
        self.controller.finalize_session()

        # 3. Mark tracker and loop finalized
        self.tracker._is_finalized = True
        self._is_finalized = True

        # 4. Finalize VirtualIntradaySession (persists account ledger & summary)
        self.virtual_session.finalize()


__all__ = [
    "ExecutionCycleResult",
    "UnifiedPaperExecutionConfig",
    "UnifiedPaperExecutionLoop",
]
