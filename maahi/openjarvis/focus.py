"""Active Trade Focus Mode & Daily Sniper Cap backed by SQLite WAL."""

from __future__ import annotations

from contextlib import closing
from datetime import datetime
import os
from pathlib import Path
import sqlite3
import threading
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


def get_max_scalps_per_day(override: int | None = None) -> int:
    if override is not None:
        return max(1, int(override))
    raw = os.environ.get("MAAHI_MAX_SCALPS_PER_DAY", "2").strip()
    try:
        return max(1, int(raw))
    except ValueError:
        return 2


def _normalize_ist(dt: datetime | None) -> datetime:
    if dt is None:
        return datetime.now(IST)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=IST)
    return dt.astimezone(IST)


def _normalize_side(side: str) -> str:
    s = str(side or "").strip().upper()
    if s in {"BUY", "LONG"}:
        return "BUY"
    if s in {"SHORT", "SELL"}:
        return "SHORT"
    raise ValueError(f"Invalid scalp side {side!r}; expected BUY or SHORT")


class ScalpFocusManager:
    """Persists daily sniper cap (default 2/day) and single-symbol Focus Mode state in SQLite."""

    def __init__(
        self,
        db_path: str | Path = Path(".stock_bot_runtime/maahi_memory.db"),
        *,
        max_scalps_per_day: int | None = None,
    ) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._explicit_max_cap = max_scalps_per_day
        self._lock = threading.RLock()
        self._init_schema()

    @property
    def max_scalps_per_day(self) -> int:
        return get_max_scalps_per_day(self._explicit_max_cap)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA busy_timeout=5000")
        return conn

    def _init_schema(self) -> None:
        with self._lock, closing(self._connect()) as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sniper_daily_state (
                    session_date_ist TEXT PRIMARY KEY,
                    scalps_taken INTEGER NOT NULL DEFAULT 0,
                    updated_at_ist TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS active_scalp_trades (
                    trade_id TEXT PRIMARY KEY,
                    session_date_ist TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    side TEXT NOT NULL,
                    qty INTEGER NOT NULL DEFAULT 1,
                    entry_price REAL NOT NULL,
                    hard_sl REAL NOT NULL,
                    target_price REAL NOT NULL,
                    trailing_sl REAL NOT NULL,
                    opened_at_ist TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'ACTIVE',
                    be_alerted INTEGER NOT NULL DEFAULT 0,
                    target_alerted INTEGER NOT NULL DEFAULT 0,
                    sl_alerted INTEGER NOT NULL DEFAULT 0,
                    ofi_warned INTEGER NOT NULL DEFAULT 0,
                    time_stop_warned INTEGER NOT NULL DEFAULT 0,
                    exit_price REAL,
                    realized_pnl_bps REAL,
                    realized_pnl_inr REAL,
                    exit_reason TEXT,
                    closed_at_ist TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_active_scalp_status ON active_scalp_trades(status, opened_at_ist DESC);
                """
            )
            conn.commit()

    @staticmethod
    def _row_to_trade(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        return {
            "trade_id": str(row["trade_id"]),
            "session_date_ist": str(row["session_date_ist"]),
            "symbol": str(row["symbol"]),
            "side": str(row["side"]),
            "qty": int(row["qty"]),
            "entry_price": float(row["entry_price"]),
            "hard_sl": float(row["hard_sl"]),
            "target_price": float(row["target_price"]),
            "trailing_sl": float(row["trailing_sl"]),
            "opened_at_ist": str(row["opened_at_ist"]),
            "status": str(row["status"]),
            "be_alerted": bool(row["be_alerted"]),
            "target_alerted": bool(row["target_alerted"]),
            "sl_alerted": bool(row["sl_alerted"]),
            "ofi_warned": bool(row["ofi_warned"]),
            "time_stop_warned": bool(row["time_stop_warned"]),
            "exit_price": float(row["exit_price"]) if row["exit_price"] is not None else None,
            "realized_pnl_bps": float(row["realized_pnl_bps"]) if row["realized_pnl_bps"] is not None else None,
            "realized_pnl_inr": float(row["realized_pnl_inr"]) if row["realized_pnl_inr"] is not None else None,
            "exit_reason": row["exit_reason"],
            "closed_at_ist": row["closed_at_ist"],
        }

    def get_active_trade(self) -> dict[str, Any] | None:
        with self._lock, closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT * FROM active_scalp_trades WHERE status = 'ACTIVE' ORDER BY opened_at_ist DESC LIMIT 1"
            ).fetchone()
        return self._row_to_trade(row)

    def get_scalps_taken_today(self, now_ist: datetime | None = None) -> int:
        day_str = _normalize_ist(now_ist).date().isoformat()
        with self._lock, closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT scalps_taken FROM sniper_daily_state WHERE session_date_ist = ?",
                (day_str,),
            ).fetchone()
        return int(row["scalps_taken"]) if row is not None else 0

    def get_daily_status(self, now_ist: datetime | None = None) -> dict[str, Any]:
        now = _normalize_ist(now_ist)
        day_str = now.date().isoformat()
        taken = self.get_scalps_taken_today(now)
        cap = self.max_scalps_per_day
        active = self.get_active_trade()
        cap_reached = taken >= cap
        if active is not None:
            mode = "FOCUS_MODE"
        elif cap_reached:
            mode = "DAILY_CAP_REACHED"
        else:
            mode = "SNIPER_SCAN"
        return {
            "mode": mode,
            "session_date_ist": day_str,
            "scalps_taken_today": taken,
            "max_scalps_per_day": cap,
            "sniper_cap_reached": cap_reached,
            "active_trade": active,
        }

    def lock_active_trade(
        self,
        *,
        symbol: str,
        side: str,
        entry_price: float,
        hard_sl: float | None = None,
        target_price: float | None = None,
        qty: int = 1,
        now_ist: datetime | None = None,
    ) -> dict[str, Any]:
        now = _normalize_ist(now_ist)
        day_str = now.date().isoformat()
        sym = str(symbol or "").strip().upper()
        if not sym:
            return {"ok": False, "error": "symbol is required", "status_code": 400}
        try:
            norm_side = _normalize_side(side)
        except ValueError as exc:
            return {"ok": False, "error": str(exc), "status_code": 400}

        try:
            entry = float(entry_price)
        except (TypeError, ValueError):
            return {"ok": False, "error": "entry_price must be numeric", "status_code": 400}
        if entry <= 0:
            return {"ok": False, "error": "entry_price must be positive", "status_code": 400}

        if hard_sl is None or float(hard_sl) <= 0:
            sl_val = round(entry * (1.0 - 0.0030), 2) if norm_side == "BUY" else round(entry * (1.0 + 0.0030), 2)
        else:
            sl_val = round(float(hard_sl), 2)
        if target_price is None or float(target_price) <= 0:
            tgt_val = round(entry * (1.0 + 0.0045), 2) if norm_side == "BUY" else round(entry * (1.0 - 0.0045), 2)
        else:
            tgt_val = round(float(target_price), 2)
        qty_i = max(1, int(qty or 1))
        cap = self.max_scalps_per_day

        with self._lock, closing(self._connect()) as conn:
            existing = conn.execute(
                "SELECT * FROM active_scalp_trades WHERE status = 'ACTIVE' LIMIT 1"
            ).fetchone()
            if existing is not None:
                return {
                    "ok": False,
                    "error": f"Focus Mode is already locked on {existing['symbol']} {existing['side']}. Exit it first.",
                    "status_code": 409,
                    "active_trade": self._row_to_trade(existing),
                }

            row = conn.execute(
                "SELECT scalps_taken FROM sniper_daily_state WHERE session_date_ist = ?",
                (day_str,),
            ).fetchone()
            taken = int(row["scalps_taken"]) if row is not None else 0
            if taken >= cap:
                return {
                    "ok": False,
                    "error": f"Daily sniper cap reached ({taken}/{cap}). No more scalps today.",
                    "sniper_cap_reached": True,
                    "scalps_taken_today": taken,
                    "max_scalps_per_day": cap,
                    "status_code": 409,
                }

            trade_id = f"SCALP-{uuid4().hex[:10].upper()}"
            opened_iso = now.isoformat()
            new_taken = taken + 1
            conn.execute(
                """
                INSERT INTO active_scalp_trades(
                    trade_id, session_date_ist, symbol, side, qty,
                    entry_price, hard_sl, target_price, trailing_sl,
                    opened_at_ist, status,
                    be_alerted, target_alerted, sl_alerted, ofi_warned, time_stop_warned
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ACTIVE', 0, 0, 0, 0, 0)
                """,
                (trade_id, day_str, sym, norm_side, qty_i, round(entry, 2), sl_val, tgt_val, sl_val, opened_iso),
            )
            conn.execute(
                """
                INSERT INTO sniper_daily_state(session_date_ist, scalps_taken, updated_at_ist)
                VALUES (?, ?, ?)
                ON CONFLICT(session_date_ist) DO UPDATE SET
                    scalps_taken = excluded.scalps_taken,
                    updated_at_ist = excluded.updated_at_ist
                """,
                (day_str, new_taken, opened_iso),
            )
            conn.commit()
            saved = conn.execute("SELECT * FROM active_scalp_trades WHERE trade_id = ?", (trade_id,)).fetchone()

        return {
            "ok": True,
            "mode": "FOCUS_MODE",
            "active_trade": self._row_to_trade(saved),
            "scalps_taken_today": new_taken,
            "max_scalps_per_day": cap,
            "sniper_cap_reached": new_taken >= cap,
        }

    def move_sl_to_breakeven(self, now_ist: datetime | None = None) -> dict[str, Any]:
        _ = _normalize_ist(now_ist)
        with self._lock, closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT * FROM active_scalp_trades WHERE status = 'ACTIVE' ORDER BY opened_at_ist DESC LIMIT 1"
            ).fetchone()
            if row is None:
                return {"ok": False, "error": "No active scalp trade locked.", "status_code": 404}
            entry = float(row["entry_price"])
            conn.execute(
                "UPDATE active_scalp_trades SET trailing_sl = ?, be_alerted = 1 WHERE trade_id = ?",
                (entry, str(row["trade_id"])),
            )
            conn.commit()
            updated = conn.execute("SELECT * FROM active_scalp_trades WHERE trade_id = ?", (str(row["trade_id"]),)).fetchone()
        return {"ok": True, "active_trade": self._row_to_trade(updated)}

    def evaluate_active_trade_tick(
        self,
        *,
        live_ltp: float | None,
        live_ofi: float | None = None,
        live_vwap: float | None = None,
        now_ist: datetime | None = None,
    ) -> dict[str, Any] | None:
        now = _normalize_ist(now_ist)
        trade = self.get_active_trade()
        if trade is None:
            return None

        sym = trade["symbol"]
        side = trade["side"]
        entry = float(trade["entry_price"])
        hard_sl = float(trade["hard_sl"])
        trailing_sl = float(trade["trailing_sl"])
        target = float(trade["target_price"])
        qty = int(trade["qty"])
        eff_sl = max(hard_sl, trailing_sl) if side == "BUY" else min(hard_sl, trailing_sl)

        try:
            opened_dt = datetime.fromisoformat(trade["opened_at_ist"]).astimezone(IST)
            hold_minutes = max(0.0, (now - opened_dt).total_seconds() / 60.0)
        except Exception:
            hold_minutes = 0.0

        ltp_valid = live_ltp is not None and float(live_ltp) > 0
        ltp = round(float(live_ltp), 2) if ltp_valid else None

        if ltp is None:
            return {
                **trade,
                "effective_sl": round(eff_sl, 2),
                "live_ltp": None,
                "pnl_bps": 0.0,
                "pnl_inr": 0.0,
                "dist_to_target_bps": None,
                "dist_to_sl_bps": None,
                "hold_minutes": round(hold_minutes, 2),
                "suggested_action": "HOLD",
                "focus_spoken_alert": "",
                "alert_event_id": "",
                "repeat_urgent": False,
            }

        sign = 1.0 if side == "BUY" else -1.0
        pnl_bps = ((ltp - entry) / entry) * 10_000.0 * sign
        pnl_inr = (ltp - entry) * qty * sign
        dist_to_target_bps = ((target - ltp) / entry) * 10_000.0 * sign
        dist_to_sl_bps = ((ltp - eff_sl) / entry) * 10_000.0 * sign
        total_target_bps = max(0.0, ((target - entry) / entry) * 10_000.0 * sign)

        suggested_action = "HOLD"
        spoken = ""
        repeat_urgent = False
        new_trailing_sl = trailing_sl
        updates: dict[str, Any] = {}

        target_hit = (side == "BUY" and ltp >= target) or (side == "SHORT" and ltp <= target)
        sl_hit = (side == "BUY" and ltp <= eff_sl) or (side == "SHORT" and ltp >= eff_sl)
        be_trigger = (pnl_bps >= 20.0) or (total_target_bps > 0.0 and pnl_bps >= 0.5 * total_target_bps)
        ofi_against = (
            (side == "BUY" and live_ofi is not None and live_ofi < -50.0 and live_vwap is not None and live_vwap > 0 and ltp < live_vwap)
            or (side == "SHORT" and live_ofi is not None and live_ofi > 50.0 and live_vwap is not None and live_vwap > 0 and ltp > live_vwap)
        )
        now_hhmm = now.hour * 60 + now.minute
        time_stop = (hold_minutes >= 15.0 and pnl_bps <= 0.0) or (now_hhmm >= 15 * 60 + 10)

        if target_hit:
            suggested_action = "EXIT_TARGET_HIT"
            spoken = f"Target hit on {sym}! Book profit now."
            repeat_urgent = True
            if not trade["target_alerted"]:
                updates["target_alerted"] = 1
        elif sl_hit:
            suggested_action = "EXIT_SL_HIT"
            spoken = f"Stop loss hit on {sym}! Exit immediately."
            repeat_urgent = True
            if not trade["sl_alerted"]:
                updates["sl_alerted"] = 1
        elif be_trigger and not trade["be_alerted"]:
            suggested_action = "MOVE_SL_BREAKEVEN"
            new_trailing_sl = entry
            eff_sl = max(hard_sl, new_trailing_sl) if side == "BUY" else min(hard_sl, new_trailing_sl)
            spoken = f"Up {pnl_bps:.0f} bps on {sym}. Move stop loss to breakeven at rupees {entry:.2f}."
            updates["be_alerted"] = 1
            updates["trailing_sl"] = entry
        elif ofi_against and not trade["ofi_warned"]:
            suggested_action = "OFI_REVERSAL_WARNING"
            spoken = f"Warning: order flow turning against your {sym} {side}. Tighten stop or exit."
            updates["ofi_warned"] = 1
        elif time_stop and not trade["time_stop_warned"]:
            suggested_action = "TIME_STOP_WARNING"
            spoken = f"Time stop on {sym}. Square off position."
            updates["time_stop_warned"] = 1

        if updates:
            set_sql = ", ".join(f"{k} = ?" for k in updates)
            vals = list(updates.values()) + [trade["trade_id"]]
            with self._lock, closing(self._connect()) as conn:
                conn.execute(f"UPDATE active_scalp_trades SET {set_sql} WHERE trade_id = ?", vals)
                conn.commit()
            trade.update({k: (bool(v) if k.endswith("_alerted") or k.endswith("_warned") else v) for k, v in updates.items()})

        alert_event_id = f"{trade['trade_id']}:{suggested_action}" if spoken else ""
        return {
            **trade,
            "trailing_sl": round(float(new_trailing_sl), 2),
            "effective_sl": round(float(eff_sl), 2),
            "live_ltp": ltp,
            "pnl_bps": round(pnl_bps, 2),
            "pnl_inr": round(pnl_inr, 2),
            "dist_to_target_bps": round(dist_to_target_bps, 2),
            "dist_to_sl_bps": round(dist_to_sl_bps, 2),
            "hold_minutes": round(hold_minutes, 2),
            "suggested_action": suggested_action,
            "focus_spoken_alert": spoken,
            "alert_event_id": alert_event_id,
            "repeat_urgent": repeat_urgent,
        }

    def release_active_trade(
        self,
        *,
        exit_price: float | None = None,
        reason: str = "MANUAL_EXIT",
        now_ist: datetime | None = None,
    ) -> dict[str, Any]:
        now = _normalize_ist(now_ist)
        with self._lock, closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT * FROM active_scalp_trades WHERE status = 'ACTIVE' ORDER BY opened_at_ist DESC LIMIT 1"
            ).fetchone()
            if row is None:
                return {"ok": False, "error": "No active scalp trade to release.", "status_code": 404}
            trade = self._row_to_trade(row)
            assert trade is not None
            entry = float(trade["entry_price"])
            qty = int(trade["qty"])
            sign = 1.0 if trade["side"] == "BUY" else -1.0
            ex_px: float | None = None
            pnl_bps: float | None = None
            pnl_inr: float | None = None
            if exit_price is not None and float(exit_price) > 0:
                ex_px = round(float(exit_price), 2)
                pnl_bps = round(((ex_px - entry) / entry) * 10_000.0 * sign, 2)
                pnl_inr = round((ex_px - entry) * qty * sign, 2)

            conn.execute(
                """
                UPDATE active_scalp_trades
                SET status = 'CLOSED',
                    exit_price = ?,
                    realized_pnl_bps = ?,
                    realized_pnl_inr = ?,
                    exit_reason = ?,
                    closed_at_ist = ?
                WHERE trade_id = ?
                """,
                (ex_px, pnl_bps, pnl_inr, str(reason or "MANUAL_EXIT"), now.isoformat(), trade["trade_id"]),
            )
            conn.commit()
            closed_row = conn.execute("SELECT * FROM active_scalp_trades WHERE trade_id = ?", (trade["trade_id"],)).fetchone()

        status = self.get_daily_status(now)
        return {
            "ok": True,
            "closed_trade": self._row_to_trade(closed_row),
            "mode": status["mode"],
            "scalps_taken_today": status["scalps_taken_today"],
            "max_scalps_per_day": status["max_scalps_per_day"],
            "sniper_cap_reached": status["sniper_cap_reached"],
        }
