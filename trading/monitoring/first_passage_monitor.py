"""Authoritative First-Passage Outcome Tracker for Prospective Validations.

Implements Tasks 3 & 4 requirements:
- Tracks forward decision execution against subsequent chronological 5-minute bars.
- Determines whether Target is hit first, Stop-Loss is hit first, or Horizon expires.
- Explicitly tracks: time_to_target_seconds, time_to_stop_seconds, time_to_outcome_seconds.
- Tracks Maximum Favorable Excursion (MFE) and Maximum Adverse Excursion (MAE).
- Explicitly detects same-candle dual-touch ambiguity and resolves it conservatively
  by assuming STOP-LOSS was hit first (-1.0R, net of transaction friction).
- Explicitly marks `is_executed: bool` (True ONLY if entry was filled; never counts untriggered recommendations as trades).
- Maintains immutable original entry, stop, and target levels.
- Chained hash architecture linking outcomes sequentially.
- Persists immutable outcome records to `.stock_bot_runtime/journal/prospective_outcomes_{YYYYMMDD}.jsonl`.
- STRICT SAFETY: Observation only; live broker execution is disabled.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import os
from pathlib import Path
from threading import RLock
from typing import Any, Mapping, Sequence

from trading.monitoring.prospective_journal import ProspectiveDecisionRecord


class FirstPassageOutcomeStatus(str, Enum):
    """Categorical realization status of a prospective trade decision."""

    TARGET_FIRST = "TARGET_FIRST"
    STOP_FIRST = "STOP_FIRST"
    STOP_FIRST_AMBIGUOUS = "STOP_FIRST_AMBIGUOUS"
    EXPIRED = "EXPIRED"
    UNFILLED = "UNFILLED"
    PENDING = "PENDING"
    NO_TRADE_BYPASSED = "NO_TRADE_BYPASSED"


@dataclass(frozen=True, slots=True)
class FirstPassageOutcomeRecord:
    """Immutable record of the realized forward outcome of a prospective decision."""

    outcome_id: str
    decision_id: str
    symbol: str
    direction: str
    entry_price: float | None
    stop_loss: float | None
    target_price: float | None
    outcome_status: FirstPassageOutcomeStatus
    is_executed: bool = True
    entry_timestamp: str | None = None
    exit_timestamp: str | None = None
    exit_price: float | None = None
    bars_held: int = 0
    time_to_target_seconds: float | None = None
    time_to_stop_seconds: float | None = None
    time_to_outcome_seconds: float = 0.0
    mfe_pct: float = 0.0
    mae_pct: float = 0.0
    gross_return_bps: float = 0.0
    transaction_costs_bps: float = 14.0
    net_return_bps: float = 0.0
    realized_r_multiple: float = 0.0
    is_dual_touch: bool = False
    notes: str = ""
    prev_hash: str = "GENESIS"
    sha256_checksum: str = ""
    chain_hash: str = ""
    live_broker_locked: bool = True

    def __post_init__(self) -> None:
        if not self.live_broker_locked:
            raise ValueError("CRITICAL SECURITY INVARIANT: live_broker_locked must ALWAYS be True.")
        if not self.sha256_checksum:
            payload = {
                "outcome_id": self.outcome_id,
                "decision_id": self.decision_id,
                "symbol": self.symbol,
                "direction": self.direction,
                "entry_price": round(self.entry_price, 4) if self.entry_price is not None else None,
                "stop_loss": round(self.stop_loss, 4) if self.stop_loss is not None else None,
                "target_price": round(self.target_price, 4) if self.target_price is not None else None,
                "outcome_status": self.outcome_status.value,
                "is_executed": self.is_executed,
                "entry_timestamp": self.entry_timestamp,
                "exit_timestamp": self.exit_timestamp,
                "exit_price": round(self.exit_price, 4) if self.exit_price is not None else None,
                "bars_held": self.bars_held,
                "time_to_target_seconds": round(self.time_to_target_seconds, 2) if self.time_to_target_seconds is not None else None,
                "time_to_stop_seconds": round(self.time_to_stop_seconds, 2) if self.time_to_stop_seconds is not None else None,
                "time_to_outcome_seconds": round(self.time_to_outcome_seconds, 2),
                "mfe_pct": round(self.mfe_pct, 4),
                "mae_pct": round(self.mae_pct, 4),
                "gross_return_bps": round(self.gross_return_bps, 2),
                "transaction_costs_bps": round(self.transaction_costs_bps, 2),
                "net_return_bps": round(self.net_return_bps, 2),
                "realized_r_multiple": round(self.realized_r_multiple, 4),
                "is_dual_touch": self.is_dual_touch,
            }
            digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()
            object.__setattr__(self, "sha256_checksum", digest)

        if not self.chain_hash:
            chain_payload = f"{self.prev_hash}:{self.sha256_checksum}"
            c_hash = hashlib.sha256(chain_payload.encode("utf-8")).hexdigest()
            object.__setattr__(self, "chain_hash", c_hash)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["outcome_status"] = self.outcome_status.value
        return d


class FirstPassageMonitor:
    """Evaluates and records forward first-passage outcomes for canonical decisions."""

    def __init__(
        self,
        root_dir: Path | str | None = None,
        transaction_costs_bps: float = 14.0,
        max_horizon_bars: int = 12,  # 12 * 5m = 60 minutes intraday horizon
        seconds_per_bar: float = 300.0,
    ) -> None:
        self.root_dir = Path(root_dir) if root_dir else Path(".stock_bot_runtime/journal")
        self.root_dir.mkdir(parents=True, exist_ok=True)
        self.transaction_costs_bps = float(transaction_costs_bps)
        self.max_horizon_bars = max_horizon_bars
        self.seconds_per_bar = seconds_per_bar
        self._latest_outcome_chain_hash: dict[str, str] = {}
        self._io_lock: RLock = RLock()

    def evaluate_decision_outcome(
        self,
        decision: ProspectiveDecisionRecord,
        subsequent_bars: Sequence[Mapping[str, Any]],
        *,
        custom_transaction_costs_bps: float | None = None,
    ) -> FirstPassageOutcomeRecord:
        """Trace decision against subsequent chronological bars and generate outcome record."""
        dec_id = decision.decision_id
        symbol = decision.symbol
        direction = decision.direction
        entry_p = decision.entry_price
        stop_p = decision.stop_loss
        target_p = decision.target_price
        date_str = decision.session_date.replace("-", "")
        out_id = f"OUT-{symbol}-{date_str}-{dec_id[-8:]}"
        costs_bps = custom_transaction_costs_bps if custom_transaction_costs_bps is not None else self.transaction_costs_bps

        with self._io_lock:
            prev_h = self._latest_outcome_chain_hash.get(decision.session_date, "GENESIS")

        # If decision is NO_TRADE or not actionable, bypass trade tracking
        if direction == "NO_TRADE" or decision.final_decision_status in ("NO_TRADE", "REJECTED", "BLOCKED"):
            return FirstPassageOutcomeRecord(
                outcome_id=out_id,
                decision_id=dec_id,
                symbol=symbol,
                direction=direction,
                entry_price=entry_p,
                stop_loss=stop_p,
                target_price=target_p,
                outcome_status=FirstPassageOutcomeStatus.NO_TRADE_BYPASSED,
                is_executed=False,
                entry_timestamp=None,
                exit_timestamp=None,
                exit_price=None,
                bars_held=0,
                time_to_target_seconds=None,
                time_to_stop_seconds=None,
                time_to_outcome_seconds=0.0,
                mfe_pct=0.0,
                mae_pct=0.0,
                gross_return_bps=0.0,
                transaction_costs_bps=0.0,
                net_return_bps=0.0,
                realized_r_multiple=0.0,
                is_dual_touch=False,
                notes=f"Bypassed: decision status is {decision.final_decision_status}.",
                prev_hash=prev_h,
                live_broker_locked=True,
            )

        if not subsequent_bars or entry_p is None or stop_p is None or target_p is None:
            return FirstPassageOutcomeRecord(
                outcome_id=out_id,
                decision_id=dec_id,
                symbol=symbol,
                direction=direction,
                entry_price=entry_p,
                stop_loss=stop_p,
                target_price=target_p,
                outcome_status=FirstPassageOutcomeStatus.PENDING,
                is_executed=False,
                entry_timestamp=None,
                exit_timestamp=None,
                exit_price=None,
                bars_held=0,
                time_to_target_seconds=None,
                time_to_stop_seconds=None,
                time_to_outcome_seconds=0.0,
                mfe_pct=0.0,
                mae_pct=0.0,
                gross_return_bps=0.0,
                transaction_costs_bps=0.0,
                net_return_bps=0.0,
                realized_r_multiple=0.0,
                is_dual_touch=False,
                notes="Pending: Awaiting forward market data bars.",
                prev_hash=prev_h,
                live_broker_locked=True,
            )

        is_long = direction == "LONG"
        risk_dist = abs(entry_p - stop_p)
        if risk_dist <= 0:
            risk_dist = entry_p * 0.005  # 50 bps fallback

        # Step 1: Detect entry fill
        entry_reached = False
        entry_idx = -1
        entry_ts = None

        for idx, bar in enumerate(subsequent_bars):
            h = float(bar.get("high", bar.get("high_price", 0.0)))
            l = float(bar.get("low", bar.get("low_price", 0.0)))
            ts = str(bar.get("timestamp", ""))

            if is_long:
                if l <= entry_p <= h or (idx == 0 and l <= entry_p):
                    entry_reached = True
                    entry_idx = idx
                    entry_ts = ts
                    break
            else:
                if l <= entry_p <= h or (idx == 0 and h >= entry_p):
                    entry_reached = True
                    entry_idx = idx
                    entry_ts = ts
                    break

        if not entry_reached:
            # Entry never touched: Must NEVER count as executed trade!
            return FirstPassageOutcomeRecord(
                outcome_id=out_id,
                decision_id=dec_id,
                symbol=symbol,
                direction=direction,
                entry_price=entry_p,
                stop_loss=stop_p,
                target_price=target_p,
                outcome_status=FirstPassageOutcomeStatus.UNFILLED,
                is_executed=False,
                entry_timestamp=None,
                exit_timestamp=None,
                exit_price=None,
                bars_held=len(subsequent_bars),
                time_to_target_seconds=None,
                time_to_stop_seconds=None,
                time_to_outcome_seconds=0.0,
                mfe_pct=0.0,
                mae_pct=0.0,
                gross_return_bps=0.0,
                transaction_costs_bps=0.0,
                net_return_bps=0.0,
                realized_r_multiple=0.0,
                is_dual_touch=False,
                notes="Unfilled: Entry level was never touched within observation window.",
                prev_hash=prev_h,
                live_broker_locked=True,
            )

        # Step 2: Track forward from entry
        mfe_points = 0.0
        mae_points = 0.0
        bars_held = 0
        status = FirstPassageOutcomeStatus.PENDING
        exit_p = None
        exit_ts = None
        is_dual_touch = False
        notes = "Position active"

        time_to_target = None
        time_to_stop = None

        for idx in range(entry_idx, len(subsequent_bars)):
            bar = subsequent_bars[idx]
            h = float(bar.get("high", bar.get("high_price", 0.0)))
            l = float(bar.get("low", bar.get("low_price", 0.0)))
            c = float(bar.get("close", bar.get("close_price", 0.0)))
            ts = str(bar.get("timestamp", ""))
            bars_held += 1

            if is_long:
                favorable = max(0.0, h - entry_p)
                adverse = max(0.0, entry_p - l)
            else:
                favorable = max(0.0, entry_p - l)
                adverse = max(0.0, h - entry_p)

            mfe_points = max(mfe_points, favorable)
            mae_points = max(mae_points, adverse)

            # Check Stop and Target
            if is_long:
                stop_hit = l <= stop_p
                target_hit = h >= target_p
            else:
                stop_hit = h >= stop_p
                target_hit = l <= target_p

            elapsed_seconds = bars_held * self.seconds_per_bar

            # Check Dual Touch Ambiguity
            if stop_hit and target_hit:
                is_dual_touch = True
                status = FirstPassageOutcomeStatus.STOP_FIRST_AMBIGUOUS
                exit_p = stop_p  # Conservative: assume SL hit first
                exit_ts = ts
                time_to_stop = elapsed_seconds
                time_to_target = elapsed_seconds
                notes = (
                    f"Ambiguous: Target (₹{target_p:.2f}) and Stop (₹{stop_p:.2f}) touched within "
                    f"bar {ts}. Conservatively accounted as STOP LOSS HIT first."
                )
                break

            if stop_hit:
                status = FirstPassageOutcomeStatus.STOP_FIRST
                exit_p = stop_p
                exit_ts = ts
                time_to_stop = elapsed_seconds
                notes = f"Stop loss hit at ₹{stop_p:.2f}."
                break

            if target_hit:
                status = FirstPassageOutcomeStatus.TARGET_FIRST
                exit_p = target_p
                exit_ts = ts
                time_to_target = elapsed_seconds
                notes = f"Target hit at ₹{target_p:.2f}."
                break

            # Horizon Expiry Check
            if bars_held >= self.max_horizon_bars or idx == len(subsequent_bars) - 1:
                status = FirstPassageOutcomeStatus.EXPIRED
                exit_p = c
                exit_ts = ts
                notes = f"Observation horizon expired after {bars_held} bars at ₹{c:.2f}."
                break

        # Calculate Financials
        mfe_pct = mfe_points / entry_p
        mae_pct = mae_points / entry_p
        time_to_outcome = bars_held * self.seconds_per_bar

        if exit_p is not None:
            if is_long:
                gross_ret = (exit_p - entry_p) / entry_p
            else:
                gross_ret = (entry_p - exit_p) / entry_p

            gross_bps = gross_ret * 10_000.0
            net_bps = gross_bps - costs_bps
            r_mult = ((exit_p - entry_p) / risk_dist) if is_long else ((entry_p - exit_p) / risk_dist)
            # Subtract transaction costs impact in R
            r_friction = (costs_bps / 10_000.0) * entry_p / risk_dist
            net_r = r_mult - r_friction
        else:
            gross_bps = 0.0
            net_bps = 0.0
            net_r = 0.0

        rec = FirstPassageOutcomeRecord(
            outcome_id=out_id,
            decision_id=dec_id,
            symbol=symbol,
            direction=direction,
            entry_price=entry_p,
            stop_loss=stop_p,
            target_price=target_p,
            outcome_status=status,
            is_executed=True,
            entry_timestamp=entry_ts,
            exit_timestamp=exit_ts,
            exit_price=exit_p,
            bars_held=bars_held,
            time_to_target_seconds=time_to_target,
            time_to_stop_seconds=time_to_stop,
            time_to_outcome_seconds=time_to_outcome,
            mfe_pct=mfe_pct,
            mae_pct=mae_pct,
            gross_return_bps=gross_bps,
            transaction_costs_bps=costs_bps,
            net_return_bps=net_bps,
            realized_r_multiple=net_r,
            is_dual_touch=is_dual_touch,
            notes=notes,
            prev_hash=prev_h,
            live_broker_locked=True,
        )

        self.append_outcome(rec, date_str=date_str)
        with self._io_lock:
            self._latest_outcome_chain_hash[decision.session_date] = rec.chain_hash

        return rec

    def append_outcome(self, record: FirstPassageOutcomeRecord, date_str: str) -> None:
        """Write-once append-only write of outcome record to session journal with fsync."""
        with self._io_lock:
            path = self.root_dir / f"prospective_outcomes_{date_str}.jsonl"
            line = json.dumps(record.to_dict(), sort_keys=True) + "\n"
            with open(path, "a", encoding="utf-8") as f:
                f.write(line)
                f.flush()
                os.fsync(f.fileno())

    def load_session_outcomes(self, session_date: str) -> list[FirstPassageOutcomeRecord]:
        """Load valid outcome records from disk for a specific session date."""
        date_str = session_date.replace("-", "")
        path = self.root_dir / f"prospective_outcomes_{date_str}.jsonl"
        if not path.exists():
            return []

        results: list[FirstPassageOutcomeRecord] = []
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                    results.append(FirstPassageOutcomeRecord(**d))
                except Exception:
                    pass
        return results
