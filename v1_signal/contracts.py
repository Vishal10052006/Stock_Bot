"""Canonical Version-1 human-review signal contract.

References:
- VERSION-1-TARGET.txt
- VERSION-01-ROADMAP-DEFINITION-OF-DONE.txt
- live_signal/models.py
- trading/strategy/models.py
- trading/risk/gate.py

The contract is the single presentation boundary for V1. It contains the
authoritative BUY/SELL/WAIT decision, trade levels, evidence, risk conditions,
and provenance needed by the dashboard and human reviewer.

It is deliberately broker-free: the system produces the BUY/SELL/WAIT decision and
trade levels for manual real-money execution; constructing or serializing this
contract cannot place, submit, modify, or cancel a broker order.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
import hashlib
import json
import math
from typing import Any, Mapping

import pandas as pd

from live_signal.models import LiveSignal, LiveSignalStatus
from trading.strategy.models import StrategyDirection
from nse_universe.v1_gates import V1_HARD_GATE_NAMES


class V1Signal(str, Enum):
    """Human-review action vocabulary required by Version 1."""

    BUY = "BUY"
    SHORT = "SHORT"
    SELL = "SELL"  # Backward-compatibility alias for SHORT
    WAIT = "WAIT"

    @classmethod
    def _missing_(cls, value: object) -> Any:
        if isinstance(value, str):
            val_upper = value.strip().upper()
            if val_upper == "SHORT":
                return cls.SHORT
            if val_upper == "SELL":
                return cls.SELL
            if val_upper == "BUY":
                return cls.BUY
            if val_upper == "WAIT":
                return cls.WAIT
        return super()._missing_(value)

    @property
    def is_actionable(self) -> bool:
        return self in {V1Signal.BUY, V1Signal.SHORT, V1Signal.SELL}

    @property
    def is_short(self) -> bool:
        return self in {V1Signal.SHORT, V1Signal.SELL}

    @property
    def is_buy(self) -> bool:
        return self is V1Signal.BUY


class V1SetupStatus(str, Enum):
    """Authoritative lifecycle states for confirmed trading setups."""

    PENDING_CONFIRMATION = "PENDING_CONFIRMATION"  # Candidate created, awaiting gate/risk checks
    CONFIRMED = "CONFIRMED"                        # All gates passed, setup levels frozen
    WAITING_TRIGGER = "WAITING_TRIGGER"            # Setup confirmed, waiting for price/time trigger
    TRIGGERED = "TRIGGERED"                        # Entry condition met (price touched or candle confirmed)
    INVALIDATED = "INVALIDATED"                    # Terminated early (e.g. gate fail, stale data, stop breached before entry)
    EXPIRED = "EXPIRED"                            # Reached validity deadline without triggering
    REPLACED = "REPLACED"                          # Replaced in daily shortlist by an approved higher-priority setup
    NO_TRADE = "NO_TRADE"                          # Terminal: no valid candidate or intentionally rejected

    @classmethod
    def _missing_(cls, value: object) -> Any:
        if isinstance(value, str):
            val_upper = value.strip().upper()
            if val_upper in ("BLOCKED", "REJECTED", "VETOED"):
                return cls.NO_TRADE
            if val_upper in ("REVIEW_REQUIRED", "PENDING"):
                return cls.PENDING_CONFIRMATION
        return super()._missing_(value)


class IllegalStateTransitionError(ValueError):
    """Raised when an illegal setup lifecycle transition is attempted."""


ALLOWED_SETUP_TRANSITIONS: Mapping[V1SetupStatus, frozenset[V1SetupStatus]] = {
    V1SetupStatus.PENDING_CONFIRMATION: frozenset({
        V1SetupStatus.CONFIRMED,
        V1SetupStatus.INVALIDATED,
        V1SetupStatus.EXPIRED,
        V1SetupStatus.REPLACED,
        V1SetupStatus.NO_TRADE,
    }),
    V1SetupStatus.CONFIRMED: frozenset({
        V1SetupStatus.WAITING_TRIGGER,
        V1SetupStatus.TRIGGERED,
        V1SetupStatus.INVALIDATED,
        V1SetupStatus.EXPIRED,
        V1SetupStatus.REPLACED,
    }),
    V1SetupStatus.WAITING_TRIGGER: frozenset({
        V1SetupStatus.TRIGGERED,
        V1SetupStatus.INVALIDATED,
        V1SetupStatus.EXPIRED,
        V1SetupStatus.REPLACED,
    }),
    V1SetupStatus.TRIGGERED: frozenset({
        V1SetupStatus.INVALIDATED,
        V1SetupStatus.EXPIRED,
    }),
    V1SetupStatus.INVALIDATED: frozenset(),  # Terminal
    V1SetupStatus.EXPIRED: frozenset(),      # Terminal
    V1SetupStatus.REPLACED: frozenset(),     # Terminal
    V1SetupStatus.NO_TRADE: frozenset(),     # Terminal
}


def validate_setup_transition(current: V1SetupStatus, target: V1SetupStatus) -> None:
    """Validate that transition from current to target lifecycle status is legal."""
    curr = V1SetupStatus(current)
    tgt = V1SetupStatus(target)
    if curr == tgt:
        return
    allowed = ALLOWED_SETUP_TRANSITIONS.get(curr, frozenset())
    if tgt not in allowed:
        raise IllegalStateTransitionError(
            f"Illegal setup lifecycle transition from {curr.value} to {tgt.value}"
        )


@dataclass(frozen=True, slots=True)
class ConfirmedSetup:
    """Immutable, versioned record of a confirmed trading setup."""

    setup_id: str
    symbol: str
    direction: V1Signal
    status: V1SetupStatus
    entry_price: float
    stop_loss: float
    target: float
    risk_reward: float
    decision_timestamp: pd.Timestamp
    valid_until: pd.Timestamp
    entry_trigger: str
    version: int = 1
    exchange: str = "NSE"
    created_at: pd.Timestamp | None = None
    confirmed_at: pd.Timestamp | None = None
    invalidation_reason: str | None = None
    invalidation_timestamp: pd.Timestamp | None = None
    previous_version_id: str | None = None
    provenance: Mapping[str, str] = field(default_factory=dict)
    gates: Mapping[str, Any] = field(default_factory=dict)
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.setup_id or not self.setup_id.strip():
            raise ValueError("setup_id must not be empty")
        sym = self.symbol.strip().upper()
        if not sym:
            raise ValueError("symbol must not be empty")
        if self.version < 1:
            raise ValueError("version must be a positive integer (>= 1)")
        if self.version > 1 and not self.previous_version_id:
            raise ValueError("revisions with version > 1 require previous_version_id")

        dir_val = V1Signal(self.direction)
        if dir_val not in (V1Signal.BUY, V1Signal.SHORT, V1Signal.SELL):
            raise ValueError(f"ConfirmedSetup direction must be BUY or SHORT, got {dir_val}")

        stat_val = V1SetupStatus(self.status)

        dec_ts = pd.Timestamp(self.decision_timestamp)
        if dec_ts.tzinfo is None:
            raise ValueError("decision_timestamp must be timezone-aware")
        vu_ts = pd.Timestamp(self.valid_until)
        if vu_ts.tzinfo is None:
            raise ValueError("valid_until must be timezone-aware")
        if vu_ts < dec_ts:
            raise ValueError("valid_until must not precede decision_timestamp")

        cr_ts = pd.Timestamp(self.created_at) if self.created_at is not None else dec_ts
        if cr_ts.tzinfo is None:
            raise ValueError("created_at must be timezone-aware")

        conf_ts = pd.Timestamp(self.confirmed_at) if self.confirmed_at is not None else None
        if conf_ts is not None and conf_ts.tzinfo is None:
            raise ValueError("confirmed_at must be timezone-aware")
        if conf_ts is None and stat_val in (
            V1SetupStatus.CONFIRMED,
            V1SetupStatus.WAITING_TRIGGER,
            V1SetupStatus.TRIGGERED,
        ):
            conf_ts = cr_ts

        inval_ts = pd.Timestamp(self.invalidation_timestamp) if self.invalidation_timestamp is not None else None
        if inval_ts is not None and inval_ts.tzinfo is None:
            raise ValueError("invalidation_timestamp must be timezone-aware")

        inval_reason = self.invalidation_reason
        if stat_val is V1SetupStatus.INVALIDATED:
            if not inval_reason or not inval_reason.strip():
                raise ValueError("INVALIDATED status requires an invalidation_reason")
            if inval_ts is None:
                inval_ts = pd.Timestamp.now(tz="UTC")
        elif stat_val is V1SetupStatus.EXPIRED:
            if not inval_reason:
                inval_reason = "Setup validity expired"
            if inval_ts is None:
                inval_ts = vu_ts
        elif stat_val is V1SetupStatus.REPLACED:
            if not inval_reason:
                inval_reason = "Replaced in daily shortlist"
            if inval_ts is None:
                inval_ts = pd.Timestamp.now(tz="UTC")

        # Validate numeric levels
        entry = float(self.entry_price)
        stop = float(self.stop_loss)
        target = float(self.target)
        rr = float(self.risk_reward)
        for name, val in (("entry_price", entry), ("stop_loss", stop), ("target", target), ("risk_reward", rr)):
            if not math.isfinite(val) or val <= 0:
                raise ValueError(f"{name} must be positive and finite")

        # Directional geometry validation
        if dir_val is V1Signal.BUY:
            if not (stop < entry < target):
                raise ValueError(
                    f"BUY levels must satisfy stop_loss ({stop}) < entry ({entry}) < target ({target})"
                )
        elif dir_val in (V1Signal.SHORT, V1Signal.SELL):
            if not (target < entry < stop):
                raise ValueError(
                    f"SHORT levels must satisfy target ({target}) < entry ({entry}) < stop_loss ({stop})"
                )

        risk_dist = abs(entry - stop)
        reward_dist = abs(target - entry)
        if risk_dist <= 0:
            raise ValueError("Stop loss distance must be positive")
        computed_rr = reward_dist / risk_dist
        if not math.isclose(rr, computed_rr, rel_tol=1e-6, abs_tol=1e-6):
            raise ValueError(f"risk_reward ({rr}) does not match price levels geometry ({computed_rr})")
        if rr < 1.5 - 1e-9:
            raise ValueError(f"Confirmed setup reward/risk ratio ({rr:.2f}) violates minimum 1.5R policy")

        if not self.entry_trigger or not self.entry_trigger.strip():
            raise ValueError("entry_trigger condition must not be empty")

        prov = {str(k): str(v) for k, v in dict(self.provenance).items()}
        gt = dict(self.gates)
        meta = dict(self.metadata)

        object.__setattr__(self, "symbol", sym)
        object.__setattr__(self, "direction", dir_val)
        object.__setattr__(self, "status", stat_val)
        object.__setattr__(self, "decision_timestamp", dec_ts)
        object.__setattr__(self, "valid_until", vu_ts)
        object.__setattr__(self, "created_at", cr_ts)
        object.__setattr__(self, "confirmed_at", conf_ts)
        object.__setattr__(self, "invalidation_timestamp", inval_ts)
        object.__setattr__(self, "invalidation_reason", inval_reason)
        object.__setattr__(self, "entry_price", entry)
        object.__setattr__(self, "stop_loss", stop)
        object.__setattr__(self, "target", target)
        object.__setattr__(self, "risk_reward", rr)
        object.__setattr__(self, "provenance", prov)
        object.__setattr__(self, "gates", gt)
        object.__setattr__(self, "metadata", meta)

    @property
    def stop_loss_price(self) -> float:
        return self.stop_loss

    @property
    def target_price(self) -> float:
        return self.target

    @property
    def risk_reward_ratio(self) -> float:
        return self.risk_reward

    @property
    def confirmation_reason(self) -> str:
        return str(self.metadata.get("confirmation_reason", ""))

    @property
    def revision_reason(self) -> str:
        return str(self.metadata.get("revision_reason", ""))

    def is_expired(self, as_of: pd.Timestamp | datetime | None = None) -> bool:
        check = pd.Timestamp(as_of) if as_of is not None else pd.Timestamp.now(tz="UTC")
        if check.tzinfo is None:
            check = check.tz_localize("UTC")
        return bool(check > self.valid_until)

    def is_active(self, as_of: pd.Timestamp | datetime | None = None) -> bool:
        if self.status not in (
            V1SetupStatus.CONFIRMED,
            V1SetupStatus.WAITING_TRIGGER,
            V1SetupStatus.TRIGGERED,
        ):
            return False
        return not self.is_expired(as_of)

    @property
    def fingerprint(self) -> str:
        canonical = json.dumps(self.as_dict(include_fingerprint=False), sort_keys=True, separators=(",", ":"), default=str)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def as_dict(self, include_fingerprint: bool = True) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "setup_id": self.setup_id,
            "version": self.version,
            "symbol": self.symbol,
            "exchange": self.exchange,
            "direction": self.direction.value,
            "status": self.status.value,
            "entry_price": self.entry_price,
            "stop_loss": self.stop_loss,
            "stop_loss_price": self.stop_loss,
            "target": self.target,
            "target_price": self.target,
            "risk_reward": self.risk_reward,
            "risk_reward_ratio": self.risk_reward,
            "decision_timestamp": self.decision_timestamp.isoformat(),
            "valid_until": self.valid_until.isoformat(),
            "entry_trigger": self.entry_trigger,
            "created_at": self.created_at.isoformat() if self.created_at is not None else None,
            "confirmed_at": self.confirmed_at.isoformat() if self.confirmed_at is not None else None,
            "invalidation_reason": self.invalidation_reason,
            "invalidation_timestamp": self.invalidation_timestamp.isoformat() if self.invalidation_timestamp is not None else None,
            "previous_version_id": self.previous_version_id,
            "provenance": dict(self.provenance),
            "gates": dict(self.gates),
            "metadata": dict(self.metadata),
        }
        if include_fingerprint:
            canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
            payload["fingerprint"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        return payload

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "ConfirmedSetup":
        sl = data.get("stop_loss") if data.get("stop_loss") is not None else data.get("stop_loss_price")
        tgt = data.get("target") if data.get("target") is not None else data.get("target_price")
        rr = data.get("risk_reward") if data.get("risk_reward") is not None else data.get("risk_reward_ratio")
        return cls(
            setup_id=str(data["setup_id"]),
            version=int(data.get("version", 1)),
            symbol=str(data["symbol"]),
            exchange=str(data.get("exchange", "NSE")),
            direction=V1Signal(str(data["direction"])),
            status=V1SetupStatus(str(data["status"])),
            entry_price=float(data["entry_price"]),
            stop_loss=float(sl),
            target=float(tgt),
            risk_reward=float(rr),
            decision_timestamp=pd.Timestamp(data["decision_timestamp"]),
            valid_until=pd.Timestamp(data["valid_until"]),
            entry_trigger=str(data["entry_trigger"]),
            created_at=pd.Timestamp(data["created_at"]) if data.get("created_at") else None,
            confirmed_at=pd.Timestamp(data["confirmed_at"]) if data.get("confirmed_at") else None,
            invalidation_reason=str(data["invalidation_reason"]) if data.get("invalidation_reason") else None,
            invalidation_timestamp=pd.Timestamp(data["invalidation_timestamp"]) if data.get("invalidation_timestamp") else None,
            previous_version_id=str(data["previous_version_id"]) if data.get("previous_version_id") else None,
            provenance=dict(data.get("provenance", {})),
            gates=dict(data.get("gates", {})),
            metadata=dict(data.get("metadata", {})),
        )

    @classmethod
    def create(
        cls,
        *,
        symbol: str,
        direction: V1Signal | str,
        entry_price: float,
        stop_loss_price: float | None = None,
        target_price: float | None = None,
        stop_loss: float | None = None,
        target: float | None = None,
        risk_reward: float | None = None,
        risk_reward_ratio: float | None = None,
        decision_timestamp: pd.Timestamp | datetime,
        valid_until: pd.Timestamp | datetime,
        entry_trigger: str,
        setup_id: str | None = None,
        version: int = 1,
        exchange: str = "NSE",
        status: V1SetupStatus | str = V1SetupStatus.CONFIRMED,
        created_at: pd.Timestamp | datetime | None = None,
        confirmed_at: pd.Timestamp | datetime | None = None,
        invalidation_reason: str | None = None,
        invalidation_timestamp: pd.Timestamp | datetime | None = None,
        previous_version_id: str | None = None,
        provenance: Mapping[str, str] | None = None,
        gates: Mapping[str, Any] | None = None,
        strategy_id: str | None = None,
        model_version: str | None = None,
        data_provenance: str | None = None,
        hard_gates_passed: Sequence[str] | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> "ConfirmedSetup":
        sl = stop_loss if stop_loss is not None else stop_loss_price
        tgt = target if target is not None else target_price
        if sl is None:
            raise ValueError("stop_loss or stop_loss_price is required")
        if tgt is None:
            raise ValueError("target or target_price is required")

        dir_val = V1Signal(direction)
        stat_val = V1SetupStatus(status)
        dec_ts = pd.Timestamp(decision_timestamp)
        vu_ts = pd.Timestamp(valid_until)

        # Directional geometry validation upfront for clear messages
        if dir_val is V1Signal.BUY:
            if not (sl < entry_price < tgt):
                raise ValueError(
                    f"Invalid BUY price geometry: requires stop_loss ({sl}) < entry ({entry_price}) < target ({tgt})"
                )
        elif dir_val in (V1Signal.SHORT, V1Signal.SELL):
            if not (tgt < entry_price < sl):
                raise ValueError(
                    f"Invalid SHORT price geometry: requires target ({tgt}) < entry ({entry_price}) < stop_loss ({sl})"
                )

        if risk_reward is not None:
            rr_val = float(risk_reward)
        elif risk_reward_ratio is not None:
            rr_val = float(risk_reward_ratio)
        else:
            calc = _rr(
                StrategyDirection.LONG if dir_val is V1Signal.BUY else StrategyDirection.SHORT,
                entry_price,
                sl,
                tgt,
            )
            rr_val = float(calc) if calc is not None else 0.0

        if setup_id is None:
            key = f"{symbol}:{entry_price:.2f}:{tgt:.2f}:{sl:.2f}:{int(dec_ts.timestamp())}"
            setup_id = f"SETUP-{symbol.upper()}-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:12].upper()

        prov = dict(provenance or {})
        if strategy_id:
            prov["strategy_id"] = str(strategy_id)
        if model_version:
            prov["model_version"] = str(model_version)
        if data_provenance:
            prov["data_provenance"] = str(data_provenance)

        gt = dict(gates or {})
        if hard_gates_passed:
            gt["hard_gates_passed"] = list(hard_gates_passed)

        meta = dict(metadata or {})

        return cls(
            setup_id=setup_id,
            version=version,
            symbol=symbol,
            exchange=exchange,
            direction=dir_val,
            status=stat_val,
            entry_price=entry_price,
            stop_loss=sl,
            target=tgt,
            risk_reward=rr_val,
            decision_timestamp=dec_ts,
            valid_until=vu_ts,
            entry_trigger=entry_trigger,
            created_at=pd.Timestamp(created_at) if created_at is not None else dec_ts,
            confirmed_at=pd.Timestamp(confirmed_at) if confirmed_at is not None else (dec_ts if stat_val is V1SetupStatus.CONFIRMED else None),
            invalidation_reason=invalidation_reason,
            invalidation_timestamp=pd.Timestamp(invalidation_timestamp) if invalidation_timestamp is not None else None,
            previous_version_id=previous_version_id,
            provenance=prov,
            gates=gt,
            metadata=meta,
        )

    def transition_to(
        self,
        new_status: V1SetupStatus,
        *,
        timestamp: pd.Timestamp | datetime | None = None,
        reason: str = "",
    ) -> "ConfirmedSetup":
        new_st = V1SetupStatus(new_status)
        if new_st == self.status:
            return self
        validate_setup_transition(self.status, new_st)
        ts = pd.Timestamp(timestamp) if timestamp is not None else pd.Timestamp.now(tz="UTC")
        if ts.tzinfo is None:
            raise ValueError("transition timestamp must be timezone-aware")

        inval_reason = self.invalidation_reason
        inval_ts = self.invalidation_timestamp
        conf_ts = self.confirmed_at
        new_meta = dict(self.metadata)

        if new_st is V1SetupStatus.CONFIRMED:
            conf_ts = ts
            if reason.strip():
                new_meta["confirmation_reason"] = reason.strip()
        elif new_st is V1SetupStatus.INVALIDATED:
            inval_reason = reason.strip() or "Explicitly invalidated"
            inval_ts = ts
        elif new_st is V1SetupStatus.EXPIRED:
            inval_reason = reason.strip() or "Setup validity expired"
            inval_ts = ts
        elif new_st is V1SetupStatus.REPLACED:
            inval_reason = reason.strip() or "Replaced in daily shortlist"
            inval_ts = ts

        return ConfirmedSetup(
            setup_id=self.setup_id,
            version=self.version,
            symbol=self.symbol,
            exchange=self.exchange,
            direction=self.direction,
            status=new_st,
            entry_price=self.entry_price,
            stop_loss=self.stop_loss,
            target=self.target,
            risk_reward=self.risk_reward,
            decision_timestamp=self.decision_timestamp,
            valid_until=self.valid_until,
            entry_trigger=self.entry_trigger,
            created_at=self.created_at,
            confirmed_at=conf_ts,
            invalidation_reason=inval_reason,
            invalidation_timestamp=inval_ts,
            previous_version_id=self.previous_version_id,
            provenance=self.provenance,
            gates=self.gates,
            metadata=new_meta,
        )

    def create_revision(
        self,
        *,
        new_entry: float | None = None,
        new_stop: float | None = None,
        new_target: float | None = None,
        new_entry_price: float | None = None,
        new_stop_loss_price: float | None = None,
        new_target_price: float | None = None,
        reason: str,
        timestamp: pd.Timestamp | datetime | None = None,
        updated_at: pd.Timestamp | datetime | None = None,
        new_trigger: str | None = None,
        new_valid_until: pd.Timestamp | datetime | None = None,
    ) -> "ConfirmedSetup":
        if self.status not in (V1SetupStatus.CONFIRMED, V1SetupStatus.WAITING_TRIGGER):
            raise ValueError(
                f"Cannot revise setup in status {self.status.value}; revisions only permitted before trigger."
            )
        if not reason.strip():
            raise ValueError("Revision reason must not be empty")

        entry_val = new_entry if new_entry is not None else new_entry_price
        stop_val = new_stop if new_stop is not None else new_stop_loss_price
        target_val = new_target if new_target is not None else new_target_price
        if entry_val is None or stop_val is None or target_val is None:
            raise ValueError("new entry, stop loss, and target prices are required for revision")

        ts_raw = timestamp if timestamp is not None else updated_at
        ts = pd.Timestamp(ts_raw) if ts_raw is not None else pd.Timestamp.now(tz="UTC")
        if ts.tzinfo is None:
            raise ValueError("revision timestamp must be timezone-aware")
        vu = pd.Timestamp(new_valid_until) if new_valid_until is not None else self.valid_until
        if vu.tzinfo is None:
            raise ValueError("new_valid_until must be timezone-aware")

        calc_rr = _rr(
            StrategyDirection.LONG if self.direction is V1Signal.BUY else StrategyDirection.SHORT,
            entry_val,
            stop_val,
            target_val,
        )
        if calc_rr is None or calc_rr <= 0:
            raise ValueError("Revised levels produce invalid reward/risk ratio")

        new_meta = dict(self.metadata)
        new_meta["revision_reason"] = reason.strip()
        new_meta["revised_at"] = ts.isoformat()
        new_meta["prior_version"] = self.version

        return ConfirmedSetup(
            setup_id=self.setup_id,
            version=self.version + 1,
            symbol=self.symbol,
            exchange=self.exchange,
            direction=self.direction,
            status=V1SetupStatus.CONFIRMED,
            entry_price=entry_val,
            stop_loss=stop_val,
            target=target_val,
            risk_reward=calc_rr,
            decision_timestamp=ts,
            valid_until=vu,
            entry_trigger=new_trigger.strip() if new_trigger else self.entry_trigger,
            created_at=self.created_at,
            confirmed_at=ts,
            invalidation_reason=None,
            invalidation_timestamp=None,
            previous_version_id=f"{self.setup_id}:v{self.version}",
            provenance=self.provenance,
            gates=self.gates,
            metadata=new_meta,
        )


@dataclass(frozen=True, slots=True)
class V1Evidence:
    """One piece of decision-time evidence with explicit provenance."""

    category: str
    source: str
    timestamp: pd.Timestamp
    status: str
    reason: str
    details: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        ts = pd.Timestamp(self.timestamp)
        if ts.tzinfo is None:
            raise ValueError("V1 evidence timestamp must be timezone-aware")
        if not self.category.strip():
            raise ValueError("V1 evidence category must not be empty")
        if not self.source.strip():
            raise ValueError("V1 evidence source must not be empty")
        if not self.status.strip():
            raise ValueError("V1 evidence status must not be empty")
        if not self.reason.strip():
            raise ValueError("V1 evidence reason must not be empty")
        if not isinstance(self.details, Mapping):
            raise TypeError("V1 evidence details must be a mapping")
        object.__setattr__(self, "timestamp", ts)
        object.__setattr__(self, "details", dict(self.details))


@dataclass(frozen=True, slots=True)
class V1SignalContract:
    """Immutable canonical signal presented to the human reviewer."""

    signal_id: str
    timestamp: pd.Timestamp
    symbol: str
    signal: V1Signal
    entry: float | None
    stop_loss: float | None
    target: float | None
    risk_reward: float | None
    confidence: float | None
    prediction_evidence: Mapping[str, Any]
    valid_until: pd.Timestamp
    news_research_evidence: tuple[V1Evidence, ...] = ()
    technical_evidence: tuple[V1Evidence, ...] = ()
    fundamental_evidence: tuple[V1Evidence, ...] = ()
    market_sector_evidence: tuple[V1Evidence, ...] = ()
    supporting_factors: tuple[str, ...] = ()
    contradicting_factors: tuple[str, ...] = ()
    risk_conditions: tuple[str, ...] = ()
    level_reasons: Mapping[str, str] = field(default_factory=dict)
    provenance: Mapping[str, str] = field(default_factory=dict)
    gates: Mapping[str, Any] = field(default_factory=dict)
    confirmed_setup: ConfirmedSetup | None = None
    setup_status: V1SetupStatus | None = None
    authority: str = "MANUAL_REAL_MONEY_REVIEW"
    broker_execution: bool = False
    wait_reasons: tuple[str, ...] = ()
    rejected_candidates: tuple[Mapping[str, Any], ...] = ()
    unavailable_evidence: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        ts = pd.Timestamp(self.timestamp)
        valid_until = pd.Timestamp(self.valid_until)
        if ts.tzinfo is None or valid_until.tzinfo is None:
            raise ValueError("V1 timestamps must be timezone-aware")
        if valid_until <= ts:
            raise ValueError("valid_until must not precede signal timestamp and must be strictly later than signal timestamp")
        if not self.signal_id.strip():
            raise ValueError("signal_id must not be empty")
        symbol = self.symbol.strip().upper()
        if not symbol:
            raise ValueError("symbol must not be empty")
        if self.entry is not None:
            _finite(self.entry, "entry")
            if float(self.entry) <= 0:
                raise ValueError("entry must be positive and finite")
        if self.stop_loss is not None:
            _finite(self.stop_loss, "stop_loss")
            if float(self.stop_loss) <= 0:
                raise ValueError("stop_loss must be positive and finite")
        if self.target is not None:
            _finite(self.target, "target")
            if float(self.target) <= 0:
                raise ValueError("target must be positive and finite")
        if self.confidence is not None and not 0.0 <= self.confidence <= 1.0:
            raise ValueError("confidence must be in [0, 1]")
        if self.signal is V1Signal.WAIT:
            # WAIT may omit levels; it must never authorize broker execution.
            if self.broker_execution:
                raise ValueError("WAIT signal cannot enable broker execution")
            if self.entry is not None or self.stop_loss is not None or self.target is not None:
                raise ValueError("WAIT signal must not expose actionable trade levels")
            if self.risk_reward is not None:
                raise ValueError("WAIT signal must not expose risk_reward")
        else:
            # BUY/SELL/SHORT are actionable only when the complete trade geometry is
            # present and directionally coherent.
            if self.entry is None or self.stop_loss is None or self.target is None:
                raise ValueError("BUY/SELL V1 signal requires entry, stop_loss, and target")
            if self.signal is V1Signal.BUY:
                if not self.stop_loss < self.entry < self.target:
                    raise ValueError("BUY V1 levels must satisfy stop_loss < entry < target")
            elif self.signal in (V1Signal.SELL, V1Signal.SHORT):
                if not self.target < self.entry < self.stop_loss:
                    raise ValueError("SELL V1 levels must satisfy target < entry < stop_loss")
            computed_rr = _rr(
                StrategyDirection.LONG if self.signal is V1Signal.BUY else StrategyDirection.SHORT,
                self.entry,
                self.stop_loss,
                self.target,
            )
            if computed_rr is None or not math.isfinite(computed_rr) or computed_rr <= 0:
                raise ValueError("BUY/SELL V1 signal requires a positive finite R:R")
            if self.risk_reward is None or not math.isfinite(float(self.risk_reward)):
                raise ValueError("BUY/SELL V1 signal requires a finite risk_reward")
            level_reasons = {str(k): str(v).strip() for k, v in dict(self.level_reasons).items()}
            required_level_reasons = {"entry", "stop_loss", "target"}
            if required_level_reasons - set(level_reasons):
                raise ValueError("BUY/SELL V1 signal requires reasons for Entry, Stop Loss and Target")
            if any(not level_reasons[key] for key in required_level_reasons):
                raise ValueError("BUY/SELL V1 level reasons must not be empty")
            if not math.isclose(float(self.risk_reward), computed_rr, rel_tol=1e-9, abs_tol=1e-9):
                raise ValueError("risk_reward does not match Entry/Stop/Target geometry")
            if not isinstance(self.gates, Mapping) or self.gates.get("approved") is not True:
                raise ValueError("BUY/SELL V1 signal requires an approved hard-gate report")
        if self.authority != "MANUAL_REAL_MONEY_REVIEW":
            raise ValueError("V1 signal authority must remain MANUAL_REAL_MONEY_REVIEW")
        if self.broker_execution:
            raise ValueError("V1 contract must never authorize broker execution")
        if not isinstance(self.prediction_evidence, Mapping):
            raise TypeError("prediction_evidence must be a mapping")

        evidence_groups = (
            self.news_research_evidence,
            self.technical_evidence,
            self.fundamental_evidence,
            self.market_sector_evidence,
        )
        for group in evidence_groups:
            for item in group:
                if item.timestamp > ts:
                    raise ValueError("future V1 evidence rejected")

        if self.risk_reward is not None and self.risk_reward < 0:
            raise ValueError("risk_reward must be non-negative")
        if not isinstance(self.gates, Mapping):
            raise TypeError("gates must be a mapping")
        object.__setattr__(self, "gates", dict(self.gates))

        object.__setattr__(self, "timestamp", ts)
        object.__setattr__(self, "valid_until", valid_until)
        object.__setattr__(self, "symbol", symbol)
        object.__setattr__(self, "prediction_evidence", dict(self.prediction_evidence))
        object.__setattr__(self, "provenance", dict(self.provenance))
        object.__setattr__(self, "supporting_factors", tuple(self.supporting_factors))
        object.__setattr__(self, "contradicting_factors", tuple(self.contradicting_factors))
        object.__setattr__(self, "risk_conditions", tuple(self.risk_conditions))
        object.__setattr__(
            self,
            "level_reasons",
            {str(k): str(v) for k, v in dict(self.level_reasons).items()},
        )

        # Explicit reasons for WAIT
        w_reasons = list(self.wait_reasons)
        if self.signal is V1Signal.WAIT and not w_reasons:
            if isinstance(self.gates, Mapping):
                failed_gates = self.gates.get("failed", [])
                gate_reasons = self.gates.get("reasons", {})
                for g in failed_gates:
                    r = gate_reasons.get(g, f"Hard gate '{g}' failed")
                    w_reasons.append(f"HARD_GATE_FAILED: {g} ({r})")
                if not self.gates.get("approved", False) and not failed_gates:
                    w_reasons.append("HARD_GATES: Gate report not approved")
            for cond in self.risk_conditions:
                if any(term in str(cond).upper() for term in ("REJECT", "BLOCK", "UNAVAILABLE", "LIMIT")):
                    w_reasons.append(f"RISK_CONDITION: {cond}")
            for contra in self.contradicting_factors:
                w_reasons.append(f"CONTRADICTION: {contra}")
            if not w_reasons:
                w_reasons.append("No actionable edge or trade criteria not met")
        object.__setattr__(self, "wait_reasons", tuple(w_reasons))

        # Explicit unavailable evidence
        unavail = list(self.unavailable_evidence)
        if not unavail:
            for group in evidence_groups:
                for item in group:
                    if getattr(item, "status", "").strip().upper() == "UNAVAILABLE":
                        unavail.append(f"{item.category}:{item.source} - {item.reason}")
        object.__setattr__(self, "unavailable_evidence", tuple(unavail))

        # Rejected candidates preservation
        object.__setattr__(
            self,
            "rejected_candidates",
            tuple(dict(c) for c in self.rejected_candidates if isinstance(c, Mapping)),
        )

    @property
    def is_actionable(self) -> bool:
        """Return whether this recommendation is actionable (BUY/SELL/SHORT)."""
        return self.signal.is_actionable

    @property
    def is_fresh(self) -> bool:
        """Return whether market data and decision validity are fresh."""
        data_fresh = True
        if isinstance(self.gates, Mapping):
            states = self.gates.get("states", {})
            if isinstance(states, Mapping) and "data_fresh" in states:
                data_fresh = bool(states["data_fresh"])
        return not self.is_expired and data_fresh

    @property
    def is_expired(self) -> bool:
        """Return whether the contract has passed its explicit validity boundary."""
        return pd.Timestamp.now(tz="UTC") > self.valid_until

    def evidence_view(self) -> dict[str, list[dict[str, Any]]]:
        """Return one normalized evidence view for the V1 dashboard."""
        groups = {
            "research": self.news_research_evidence,
            "technical": self.technical_evidence,
            "fundamental": self.fundamental_evidence,
            "market_sector": self.market_sector_evidence,
        }
        return {
            name: [
                {
                    "category": item.category,
                    "source": item.source,
                    "timestamp": item.timestamp.isoformat(),
                    "status": item.status,
                    "reason": item.reason,
                    "details": dict(item.details),
                }
                for item in items
            ]
            for name, items in groups.items()
        }

    @property
    def fingerprint(self) -> str:
        """Deterministic SHA-256 fingerprint of the immutable signal contract decision."""
        return self.as_dict()["fingerprint"]

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-safe dashboard/API representation."""
        payload = asdict(self)
        payload["timestamp"] = self.timestamp.isoformat()
        payload["valid_until"] = self.valid_until.isoformat()
        payload["signal"] = self.signal.value

        for key in (
            "news_research_evidence",
            "technical_evidence",
            "fundamental_evidence",
            "market_sector_evidence",
        ):
            payload[key] = [
                {
                    **item,
                    "timestamp": item["timestamp"].isoformat(),
                }
                for item in payload[key]
            ]

        payload["gates"] = dict(self.gates)
        payload["level_reasons"] = dict(self.level_reasons)
        payload["evidence_view"] = self.evidence_view()
        payload["risk_reward"] = self.risk_reward
        payload["is_expired"] = self.is_expired
        payload["is_fresh"] = self.is_fresh
        payload["is_actionable"] = self.is_actionable
        payload["broker_execution"] = False
        payload["authority"] = "MANUAL_REAL_MONEY_REVIEW"
        payload["setup_status"] = self.setup_status.value if self.setup_status else None
        payload["confirmed_setup"] = self.confirmed_setup.as_dict() if self.confirmed_setup else None
        payload["wait_reasons"] = list(self.wait_reasons)
        payload["rejected_candidates"] = [dict(c) for c in self.rejected_candidates]
        payload["unavailable_evidence"] = list(self.unavailable_evidence)

        # Compute stable fingerprint over immutable contract attributes,
        # strictly excluding dynamic wall-clock properties (is_expired, is_fresh) and the fingerprint itself.
        canonical_dict = {
            k: v for k, v in payload.items()
            if k not in ("is_expired", "is_fresh", "fingerprint")
        }
        canonical = json.dumps(canonical_dict, sort_keys=True, separators=(",", ":"), default=str)
        payload["fingerprint"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        return payload

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "V1SignalContract":
        """Rehydrate a canonical signal from an already-published JSON snapshot.

        The snapshot is treated as an untrusted transport representation. The
        contract constructor re-runs all invariants, including timestamps,
        evidence causality, authority, and broker-execution locking.
        """
        if not isinstance(data, Mapping):
            raise TypeError("V1 signal payload must be a mapping")

        def evidence_group(key: str) -> tuple[V1Evidence, ...]:
            raw = data.get(key, ())
            if not isinstance(raw, (list, tuple)):
                raise ValueError(f"{key} must be a sequence")
            return tuple(
                V1Evidence(
                    category=str(item["category"]),
                    source=str(item["source"]),
                    timestamp=pd.Timestamp(item["timestamp"]),
                    status=str(item["status"]),
                    reason=str(item["reason"]),
                    details=dict(item.get("details", {})),
                )
                for item in raw
            )

        confirmed_setup = None
        if data.get("confirmed_setup"):
            confirmed_setup = ConfirmedSetup.from_dict(data["confirmed_setup"])

        setup_status = None
        if data.get("setup_status"):
            setup_status = V1SetupStatus(str(data["setup_status"]))
        elif confirmed_setup:
            setup_status = confirmed_setup.status

        wait_reasons = tuple(data.get("wait_reasons", ()))
        rejected_candidates = tuple(
            dict(c) for c in data.get("rejected_candidates", ())
            if isinstance(c, Mapping)
        )
        unavailable_evidence = tuple(data.get("unavailable_evidence", ()))

        sig = V1Signal(str(data["signal"]))
        entry = None if data.get("entry") is None else float(data["entry"])
        stop_loss = None if data.get("stop_loss") is None else float(data["stop_loss"])
        target = None if data.get("target") is None else float(data["target"])
        risk_reward = None if data.get("risk_reward") is None else float(data["risk_reward"])
        gates = dict(data.get("gates", {}))

        # Fail-closed rules on unvalidated transport dictionaries:
        if sig is V1Signal.WAIT:
            entry = None
            stop_loss = None
            target = None
            risk_reward = None
        elif sig in (V1Signal.BUY, V1Signal.SELL, V1Signal.SHORT):
            if any(lvl is None for lvl in (entry, stop_loss, target)):
                sig = V1Signal.WAIT
                entry = stop_loss = target = risk_reward = None
                wait_reasons = (*wait_reasons, "Transport signal missing required levels; failed closed to WAIT")
            elif not (float(entry) > 0 and float(stop_loss) > 0 and float(target) > 0):
                sig = V1Signal.WAIT
                entry = stop_loss = target = risk_reward = None
                wait_reasons = (*wait_reasons, "Transport signal non-positive levels; failed closed to WAIT")
            elif sig is V1Signal.BUY and not (stop_loss < entry < target):
                sig = V1Signal.WAIT
                entry = stop_loss = target = risk_reward = None
                wait_reasons = (*wait_reasons, "Transport signal invalid BUY geometry; failed closed to WAIT")
            elif sig in (V1Signal.SELL, V1Signal.SHORT) and not (target < entry < stop_loss):
                sig = V1Signal.WAIT
                entry = stop_loss = target = risk_reward = None
                wait_reasons = (*wait_reasons, "Transport signal invalid SELL geometry; failed closed to WAIT")
            elif not isinstance(gates, Mapping) or gates.get("approved") is not True:
                sig = V1Signal.WAIT
                entry = stop_loss = target = risk_reward = None
                wait_reasons = (*wait_reasons, "Transport signal gates unapproved; failed closed to WAIT")

        return cls(
            signal_id=str(data["signal_id"]),
            timestamp=pd.Timestamp(data["timestamp"]),
            symbol=str(data["symbol"]),
            signal=sig,
            entry=entry,
            stop_loss=stop_loss,
            target=target,
            risk_reward=risk_reward,
            confidence=None if data.get("confidence") is None else float(data["confidence"]),
            prediction_evidence=dict(data.get("prediction_evidence", {})),
            valid_until=pd.Timestamp(data["valid_until"]),
            news_research_evidence=evidence_group("news_research_evidence"),
            technical_evidence=evidence_group("technical_evidence"),
            fundamental_evidence=evidence_group("fundamental_evidence"),
            market_sector_evidence=evidence_group("market_sector_evidence"),
            supporting_factors=tuple(data.get("supporting_factors", ())),
            contradicting_factors=tuple(data.get("contradicting_factors", ())),
            risk_conditions=tuple(data.get("risk_conditions", ())),
            level_reasons={str(k): str(v) for k, v in dict(data.get("level_reasons", {})).items()},
            provenance={str(k): str(v) for k, v in dict(data.get("provenance", {})).items()},
            gates=gates,
            confirmed_setup=confirmed_setup,
            setup_status=setup_status,
            authority=str(data.get("authority", "MANUAL_REAL_MONEY_REVIEW")),
            broker_execution=bool(data.get("broker_execution", False)),
            wait_reasons=wait_reasons,
            rejected_candidates=rejected_candidates,
            unavailable_evidence=unavailable_evidence,
        )


def _finite(value: float, field_name: str) -> bool:
    """Return True only for finite numeric values."""
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} must be numeric") from exc
    if not math.isfinite(result):
        raise ValueError(f"{field_name} must be finite")
    return True


