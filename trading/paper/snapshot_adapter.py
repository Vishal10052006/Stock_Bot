"""Snapshot Ingestion and Validation Adapter for STOCK_BOT V1 Live Paper Loop.

Fail-closed adapter that safely reads operator_snapshot.json, validates market data
freshness and trade setup contracts, rejects expired or invalid trade candidates,
and outputs immutable PaperEntryIntent records without broker execution.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import json
import math
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from v1_signal.contracts import V1SetupStatus, V1Signal


@dataclass(frozen=True, slots=True)
class PaperEntryIntent:
    """Immutable, validated intent to enter a paper trading position.

    Seals the exact setup ID, direction, and trade levels from the confirmed setup.
    Guarantees broker_execution is strictly False.
    """

    setup_id: str
    symbol: str
    direction: V1Signal
    entry_price: float
    stop_loss: float
    target: float
    risk_reward: float
    valid_until: datetime
    status: str
    snapshot_timestamp: datetime
    observed_ltp: float | None = None
    score: float | None = None
    broker_execution: bool = False

    def __post_init__(self) -> None:
        if not self.setup_id.strip():
            raise ValueError("setup_id must not be empty")
        if not self.symbol.strip():
            raise ValueError("symbol must not be empty")
        if not math.isfinite(self.entry_price) or self.entry_price <= 0:
            raise ValueError("entry_price must be positive and finite")
        if not math.isfinite(self.stop_loss) or self.stop_loss <= 0:
            raise ValueError("stop_loss must be positive and finite")
        if not math.isfinite(self.target) or self.target <= 0:
            raise ValueError("target must be positive and finite")
        if not math.isfinite(self.risk_reward) or self.risk_reward <= 0:
            raise ValueError("risk_reward must be positive and finite")
        if self.valid_until.tzinfo is None:
            raise ValueError("valid_until must be timezone-aware")
        if self.snapshot_timestamp.tzinfo is None:
            raise ValueError("snapshot_timestamp must be timezone-aware")
        if self.broker_execution is not False:
            raise ValueError("broker_execution must be strictly False")

    def as_dict(self) -> dict[str, Any]:
        """Return canonical dictionary representation."""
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
            "snapshot_timestamp": self.snapshot_timestamp.isoformat(),
            "observed_ltp": self.observed_ltp,
            "score": self.score,
            "broker_execution": False,
        }


@dataclass(frozen=True, slots=True)
class RejectedSetupRecord:
    """Record of a setup that failed validation with explicit reason."""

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
class SnapshotMarketContext:
    """Extracted and validated market context from the snapshot."""

    status: str
    is_live: bool
    freshness_state: str
    freshness_reason: str
    candle_age_seconds: float | None
    session_date: str | None
    candle_time: str | None
    price: float | None = None


@dataclass(frozen=True, slots=True)
class SnapshotAdapterResult:
    """Complete structured output from a snapshot reading operation."""

    success: bool
    snapshot_path: Path
    snapshot_timestamp: datetime | None
    market: SnapshotMarketContext | None
    eligible_intents: tuple[PaperEntryIntent, ...] = ()
    rejected_setups: tuple[RejectedSetupRecord, ...] = ()
    errors: tuple[str, ...] = ()

    @property
    def has_intents(self) -> bool:
        """True if one or more valid entry intents were extracted."""
        return len(self.eligible_intents) > 0


@dataclass(frozen=True, slots=True)
class SnapshotAdapterConfig:
    """Configuration for snapshot ingestion and fail-closed validation."""

    require_live_market: bool = True
    max_candle_age_seconds: float = 300.0
    allowed_freshness_states: frozenset[str] = frozenset({"LIVE"})
    eligible_statuses: frozenset[str] = frozenset({
        V1SetupStatus.CONFIRMED.value,
        V1SetupStatus.WAITING_TRIGGER.value,
        V1SetupStatus.TRIGGERED.value,
    })
    terminal_statuses: frozenset[str] = frozenset({
        V1SetupStatus.EXPIRED.value,
        V1SetupStatus.INVALIDATED.value,
        V1SetupStatus.REPLACED.value,
        V1SetupStatus.NO_TRADE.value,
    })


class SnapshotAdapter:
    """Fail-closed adapter to ingest operator snapshots and yield paper entry intents."""

    def __init__(
        self,
        config: SnapshotAdapterConfig | None = None,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.config = config or SnapshotAdapterConfig()
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def read_snapshot(
        self,
        path: str | Path,
        *,
        as_of: datetime | None = None,
        include_history: bool = False,
    ) -> SnapshotAdapterResult:
        """Read and validate the operator snapshot at path.

        Never crashes the caller on file I/O, malformed JSON, or schema errors.
        """
        snapshot_path = Path(path).resolve()

        if as_of is not None:
            if as_of.tzinfo is None:
                return SnapshotAdapterResult(
                    success=False,
                    snapshot_path=snapshot_path,
                    snapshot_timestamp=None,
                    market=None,
                    errors=("as_of evaluation timestamp must be timezone-aware",),
                )
            eval_time = as_of.astimezone(timezone.utc)
        else:
            clock_time = self._clock()
            if clock_time.tzinfo is None:
                return SnapshotAdapterResult(
                    success=False,
                    snapshot_path=snapshot_path,
                    snapshot_timestamp=None,
                    market=None,
                    errors=("clock provider returned timezone-naive datetime",),
                )
            eval_time = clock_time.astimezone(timezone.utc)

        # 1. File existence and readability
        if not snapshot_path.exists():
            return SnapshotAdapterResult(
                success=False,
                snapshot_path=snapshot_path,
                snapshot_timestamp=None,
                market=None,
                errors=(f"Snapshot file not found: {snapshot_path}",),
            )

        if not snapshot_path.is_file():
            return SnapshotAdapterResult(
                success=False,
                snapshot_path=snapshot_path,
                snapshot_timestamp=None,
                market=None,
                errors=(f"Snapshot path is not a regular file: {snapshot_path}",),
            )

        try:
            with snapshot_path.open("r", encoding="utf-8") as handle:
                raw_text = handle.read()
        except OSError as exc:
            return SnapshotAdapterResult(
                success=False,
                snapshot_path=snapshot_path,
                snapshot_timestamp=None,
                market=None,
                errors=(f"Failed to read snapshot file: {exc}",),
            )

        # 2. JSON Deserialization
        try:
            snapshot_data = json.loads(raw_text)
        except json.JSONDecodeError as exc:
            return SnapshotAdapterResult(
                success=False,
                snapshot_path=snapshot_path,
                snapshot_timestamp=None,
                market=None,
                errors=(f"Invalid JSON in snapshot: {exc}",),
            )

        if not isinstance(snapshot_data, dict):
            return SnapshotAdapterResult(
                success=False,
                snapshot_path=snapshot_path,
                snapshot_timestamp=None,
                market=None,
                errors=("Snapshot root payload is not a JSON object",),
            )

        # 3. Snapshot Timestamp
        raw_ts = snapshot_data.get("timestamp") or snapshot_data.get("metadata", {}).get("snapshot_generation_time")
        if not raw_ts:
            return SnapshotAdapterResult(
                success=False,
                snapshot_path=snapshot_path,
                snapshot_timestamp=None,
                market=None,
                errors=("Missing snapshot timestamp",),
            )

        try:
            snap_time = datetime.fromisoformat(str(raw_ts))
            if snap_time.tzinfo is None:
                snap_time = snap_time.replace(tzinfo=timezone.utc)
            else:
                snap_time = snap_time.astimezone(timezone.utc)
        except (ValueError, TypeError) as exc:
            return SnapshotAdapterResult(
                success=False,
                snapshot_path=snapshot_path,
                snapshot_timestamp=None,
                market=None,
                errors=(f"Malformed snapshot timestamp '{raw_ts}': {exc}",),
            )

        # 4. Market Context & Freshness
        market_dict = snapshot_data.get("market")
        market_context: SnapshotMarketContext | None = None
        if isinstance(market_dict, dict):
            raw_age = market_dict.get("candle_age_seconds")
            candle_age: float | None = None
            if raw_age is not None:
                try:
                    f_age = float(raw_age)
                    if math.isfinite(f_age):
                        candle_age = f_age
                except (ValueError, TypeError):
                    candle_age = None

            raw_price = market_dict.get("price")
            market_price: float | None = None
            if raw_price is not None:
                try:
                    f_price = float(raw_price)
                    if math.isfinite(f_price) and f_price > 0:
                        market_price = f_price
                except (ValueError, TypeError):
                    market_price = None

            market_context = SnapshotMarketContext(
                status=str(market_dict.get("status", "")).strip().upper(),
                is_live=bool(market_dict.get("is_live", False)),
                freshness_state=str(market_dict.get("freshness_state", "")).strip().upper(),
                freshness_reason=str(market_dict.get("freshness_reason", "")),
                candle_age_seconds=candle_age,
                session_date=market_dict.get("session_date"),
                candle_time=market_dict.get("candle_time"),
                price=market_price,
            )

        # 5. Market Freshness Gate (fail-closed if required)
        if self.config.require_live_market:
            if market_context is None:
                return SnapshotAdapterResult(
                    success=False,
                    snapshot_path=snapshot_path,
                    snapshot_timestamp=snap_time,
                    market=None,
                    errors=("Market section is missing from snapshot",),
                )

            if not market_context.is_live:
                return SnapshotAdapterResult(
                    success=False,
                    snapshot_path=snapshot_path,
                    snapshot_timestamp=snap_time,
                    market=market_context,
                    errors=(f"Market is not live (status: {market_context.status or 'UNKNOWN'})",),
                )

            if market_context.freshness_state not in self.config.allowed_freshness_states:
                reason = market_context.freshness_reason or f"State is {market_context.freshness_state}"
                return SnapshotAdapterResult(
                    success=False,
                    snapshot_path=snapshot_path,
                    snapshot_timestamp=snap_time,
                    market=market_context,
                    errors=(f"Market freshness state '{market_context.freshness_state}' is degraded: {reason}",),
                )

            if "FEED_ERROR" in market_context.status:
                return SnapshotAdapterResult(
                    success=False,
                    snapshot_path=snapshot_path,
                    snapshot_timestamp=snap_time,
                    market=market_context,
                    errors=(f"Feed error detected in market status: {market_context.status}",),
                )

            if market_context.candle_age_seconds is not None:
                if market_context.candle_age_seconds > self.config.max_candle_age_seconds:
                    return SnapshotAdapterResult(
                        success=False,
                        snapshot_path=snapshot_path,
                        snapshot_timestamp=snap_time,
                        market=market_context,
                        errors=(
                            f"Candle age {market_context.candle_age_seconds:.1f}s exceeds "
                            f"maximum threshold {self.config.max_candle_age_seconds:.1f}s",
                        ),
                    )

        # 6. Extract Candidates and Shortlist Setups
        shortlist_dict = snapshot_data.get("views", {}).get("daily_shortlist", {})
        active_candidates: list[dict[str, Any]] = []

        if isinstance(shortlist_dict, dict):
            raw_active = shortlist_dict.get("active", [])
            if isinstance(raw_active, list):
                active_candidates.extend(c for c in raw_active if isinstance(c, dict))

        history_candidates: list[dict[str, Any]] = []
        if include_history and isinstance(shortlist_dict, dict):
            raw_hist = shortlist_dict.get("history", [])
            if isinstance(raw_hist, list):
                history_candidates.extend(c for c in raw_hist if isinstance(c, dict))

        # Fallback to selected_candidates if daily_shortlist is empty/unconfigured
        if not active_candidates:
            final_cand = snapshot_data.get("views", {}).get("final_candidate", {})
            if isinstance(final_cand, dict):
                raw_selected = final_cand.get("selected_candidates", [])
                if isinstance(raw_selected, list):
                    active_candidates.extend(c for c in raw_selected if isinstance(c, dict))

        eligible_intents: list[PaperEntryIntent] = []
        rejected_setups: list[RejectedSetupRecord] = []

        # Validate each active candidate setup
        for candidate in active_candidates:
            intent, rejection = self._validate_setup(
                candidate,
                eval_time=eval_time,
                snapshot_time=snap_time,
            )
            if intent is not None:
                eligible_intents.append(intent)
            elif rejection is not None:
                rejected_setups.append(rejection)

        # Record history setups as explicitly rejected terminal setups if requested
        for candidate in history_candidates:
            _, rejection = self._validate_setup(
                candidate,
                eval_time=eval_time,
                snapshot_time=snap_time,
            )
            if rejection is not None:
                rejected_setups.append(rejection)

        return SnapshotAdapterResult(
            success=True,
            snapshot_path=snapshot_path,
            snapshot_timestamp=snap_time,
            market=market_context,
            eligible_intents=tuple(eligible_intents),
            rejected_setups=tuple(rejected_setups),
            errors=(),
        )

    def _validate_setup(
        self,
        setup: Mapping[str, Any],
        *,
        eval_time: datetime,
        snapshot_time: datetime,
    ) -> tuple[PaperEntryIntent | None, RejectedSetupRecord | None]:
        """Validate one candidate setup against strict fail-closed rules."""
        raw_id = setup.get("setup_id")
        setup_id = str(raw_id).strip() if raw_id is not None else ""
        raw_symbol = setup.get("symbol")
        symbol = str(raw_symbol).strip().upper() if raw_symbol is not None else ""
        raw_status = setup.get("status")
        status = str(raw_status).strip().upper() if raw_status is not None else "CONFIRMED"

        # 1. Setup ID check
        if not setup_id:
            return None, RejectedSetupRecord(
                setup_id=None,
                symbol=symbol or None,
                status=status,
                reason="MISSING_SETUP_ID: Setup has no setup_id",
                raw_data=setup,
            )

        # 2. Symbol check
        if not symbol:
            return None, RejectedSetupRecord(
                setup_id=setup_id,
                symbol=None,
                status=status,
                reason="MISSING_SYMBOL: Setup has no symbol",
                raw_data=setup,
            )

        # 3. Status checks
        if status in self.config.terminal_statuses:
            return None, RejectedSetupRecord(
                setup_id=setup_id,
                symbol=symbol,
                status=status,
                reason=f"TERMINAL_STATUS: Setup has terminal status '{status}'",
                raw_data=setup,
            )

        if status not in self.config.eligible_statuses:
            return None, RejectedSetupRecord(
                setup_id=setup_id,
                symbol=symbol,
                status=status,
                reason=f"INELIGIBLE_STATUS: Status '{status}' is not eligible for paper entry",
                raw_data=setup,
            )

        # 4. Direction check
        raw_dir = str(setup.get("direction", "")).strip().upper()
        if raw_dir in ("BUY", "LONG"):
            direction = V1Signal.BUY
        elif raw_dir in ("SHORT", "SELL"):
            direction = V1Signal.SHORT
        else:
            return None, RejectedSetupRecord(
                setup_id=setup_id,
                symbol=symbol,
                status=status,
                reason=f"INVALID_DIRECTION: Unknown or unsupported direction '{raw_dir}'",
                raw_data=setup,
            )

        # 5. Price fields resolution (frozen levels)
        entry_val = setup.get("entry") if setup.get("entry") is not None else setup.get("entry_price")
        stop_val = setup.get("stop_loss") if setup.get("stop_loss") is not None else setup.get("stop_loss_price")
        target_val = setup.get("target") if setup.get("target") is not None else setup.get("target_price")

        if entry_val is None:
            return None, RejectedSetupRecord(
                setup_id=setup_id,
                symbol=symbol,
                status=status,
                reason="MISSING_ENTRY_PRICE: Entry price is missing",
                raw_data=setup,
            )
        if stop_val is None:
            return None, RejectedSetupRecord(
                setup_id=setup_id,
                symbol=symbol,
                status=status,
                reason="MISSING_STOP_LOSS: Stop-loss price is missing",
                raw_data=setup,
            )
        if target_val is None:
            return None, RejectedSetupRecord(
                setup_id=setup_id,
                symbol=symbol,
                status=status,
                reason="MISSING_TARGET: Target price is missing",
                raw_data=setup,
            )

        try:
            entry_price = float(entry_val)
            stop_loss = float(stop_val)
            target = float(target_val)
        except (ValueError, TypeError) as exc:
            return None, RejectedSetupRecord(
                setup_id=setup_id,
                symbol=symbol,
                status=status,
                reason=f"INVALID_PRICE_FORMAT: Price values could not be parsed as float: {exc}",
                raw_data=setup,
            )

        for price_name, price_val in (
            ("entry", entry_price),
            ("stop_loss", stop_loss),
            ("target", target),
        ):
            if not math.isfinite(price_val):
                return None, RejectedSetupRecord(
                    setup_id=setup_id,
                    symbol=symbol,
                    status=status,
                    reason=f"NON_FINITE_PRICE: {price_name} price {price_val} is not finite",
                    raw_data=setup,
                )
            if price_val <= 0:
                return None, RejectedSetupRecord(
                    setup_id=setup_id,
                    symbol=symbol,
                    status=status,
                    reason=f"NON_POSITIVE_PRICE: {price_name} price {price_val} must be positive",
                    raw_data=setup,
                )

        # 6. Directional Geometry Validation
        if direction is V1Signal.BUY:
            if stop_loss >= entry_price:
                return None, RejectedSetupRecord(
                    setup_id=setup_id,
                    symbol=symbol,
                    status=status,
                    reason=(
                        f"INVALID_BUY_GEOMETRY: stop_loss ({stop_loss:.2f}) >= entry ({entry_price:.2f})"
                    ),
                    raw_data=setup,
                )
            if target <= entry_price:
                return None, RejectedSetupRecord(
                    setup_id=setup_id,
                    symbol=symbol,
                    status=status,
                    reason=(
                        f"INVALID_BUY_GEOMETRY: target ({target:.2f}) <= entry ({entry_price:.2f})"
                    ),
                    raw_data=setup,
                )
        elif direction is V1Signal.SHORT:
            if stop_loss <= entry_price:
                return None, RejectedSetupRecord(
                    setup_id=setup_id,
                    symbol=symbol,
                    status=status,
                    reason=(
                        f"INVALID_SHORT_GEOMETRY: stop_loss ({stop_loss:.2f}) <= entry ({entry_price:.2f})"
                    ),
                    raw_data=setup,
                )
            if target >= entry_price:
                return None, RejectedSetupRecord(
                    setup_id=setup_id,
                    symbol=symbol,
                    status=status,
                    reason=(
                        f"INVALID_SHORT_GEOMETRY: target ({target:.2f}) >= entry ({entry_price:.2f})"
                    ),
                    raw_data=setup,
                )

        # 7. Risk-Reward Ratio
        raw_rr = setup.get("risk_reward") if setup.get("risk_reward") is not None else setup.get("risk_reward_ratio")
        if raw_rr is not None:
            try:
                rr_f = float(raw_rr)
                if not math.isfinite(rr_f) or rr_f <= 0:
                    return None, RejectedSetupRecord(
                        setup_id=setup_id,
                        symbol=symbol,
                        status=status,
                        reason=f"INVALID_RISK_REWARD: risk_reward {rr_f} must be positive and finite",
                        raw_data=setup,
                    )
                risk_reward = rr_f
            except (ValueError, TypeError):
                risk_reward = abs(target - entry_price) / abs(entry_price - stop_loss)
        else:
            risk_reward = abs(target - entry_price) / abs(entry_price - stop_loss)

        # 8. Validity Deadline
        raw_vu = setup.get("valid_until")
        if not raw_vu:
            return None, RejectedSetupRecord(
                setup_id=setup_id,
                symbol=symbol,
                status=status,
                reason="MISSING_VALIDITY_DEADLINE: valid_until deadline is missing",
                raw_data=setup,
            )

        try:
            vu_dt = datetime.fromisoformat(str(raw_vu))
        except (ValueError, TypeError) as exc:
            return None, RejectedSetupRecord(
                setup_id=setup_id,
                symbol=symbol,
                status=status,
                reason=f"MALFORMED_VALIDITY_DEADLINE: '{raw_vu}' could not be parsed: {exc}",
                raw_data=setup,
            )

        if vu_dt.tzinfo is None:
            return None, RejectedSetupRecord(
                setup_id=setup_id,
                symbol=symbol,
                status=status,
                reason=f"TIMEZONE_NAIVE_DEADLINE: valid_until '{raw_vu}' must be timezone-aware",
                raw_data=setup,
            )

        vu_utc = vu_dt.astimezone(timezone.utc)

        # 9. Expiration Check
        if eval_time > vu_utc:
            return None, RejectedSetupRecord(
                setup_id=setup_id,
                symbol=symbol,
                status=status,
                reason=(
                    f"EXPIRED_SETUP: valid_until ({vu_utc.isoformat()}) preceded "
                    f"evaluation time ({eval_time.isoformat()})"
                ),
                raw_data=setup,
            )

        # 10. Extract Dynamic LTP and Score (Telemetric only; NEVER overrides entry_price)
        raw_ltp = setup.get("ltp")
        observed_ltp: float | None = None
        if raw_ltp is not None:
            try:
                f_ltp = float(raw_ltp)
                if math.isfinite(f_ltp) and f_ltp > 0:
                    observed_ltp = f_ltp
            except (ValueError, TypeError):
                observed_ltp = None

        raw_score = setup.get("score") if setup.get("score") is not None else setup.get("final_score")
        score: float | None = None
        if raw_score is not None:
            try:
                f_score = float(raw_score)
                if math.isfinite(f_score):
                    score = f_score
            except (ValueError, TypeError):
                score = None

        intent = PaperEntryIntent(
            setup_id=setup_id,
            symbol=symbol,
            direction=direction,
            entry_price=entry_price,
            stop_loss=stop_loss,
            target=target,
            risk_reward=risk_reward,
            valid_until=vu_utc,
            status=status,
            snapshot_timestamp=snapshot_time,
            observed_ltp=observed_ltp,
            score=score,
            broker_execution=False,
        )

        return intent, None


__all__ = [
    "PaperEntryIntent",
    "RejectedSetupRecord",
    "SnapshotAdapter",
    "SnapshotAdapterConfig",
    "SnapshotAdapterResult",
    "SnapshotMarketContext",
]
