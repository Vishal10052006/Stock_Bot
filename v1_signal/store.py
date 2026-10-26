"""Persistent storage for ConfirmedSetup lifecycles in STOCK_BOT V1.

Thread-safe, append-only persistent storage that records confirmed setup records,
transitions, and revisions without modifying past records or enabling broker orders.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import threading
from typing import Mapping, Sequence

import pandas as pd

from v1_signal.contracts import (
    ConfirmedSetup,
    V1SetupStatus,
    validate_setup_transition,
)


class SetupStore:
    """Thread-safe append-only persistent storage for confirmed setup lifecycles."""

    def __init__(
        self,
        path: str | Path = ".stock_bot_runtime/setups/confirmed_setups.jsonl",
    ) -> None:
        self.path = Path(path)
        self._lock = threading.RLock()

    def append(self, setup: ConfirmedSetup) -> bool:
        """Append setup to storage idempotently. Returns True if written, False if already present."""
        if not isinstance(setup, ConfirmedSetup):
            raise TypeError("setup must be a ConfirmedSetup")
        with self._lock:
            all_setups = self.read_all()
            # Idempotency check: exact same setup_id, version, status, and fingerprint
            for existing in all_setups:
                if (
                    existing.setup_id == setup.setup_id
                    and existing.version == setup.version
                    and existing.status == setup.status
                    and existing.fingerprint == setup.fingerprint
                ):
                    return False  # Already written, idempotent return

            # Lineage checks: monotonic revisions and legal lifecycle transitions
            lineage = [s for s in all_setups if s.setup_id == setup.setup_id]
            if lineage:
                latest = lineage[-1]
                if setup.version < latest.version:
                    raise ValueError(
                        f"Non-monotonic revision: incoming version {setup.version} < latest version {latest.version}"
                    )
                if setup.version == latest.version and setup.status != latest.status:
                    validate_setup_transition(latest.status, setup.status)

            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(setup.as_dict(), sort_keys=True, separators=(",", ":")))
                handle.write("\n")
            return True

    def save_confirmed_setup(self, setup: ConfirmedSetup) -> ConfirmedSetup:
        """Persist a confirmed setup and return it. Raises on failure."""
        self.append(setup)
        return setup

    def read_all(self) -> tuple[ConfirmedSetup, ...]:
        """Read all confirmed setup records from disk."""
        if not self.path.exists():
            return ()
        results: list[ConfirmedSetup] = []
        with self._lock:
            with self.path.open("r", encoding="utf-8") as handle:
                for line_no, line in enumerate(handle, start=1):
                    if not line.strip():
                        continue
                    try:
                        data = json.loads(line)
                        results.append(ConfirmedSetup.from_dict(data))
                    except Exception as exc:
                        raise ValueError(
                            f"Malformed setup record at line {line_no} in {self.path}"
                        ) from exc
        return tuple(results)

    def get_setup_lineage(self, setup_id: str) -> tuple[ConfirmedSetup, ...]:
        """Return all historical records for a setup_id in chronological order."""
        return tuple(s for s in self.read_all() if s.setup_id == setup_id)

    def get_setup(self, setup_id: str) -> ConfirmedSetup | None:
        """Return the latest setup record for setup_id, or None if not found."""
        lineage = self.get_setup_lineage(setup_id)
        return lineage[-1] if lineage else None

    def get_latest_setup(self, symbol: str) -> ConfirmedSetup | None:
        """Return the most recently written setup record for symbol."""
        sym = symbol.strip().upper()
        matching = [s for s in self.read_all() if s.symbol == sym]
        return matching[-1] if matching else None

    def get_active_setup(
        self,
        symbol: str,
        *,
        as_of: pd.Timestamp | datetime | None = None,
    ) -> ConfirmedSetup | None:
        """Return currently actionable setup for symbol, handling expiry automatically."""
        latest = self.get_latest_setup(symbol)
        if latest is None:
            return None
        if latest.status not in (
            V1SetupStatus.CONFIRMED,
            V1SetupStatus.WAITING_TRIGGER,
            V1SetupStatus.TRIGGERED,
        ):
            return None
        check_time = pd.Timestamp(as_of) if as_of is not None else pd.Timestamp.now(tz="UTC")
        if check_time.tzinfo is None:
            check_time = check_time.tz_localize("UTC")
        if check_time > latest.valid_until:
            # Expire setup on the fly and persist transition
            expired = latest.transition_to(
                V1SetupStatus.EXPIRED,
                timestamp=check_time,
                reason="Validity deadline passed",
            )
            self.append(expired)
            return None
        return latest

    def get_shortlist_setups(
        self,
        symbols: Sequence[str] = (),
        *,
        as_of: pd.Timestamp | datetime | None = None,
    ) -> tuple[ConfirmedSetup, ...]:
        """Return active or latest setups for symbols in shortlist."""
        target_symbols = [s.strip().upper() for s in symbols]
        all_setups = self.read_all()
        if not all_setups:
            return ()
        check_time = pd.Timestamp(as_of) if as_of is not None else pd.Timestamp.now(tz="UTC")
        if check_time.tzinfo is None:
            check_time = check_time.tz_localize("UTC")

        # Map to latest setup by setup_id, then sort by decision_timestamp desc
        latest_by_id: dict[str, ConfirmedSetup] = {}
        for s in all_setups:
            if not target_symbols or s.symbol in target_symbols:
                latest_by_id[s.setup_id] = s

        results: list[ConfirmedSetup] = []
        for s_id, s in latest_by_id.items():
            if s.status in (V1SetupStatus.CONFIRMED, V1SetupStatus.WAITING_TRIGGER, V1SetupStatus.TRIGGERED):
                if check_time > s.valid_until:
                    expired = s.transition_to(
                        V1SetupStatus.EXPIRED,
                        timestamp=check_time,
                        reason="Validity deadline passed",
                    )
                    self.append(expired)
                    results.append(expired)
                    continue
            results.append(s)

        # Sort by decision_timestamp descending
        results.sort(key=lambda item: item.decision_timestamp, reverse=True)
        return tuple(results)

    def transition(
        self,
        setup: ConfirmedSetup,
        new_status: V1SetupStatus,
        *,
        timestamp: pd.Timestamp | datetime | None = None,
        reason: str = "",
    ) -> ConfirmedSetup:
        """Transition setup to a new status and record in persistent store."""
        transitioned = setup.transition_to(new_status, timestamp=timestamp, reason=reason)
        self.append(transitioned)
        return transitioned

    def save(self, setup: ConfirmedSetup) -> ConfirmedSetup:
        """Alias for save_confirmed_setup."""
        return self.save_confirmed_setup(setup)

    def get(self, setup_id: str) -> ConfirmedSetup | None:
        """Return the latest record for setup_id."""
        lineage = self.get_setup_lineage(setup_id)
        return lineage[-1] if lineage else None

    def get_lineage(self, setup_id: str) -> tuple[ConfirmedSetup, ...]:
        """Alias for get_setup_lineage."""
        return self.get_setup_lineage(setup_id)

    def invalidate(
        self,
        setup_id: str,
        reason: str = "Invalidated",
        *,
        as_of: pd.Timestamp | datetime | None = None,
    ) -> ConfirmedSetup:
        """Transition latest setup record to INVALIDATED and persist."""
        latest = self.get(setup_id)
        if latest is None:
            raise KeyError(f"No setup found with ID {setup_id}")
        ts = pd.Timestamp(as_of) if as_of is not None else pd.Timestamp.now(tz="UTC")
        if ts.tzinfo is None:
            ts = ts.tz_localize("UTC")
        invalidated = latest.transition_to(V1SetupStatus.INVALIDATED, timestamp=ts, reason=reason)
        self.append(invalidated)
        return invalidated

    def expire(
        self,
        setup_id: str,
        *,
        as_of: pd.Timestamp | datetime | None = None,
    ) -> ConfirmedSetup:
        """Transition latest setup record to EXPIRED and persist."""
        latest = self.get(setup_id)
        if latest is None:
            raise KeyError(f"No setup found with ID {setup_id}")
        ts = pd.Timestamp(as_of) if as_of is not None else pd.Timestamp.now(tz="UTC")
        if ts.tzinfo is None:
            ts = ts.tz_localize("UTC")
        expired = latest.transition_to(V1SetupStatus.EXPIRED, timestamp=ts, reason="Validity window elapsed")
        self.append(expired)
        return expired

    def replace(
        self,
        setup_id: str,
        reason: str = "Replaced in daily shortlist",
        *,
        as_of: pd.Timestamp | datetime | None = None,
    ) -> ConfirmedSetup:
        """Transition latest setup record to REPLACED and persist."""
        latest = self.get(setup_id)
        if latest is None:
            raise KeyError(f"No setup found with ID {setup_id}")
        ts = pd.Timestamp(as_of) if as_of is not None else pd.Timestamp.now(tz="UTC")
        if ts.tzinfo is None:
            ts = ts.tz_localize("UTC")
        replaced = latest.transition_to(V1SetupStatus.REPLACED, timestamp=ts, reason=reason)
        self.append(replaced)
        return replaced

    def get_daily_setups(
        self,
        session_date: str | pd.Timestamp | datetime | None = None,
        *,
        as_of: pd.Timestamp | datetime | None = None,
    ) -> tuple[ConfirmedSetup, ...]:
        """Return the latest record for every setup created during the specified session date."""
        all_setups = self.read_all()
        if not all_setups:
            return ()
        check_time = pd.Timestamp(as_of) if as_of is not None else pd.Timestamp.now(tz="UTC")
        if check_time.tzinfo is None:
            check_time = check_time.tz_localize("UTC")
        ist_tz = "Asia/Kolkata"
        target_date = None
        if session_date is not None:
            if isinstance(session_date, str):
                target_date = pd.Timestamp(session_date).date()
            else:
                target_date = pd.Timestamp(session_date).astimezone(check_time.tz).date() if pd.Timestamp(session_date).tzinfo else pd.Timestamp(session_date).date()
        else:
            target_date = check_time.tz_convert(ist_tz).date()

        latest_by_id: dict[str, ConfirmedSetup] = {}
        for s in all_setups:
            s_date = pd.Timestamp(s.created_at or s.decision_timestamp).tz_convert(ist_tz).date()
            if target_date is None or s_date == target_date:
                latest_by_id[s.setup_id] = s

        results: list[ConfirmedSetup] = []
        for s_id, s in latest_by_id.items():
            if s.status in (V1SetupStatus.CONFIRMED, V1SetupStatus.WAITING_TRIGGER, V1SetupStatus.TRIGGERED):
                if check_time > s.valid_until:
                    expired = s.transition_to(
                        V1SetupStatus.EXPIRED,
                        timestamp=check_time,
                        reason="Validity deadline passed",
                    )
                    self.append(expired)
                    results.append(expired)
                    continue
            results.append(s)
        return tuple(results)


__all__ = ["SetupStore"]