def _rr(direction: StrategyDirection, entry: float | None, stop: float | None, target: float | None) -> float | None:
    """Calculate reward/risk from authoritative trade references."""
    if entry is None or stop is None or target is None:
        return None
    risk = abs(float(entry) - float(stop))
    reward = abs(float(target) - float(entry))
    if risk == 0:
        return None
    return reward / risk


def _prediction_evidence(signal: LiveSignal) -> dict[str, Any]:
    """Expose existing prediction fields without creating new predictions."""
    strategy = signal.strategy
    return {
        "class": strategy.prediction_class,
        "probability": strategy.prediction_probability,
        "margin": strategy.prediction_margin,
        "model_version": strategy.prediction_model_version,
        "feature_version": strategy.feature_version,
    }


def _deterministic_signal_id(
    *,
    timestamp: pd.Timestamp,
    symbol: str,
    direction: StrategyDirection,
    strategy_version: str,
    entry: float | None,
    stop: float | None,
    target: float | None,
) -> str:
    """Create a stable ID when adapting a canonical paper decision."""
    material = "|".join(
        (
            timestamp.isoformat(),
            symbol.strip().upper(),
            direction.value,
            strategy_version,
            str(entry),
            str(stop),
            str(target),
        )
    )
    return "V1-" + hashlib.sha256(material.encode("utf-8")).hexdigest()[:24]


