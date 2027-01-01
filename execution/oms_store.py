"""Durable SQLite WAL OMS Store & 7-State Canonical Lifecycle Helpers.

Used by `execution/engine.py` (`ExecutionEngine`) as the single authoritative
persistence layer for idempotent `client_order_id` creation, `exec_id` fill
deduplication, monotonic `cum_qty` enforcement, stale `EXCHANGE_ACK` regression
protection, and margin reservation/release.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
import math
from pathlib import Path
import sqlite3
from typing import Any


class PartialFillPolicy(str, Enum):
    SCALE_EXIT_TO_FILLED = "SCALE_EXIT_TO_FILLED"
    COMPLETE_REMAINDER = "COMPLETE_REMAINDER"
    FLATTEN_ON_TIMEOUT = "FLATTEN_ON_TIMEOUT"


class CanonicalOmsState(str, Enum):
    CREATED = "CREATED"
    PENDING_ACK = "PENDING_ACK"
    OPEN = "OPEN"
    PARTIAL_FILL = "PARTIAL_FILL"
    FILLED = "FILLED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"
    PENDING_CANCEL = "PENDING_CANCEL"
    PENDING_REPLACE = "PENDING_REPLACE"


_STATE_RANK: dict[CanonicalOmsState, int] = {
    CanonicalOmsState.CREATED: 0,
    CanonicalOmsState.PENDING_ACK: 1,
    CanonicalOmsState.OPEN: 2,
    CanonicalOmsState.PARTIAL_FILL: 3,
    CanonicalOmsState.PENDING_REPLACE: 3,
    CanonicalOmsState.PENDING_CANCEL: 4,
    CanonicalOmsState.FILLED: 5,
    CanonicalOmsState.CANCELLED: 5,
    CanonicalOmsState.REJECTED: 5,
}


@dataclass(frozen=True, slots=True)
class DurableOrderRecord:
    client_order_id: str
    symbol: str
    side: str
    quantity: float
    cum_qty: float
    avg_price: float
    status: CanonicalOmsState
    broker_order_id: str
    reserved_margin_inr: float
    egress_ip: str
    updated_at: str


class SqliteOmsStore:
    """Durable SQLite WAL store for idempotent 7-state OMS persistence."""

    def __init__(self, db_path: str | Path = ".stock_bot_runtime/oms.db") -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS oms_orders (
                    client_order_id TEXT PRIMARY KEY,
                    symbol TEXT NOT NULL,
                    side TEXT NOT NULL,
                    quantity REAL NOT NULL,
                    cum_qty REAL NOT NULL DEFAULT 0.0,
                    avg_price REAL NOT NULL DEFAULT 0.0,
                    status TEXT NOT NULL,
                    broker_order_id TEXT NOT NULL DEFAULT '',
                    reserved_margin_inr REAL NOT NULL DEFAULT 0.0,
                    egress_ip TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS oms_fills (
                    client_order_id TEXT NOT NULL,
                    exec_id TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    side TEXT NOT NULL,
                    fill_qty REAL NOT NULL,
                    fill_price REAL NOT NULL,
                    event_ts TEXT NOT NULL,
                    PRIMARY KEY (client_order_id, exec_id)
                )
                """
            )
            conn.commit()

    def create_or_get(
        self,
        *,
        client_order_id: str,
        symbol: str,
        side: str,
        quantity: float,
        reserved_margin_inr: float,
        event_ts: datetime,
        egress_ip: str = "",
    ) -> tuple[DurableOrderRecord, bool]:
        """Persist CREATED idempotently before network dispatch. Returns (record, created_new)."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT client_order_id, symbol, side, quantity, cum_qty, avg_price, status, "
                "broker_order_id, reserved_margin_inr, egress_ip, updated_at "
                "FROM oms_orders WHERE client_order_id = ?",
                (client_order_id,),
            ).fetchone()
            if row is not None:
                return self._row_to_record(row), False

            ts_iso = event_ts.isoformat()
            conn.execute(
                """
                INSERT INTO oms_orders(
                    client_order_id, symbol, side, quantity, cum_qty, avg_price,
                    status, broker_order_id, reserved_margin_inr, egress_ip, updated_at
                ) VALUES (?, ?, ?, ?, 0.0, 0.0, ?, '', ?, ?, ?)
                """,
                (
                    client_order_id,
                    symbol.strip().upper(),
                    side.strip().upper(),
                    float(quantity),
                    CanonicalOmsState.CREATED.value,
                    float(reserved_margin_inr),
                    egress_ip,
                    ts_iso,
                ),
            )
            conn.commit()
            return DurableOrderRecord(
                client_order_id=client_order_id,
                symbol=symbol.strip().upper(),
                side=side.strip().upper(),
                quantity=float(quantity),
                cum_qty=0.0,
                avg_price=0.0,
                status=CanonicalOmsState.CREATED,
                broker_order_id="",
                reserved_margin_inr=float(reserved_margin_inr),
                egress_ip=egress_ip,
                updated_at=ts_iso,
            ), True

    def get(self, client_order_id: str) -> DurableOrderRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT client_order_id, symbol, side, quantity, cum_qty, avg_price, status, "
                "broker_order_id, reserved_margin_inr, egress_ip, updated_at "
                "FROM oms_orders WHERE client_order_id = ?",
                (client_order_id,),
            ).fetchone()
            return self._row_to_record(row) if row is not None else None

    def mark_pending_ack(
        self,
        client_order_id: str,
        *,
        event_ts: datetime,
        broker_order_id: str = "",
        egress_ip: str = "",
    ) -> DurableOrderRecord:
        with self._connect() as conn:
            rec = self._must_get(conn, client_order_id)
            if _STATE_RANK[rec.status] > _STATE_RANK[CanonicalOmsState.PENDING_ACK]:
                return rec
            conn.execute(
                """
                UPDATE oms_orders
                SET status = ?, broker_order_id = COALESCE(NULLIF(?, ''), broker_order_id),
                    egress_ip = COALESCE(NULLIF(?, ''), egress_ip), updated_at = ?
                WHERE client_order_id = ?
                """,
                (CanonicalOmsState.PENDING_ACK.value, broker_order_id, egress_ip, event_ts.isoformat(), client_order_id),
            )
            conn.commit()
            return self._must_get(conn, client_order_id)

    def apply_exchange_ack(
        self,
        client_order_id: str,
        *,
        broker_order_id: str,
        event_ts: datetime,
        egress_ip: str = "",
    ) -> DurableOrderRecord:
        """Accept EXCHANGE_ACK only if state has not already progressed past OPEN."""
        with self._connect() as conn:
            rec = self._must_get(conn, client_order_id)
            # Ignore stale late EXCHANGE_ACK regressions (e.g. arrived after TRADE_FILL)
            if _STATE_RANK[rec.status] >= _STATE_RANK[CanonicalOmsState.PARTIAL_FILL] or rec.status is CanonicalOmsState.OPEN:
                if broker_order_id and not rec.broker_order_id:
                    conn.execute(
                        "UPDATE oms_orders SET broker_order_id = ?, updated_at = ? WHERE client_order_id = ?",
                        (broker_order_id, event_ts.isoformat(), client_order_id),
                    )
                    conn.commit()
                return self._must_get(conn, client_order_id)
            conn.execute(
                """
                UPDATE oms_orders
                SET status = ?, broker_order_id = ?,
                    egress_ip = COALESCE(NULLIF(?, ''), egress_ip), updated_at = ?
                WHERE client_order_id = ?
                """,
                (CanonicalOmsState.OPEN.value, broker_order_id, egress_ip, event_ts.isoformat(), client_order_id),
            )
            conn.commit()
            return self._must_get(conn, client_order_id)

    def apply_trade_fill(
        self,
        *,
        client_order_id: str,
        exec_id: str,
        fill_qty: float,
        fill_price: float,
        event_ts: datetime,
    ) -> tuple[DurableOrderRecord, bool]:
        """Apply out-of-order/in-order TRADE_FILL; deduplicate by exec_id; enforce monotonic cum_qty."""
        if not exec_id.strip():
            raise ValueError("exec_id must not be empty")
        if not math.isfinite(fill_qty) or fill_qty <= 0:
            raise ValueError(f"fill_qty must be > 0, got {fill_qty!r}")
        if not math.isfinite(fill_price) or fill_price <= 0:
            raise ValueError(f"fill_price must be > 0, got {fill_price!r}")

        with self._connect() as conn:
            rec = self._must_get(conn, client_order_id)
            dup = conn.execute(
                "SELECT 1 FROM oms_fills WHERE client_order_id = ? AND exec_id = ?",
                (client_order_id, exec_id),
            ).fetchone()
            if dup is not None:
                return rec, False

            new_cum = min(rec.quantity, rec.cum_qty + float(fill_qty))
            if new_cum < rec.cum_qty:
                return rec, False
            delta = new_cum - rec.cum_qty
            new_avg = (
                ((rec.avg_price * rec.cum_qty) + (float(fill_price) * delta)) / new_cum
                if new_cum > 0
                else rec.avg_price
            )
            new_status = (
                CanonicalOmsState.FILLED
                if new_cum + 1e-9 >= rec.quantity
                else CanonicalOmsState.PARTIAL_FILL
            )
            new_margin = 0.0 if new_status is CanonicalOmsState.FILLED else rec.reserved_margin_inr

            conn.execute(
                """
                INSERT INTO oms_fills(client_order_id, exec_id, symbol, side, fill_qty, fill_price, event_ts)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (client_order_id, exec_id, rec.symbol, rec.side, float(fill_qty), float(fill_price), event_ts.isoformat()),
            )
            conn.execute(
                """
                UPDATE oms_orders
                SET cum_qty = ?, avg_price = ?, status = ?, reserved_margin_inr = ?, updated_at = ?
                WHERE client_order_id = ?
                """,
                (new_cum, new_avg, new_status.value, new_margin, event_ts.isoformat(), client_order_id),
            )
            conn.commit()
            return self._must_get(conn, client_order_id), True

    def apply_cancel_confirm(self, client_order_id: str, *, event_ts: datetime) -> DurableOrderRecord:
        """Transition to CANCELLED and release reserved margin ONLY on explicit CANCEL_CONFIRM."""
        with self._connect() as conn:
            rec = self._must_get(conn, client_order_id)
            if rec.status is CanonicalOmsState.FILLED:
                return rec
            conn.execute(
                "UPDATE oms_orders SET status = ?, reserved_margin_inr = 0.0, updated_at = ? WHERE client_order_id = ?",
                (CanonicalOmsState.CANCELLED.value, event_ts.isoformat(), client_order_id),
            )
            conn.commit()
            return self._must_get(conn, client_order_id)

    def apply_reject(self, client_order_id: str, *, event_ts: datetime) -> DurableOrderRecord:
        with self._connect() as conn:
            rec = self._must_get(conn, client_order_id)
            if rec.status is CanonicalOmsState.FILLED:
                return rec
            conn.execute(
                "UPDATE oms_orders SET status = ?, reserved_margin_inr = 0.0, updated_at = ? WHERE client_order_id = ?",
                (CanonicalOmsState.REJECTED.value, event_ts.isoformat(), client_order_id),
            )
            conn.commit()
            return self._must_get(conn, client_order_id)

    def all_orders(self) -> list[DurableOrderRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT client_order_id, symbol, side, quantity, cum_qty, avg_price, status, "
                "broker_order_id, reserved_margin_inr, egress_ip, updated_at FROM oms_orders ORDER BY updated_at"
            ).fetchall()
            return [self._row_to_record(r) for r in rows]

    def all_fills(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT client_order_id, exec_id, symbol, side, fill_qty, fill_price, event_ts "
                "FROM oms_fills ORDER BY event_ts"
            ).fetchall()
            return [
                {
                    "client_order_id": r[0],
                    "exec_id": r[1],
                    "symbol": r[2],
                    "side": r[3],
                    "fill_qty": float(r[4]),
                    "fill_price": float(r[5]),
                    "event_ts": r[6],
                }
                for r in rows
            ]

    def net_positions(self) -> dict[str, float]:
        """Compute net signed position per symbol from deduplicated fills."""
        pos: dict[str, float] = {}
        for f in self.all_fills():
            sym = str(f["symbol"]).upper()
            sign = 1.0 if str(f["side"]).upper() == "BUY" else -1.0
            pos[sym] = pos.get(sym, 0.0) + sign * float(f["fill_qty"])
        return {k: v for k, v in pos.items() if abs(v) > 1e-9}

    @staticmethod
    def _must_get(conn: sqlite3.Connection, client_order_id: str) -> DurableOrderRecord:
        row = conn.execute(
            "SELECT client_order_id, symbol, side, quantity, cum_qty, avg_price, status, "
            "broker_order_id, reserved_margin_inr, egress_ip, updated_at "
            "FROM oms_orders WHERE client_order_id = ?",
            (client_order_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"Unknown client_order_id: {client_order_id}")
        return SqliteOmsStore._row_to_record(row)

    @staticmethod
    def _row_to_record(row: tuple[Any, ...]) -> DurableOrderRecord:
        return DurableOrderRecord(
            client_order_id=str(row[0]),
            symbol=str(row[1]),
            side=str(row[2]),
            quantity=float(row[3]),
            cum_qty=float(row[4]),
            avg_price=float(row[5]),
            status=CanonicalOmsState(str(row[6])),
            broker_order_id=str(row[7]),
            reserved_margin_inr=float(row[8]),
            egress_ip=str(row[9]),
            updated_at=str(row[10]),
        )
