"""Multi-Symbol Shortlist Paper Controller for STOCK_BOT V1.

Consumes SnapshotAdapter output, enforces strict setup_id deduplication across
repeating snapshots, validates the 30-second snapshot heartbeat boundary independently
from the 300-second completed-candle freshness contract, and coordinates multi-symbol
candidate processing with zero broker execution.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from trading.paper.paper_journal import (
    IncompatibleSessionError,
    JournalEventType,
    PaperJournalReader,
    PaperJournalWriter,
    REQUIRED_SESSION_CONFIG_KEYS,
)
from trading.paper.snapshot_adapter import (
    PaperEntryIntent,
    RejectedSetupRecord,
    SnapshotAdapter,
    SnapshotAdapterConfig,
    SnapshotAdapterResult,
)
from v1_signal.contracts import V1SetupStatus, V1Signal


@dataclass(frozen=True, slots=True)
class AcceptedCandidate:
    """An accepted, deduplicated paper entry candidate intent."""

    intent: PaperEntryIntent
    processed_at: datetime

    @property
    def setup_id(self) -> str:
        return self.intent.setup_id

    @property
    def symbol(self) -> str:
        return self.intent.symbol

    @property
    def direction(self) -> V1Signal:
        return self.intent.direction

    @property
    def entry_price(self) -> float:
        return self.intent.entry_price

    @property
    def stop_loss(self) -> float:
        return self.intent.stop_loss

    @property
    def target(self) -> float:
        return self.intent.target

    @property
    def risk_reward(self) -> float:
        return self.intent.risk_reward

    @property
    def valid_until(self) -> datetime:
        return self.intent.valid_until

    @property
    def status(self) -> str:
        return self.intent.status

    @property
    def observed_ltp(self) -> float | None:
        return self.intent.observed_ltp

    @property
    def score(self) -> float | None:
        return self.intent.score

    @property
    def snapshot_timestamp(self) -> datetime:
        return self.intent.snapshot_timestamp

    @property
    def broker_execution(self) -> bool:
        return False

    def as_dict(self) -> dict[str, Any]:
        return {
            "setup_id": self.setup_id,
            "symbol": self.symbol,
            "direction": self.direction.value,
            "entry_price": self.entry_price,
            "stop_loss": self.stop_loss,
            "target": self.target,
            "risk_reward": self.risk_reward,
            "valid_until": self.valid_until.isoformat(),
            "status": self.status,
            "processed_at": self.processed_at.isoformat(),
            "snapshot_timestamp": self.snapshot_timestamp.isoformat(),
            "observed_ltp": self.observed_ltp,
            "score": self.score,
            "broker_execution": False,
        }


@dataclass(frozen=True, slots=True)
class RejectedCandidate:
    """A candidate rejected during controller processing with explicit reason."""

    setup_id: str | None
    symbol: str | None
    status: str | None
    reason: str
    raw_data: Mapping[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "setup_id": self.setup_id,
            "symbol": self.symbol,
            "status": self.status,
            "reason": self.reason,
            "raw_data": dict(self.raw_data),
        }


@dataclass(frozen=True, slots=True)
class ControllerBatchResult:
    """Deterministic result of processing a snapshot cycle."""

    success: bool
    snapshot_path: Path | None
    evaluation_time: datetime
    snapshot_timestamp: datetime | None
    heartbeat_age_seconds: float | None
    accepted_candidates: tuple[AcceptedCandidate, ...] = ()
    rejected_candidates: tuple[RejectedCandidate, ...] = ()
    duplicate_candidates: tuple[RejectedCandidate, ...] = ()
    errors: tuple[str, ...] = ()

    @property
    def accepted_count(self) -> int:
        return len(self.accepted_candidates)

    @property
    def rejected_count(self) -> int:
        return len(self.rejected_candidates)

    @property
    def duplicate_count(self) -> int:
        return len(self.duplicate_candidates)


@dataclass(frozen=True, slots=True)
class ShortlistControllerConfig:
    """Configuration for multi-symbol shortlist controller."""

    max_heartbeat_age_seconds: float = 30.0
    max_future_skew_seconds: float = 2.0
    require_live_market: bool = True
    max_candle_age_seconds: float = 300.0
    eligible_statuses: frozenset[str] = frozenset({
        V1SetupStatus.CONFIRMED.value,
    })


class ShortlistPaperController:
    """Deterministic multi-symbol shortlist paper controller.

    Guarantees:
    - Purely observation / simulated intent orchestration (broker_execution = False).
    - Strict setup_id deduplication across lifetime of the controller.
    - Distinct setup IDs for the same symbol remain distinguishable.
    - Fails closed on stale snapshot heartbeat (>30s) or future clock skew (>2s).
    - Rejects TRIGGERED candidates as unverified entry intents.
    - Never promotes daily_shortlist.history entries.
    """

    def __init__(
        self,
        config: ShortlistControllerConfig | None = None,
        *,
        adapter: SnapshotAdapter | None = None,
        clock: Callable[[], datetime] | None = None,
        journal: PaperJournalWriter | None = None,
        session_config: Mapping[str, Any] | None = None,
        auto_init_session: bool = True,
    ) -> None:
        self.config = config or ShortlistControllerConfig()
        self._clock = clock or (lambda: datetime.now(timezone.utc))

        if adapter is not None:
            self._adapter = adapter
        else:
            adapter_config = SnapshotAdapterConfig(
                require_live_market=self.config.require_live_market,
                max_candle_age_seconds=self.config.max_candle_age_seconds,
                eligible_statuses=frozenset({
                    V1SetupStatus.CONFIRMED.value,
                    V1SetupStatus.WAITING_TRIGGER.value,
                    V1SetupStatus.TRIGGERED.value,
                }),
            )
            self._adapter = SnapshotAdapter(adapter_config, clock=self._clock)

        self._journal = journal
        self._processed_setup_ids: set[str] = set()
        self._accepted_history: list[AcceptedCandidate] = []
        self._pending_setups: dict[str, AcceptedCandidate] = {}
        self._expired_setup_ids: set[str] = set()
        self._invalidated_setup_ids: set[str] = set()
        self._is_finalized: bool = False

        if self._journal is not None:
            if self._journal.is_finalized:
                raise IncompatibleSessionError(
                    f"Session '{self._journal.session_id}' is finalized; cannot resume controller on finalized session"
                )

            if self._journal.last_seq == 0 and auto_init_session:
                init_payload = dict(session_config or {
                    "initial_equity": 100_000.0,
                    "fee_bps": 5.0,
                    "slippage_bps": 2.0,
                    "session_cutoff_time": "15:15",
                    "market_timezone": "Asia/Kolkata",
                    "strategy_version": "STRAT-v1.0",
                    "model_version": "v1.0",
                    "risk_version": "RISK-v1.0",
                })
                self._journal.append(
                    JournalEventType.SESSION_INIT,
                    init_payload,
                    timestamp=self._now(),
                )
            elif self._journal.last_seq > 0:
                self._recover_from_journal(session_config=session_config)

    @property
    def is_finalized(self) -> bool:
        """True if the controller session is finalized (in-memory or journaled)."""
        return self._is_finalized or (self._journal is not None and self._journal.is_finalized)

    def _now(self) -> datetime:
        clock_val = self._clock()
        if clock_val.tzinfo is None:
            raise ValueError(
                f"Authoritative clock must return timezone-aware datetime, got naive {clock_val!r}"
            )
        return clock_val.astimezone(timezone.utc)

    def _recover_from_journal(self, session_config: Mapping[str, Any] | None = None) -> None:
        """Replay validated journal events to restore admitted, pending, and expired setups."""
        if self._journal is None:
            return

        events = PaperJournalReader.read_events(
            self._journal.path,
            expected_session_id=self._journal.session_id,
        )

        if not events:
            return

        # 1. Validate SESSION_INIT config
        init_event = events[0]
        for req_k in REQUIRED_SESSION_CONFIG_KEYS:
            if req_k not in init_event.payload:
                raise IncompatibleSessionError(
                    f"Journal SESSION_INIT missing required configuration key '{req_k}'"
                )

        if session_config is not None:
            for k, expected_v in session_config.items():
                if k not in init_event.payload:
                    raise IncompatibleSessionError(
                        f"Expected session configuration key '{k}' missing from journal SESSION_INIT"
                    )
                if init_event.payload[k] != expected_v:
                    raise IncompatibleSessionError(
                        f"Session configuration mismatch for '{k}': expected {expected_v}, journal has {init_event.payload[k]}"
                    )

        # 2. Replay lifecycle events in order
        for e in events:
            ev_type = e.event_type
            payload = e.payload

            if ev_type is JournalEventType.SETUP_ADMITTED:
                setup_id = str(payload["setup_id"]).strip()
                intent = PaperEntryIntent(
                    setup_id=setup_id,
                    symbol=str(payload["symbol"]).strip().upper(),
                    direction=V1Signal(str(payload["direction"]).strip().upper()),
                    entry_price=float(payload["entry_price"]),
                    stop_loss=float(payload["stop_loss"]),
                    target=float(payload["target"]),
                    risk_reward=float(payload["risk_reward"]),
                    valid_until=datetime.fromisoformat(payload["valid_until"]),
                    status=str(payload["status"]),
                    snapshot_timestamp=datetime.fromisoformat(payload["snapshot_timestamp"])
                    if payload.get("snapshot_timestamp")
                    else e.timestamp,
                    score=float(payload["score"]) if payload.get("score") is not None else None,
                    broker_execution=False,
                )
                candidate = AcceptedCandidate(intent=intent, processed_at=e.timestamp)
                self._processed_setup_ids.add(setup_id)
                self._pending_setups[setup_id] = candidate
                self._accepted_history.append(candidate)

            elif ev_type is JournalEventType.SETUP_EXPIRED:
                setup_id = str(payload["setup_id"]).strip()
                if setup_id in self._pending_setups:
                    del self._pending_setups[setup_id]
                self._expired_setup_ids.add(setup_id)

            elif ev_type is JournalEventType.SETUP_INVALIDATED:
                setup_id = str(payload["setup_id"]).strip()
                if setup_id in self._pending_setups:
                    del self._pending_setups[setup_id]
                self._invalidated_setup_ids.add(setup_id)

            elif ev_type is JournalEventType.POSITION_OPENED:
                setup_id = str(payload.get("setup_id", "")).strip()
                if setup_id in self._pending_setups:
                    del self._pending_setups[setup_id]

            elif ev_type is JournalEventType.SESSION_FINALIZE:
                self._is_finalized = True

        # 3. Post-recovery expiry evaluation against authoritative clock (F-03)
        now = self._now()
        for sid, cand in list(self._pending_setups.items()):
            if now > cand.valid_until:
                self.expire_setup(sid, reason="Validity deadline passed prior to recovery", timestamp=now)

    @property
    def processed_setup_count(self) -> int:
        """Total distinct setup IDs admitted by this controller instance."""
        return len(self._processed_setup_ids)

    def is_setup_processed(self, setup_id: str) -> bool:
        """True if the given setup_id has already been processed."""
        return str(setup_id).strip() in self._processed_setup_ids

    @property
    def pending_setups(self) -> tuple[AcceptedCandidate, ...]:
        """All active pending candidates waiting for entry trigger."""
        return tuple(self._pending_setups.values())

    @property
    def pending_setup_count(self) -> int:
        """Count of active pending candidates."""
        return len(self._pending_setups)

    def get_pending_setup(self, setup_id: str) -> AcceptedCandidate | None:
        """Return active pending candidate for setup_id, or None."""
        return self._pending_setups.get(str(setup_id).strip())

    def is_setup_pending(self, setup_id: str) -> bool:
        """True if the setup is currently pending."""
        return str(setup_id).strip() in self._pending_setups

    def is_setup_expired(self, setup_id: str) -> bool:
        """True if the setup was expired."""
        return str(setup_id).strip() in self._expired_setup_ids

    def is_setup_invalidated(self, setup_id: str) -> bool:
        """True if the setup was invalidated."""
        return str(setup_id).strip() in self._invalidated_setup_ids

    def expire_setup(
        self,
        setup_id: str,
        *,
        reason: str = "Validity deadline passed",
        timestamp: datetime | None = None,
    ) -> bool:
        """Expire a pending setup. Durably persists SETUP_EXPIRED before memory mutation.

        Returns:
            True if setup was pending and transitioned to expired.
            False if setup was already terminal (expired or invalidated) - idempotent no-op.

        Raises:
            IncompatibleSessionError: If the controller session is finalized.
            KeyError: If setup_id was never processed.
        """
        if self.is_finalized:
            raise IncompatibleSessionError(
                f"Session '{self._journal.session_id if self._journal else 'UNJOURNALED'}' is finalized; cannot expire setup"
            )

        sid = str(setup_id).strip()
        if sid not in self._processed_setup_ids:
            raise KeyError(f"Setup ID '{sid}' is not recognized")

        # Idempotent check: if already terminal, do not append duplicate events
        if sid in self._expired_setup_ids or sid in self._invalidated_setup_ids:
            return False

        if sid not in self._pending_setups:
            return False

        candidate = self._pending_setups.get(sid)
        if candidate is None:
            candidate = next((c for c in self._accepted_history if c.setup_id == sid), None)
        symbol = candidate.symbol if candidate else "UNKNOWN"
        ts = timestamp or self._now()

        if self._journal is not None:
            self._journal.append(
                JournalEventType.SETUP_EXPIRED,
                {
                    "setup_id": sid,
                    "symbol": symbol,
                    "reason": reason,
                    "expired_at": ts.astimezone(timezone.utc).isoformat(),
                },
                timestamp=ts,
            )

        if sid in self._pending_setups:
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
        """Invalidate a pending setup. Durably persists SETUP_INVALIDATED before memory mutation.

        Returns:
            True if setup was pending and transitioned to invalidated.
            False if setup was already terminal (expired or invalidated) - idempotent no-op.

        Raises:
            IncompatibleSessionError: If the controller session is finalized.
            KeyError: If setup_id was never processed.
        """
        if self.is_finalized:
            raise IncompatibleSessionError(
                f"Session '{self._journal.session_id if self._journal else 'UNJOURNALED'}' is finalized; cannot invalidate setup"
            )

        sid = str(setup_id).strip()
        if sid not in self._processed_setup_ids:
            raise KeyError(f"Setup ID '{sid}' is not recognized")

        # Idempotent check: if already terminal, do not append duplicate events
        if sid in self._invalidated_setup_ids or sid in self._expired_setup_ids:
            return False

        if sid not in self._pending_setups:
            return False

        candidate = self._pending_setups.get(sid)
        if candidate is None:
            candidate = next((c for c in self._accepted_history if c.setup_id == sid), None)
        symbol = candidate.symbol if candidate else "UNKNOWN"
        ts = timestamp or self._now()

        if self._journal is not None:
            self._journal.append(
                JournalEventType.SETUP_INVALIDATED,
                {
                    "setup_id": sid,
                    "symbol": symbol,
                    "reason": reason,
                    "invalidated_at": ts.astimezone(timezone.utc).isoformat(),
                },
                timestamp=ts,
            )

        if sid in self._pending_setups:
            del self._pending_setups[sid]
        self._invalidated_setup_ids.add(sid)
        return True

    def finalize_session(
        self,
        *,
        final_equity: float = 100_000.0,
        realized_pnl: float = 0.0,
        unrealized_pnl: float = 0.0,
        gross_exposure: float = 0.0,
        open_positions: int = 0,
        completed_trades: int = 0,
        timestamp: datetime | None = None,
    ) -> None:
        """Finalize the paper session. Persists SESSION_FINALIZE and marks session terminal."""
        if self.is_finalized:
            raise IncompatibleSessionError(
                f"Session '{self._journal.session_id if self._journal else 'UNJOURNALED'}' is already finalized"
            )
        ts = timestamp or self._now()
        if self._journal is not None:
            self._journal.append(
                JournalEventType.SESSION_FINALIZE,
                {
                    "final_equity": final_equity,
                    "realized_pnl": realized_pnl,
                    "unrealized_pnl": unrealized_pnl,
                    "gross_exposure": gross_exposure,
                    "open_positions": open_positions,
                    "completed_trades": completed_trades,
                    "finalized_at": ts.astimezone(timezone.utc).isoformat(),
                },
                timestamp=ts,
            )
        self._is_finalized = True

    def process_snapshot(
        self,
        path: str | Path,
    ) -> ControllerBatchResult:
        """Ingest, validate, and coordinate candidates from the snapshot at path."""
        snapshot_path = Path(path).resolve()

        if self.is_finalized:
            raise IncompatibleSessionError(
                f"Session '{self._journal.session_id if self._journal else 'UNJOURNALED'}' is finalized; no further snapshots can be processed"
            )

        # 1. Authoritative evaluation time
        now = self._now()

        # Check automatic expiry for active pending setups
        for sid, cand in list(self._pending_setups.items()):
            if now > cand.valid_until:
                self.expire_setup(sid, reason="Validity deadline passed", timestamp=now)

        # 2. Ingest via SnapshotAdapter (delegating file reading & market/setup validation)
        # Never pass arbitrary as_of: evaluation uses the authoritative clock.
        adapter_result = self._adapter.read_snapshot(
            snapshot_path,
            include_history=False,
        )

        if not adapter_result.success:
            converted_rejected = tuple(
                RejectedCandidate(
                    setup_id=r.setup_id,
                    symbol=r.symbol,
                    status=r.status,
                    reason=r.reason,
                    raw_data=r.raw_data,
                )
                for r in adapter_result.rejected_setups
            )
            return ControllerBatchResult(
                success=False,
                snapshot_path=snapshot_path,
                evaluation_time=now,
                snapshot_timestamp=adapter_result.snapshot_timestamp,
                heartbeat_age_seconds=None,
                accepted_candidates=(),
                rejected_candidates=converted_rejected,
                duplicate_candidates=(),
                errors=adapter_result.errors,
            )

        snap_time = adapter_result.snapshot_timestamp
        if snap_time is None:
            return ControllerBatchResult(
                success=False,
                snapshot_path=snapshot_path,
                evaluation_time=now,
                snapshot_timestamp=None,
                heartbeat_age_seconds=None,
                errors=("Snapshot timestamp is missing or null",),
            )

        # 3. Future Clock Skew Guard
        max_skew = timedelta(seconds=self.config.max_future_skew_seconds)
        if snap_time > now + max_skew:
            skew_sec = (snap_time - now).total_seconds()
            return ControllerBatchResult(
                success=False,
                snapshot_path=snapshot_path,
                evaluation_time=now,
                snapshot_timestamp=snap_time,
                heartbeat_age_seconds=None,
                errors=(
                    f"Snapshot timestamp ({snap_time.isoformat()}) is in the future by "
                    f"{skew_sec:.1f}s, exceeding allowed clock skew ({self.config.max_future_skew_seconds:.1f}s)",
                ),
            )

        # 4. Snapshot File Heartbeat Age Guard (independent from 300s candle age)
        heartbeat_age = max(0.0, (now - snap_time).total_seconds())
        if heartbeat_age > self.config.max_heartbeat_age_seconds:
            return ControllerBatchResult(
                success=False,
                snapshot_path=snapshot_path,
                evaluation_time=now,
                snapshot_timestamp=snap_time,
                heartbeat_age_seconds=heartbeat_age,
                errors=(
                    f"Snapshot heartbeat is stale: age {heartbeat_age:.1f}s exceeds "
                    f"maximum allowed heartbeat age {self.config.max_heartbeat_age_seconds:.1f}s",
                ),
            )

        batch_accepted: list[AcceptedCandidate] = []
        batch_rejected: list[RejectedCandidate] = []
        batch_duplicates: list[RejectedCandidate] = []

        # Carry forward any setups rejected during adapter parsing
        for r in adapter_result.rejected_setups:
            batch_rejected.append(
                RejectedCandidate(
                    setup_id=r.setup_id,
                    symbol=r.symbol,
                    status=r.status,
                    reason=r.reason,
                    raw_data=r.raw_data,
                )
            )

        # 5. Process and coordinate eligible intents
        for intent in adapter_result.eligible_intents:
            setup_id = intent.setup_id
            status = intent.status

            # Critical Status Safety:
            # Until a safe, explicit transition rule is demonstrated, reject TRIGGERED setups as new entry intents.
            if status == V1SetupStatus.TRIGGERED.value:
                batch_rejected.append(
                    RejectedCandidate(
                        setup_id=setup_id,
                        symbol=intent.symbol,
                        status=status,
                        reason="INELIGIBLE_STATUS: Status 'TRIGGERED' rejected as new entry intent (unverified trigger transition rule)",
                        raw_data=intent.as_dict(),
                    )
                )
                continue

            if status not in self.config.eligible_statuses:
                batch_rejected.append(
                    RejectedCandidate(
                        setup_id=setup_id,
                        symbol=intent.symbol,
                        status=status,
                        reason=f"INELIGIBLE_STATUS: Status '{status}' is not eligible for entry intent",
                        raw_data=intent.as_dict(),
                    )
                )
                continue

            # Strict setup_id Deduplication:
            if setup_id in self._processed_setup_ids:
                batch_duplicates.append(
                    RejectedCandidate(
                        setup_id=setup_id,
                        symbol=intent.symbol,
                        status=status,
                        reason=f"DUPLICATE_SETUP_ID: Setup ID '{setup_id}' has already been processed",
                        raw_data=intent.as_dict(),
                    )
                )
                continue

            # 1. If journal configured, durably append SETUP_ADMITTED before mutating memory
            if self._journal is not None:
                admitted_payload = {
                    "setup_id": setup_id,
                    "symbol": intent.symbol,
                    "direction": intent.direction.value,
                    "entry_price": intent.entry_price,
                    "stop_loss": intent.stop_loss,
                    "target": intent.target,
                    "risk_reward": intent.risk_reward,
                    "valid_until": intent.valid_until.isoformat(),
                    "status": intent.status,
                    "snapshot_timestamp": intent.snapshot_timestamp.isoformat(),
                    "score": intent.score,
                }
                self._journal.append(
                    JournalEventType.SETUP_ADMITTED,
                    admitted_payload,
                    timestamp=now,
                )

            # 2. Mutate in-memory state only after durable append succeeds
            self._processed_setup_ids.add(setup_id)
            accepted = AcceptedCandidate(
                intent=intent,
                processed_at=now,
            )
            self._pending_setups[setup_id] = accepted
            batch_accepted.append(accepted)
            self._accepted_history.append(accepted)

        return ControllerBatchResult(
            success=True,
            snapshot_path=snapshot_path,
            evaluation_time=now,
            snapshot_timestamp=snap_time,
            heartbeat_age_seconds=heartbeat_age,
            accepted_candidates=tuple(batch_accepted),
            rejected_candidates=tuple(batch_rejected),
            duplicate_candidates=tuple(batch_duplicates),
            errors=(),
        )


__all__ = [
    "AcceptedCandidate",
    "ControllerBatchResult",
    "RejectedCandidate",
    "ShortlistControllerConfig",
    "ShortlistPaperController",
]