def _risk_levels_from_decision(decision: Any) -> tuple[float | None, float | None, float | None]:
    """Prefer authoritative RiskAssessment levels over Strategy placeholders."""
    assessment = getattr(decision, "risk_assessment", None)
    if assessment is not None:
        return (
            getattr(assessment, "entry_price", None),
            getattr(assessment, "stop_price", None),
            getattr(assessment, "target_price", None),
        )
    strategy = getattr(decision, "strategy", None)
    return (
        getattr(strategy, "entry_reference", None),
        getattr(strategy, "stop_reference", None),
        getattr(strategy, "target_reference", None),
    )


def build_v1_signal_from_decision(
    decision: Any,
    *,
    valid_until: pd.Timestamp,
    research_context: Any | None = None,
    market_context: Any | None = None,
    sector_context: Any | None = None,
    fundamental_context: Any | None = None,
    gates: Mapping[str, Any] | None = None,
    rejected_candidates: tuple[Mapping[str, Any], ...] | Sequence[Mapping[str, Any]] = (),
    wait_reasons: tuple[str, ...] | Sequence[str] = (),
) -> V1SignalContract:
    """Adapt the canonical live-paper Strategy/Risk result into V1.

    This is a presentation adapter only. It reuses the already-authoritative
    Prediction/Strategy/Risk outputs and cannot submit or authorize a broker
    order.
    """
    if decision is None or not hasattr(decision, "prediction") or not hasattr(decision, "strategy"):
        raise TypeError("decision must expose prediction and strategy")

    prediction = decision.prediction
    strategy = decision.strategy
    research_context = (
        getattr(decision, "research_context", None)
        if research_context is None
        else research_context
    )
    market_context = (
        getattr(decision, "market_context", None)
        if market_context is None
        else market_context
    )
    sector_context = (
        getattr(decision, "sector_context", None)
        if sector_context is None
        else sector_context
    )
    fundamental_context = (
        getattr(decision, "fundamental_context", None)
        if fundamental_context is None
        else fundamental_context
    )
    timestamp = pd.Timestamp(strategy.timestamp)
    if timestamp.tzinfo is None:
        raise ValueError("decision timestamp must be timezone-aware")

    direction = strategy.direction
    if gates is None and hasattr(decision, "v1_gate_report") and decision.v1_gate_report is not None:
        report = decision.v1_gate_report
        gate_payload = report.as_dict() if hasattr(report, "as_dict") else dict(report)
    else:
        gate_payload = dict(gates or {})

    gate_states = gate_payload.get("states", {})
    gate_approved = bool(gate_payload.get("approved", False))
    if gate_approved:
        gate_approved = (
            isinstance(gate_states, Mapping)
            and all(gate_states.get(name) is True for name in V1_HARD_GATE_NAMES)
        )

    # Check risk status as hard veto: risk retains absolute veto authority
    risk_status = str(getattr(decision, "risk_status", "APPROVED") or "APPROVED").strip().upper()
    if risk_status not in ("APPROVED", "MANUAL_BUY_SELL_REQUIRED"):
        gate_approved = False

    # Check M3 News Risk Gate: hard block or unknown fails safe
    news_risk = getattr(decision, "news_risk_assessment", None) or research_context
    if news_risk is not None:
        gate_status = getattr(news_risk, "gate_status", "")
        if (
            getattr(news_risk, "is_blocked", False)
            or getattr(news_risk, "is_unknown", False)
            or gate_status in ("BLOCK", "UNKNOWN")
        ):
            gate_approved = False

    # Check M4 canonical DecisionPipeline record if present: only ELIGIBLE_FOR_REVIEW can be actionable
    decision_record = getattr(decision, "decision_record", None)
    if decision_record is not None:
        dec_status = getattr(decision_record, "status", None)
        if dec_status is not None:
            status_val = getattr(dec_status, "value", str(dec_status)).strip().upper()
            if status_val != "ELIGIBLE_FOR_REVIEW":
                gate_approved = False

    # Check prediction class: NO_EDGE or missing prediction cannot authorize actionable trade
    pred_class = getattr(prediction, "predicted_class", None)
    if pred_class in ("NO_EDGE", None) or not pred_class:
        gate_approved = False

    # Check expiration: if valid_until <= timestamp, cannot be actionable
    if valid_until <= timestamp:
        gate_approved = False

    # Check prediction probability: model forecasts cannot independently authorize BUY/SELL
    if direction not in (StrategyDirection.LONG, StrategyDirection.SHORT):
        gate_approved = False

    # V1 hard gates are authoritative: without an explicit approved gate
    # report the presentation boundary must fail closed to WAIT.
    if gate_approved:
        signal = (
            V1Signal.BUY
            if direction is StrategyDirection.LONG
            else V1Signal.SELL
            if direction is StrategyDirection.SHORT
            else V1Signal.WAIT
        )
        entry, stop_loss, target = _risk_levels_from_decision(decision)
        if entry is None or stop_loss is None or target is None:
            signal = V1Signal.WAIT
            entry = stop_loss = target = None
        elif not (float(entry) > 0 and float(stop_loss) > 0 and float(target) > 0):
            signal = V1Signal.WAIT
            entry = stop_loss = target = None
        elif signal is V1Signal.BUY and not (float(stop_loss) < float(entry) < float(target)):
            signal = V1Signal.WAIT
            entry = stop_loss = target = None
        elif signal in (V1Signal.SELL, V1Signal.SHORT) and not (float(target) < float(entry) < float(stop_loss)):
            signal = V1Signal.WAIT
            entry = stop_loss = target = None
    else:
        signal = V1Signal.WAIT
        entry = stop_loss = target = None

    if signal is V1Signal.WAIT:
        entry = stop_loss = target = None

    # Calibration check: verify calibration status before treating scores as validated calibrated probabilities
    cal_version = str(getattr(prediction, "calibration_version", "") or "").strip()
    is_calibrated = bool(cal_version and cal_version.lower() not in {"none", "uncalibrated", "raw"})

    prediction_evidence = {
        "class": getattr(prediction, "predicted_class", None),
        "probabilities": _prediction_probabilities(prediction),
        "probability": strategy.prediction_probability,
        "margin": strategy.prediction_margin,
        "is_calibrated": is_calibrated,
        "model_version": getattr(prediction, "model_version", None),
        "feature_version": getattr(prediction, "feature_version", None),
        "calibration_version": getattr(prediction, "calibration_version", None),
        "analysis_version": getattr(prediction, "analysis_version", None),
        "target_version": getattr(prediction, "target_version", None),
    }

    technical = (
        V1Evidence(
            category="technical",
            source="strategy-engine",
            timestamp=timestamp,
            status="SUPPORTING" if direction is not StrategyDirection.NO_TRADE else "NEUTRAL",
            reason=strategy.rationale,
            details={
                "regime": strategy.regime,
                "regime_probability": strategy.regime_probability,
                "features": dict(strategy.features),
            },
        ),
    )

    research = ()
    if research_context is not None:
        research_as_of = _context_value(research_context, "as_of")
        if research_as_of is None:
            raise ValueError("research context must provide as_of")
        research_ts = pd.Timestamp(research_as_of)
        if research_ts.tzinfo is None:
            raise ValueError("research context timestamp must be timezone-aware")
        research_stance = str(
            _context_value(research_context, "research_stance", "UNKNOWN")
        )
        research = (
            V1Evidence(
                category="news_research",
                source="research-runtime",
                timestamp=research_ts,
                status=(
                    "SUPPORTING"
                    if research_stance not in {"NEGATIVE", "BEARISH"}
                    else "CONTRADICTING"
                ),
                reason=f"Research stance={research_stance}",
                details={
                    "research_score": _context_value(
                        research_context, "research_score"
                    ),
                    "research_confidence": _context_value(
                        research_context, "research_confidence"
                    ),
                    "evidence_count": _context_value(
                        research_context, "evidence_count"
                    ),
                    "source_count": _context_value(
                        research_context, "source_count"
                    ),
                    "conflict_score": _context_value(
                        research_context, "conflict_score"
                    ),
                    "research_version": _context_value(
                        research_context, "research_version"
                    ),
                },
            ),
        )

    market = ()
    if market_context is not None:
        market_ts = pd.Timestamp(getattr(market_context, "timestamp", timestamp))
        if market_ts.tzinfo is None:
            raise ValueError("market context timestamp must be timezone-aware")
        market = (
            V1Evidence(
                category="market_sector",
                source="market-bot",
                timestamp=market_ts,
                status="OBSERVED",
                reason="Market context used by the canonical analysis path.",
                details={"market_context": _safe_mapping(market_context)},
            ),
        )
    else:
        market = (
            V1Evidence(
                category="market_sector",
                source="market-analysis",
                timestamp=timestamp,
                status="UNAVAILABLE",
                reason="Market context was not supplied to the V1 presentation boundary.",
                details={"available": False},
            ),
        )

    sector_mapping = _safe_mapping(sector_context)
    if not sector_mapping and market_context is not None:
        sector_mapping = _safe_mapping(getattr(market_context, "sectors", {}))
    sector = (
        V1Evidence(
            category="sector",
            source="analysis-bot",
            timestamp=timestamp,
            status="OBSERVED" if sector_mapping else "UNAVAILABLE",
            reason=(
                "Point-in-time sector context was supplied by Analysis Bot."
                if sector_mapping
                else "Point-in-time sector context was unavailable."
            ),
            details={"context": sector_mapping, "available": bool(sector_mapping)},
        ),
    )

    fundamental_mapping = _safe_mapping(fundamental_context)
    fundamental = (
        V1Evidence(
            category="fundamental",
            source="analysis-bot",
            timestamp=timestamp,
            status="OBSERVED" if fundamental_mapping else "UNAVAILABLE",
            reason=(
                "Point-in-time fundamental context was supplied by Analysis Bot."
                if fundamental_mapping
                else "Point-in-time fundamental context was unavailable."
            ),
            details={
                "context": fundamental_mapping,
                "available": bool(fundamental_mapping),
            },
        ),
    )

    market_sector = market + sector

    supporting = []
    contradicting = []
    if strategy.prediction_class and direction.value in {"LONG", "SHORT"}:
        supporting.append(f"Prediction class {strategy.prediction_class} passed strategy evaluation.")
    if strategy.regime:
        supporting.append(f"Regime={strategy.regime} with probability={strategy.regime_probability}.")
    if strategy.primary_reason is not None:
        contradicting.append(strategy.primary_reason.value)

    risk_conditions = [
        f"Risk status={getattr(decision, 'risk_status', 'UNKNOWN')}.",
    ]
    if getattr(decision, "risk_reason", ""):
        risk_conditions.append(str(decision.risk_reason))

    calculated_wait_reasons = list(wait_reasons)
    if signal is V1Signal.WAIT and not calculated_wait_reasons:
        if gate_payload:
            failed_gates = gate_payload.get("failed", [])
            gate_reasons = gate_payload.get("reasons", {})
            for g in failed_gates:
                r = gate_reasons.get(g, f"Hard gate '{g}' failed")
                calculated_wait_reasons.append(f"Gate '{g}' failed: {r}")
            if not gate_approved and not failed_gates:
                calculated_wait_reasons.append("V1 hard-gate report was not approved")
        else:
            calculated_wait_reasons.append("V1 hard-gate report missing: failed closed to WAIT")

        if risk_status not in ("APPROVED", "MANUAL_BUY_SELL_REQUIRED"):
            calculated_wait_reasons.append(f"Risk status '{risk_status}': {getattr(decision, 'risk_reason', 'Vetoed by risk controls')}")

        if news_risk is not None:
            is_blk = getattr(news_risk, "is_blocked", False) or getattr(news_risk, "gate_status", "") == "BLOCK"
            is_unk = getattr(news_risk, "is_unknown", False) or getattr(news_risk, "gate_status", "") == "UNKNOWN"
            if is_unk:
                calculated_wait_reasons.append(f"News risk gate unknown/unavailable: {getattr(news_risk, 'explanation', getattr(news_risk, 'reasons', ['News context unavailable or unknown']))}")
            elif is_blk:
                calculated_wait_reasons.append(f"News risk gate blocked: {getattr(news_risk, 'explanation', getattr(news_risk, 'reasons', ['Blocked by news risk policy']))}")

        if decision_record is not None and getattr(decision_record, "status", None) is not None:
            rec_status = getattr(decision_record.status, "value", str(decision_record.status)).strip().upper()
            if rec_status != "ELIGIBLE_FOR_REVIEW":
                calculated_wait_reasons.append(f"Canonical decision status '{rec_status}': {getattr(decision_record, 'reason_codes', ())}")

        if pred_class in ("NO_EDGE", None) or not pred_class:
            calculated_wait_reasons.append(f"Prediction class is '{pred_class}': setup has no actionable edge")

        if valid_until <= timestamp:
            calculated_wait_reasons.append("Decision validity has expired")

        if direction not in (StrategyDirection.LONG, StrategyDirection.SHORT):
            calculated_wait_reasons.append(f"Strategy evaluated direction={direction}: {getattr(strategy, 'rationale', 'No actionable edge')}")

    return V1SignalContract(
        signal_id=_deterministic_signal_id(
            timestamp=timestamp,
            symbol=strategy.symbol,
            direction=direction,
            strategy_version=strategy.strategy_version,
            entry=entry,
            stop=stop_loss,
            target=target,
        ),
        timestamp=timestamp,
        symbol=strategy.symbol,
        signal=signal,
        entry=entry,
        stop_loss=stop_loss,
        target=target,
        risk_reward=_rr(direction, entry, stop_loss, target) if signal is not V1Signal.WAIT else None,
        confidence=strategy.prediction_probability,
        prediction_evidence=prediction_evidence,
        valid_until=valid_until,
        news_research_evidence=research,
        technical_evidence=technical,
        fundamental_evidence=fundamental,
        market_sector_evidence=market_sector,
        supporting_factors=tuple(supporting),
        contradicting_factors=tuple(contradicting),
        risk_conditions=tuple(risk_conditions),
        level_reasons=(
            {
                "entry": f"Strategy entry reference; rationale: {strategy.rationale}",
                "stop_loss": f"Risk/strategy invalidation reference at {stop_loss}.",
                "target": f"Risk/strategy target reference at {target}.",
            }
            if signal is not V1Signal.WAIT
            else {}
        ),
        gates=gate_payload,
        provenance={
            "strategy_version": strategy.strategy_version,
            "prediction_model_version": str(getattr(prediction, "model_version", "")),
            "prediction_target_version": str(getattr(prediction, "target_version", "")),
            "prediction_calibration_version": str(
                getattr(prediction, "calibration_version", "")
            ),
            "analysis_version": str(getattr(prediction, "analysis_version", "")),
            "feature_version": str(getattr(prediction, "feature_version", "")),
            "data_version": str(strategy.provenance.get("data_version", "")),
            "market_version": str(
                getattr(getattr(market_context, "metadata", None), "market_version", "")
            ),
            "research_version": str(
                getattr(research_context, "research_version", "")
            ),
            "risk_version": str(getattr(decision, "risk_version", "")),
        },
        authority="MANUAL_REAL_MONEY_REVIEW",
        broker_execution=False,
        wait_reasons=tuple(calculated_wait_reasons),
        rejected_candidates=tuple(dict(c) for c in rejected_candidates if isinstance(c, Mapping)),
    )


def _prediction_probabilities(prediction: Any) -> dict[str, float]:
    """Return the real model probabilities without synthesizing a distribution."""
    table = getattr(prediction, "probabilities", None)
    if table is None or not hasattr(table, "iloc") or len(table) != 1:
        raise ValueError("prediction probabilities must contain exactly one row")
    row = table.iloc[0]
    keys = ("LONG_SUCCESS", "SHORT_SUCCESS", "NO_EDGE")
    values = {key: float(row[key]) for key in keys}
    if any(not math.isfinite(value) or value < 0.0 or value > 1.0 for value in values.values()):
        raise ValueError("prediction probabilities must be finite and in [0, 1]")
    if abs(sum(values.values()) - 1.0) > 1e-6:
        raise ValueError("prediction probabilities must sum to 1")
    return values


def _context_value(value: Any, key: str, default: Any = None) -> Any:
    """Read a context field from either a typed object or a mapping."""
    if isinstance(value, Mapping):
        return value.get(key, default)
    return getattr(value, key, default)


def _safe_mapping(value: Any) -> dict[str, Any]:
    """Serialize simple context fields without inventing market semantics."""
    if isinstance(value, Mapping):
        return {str(key): value_item for key, value_item in value.items()}
    result = {}
    for key in ("benchmark", "regime", "regime_probability", "trend", "breadth", "volatility"):
        if hasattr(value, key):
            result[key] = getattr(value, key)
    return result


def build_v1_signal(
    live_signal: LiveSignal,
    *,
    valid_until: pd.Timestamp,
    news_research_evidence: tuple[V1Evidence, ...] = (),
    technical_evidence: tuple[V1Evidence, ...] = (),
    fundamental_evidence: tuple[V1Evidence, ...] = (),
    market_sector_evidence: tuple[V1Evidence, ...] = (),
    supporting_factors: tuple[str, ...] = (),
    contradicting_factors: tuple[str, ...] = (),
    risk_conditions: tuple[str, ...] = (),
    gates: Mapping[str, Any] | None = None,
    wait_reasons: tuple[str, ...] | Sequence[str] = (),
    rejected_candidates: tuple[Mapping[str, Any], ...] | Sequence[Mapping[str, Any]] = (),
    unavailable_evidence: tuple[str, ...] | Sequence[str] = (),
) -> V1SignalContract:
    """Adapt the existing LiveSignal into the canonical V1 review contract."""
    if not isinstance(live_signal, LiveSignal):
        raise TypeError("live_signal must be a LiveSignal")

    gate_payload = dict(gates) if gates is not None else {"approved": live_signal.status is LiveSignalStatus.ACTIONABLE}
    gate_states = gate_payload.get("states", {})
    gate_approved = bool(gate_payload.get("approved", False))
    if gate_approved and isinstance(gate_states, Mapping) and gate_states:
        gate_approved = all(gate_states.get(name) is True for name in V1_HARD_GATE_NAMES)

    if gate_approved and live_signal.status is LiveSignalStatus.ACTIONABLE:
        signal = (
            V1Signal.BUY
            if live_signal.direction is StrategyDirection.LONG
            else V1Signal.SELL
        )
        entry = live_signal.entry_price
        stop = live_signal.stop_price
        target = live_signal.target_price
        rr = _rr(live_signal.direction, entry, stop, target)
    else:
        signal = V1Signal.WAIT
        entry = None
        stop = None
        target = None
        rr = None

    calculated_wait_reasons = list(wait_reasons)
    if signal is V1Signal.WAIT and not calculated_wait_reasons:
        if live_signal.status is not LiveSignalStatus.ACTIONABLE:
            calculated_wait_reasons.append(f"LiveSignalStatus={live_signal.status.value}: not actionable")
        if not gate_approved:
            calculated_wait_reasons.append("Gate report was not approved")

    return V1SignalContract(
        signal_id=live_signal.signal_id,
        timestamp=live_signal.timestamp,
        symbol=live_signal.symbol,
        signal=signal,
        entry=entry,
        stop_loss=stop,
        target=target,
        risk_reward=rr,
        confidence=live_signal.strategy.prediction_probability,
        prediction_evidence=_prediction_evidence(live_signal),
        valid_until=valid_until,
        news_research_evidence=news_research_evidence,
        technical_evidence=technical_evidence,
        fundamental_evidence=fundamental_evidence,
        market_sector_evidence=market_sector_evidence,
        supporting_factors=supporting_factors,
        contradicting_factors=contradicting_factors,
        risk_conditions=tuple(
            list(risk_conditions)
            + ([live_signal.risk_reason] if live_signal.risk_reason else [])
        ),
        level_reasons=(
            {
                "entry": "Live Strategy/Risk entry reference.",
                "stop_loss": "Live Strategy/Risk invalidation reference.",
                "target": "Live Strategy/Risk target reference.",
            }
            if signal is not V1Signal.WAIT
            else {}
        ),
        gates=gate_payload,
        provenance=live_signal.provenance,
        authority="MANUAL_REAL_MONEY_REVIEW",
        broker_execution=False,
        wait_reasons=tuple(calculated_wait_reasons),
        rejected_candidates=tuple(dict(c) for c in rejected_candidates if isinstance(c, Mapping)),
        unavailable_evidence=tuple(unavailable_evidence),
    )


__all__ = [
    "ALLOWED_SETUP_TRANSITIONS",
    "ConfirmedSetup",
    "IllegalStateTransitionError",
    "V1Evidence",
    "V1SetupStatus",
    "V1Signal",
    "V1SignalContract",
    "build_v1_signal",
    "build_v1_signal_from_decision",
    "validate_setup_transition",
]
