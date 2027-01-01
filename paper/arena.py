"""Multi-Strategy Paper Arena with SQLite WAL Isolation & Restart Recovery (Step 4).

Design invariants:
- Strictly PAPER mode (zero live broker orders; preserves STOCK_BOT_LIVE_BROKER_ENABLED=false).
- Isolated Rs 20,000 sub-accounts sharing identical fills (STOP_FIRST + gap-through open),
  verified March 1, 2026 Navia costs (core/costs.py), and 15:15 IST mandatory square-off.
- Two-tier risk separation: per-slot 1.5% daily loss suspend, 10% drawdown suspend, and
  last-50-trade negative-expectancy suspend (portfolio PreTradeRMS remains 3%/6%/10% untouched).
- Strict caps: 1 active Champion ("Old Guard" default), max 3 active Challengers, 1 always-on
  Coin Toss benchmark (is_benchmark_only=True, never promotable), and 1 auto-created 28-day
  SHADOW_RETAINED slot holding the previous Champion after owner-approved replacement.
- Crash-safe SQLite WAL persistence (.stock_bot_runtime/paper_arena.db), idempotent restart
  recovery (zero duplicate trades), and gap-missed stop invalidation (gap_invalidated=True).
"""

from __future__ import annotations

from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime, time, timedelta
import json
import math
from pathlib import Path
import sqlite3
from typing import Any, Iterator, Mapping, Sequence
from uuid import uuid4
from zoneinfo import ZoneInfo

import numpy as np

from backtesting.costs import CostConfig, TransactionCostModel
from backtesting.fills import FillConfig, FillModel
from core.fills import ExitReason, IntrabarOrder, resolve_intrabar_exit
from edge_validation.fingerprint import current_git_commit
from learning.arena_promotion import (
    BENCHMARK_STRATEGY_IDS,
    ArenaPromotionPolicy,
    ManualApprovalRequiredError,
    compute_slot_r_metrics,
    evaluate_arena_promotion,
    record_arena_transition_in_champion_store,
)
from learning.lifecycle import ChampionStore
from market.data.historical.nse_calendar import NSETradingCalendar
from research.hypothesis.variant_queue import get_display_name
from trading.strategy.models import StrategyDirection

IST = ZoneInfo("Asia/Kolkata")
DEFAULT_ARENA_DB_PATH = Path(".stock_bot_runtime/paper_arena.db")
DEFAULT_ARENA_BACKUP_DIR = Path(".stock_bot_runtime/paper_arena_backups")

ENTRY_OPEN_IST = time(9, 15)
ENTRY_CUTOFF_IST = time(15, 15)
SESSION_CLOSE_IST = time(15, 30)
STALE_FEED_MINUTES = 10.0  # > 2 consecutive 5-minute candles


class MaxChallengersReachedError(RuntimeError):
    """Raised when attempting to register a 4th active Challenger slot."""


@dataclass(frozen=True, slots=True)
class PaperArenaConfig:
    initial_equity_inr: float = 20_000.0
    risk_per_trade_fraction: float = 0.005       # 0.5% risk per trade
    max_trades_per_day: int = 5
    max_open_positions: int = 3
    max_active_challengers: int = 3
    max_daily_loss_suspend_fraction: float = 0.015  # 1.5% per-strategy suspend
    max_drawdown_suspend_fraction: float = 0.10     # 10.0% per-strategy suspend
    last_n_suspend_trades: int = 50                 # last 50 valid trades < 0 expectancy suspend
    stale_feed_minutes: float = STALE_FEED_MINUTES
    entry_open_ist: time = ENTRY_OPEN_IST
    square_off_ist: time = ENTRY_CUTOFF_IST
    session_close_ist: time = SESSION_CLOSE_IST
    cost_profile: str = "navia_intraday_equity"
    slippage_tier: str = "high"
    coin_toss_seed: int = 42
    shadow_retention_days: int = 28


class PaperArena:
    """SQLite-WAL isolated multi-strategy Paper Arena coordinator."""

    def __init__(
        self,
        db_path: str | Path = DEFAULT_ARENA_DB_PATH,
        *,
        config: PaperArenaConfig | None = None,
        cost_config: CostConfig | None = None,
        fill_config: FillConfig | None = None,
        calendar: NSETradingCalendar | None = None,
        promotion_policy: ArenaPromotionPolicy | None = None,
        champion_store_path: str | Path | None = None,
        startup_ts_ist: datetime | None = None,
        run_id: str | None = None,
    ) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.champion_store_path = (
            Path(champion_store_path)
            if champion_store_path is not None
            else self.db_path.with_name(f"{self.db_path.stem}_champions.jsonl")
        )
        self.champion_store = ChampionStore(self.champion_store_path)
        self.config = config or PaperArenaConfig()
        self.cost_config = cost_config or CostConfig.for_profile(self.config.cost_profile)
        self.fill_config = fill_config or FillConfig.from_conservative_tier(
            tier=self.config.slippage_tier,
            notional_inr=self.config.initial_equity_inr,
        )
        self.cost_model = TransactionCostModel(self.cost_config)
        self.fill_model = FillModel(self.fill_config)
        self.calendar = calendar or NSETradingCalendar()
        self.promotion_policy = promotion_policy or ArenaPromotionPolicy(
            shadow_retention_days=self.config.shadow_retention_days
        )
        self.code_commit = current_git_commit()
        self.run_id = run_id or f"ARENA-{uuid4().hex[:10]}"
        self._startup_ts_ist = self._normalize_ist(startup_ts_ist) if startup_ts_ist is not None else None
        self._coin_rng = np.random.default_rng(self.config.coin_toss_seed)
        self._last_market_status = "UNKNOWN"
        self._last_data_status = "OK"

        self._init_schema()
        self._ensure_default_slots()

    @staticmethod
    def _normalize_ist(ts: datetime | str | None) -> datetime:
        if ts is None:
            return datetime.now(IST)
        if isinstance(ts, str):
            parsed = datetime.fromisoformat(ts)
        else:
            parsed = ts
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=IST)
        return parsed.astimezone(IST)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """Yield a WAL SQLite connection and guarantee commit/rollback + close (zero FD leaks)."""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS arena_slots (
                    slot_id TEXT PRIMARY KEY,
                    role TEXT NOT NULL,
                    strategy_id TEXT NOT NULL,
                    display_name TEXT NOT NULL,
                    strategy_version TEXT NOT NULL,
                    run_id TEXT NOT NULL,
                    cost_version TEXT NOT NULL,
                    code_commit TEXT NOT NULL,
                    initial_equity REAL NOT NULL,
                    cash_equity REAL NOT NULL,
                    peak_equity REAL NOT NULL,
                    day_start_equity REAL NOT NULL,
                    active_date TEXT,
                    trades_today INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL,
                    suspend_reason TEXT,
                    is_benchmark_only INTEGER NOT NULL DEFAULT 0,
                    use_ml INTEGER NOT NULL DEFAULT 0,
                    planned_rr REAL NOT NULL DEFAULT 1.5,
                    shadow_retention_until TEXT,
                    created_at_ist TEXT NOT NULL,
                    updated_at_ist TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS arena_positions (
                    position_id TEXT PRIMARY KEY,
                    slot_id TEXT NOT NULL,
                    run_id TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    direction TEXT NOT NULL,
                    quantity REAL NOT NULL,
                    entry_time TEXT NOT NULL,
                    entry_price REAL NOT NULL,
                    requested_price REAL NOT NULL,
                    stop_price REAL NOT NULL,
                    target_price REAL NOT NULL,
                    risk_per_unit REAL NOT NULL,
                    risk_inr REAL NOT NULL,
                    planned_rr REAL NOT NULL,
                    entry_fees REAL NOT NULL,
                    entry_slippage_cost REAL NOT NULL,
                    trail_atr_mult REAL,
                    eod_cutoff_minute INTEGER,
                    entry_cost_json TEXT,
                    status TEXT NOT NULL,
                    updated_at_ist TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS arena_trades (
                    trade_id TEXT PRIMARY KEY,
                    position_id TEXT NOT NULL,
                    slot_id TEXT NOT NULL,
                    run_id TEXT NOT NULL,
                    strategy_id TEXT NOT NULL,
                    strategy_version TEXT NOT NULL,
                    cost_version TEXT NOT NULL,
                    code_commit TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    direction TEXT NOT NULL,
                    trading_date TEXT NOT NULL,
                    entry_time TEXT NOT NULL,
                    exit_time TEXT NOT NULL,
                    entry_price REAL NOT NULL,
                    exit_price REAL NOT NULL,
                    quantity REAL NOT NULL,
                    gross_pnl REAL NOT NULL,
                    fees REAL NOT NULL,
                    slippage_cost REAL NOT NULL,
                    net_pnl REAL NOT NULL,
                    stop_price REAL,
                    risk_inr REAL,
                    realized_r REAL,
                    planned_rr REAL,
                    exit_reason TEXT NOT NULL,
                    gap_invalidated INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS champion_history (
                    event_id TEXT PRIMARY KEY,
                    timestamp_ist TEXT NOT NULL,
                    action TEXT NOT NULL,
                    from_slot_id TEXT,
                    from_strategy_id TEXT,
                    to_slot_id TEXT,
                    to_strategy_id TEXT,
                    approved_by TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    shadow_retention_until TEXT,
                    evaluation_json TEXT
                );

                CREATE TABLE IF NOT EXISTS system_events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp_ist TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    slot_id TEXT,
                    symbol TEXT,
                    detail TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS arena_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )

    def _log_event(
        self,
        conn: sqlite3.Connection,
        *,
        ts_ist: datetime,
        event_type: str,
        detail: str,
        severity: str = "INFO",
        slot_id: str | None = None,
        symbol: str | None = None,
    ) -> None:
        conn.execute(
            """
            INSERT INTO system_events(timestamp_ist, severity, event_type, slot_id, symbol, detail)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (ts_ist.isoformat(), severity, event_type, slot_id, symbol, detail),
        )

    def _ensure_default_slots(self) -> None:
        now_s = datetime.now(IST).isoformat()
        with self._connect() as conn:
            champ = conn.execute(
                "SELECT slot_id FROM arena_slots WHERE role = 'CHAMPION' LIMIT 1"
            ).fetchone()
            if champ is None:
                conn.execute(
                    """
                    INSERT INTO arena_slots(
                        slot_id, role, strategy_id, display_name, strategy_version, run_id,
                        cost_version, code_commit, initial_equity, cash_equity, peak_equity,
                        day_start_equity, active_date, trades_today, status, suspend_reason,
                        is_benchmark_only, use_ml, planned_rr, shadow_retention_until, created_at_ist, updated_at_ist
                    ) VALUES (?, 'CHAMPION', 'BaselineStrategy_v1.0', 'Old Guard', 'v1.0', ?, ?, ?, ?, ?, ?, ?, NULL, 0, 'ACTIVE', NULL, 0, 0, 1.5, NULL, ?, ?)
                    """,
                    (
                        "SLOT-CHAMPION-INIT",
                        self.run_id,
                        self.cost_config.config_id,
                        self.code_commit,
                        self.config.initial_equity_inr,
                        self.config.initial_equity_inr,
                        self.config.initial_equity_inr,
                        self.config.initial_equity_inr,
                        now_s,
                        now_s,
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO champion_history(
                        event_id, timestamp_ist, action, from_slot_id, from_strategy_id,
                        to_slot_id, to_strategy_id, approved_by, reason, shadow_retention_until, evaluation_json
                    ) VALUES (?, ?, 'INIT', NULL, NULL, 'SLOT-CHAMPION-INIT', 'BaselineStrategy_v1.0', 'system_init', 'Default baseline champion initialized', NULL, NULL)
                    """,
                    (f"CH-{uuid4().hex[:10]}", now_s),
                )

            coin = conn.execute(
                "SELECT slot_id FROM arena_slots WHERE role = 'COIN_TOSS' LIMIT 1"
            ).fetchone()
            if coin is None:
                conn.execute(
                    """
                    INSERT INTO arena_slots(
                        slot_id, role, strategy_id, display_name, strategy_version, run_id,
                        cost_version, code_commit, initial_equity, cash_equity, peak_equity,
                        day_start_equity, active_date, trades_today, status, suspend_reason,
                        is_benchmark_only, use_ml, planned_rr, shadow_retention_until, created_at_ist, updated_at_ist
                    ) VALUES (?, 'COIN_TOSS', 'COIN_TOSS', 'Coin Toss', 'v1.0', ?, ?, ?, ?, ?, ?, ?, NULL, 0, 'ACTIVE', NULL, 1, 0, 1.5, NULL, ?, ?)
                    """,
                    (
                        "SLOT-COIN-TOSS",
                        self.run_id,
                        self.cost_config.config_id,
                        self.code_commit,
                        self.config.initial_equity_inr,
                        self.config.initial_equity_inr,
                        self.config.initial_equity_inr,
                        self.config.initial_equity_inr,
                        now_s,
                        now_s,
                    ),
                )

    def register_challenger(
        self,
        strategy_id: str,
        *,
        slot_id: str | None = None,
        display_name: str | None = None,
        strategy_version: str = "v1.0",
        planned_rr: float = 1.5,
        use_ml: bool = False,
        is_benchmark_only: bool = False,
        now_ist: datetime | None = None,
    ) -> dict[str, Any]:
        """Register a new isolated Challenger slot (hard cap: max 3 active challengers)."""
        if use_ml:
            raise ValueError("use_ml=True is strictly forbidden in Paper Arena (Phase 5 ML parked).")
        sid_u = str(strategy_id).strip().upper()
        if is_benchmark_only or sid_u in BENCHMARK_STRATEGY_IDS:
            raise ValueError("Coin Toss / benchmark-only strategy cannot be registered as a Challenger.")

        now_val = self._normalize_ist(now_ist)
        with self._connect() as conn:
            cnt = int(
                conn.execute(
                    "SELECT COUNT(*) AS c FROM arena_slots WHERE role = 'CHALLENGER' AND status != 'ARCHIVED'"
                ).fetchone()["c"]
            )
            if cnt >= self.config.max_active_challengers:
                raise MaxChallengersReachedError(
                    f"MAX_ACTIVE_CHALLENGERS_REACHED ({cnt}/{self.config.max_active_challengers})"
                )

            sid = slot_id or f"SLOT-CH-{uuid4().hex[:8].upper()}"
            dname = display_name or get_display_name(strategy_id)
            conn.execute(
                """
                INSERT INTO arena_slots(
                    slot_id, role, strategy_id, display_name, strategy_version, run_id,
                    cost_version, code_commit, initial_equity, cash_equity, peak_equity,
                    day_start_equity, active_date, trades_today, status, suspend_reason,
                    is_benchmark_only, use_ml, planned_rr, shadow_retention_until, created_at_ist, updated_at_ist
                ) VALUES (?, 'CHALLENGER', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 0, 'ACTIVE', NULL, 0, 0, ?, NULL, ?, ?)
                """,
                (
                    sid,
                    strategy_id,
                    dname,
                    strategy_version,
                    self.run_id,
                    self.cost_config.config_id,
                    self.code_commit,
                    self.config.initial_equity_inr,
                    self.config.initial_equity_inr,
                    self.config.initial_equity_inr,
                    self.config.initial_equity_inr,
                    float(planned_rr),
                    now_val.isoformat(),
                    now_val.isoformat(),
                ),
            )
            self._log_event(
                conn,
                ts_ist=now_val,
                event_type="CHALLENGER_REGISTERED",
                slot_id=sid,
                detail=f"Registered challenger {dname} ({strategy_id} {strategy_version})",
            )
            row = conn.execute("SELECT * FROM arena_slots WHERE slot_id = ?", (sid,)).fetchone()
            return dict(row)

    def _roll_day_if_needed(self, conn: sqlite3.Connection, slot: sqlite3.Row, trading_date: str) -> sqlite3.Row:
        if slot["active_date"] == trading_date:
            return slot
        conn.execute(
            """
            UPDATE arena_slots
            SET active_date = ?, day_start_equity = cash_equity, trades_today = 0
            WHERE slot_id = ?
            """,
            (trading_date, slot["slot_id"]),
        )
        return conn.execute("SELECT * FROM arena_slots WHERE slot_id = ?", (slot["slot_id"],)).fetchone()

    def _evaluate_slot_suspend(
        self,
        conn: sqlite3.Connection,
        slot_id: str,
        ts_ist: datetime,
    ) -> None:
        slot = conn.execute("SELECT * FROM arena_slots WHERE slot_id = ?", (slot_id,)).fetchone()
        if slot is None or slot["role"] == "COIN_TOSS" or slot["status"] == "SUSPENDED":
            return

        cash = float(slot["cash_equity"])
        day_start = float(slot["day_start_equity"])
        peak = float(slot["peak_equity"])
        reason: str | None = None

        if day_start > 0.0 and (cash - day_start) <= -(day_start * self.config.max_daily_loss_suspend_fraction):
            reason = "SUSPENDED_DAILY_LOSS_1.5PCT"
        elif peak > 0.0 and ((peak - cash) / peak) >= self.config.max_drawdown_suspend_fraction:
            reason = "SUSPENDED_DRAWDOWN_10PCT"
        else:
            valid_rows = conn.execute(
                """
                SELECT position_id, SUM(net_pnl) AS epnl
                FROM arena_trades
                WHERE slot_id = ? AND gap_invalidated = 0
                GROUP BY position_id
                ORDER BY MAX(exit_time) DESC
                LIMIT ?
                """,
                (slot_id, self.config.last_n_suspend_trades),
            ).fetchall()
            if len(valid_rows) >= self.config.last_n_suspend_trades:
                avg_pnl = sum(float(r["epnl"]) for r in valid_rows) / float(len(valid_rows))
                if avg_pnl < 0.0:
                    reason = "SUSPENDED_LAST50_NEGATIVE_EXP"

        if reason is not None:
            conn.execute(
                "UPDATE arena_slots SET status = 'SUSPENDED', suspend_reason = ?, updated_at_ist = ? WHERE slot_id = ?",
                (reason, ts_ist.isoformat(), slot_id),
            )
            self._log_event(
                conn,
                ts_ist=ts_ist,
                severity="WARNING",
                event_type="SLOT_SUSPENDED",
                slot_id=slot_id,
                detail=reason,
            )

    def _close_position_record(
        self,
        conn: sqlite3.Connection,
        pos: sqlite3.Row,
        *,
        exit_ts_ist: datetime,
        raw_exit_price: float,
        exit_reason: str,
        bar_volume: float = 500_000.0,
        gap_invalidated: bool = False,
        leg_tag: str = "FULL",
    ) -> dict[str, Any] | None:
        trade_id = f"{pos['position_id']}:{leg_tag}"
        existing = conn.execute("SELECT trade_id FROM arena_trades WHERE trade_id = ?", (trade_id,)).fetchone()
        if existing is not None:
            return None

        slot = conn.execute("SELECT * FROM arena_slots WHERE slot_id = ?", (pos["slot_id"],)).fetchone()
        if slot is None:
            return None

        qty = float(pos["quantity"])
        entry_dir = StrategyDirection(str(pos["direction"]))
        exit_dir = StrategyDirection.SHORT if entry_dir is StrategyDirection.LONG else StrategyDirection.LONG
        fill = self.fill_model.fill(
            price=float(raw_exit_price),
            quantity=qty,
            direction=exit_dir,
            bar_volume=max(float(bar_volume), qty * 20.0),
            timestamp=exit_ts_ist,
        )
        if fill.rejected or fill.quantity < qty:
            bps = self.fill_config.min_bps if self.fill_config.mode == "nse_intraday" else self.fill_config.slippage_bps
            fill = FillModel(FillConfig.legacy(slippage_bps=bps)).fill(price=float(raw_exit_price), quantity=qty, direction=exit_dir)

        exit_cost = self.cost_model.calculate(price=fill.fill_price, quantity=qty, side=exit_dir)
        req_entry = float(pos["requested_price"])
        gross = (raw_exit_price - req_entry) * qty if entry_dir is StrategyDirection.LONG else (req_entry - raw_exit_price) * qty
        fees = float(pos["entry_fees"]) + float(exit_cost.total)
        slip = float(pos["entry_slippage_cost"]) + float(fill.slippage_cost)
        net_pnl = gross - fees - slip
        risk_inr = float(pos["risk_inr"])
        realized_r = (net_pnl / risk_inr) if risk_inr > 0.0 else 0.0
        trading_date = self._normalize_ist(str(pos["entry_time"])).date().isoformat()

        conn.execute(
            """
            INSERT OR IGNORE INTO arena_trades(
                trade_id, position_id, slot_id, run_id, strategy_id, strategy_version,
                cost_version, code_commit, symbol, direction, trading_date, entry_time,
                exit_time, entry_price, exit_price, quantity, gross_pnl, fees,
                slippage_cost, net_pnl, stop_price, risk_inr, realized_r, planned_rr,
                exit_reason, gap_invalidated
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                trade_id,
                pos["position_id"],
                pos["slot_id"],
                pos["run_id"],
                slot["strategy_id"],
                slot["strategy_version"],
                slot["cost_version"],
                slot["code_commit"],
                pos["symbol"],
                pos["direction"],
                trading_date,
                pos["entry_time"],
                exit_ts_ist.isoformat(),
                float(pos["entry_price"]),
                float(fill.fill_price),
                qty,
                float(gross),
                float(fees),
                float(slip),
                float(net_pnl),
                float(pos["stop_price"]),
                risk_inr,
                float(realized_r),
                float(pos["planned_rr"]),
                exit_reason,
                1 if gap_invalidated else 0,
            ),
        )
        conn.execute(
            "UPDATE arena_positions SET status = 'CLOSED', updated_at_ist = ? WHERE position_id = ?",
            (exit_ts_ist.isoformat(), pos["position_id"]),
        )
        new_cash = float(slot["cash_equity"]) + float(net_pnl)
        new_peak = max(float(slot["peak_equity"]), new_cash)
        conn.execute(
            "UPDATE arena_slots SET cash_equity = ?, peak_equity = ?, updated_at_ist = ? WHERE slot_id = ?",
            (new_cash, new_peak, exit_ts_ist.isoformat(), pos["slot_id"]),
        )
        if gap_invalidated:
            self._log_event(
                conn,
                ts_ist=exit_ts_ist,
                severity="WARNING",
                event_type="GAP_MISSED_STOP_INVALIDATED",
                slot_id=pos["slot_id"],
                symbol=pos["symbol"],
                detail=f"Closed at gap/recovery price {raw_exit_price:.2f} (stop was {pos['stop_price']:.2f}); excluded from promotion stats.",
            )
        self._evaluate_slot_suspend(conn, pos["slot_id"], exit_ts_ist)
        return {
            "trade_id": trade_id,
            "slot_id": pos["slot_id"],
            "symbol": pos["symbol"],
            "net_pnl": float(net_pnl),
            "realized_r": float(realized_r),
            "exit_reason": exit_reason,
            "gap_invalidated": bool(gap_invalidated),
        }

    def open_position(
        self,
        slot_id: str,
        *,
        symbol: str,
        direction: StrategyDirection | str,
        timestamp: datetime,
        requested_price: float,
        stop_price: float,
        target_price: float,
        bar_volume: float = 500_000.0,
        trail_atr_mult: float | None = None,
        eod_cutoff_minute: int = 15 * 60 + 15,
    ) -> dict[str, Any]:
        """Attempt to open an isolated position respecting all per-slot risk, holiday, and stale guards."""
        ts_ist = self._normalize_ist(timestamp)
        sym = str(symbol).strip().upper()
        dir_enum = direction if isinstance(direction, StrategyDirection) else StrategyDirection(str(direction).strip().upper())

        if self._startup_ts_ist is not None and ts_ist < self._startup_ts_ist:
            return {"opened": False, "reason": "MID_SESSION_PRE_STARTUP_SKIP"}

        if not self.calendar.is_trading_day(ts_ist.date()):
            self._last_market_status = "HOLIDAY_CLOSED"
            with self._connect() as conn:
                self._log_event(conn, ts_ist=ts_ist, event_type="MARKET_CLOSED_BLOCK", slot_id=slot_id, symbol=sym, detail=f"Non-trading day {ts_ist.date().isoformat()}")
            return {"opened": False, "reason": "MARKET_CLOSED_BLOCK"}

        local_t = ts_ist.timetz().replace(tzinfo=None)
        if local_t < self.config.entry_open_ist or local_t >= self.config.square_off_ist:
            self._last_market_status = "OUTSIDE_ENTRY_WINDOW"
            return {"opened": False, "reason": "MARKET_CLOSED_BLOCK"}
        self._last_market_status = "OPEN"

        with self._connect() as conn:
            paused_row = conn.execute(
                "SELECT value FROM arena_meta WHERE key = 'arena_paused'"
            ).fetchone()
            if paused_row is not None and str(paused_row["value"]) == "1":
                return {"opened": False, "reason": "ARENA_PAUSED"}

            # Stale feed check (> 10 min = > 2 5m candles on same day)
            last_raw = conn.execute(
                "SELECT value FROM arena_meta WHERE key = ?",
                (f"last_candle_ts:{sym}",),
            ).fetchone()
            if last_raw is not None:
                last_dt = self._normalize_ist(str(last_raw["value"]))
                if last_dt.date() == ts_ist.date() and (ts_ist - last_dt) > timedelta(minutes=self.config.stale_feed_minutes):
                    self._last_data_status = "STALE"
                    self._log_event(
                        conn,
                        ts_ist=ts_ist,
                        severity="WARNING",
                        event_type="DATA_STALE_BLOCK",
                        slot_id=slot_id,
                        symbol=sym,
                        detail=f"Feed gap {(ts_ist - last_dt).total_seconds() / 60.0:.1f}m > {self.config.stale_feed_minutes:.0f}m",
                    )
                    return {"opened": False, "reason": "DATA_STALE_BLOCK"}
            self._last_data_status = "OK"

            slot = conn.execute("SELECT * FROM arena_slots WHERE slot_id = ?", (slot_id,)).fetchone()
            if slot is None:
                raise KeyError(f"Unknown arena slot_id: {slot_id!r}")
            slot = self._roll_day_if_needed(conn, slot, ts_ist.date().isoformat())

            if slot["status"] != "ACTIVE":
                return {"opened": False, "reason": str(slot["suspend_reason"] or slot["status"])}

            pos_id = f"{slot_id}:{sym}:{ts_ist.isoformat()}"
            if conn.execute("SELECT position_id FROM arena_positions WHERE position_id = ?", (pos_id,)).fetchone() is not None:
                return {"opened": False, "reason": "DUPLICATE_ENTRY_BLOCKED"}

            open_rows = conn.execute(
                "SELECT symbol FROM arena_positions WHERE slot_id = ? AND status = 'OPEN'",
                (slot_id,),
            ).fetchall()
            if any(str(r["symbol"]) == sym for r in open_rows):
                return {"opened": False, "reason": "SYMBOL_ALREADY_OPEN"}
            if len(open_rows) >= self.config.max_open_positions:
                return {"opened": False, "reason": "MAX_OPEN_POSITIONS"}
            if int(slot["trades_today"]) >= self.config.max_trades_per_day:
                return {"opened": False, "reason": "MAX_TRADES_PER_DAY"}

            eq = float(slot["cash_equity"])
            px = float(requested_price)
            sp = float(stop_price)
            tp = float(target_price)
            stop_dist = (px - sp) if dir_enum is StrategyDirection.LONG else (sp - px)
            if not math.isfinite(stop_dist) or stop_dist <= 0.0:
                return {"opened": False, "reason": "INVALID_STOP_DISTANCE"}
            target_dist = (tp - px) if dir_enum is StrategyDirection.LONG else (px - tp)
            planned_rr = (target_dist / stop_dist) if target_dist > 0.0 else float(slot["planned_rr"])

            risk_budget = eq * self.config.risk_per_trade_fraction
            risk_qty = math.floor(risk_budget / stop_dist)
            cap_qty = math.floor((0.75 * eq) / px)
            qty = float(min(risk_qty, cap_qty))
            if qty < 1.0:
                # Allow 1-share floor only if single-share risk <= 2x budget and <= equity
                if px <= eq and stop_dist <= max(risk_budget * 2.0, 1e-6):
                    qty = 1.0
                else:
                    return {"opened": False, "reason": "POSITION_SIZE_ZERO"}

            fill = self.fill_model.fill(
                price=px,
                quantity=qty,
                direction=dir_enum,
                bar_volume=max(float(bar_volume), qty * 20.0),
                timestamp=ts_ist,
            )
            if fill.rejected:
                return {"opened": False, "reason": str(fill.rejection_reason or "FILL_REJECTED")}
            entry_cost = self.cost_model.calculate(price=fill.fill_price, quantity=qty, side=dir_enum)
            risk_per_unit = abs(fill.fill_price - sp)
            risk_inr = risk_per_unit * qty

            conn.execute(
                """
                INSERT OR IGNORE INTO arena_positions(
                    position_id, slot_id, run_id, symbol, direction, quantity, entry_time,
                    entry_price, requested_price, stop_price, target_price, risk_per_unit,
                    risk_inr, planned_rr, entry_fees, entry_slippage_cost, trail_atr_mult,
                    eod_cutoff_minute, entry_cost_json, status, updated_at_ist
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'OPEN', ?)
                """,
                (
                    pos_id,
                    slot_id,
                    slot["run_id"],
                    sym,
                    dir_enum.value,
                    qty,
                    ts_ist.isoformat(),
                    float(fill.fill_price),
                    px,
                    sp,
                    tp,
                    float(risk_per_unit),
                    float(risk_inr),
                    float(planned_rr),
                    float(entry_cost.total),
                    float(fill.slippage_cost),
                    trail_atr_mult,
                    int(eod_cutoff_minute),
                    json.dumps(entry_cost.to_dict(), sort_keys=True),
                    ts_ist.isoformat(),
                ),
            )
            conn.execute(
                "UPDATE arena_slots SET trades_today = trades_today + 1, updated_at_ist = ? WHERE slot_id = ?",
                (ts_ist.isoformat(), slot_id),
            )
            return {
                "opened": True,
                "position_id": pos_id,
                "symbol": sym,
                "direction": dir_enum.value,
                "quantity": qty,
                "entry_price": float(fill.fill_price),
                "risk_inr": float(risk_inr),
                "planned_rr": float(planned_rr),
            }

    def process_bar(
        self,
        *,
        symbol: str,
        timestamp: datetime,
        bar_open: float,
        bar_high: float,
        bar_low: float,
        bar_close: float,
        bar_volume: float = 500_000.0,
        signals_by_slot: Mapping[str, Mapping[str, Any]] | None = None,
        mirror_coin_toss_from: str | None = None,
    ) -> dict[str, Any]:
        """Process one completed 5m bar across all slots (exits, gaps, 15:15 square-off, entries)."""
        ts_ist = self._normalize_ist(timestamp)
        sym = str(symbol).strip().upper()
        local_t = ts_ist.timetz().replace(tzinfo=None)
        closed_events: list[dict[str, Any]] = []
        entry_events: list[dict[str, Any]] = []

        if not self.calendar.is_trading_day(ts_ist.date()):
            self._last_market_status = "HOLIDAY_CLOSED"
            with self._connect() as conn:
                self._log_event(conn, ts_ist=ts_ist, event_type="MARKET_CLOSED_BLOCK", symbol=sym, detail=f"Holiday {ts_ist.date().isoformat()}")
            return {"closed": [], "entries": [], "market_status": "HOLIDAY_CLOSED", "data_status": "BLOCKED"}

        self._last_market_status = "OPEN" if self.config.entry_open_ist <= local_t < self.config.session_close_ist else "CLOSED"

        with self._connect() as conn:
            last_row = conn.execute(
                "SELECT value FROM arena_meta WHERE key = ?",
                (f"last_candle_ts:{sym}",),
            ).fetchone()
            feed_gap = False
            if last_row is not None:
                last_dt = self._normalize_ist(str(last_row["value"]))
                if last_dt.date() == ts_ist.date() and (ts_ist - last_dt) > timedelta(minutes=self.config.stale_feed_minutes):
                    feed_gap = True
                    self._last_data_status = "STALE"
                    self._log_event(
                        conn,
                        ts_ist=ts_ist,
                        severity="WARNING",
                        event_type="FEED_GAP_DETECTED",
                        symbol=sym,
                        detail=f"Elapsed {(ts_ist - last_dt).total_seconds() / 60.0:.1f}m between candles",
                    )
                else:
                    self._last_data_status = "OK"
            else:
                self._last_data_status = "OK"

            # Manage open positions on this symbol across ALL slots
            open_pos = conn.execute(
                "SELECT * FROM arena_positions WHERE symbol = ? AND status = 'OPEN'",
                (sym,),
            ).fetchall()
            for pos in open_pos:
                exit_res = resolve_intrabar_exit(
                    direction=str(pos["direction"]),
                    bar_open=float(bar_open),
                    bar_high=float(bar_high),
                    bar_low=float(bar_low),
                    stop_price=float(pos["stop_price"]),
                    target_price=float(pos["target_price"]),
                    mode=IntrabarOrder.STOP_FIRST,
                )
                if exit_res.triggered:
                    is_gap_stop = bool(feed_gap and exit_res.reason is ExitReason.STOP_LOSS)
                    closed = self._close_position_record(
                        conn,
                        pos,
                        exit_ts_ist=ts_ist,
                        raw_exit_price=float(exit_res.exit_price),
                        exit_reason=exit_res.reason.value,
                        bar_volume=bar_volume,
                        gap_invalidated=is_gap_stop,
                    )
                    if closed is not None:
                        closed_events.append(closed)
                elif local_t >= self.config.square_off_ist:
                    closed = self._close_position_record(
                        conn,
                        pos,
                        exit_ts_ist=ts_ist,
                        raw_exit_price=float(bar_close),
                        exit_reason="EOD_1515_SQUAREOFF",
                        bar_volume=bar_volume,
                        gap_invalidated=False,
                    )
                    if closed is not None:
                        closed_events.append(closed)

            # Update last seen candle timestamp AFTER gap evaluation
            conn.execute(
                "INSERT INTO arena_meta(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (f"last_candle_ts:{sym}", ts_ist.isoformat()),
            )

        # Open entries only if not a feed gap and inside trading window
        if signals_by_slot and not feed_gap and self.config.entry_open_ist <= local_t < self.config.square_off_ist:
            for slot_id, sig in signals_by_slot.items():
                res = self.open_position(
                    slot_id,
                    symbol=sym,
                    direction=sig["direction"],
                    timestamp=ts_ist,
                    requested_price=float(sig.get("entry_price", bar_open)),
                    stop_price=float(sig["stop_price"]),
                    target_price=float(sig["target_price"]),
                    bar_volume=bar_volume,
                    trail_atr_mult=sig.get("trail_atr_mult"),
                )
                entry_events.append({"slot_id": slot_id, **res})
                if mirror_coin_toss_from == slot_id and res.get("opened"):
                    flip_dir = StrategyDirection.LONG if bool(self._coin_rng.random() < 0.5) else StrategyDirection.SHORT
                    px = float(sig.get("entry_price", bar_open))
                    stop_dist = abs(px - float(sig["stop_price"]))
                    tgt_dist = abs(float(sig["target_price"]) - px)
                    ct_stop = (px - stop_dist) if flip_dir is StrategyDirection.LONG else (px + stop_dist)
                    ct_tgt = (px + tgt_dist) if flip_dir is StrategyDirection.LONG else (px - tgt_dist)
                    ct_res = self.open_position(
                        "SLOT-COIN-TOSS",
                        symbol=sym,
                        direction=flip_dir,
                        timestamp=ts_ist,
                        requested_price=px,
                        stop_price=ct_stop,
                        target_price=ct_tgt,
                        bar_volume=bar_volume,
                    )
                    entry_events.append({"slot_id": "SLOT-COIN-TOSS", **ct_res})

        return {
            "closed": closed_events,
            "entries": entry_events,
            "market_status": self._last_market_status,
            "data_status": "STALE" if feed_gap else "OK",
        }

    def recover_on_restart(
        self,
        *,
        recovery_bars: Mapping[str, Mapping[str, float]] | None = None,
        timestamp: datetime | None = None,
    ) -> dict[str, Any]:
        """Reload open positions from SQLite WAL and invalidate any gap-missed stops."""
        ts_ist = self._normalize_ist(timestamp)
        reloaded: list[dict[str, Any]] = []
        invalidated: list[dict[str, Any]] = []

        with self._connect() as conn:
            open_rows = conn.execute("SELECT * FROM arena_positions WHERE status = 'OPEN'").fetchall()
            for pos in open_rows:
                reloaded.append(dict(pos))
                sym = str(pos["symbol"])
                if recovery_bars and sym in recovery_bars:
                    rb = recovery_bars[sym]
                    b_open = float(rb["open"])
                    b_high = float(rb.get("high", b_open))
                    b_low = float(rb.get("low", b_open))
                    exit_res = resolve_intrabar_exit(
                        direction=str(pos["direction"]),
                        bar_open=b_open,
                        bar_high=b_high,
                        bar_low=b_low,
                        stop_price=float(pos["stop_price"]),
                        target_price=float(pos["target_price"]),
                        mode=IntrabarOrder.STOP_FIRST,
                    )
                    if exit_res.triggered and exit_res.reason is ExitReason.STOP_LOSS:
                        closed = self._close_position_record(
                            conn,
                            pos,
                            exit_ts_ist=ts_ist,
                            raw_exit_price=float(b_open if exit_res.gapped_through else exit_res.exit_price),
                            exit_reason="GAP_MISSED_STOP_INVALIDATED",
                            gap_invalidated=True,
                        )
                        if closed is not None:
                            invalidated.append(closed)

            self._log_event(
                conn,
                ts_ist=ts_ist,
                event_type="RESTART_RECOVERY",
                detail=f"Reloaded {len(reloaded)} open position(s); invalidated {len(invalidated)} gap-missed stop(s).",
            )
        return {
            "reloaded_open_positions": len(reloaded),
            "invalidated_gap_stops": invalidated,
        }

    def backup_arena_db(self, backup_dir: str | Path = DEFAULT_ARENA_BACKUP_DIR, *, backup_date: str | None = None) -> Path:
        """Create a consistent daily SQLite online backup."""
        bdir = Path(backup_dir)
        bdir.mkdir(parents=True, exist_ok=True)
        tag = backup_date or datetime.now(IST).date().isoformat()
        target = bdir / f"paper_arena_{tag}.db"
        with self._connect() as src, closing(sqlite3.connect(target)) as dst:
            src.backup(dst)
            dst.commit()
        return target

    def _slot_trades(self, conn: sqlite3.Connection, slot_id: str) -> list[dict[str, Any]]:
        rows = conn.execute(
            "SELECT * FROM arena_trades WHERE slot_id = ? ORDER BY exit_time ASC, trade_id ASC",
            (slot_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def _evaluate_slot_vs_champion(self, conn: sqlite3.Connection, slot: sqlite3.Row) -> dict[str, Any]:
        champ = conn.execute("SELECT * FROM arena_slots WHERE role = 'CHAMPION' LIMIT 1").fetchone()
        coin = conn.execute("SELECT * FROM arena_slots WHERE role = 'COIN_TOSS' LIMIT 1").fetchone()
        if champ is None:
            raise RuntimeError("No active CHAMPION slot in Paper Arena")

        champ_trades = self._slot_trades(conn, str(champ["slot_id"]))
        coin_trades = self._slot_trades(conn, str(coin["slot_id"])) if coin is not None else []
        slot_trades = self._slot_trades(conn, str(slot["slot_id"]))
        return evaluate_arena_promotion(
            champ_trades,
            slot_trades,
            coin_trades,
            challenger_id=str(slot["strategy_id"]),
            is_benchmark_only=bool(slot["is_benchmark_only"]),
            starting_equity=float(slot["initial_equity"]),
            policy=self.promotion_policy,
        ).to_dict()

    def approve_replacement(
        self,
        challenger_slot_id: str,
        *,
        approved_by: str | None = None,
        auto_promote: bool = False,
        now_ist: datetime | None = None,
    ) -> dict[str, Any]:
        """Explicit owner approval promoting an eligible Challenger and retaining old Champion 28 days."""
        if auto_promote or not str(approved_by or "").strip():
            raise ManualApprovalRequiredError(
                "Champion never replaces automatically; explicit owner approval (approved_by) is required."
            )
        ts_ist = self._normalize_ist(now_ist)
        with self._connect() as conn:
            chall = conn.execute("SELECT * FROM arena_slots WHERE slot_id = ?", (challenger_slot_id,)).fetchone()
            if chall is None:
                raise KeyError(f"Unknown challenger slot_id: {challenger_slot_id!r}")
            if bool(chall["is_benchmark_only"]) or str(chall["strategy_id"]).upper() in BENCHMARK_STRATEGY_IDS:
                raise ValueError("BENCHMARK_NEVER_PROMOTED: Coin Toss cannot become Champion.")
            if str(chall["role"]) != "CHALLENGER":
                raise ValueError(f"Slot {challenger_slot_id!r} has role {chall['role']!r}, expected 'CHALLENGER'.")

            ev = self._evaluate_slot_vs_champion(conn, chall)
            if not ev["eligible"]:
                raise ValueError(f"Challenger {challenger_slot_id!r} is NOT eligible for promotion: {ev['reason']}")

            champ = conn.execute("SELECT * FROM arena_slots WHERE role = 'CHAMPION' LIMIT 1").fetchone()
            if champ is None:
                raise RuntimeError("No active CHAMPION slot found")

            # Archive any previous expired/existing SHADOW_RETAINED slot
            conn.execute(
                "UPDATE arena_slots SET role = 'ARCHIVED', status = 'ARCHIVED', updated_at_ist = ? WHERE role = 'SHADOW_RETAINED'",
                (ts_ist.isoformat(),),
            )
            ret_until = (ts_ist + timedelta(days=self.config.shadow_retention_days)).isoformat()
            conn.execute(
                """
                UPDATE arena_slots
                SET role = 'SHADOW_RETAINED', shadow_retention_until = ?, updated_at_ist = ?
                WHERE slot_id = ?
                """,
                (ret_until, ts_ist.isoformat(), champ["slot_id"]),
            )
            conn.execute(
                """
                UPDATE arena_slots
                SET role = 'CHAMPION', shadow_retention_until = NULL, updated_at_ist = ?
                WHERE slot_id = ?
                """,
                (ts_ist.isoformat(), chall["slot_id"]),
            )
            event_id = f"CH-{uuid4().hex[:10]}"
            conn.execute(
                """
                INSERT INTO champion_history(
                    event_id, timestamp_ist, action, from_slot_id, from_strategy_id,
                    to_slot_id, to_strategy_id, approved_by, reason, shadow_retention_until, evaluation_json
                ) VALUES (?, ?, 'PROMOTE', ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    ts_ist.isoformat(),
                    champ["slot_id"],
                    champ["strategy_id"],
                    chall["slot_id"],
                    chall["strategy_id"],
                    str(approved_by).strip(),
                    ev["reason"],
                    ret_until,
                    json.dumps(ev, sort_keys=True),
                ),
            )
            store_meta = record_arena_transition_in_champion_store(
                self.champion_store,
                from_version=f"{champ['strategy_id']}:{champ['strategy_version']}:{champ['slot_id']}",
                to_version=f"{chall['strategy_id']}:{chall['strategy_version']}:{chall['slot_id']}",
                approved_by=str(approved_by).strip(),
                reason=ev["reason"],
                experiment_id=event_id,
                activated_at_iso=ts_ist.isoformat(),
                evidence_payload=ev,
            )
            self._log_event(
                conn,
                ts_ist=ts_ist,
                event_type="CHAMPION_REPLACED",
                slot_id=chall["slot_id"],
                detail=f"{approved_by} promoted {chall['display_name']} replacing {champ['display_name']} (shadow retained until {ret_until[:10]})",
            )
        return {
            "status": "PROMOTED",
            "new_champion_slot_id": challenger_slot_id,
            "shadow_retained_slot_id": str(champ["slot_id"]),
            "shadow_retention_until": ret_until,
            "champion_store_path": str(self.champion_store_path),
            **store_meta,
            "evaluation": ev,
        }

    def rollback_champion(
        self,
        *,
        approved_by: str | None = None,
        auto_promote: bool = False,
        reason: str = "OWNER_ROLLBACK",
        now_ist: datetime | None = None,
    ) -> dict[str, Any]:
        """Restore the 28-day retained previous Champion back to CHAMPION with owner approval."""
        if auto_promote or not str(approved_by or "").strip():
            raise ManualApprovalRequiredError("Rollback requires explicit owner approval (approved_by).")
        ts_ist = self._normalize_ist(now_ist)
        with self._connect() as conn:
            champ = conn.execute("SELECT * FROM arena_slots WHERE role = 'CHAMPION' LIMIT 1").fetchone()
            retained = conn.execute("SELECT * FROM arena_slots WHERE role = 'SHADOW_RETAINED' LIMIT 1").fetchone()
            if champ is None or retained is None:
                raise ValueError("No SHADOW_RETAINED previous champion available for rollback.")

            conn.execute(
                "UPDATE arena_slots SET role = 'CHALLENGER', updated_at_ist = ? WHERE slot_id = ?",
                (ts_ist.isoformat(), champ["slot_id"]),
            )
            conn.execute(
                "UPDATE arena_slots SET role = 'CHAMPION', shadow_retention_until = NULL, updated_at_ist = ? WHERE slot_id = ?",
                (ts_ist.isoformat(), retained["slot_id"]),
            )
            event_id = f"CH-{uuid4().hex[:10]}"
            conn.execute(
                """
                INSERT INTO champion_history(
                    event_id, timestamp_ist, action, from_slot_id, from_strategy_id,
                    to_slot_id, to_strategy_id, approved_by, reason, shadow_retention_until, evaluation_json
                ) VALUES (?, ?, 'ROLLBACK', ?, ?, ?, ?, ?, ?, NULL, NULL)
                """,
                (
                    event_id,
                    ts_ist.isoformat(),
                    champ["slot_id"],
                    champ["strategy_id"],
                    retained["slot_id"],
                    retained["strategy_id"],
                    str(approved_by).strip(),
                    str(reason),
                ),
            )
            store_meta = record_arena_transition_in_champion_store(
                self.champion_store,
                from_version=f"{champ['strategy_id']}:{champ['strategy_version']}:{champ['slot_id']}",
                to_version=f"{retained['strategy_id']}:{retained['strategy_version']}:{retained['slot_id']}",
                approved_by=str(approved_by).strip(),
                reason=str(reason),
                experiment_id=event_id,
                activated_at_iso=ts_ist.isoformat(),
                evidence_payload={"action": "ROLLBACK", "reason": str(reason), "from": str(champ["slot_id"]), "to": str(retained["slot_id"])},
                rollback_of=f"{champ['strategy_id']}:{champ['strategy_version']}:{champ['slot_id']}",
            )
            self._log_event(
                conn,
                ts_ist=ts_ist,
                severity="WARNING",
                event_type="CHAMPION_ROLLED_BACK",
                slot_id=retained["slot_id"],
                detail=f"{approved_by} rolled back from {champ['display_name']} to {retained['display_name']}: {reason}",
            )
        return {
            "status": "ROLLED_BACK",
            "restored_champion_slot_id": str(retained["slot_id"]),
            "demoted_slot_id": str(champ["slot_id"]),
            "champion_store_path": str(self.champion_store_path),
            **store_meta,
            "reason": str(reason),
        }

    def is_paused(self) -> bool:
        """Return whether new Paper Arena entry admission is manually paused."""
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM arena_meta WHERE key = 'arena_paused'").fetchone()
            return bool(row is not None and str(row["value"]) == "1")

    def set_paused(self, paused: bool, *, now_ist: datetime | None = None, actor: str = "owner") -> dict[str, Any]:
        """Persist manual pause/resume flag for Paper Arena entry admission."""
        ts_ist = self._normalize_ist(now_ist)
        val = "1" if paused else "0"
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO arena_meta(key, value) VALUES ('arena_paused', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (val,),
            )
            self._log_event(
                conn,
                ts_ist=ts_ist,
                severity="WARNING" if paused else "INFO",
                event_type="ARENA_PAUSED" if paused else "ARENA_RESUMED",
                detail=f"Paper Arena entry admission {'paused' if paused else 'resumed'} by {actor}",
            )
        return {"arena_paused": bool(paused), "updated_at_ist": ts_ist.isoformat()}

    def get_slot_trades(self, slot_id: str | None = None, *, limit: int = 100) -> list[dict[str, Any]]:
        """Return recent trades directly from arena_trades (1:1 SQLite match)."""
        lim = max(1, min(int(limit), 1000))
        with self._connect() as conn:
            if slot_id:
                rows = conn.execute(
                    "SELECT * FROM arena_trades WHERE slot_id = ? ORDER BY exit_time DESC, trade_id DESC LIMIT ?",
                    (str(slot_id), lim),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM arena_trades ORDER BY exit_time DESC, trade_id DESC LIMIT ?",
                    (lim,),
                ).fetchall()
        return [dict(r) for r in rows]

    def get_system_events(self, *, limit: int = 100) -> list[dict[str, Any]]:
        """Return recent Paper Arena system_events ordered newest first."""
        lim = max(1, min(int(limit), 500))
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT event_id, timestamp_ist, severity, event_type, slot_id, symbol, detail FROM system_events ORDER BY event_id DESC LIMIT ?",
                (lim,),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_slot_drilldown(self, slot_id: str, *, limit: int = 200) -> dict[str, Any]:
        """Return full click-to-inspect drilldown payload for one Arena slot."""
        with self._connect() as conn:
            slot_r = conn.execute("SELECT * FROM arena_slots WHERE slot_id = ?", (str(slot_id),)).fetchone()
            if slot_r is None:
                raise KeyError(f"Unknown arena slot_id: {slot_id!r}")
            trades_asc = self._slot_trades(conn, str(slot_id))
            ev_dict = (
                self._evaluate_slot_vs_champion(conn, slot_r)
                if str(slot_r["role"]) == "CHALLENGER"
                else None
            )

        starting_eq = float(slot_r["initial_equity"])
        m = compute_slot_r_metrics(trades_asc, starting_equity=starting_eq, default_planned_rr=float(slot_r["planned_rr"]))

        eq_inr = starting_eq
        cum_r = 0.0
        gross_sum = 0.0
        fees_sum = 0.0
        slip_sum = 0.0
        net_sum = 0.0
        equity_curve: list[dict[str, Any]] = []
        for t in trades_asc:
            gross_sum += float(t.get("gross_pnl") or 0.0)
            fees_sum += float(t.get("fees") or 0.0)
            slip_sum += float(t.get("slippage_cost") or 0.0)
            net_v = float(t.get("net_pnl") or 0.0)
            net_sum += net_v
            if bool(t.get("gap_invalidated", 0)):
                continue
            r_v = float(t.get("realized_r") or 0.0)
            cum_r += r_v
            eq_inr += net_v
            equity_curve.append(
                {
                    "trade_id": str(t["trade_id"]),
                    "trading_date": str(t["trading_date"]),
                    "exit_time": str(t["exit_time"]),
                    "symbol": str(t["symbol"]),
                    "trade_r": round(r_v, 4),
                    "cum_r": round(cum_r, 4),
                    "net_pnl_inr": round(net_v, 2),
                    "equity_inr": round(eq_inr, 2),
                }
            )

        trades_desc = list(reversed(trades_asc))[: max(1, min(int(limit), 1000))]
        return {
            "slot": {
                "slot_id": str(slot_r["slot_id"]),
                "role": str(slot_r["role"]),
                "strategy_id": str(slot_r["strategy_id"]),
                "display_name": str(slot_r["display_name"]),
                "strategy_version": str(slot_r["strategy_version"]),
                "status": str(slot_r["status"]),
                "suspend_reason": slot_r["suspend_reason"],
                "initial_equity_inr": starting_eq,
                "cash_equity_inr": round(float(slot_r["cash_equity"]), 2),
                "is_benchmark_only": bool(slot_r["is_benchmark_only"]),
                "use_ml": bool(slot_r["use_ml"]),
                "shadow_retention_until": slot_r["shadow_retention_until"],
            },
            "metrics": {
                "trades_completed": m.valid_trades,
                "gap_invalidated_count": m.gap_invalidated_count,
                "active_days": m.active_days,
                "weeks_completed": m.weeks_completed,
                "win_rate_pct": round(m.win_rate * 100.0, 2),
                "planned_rr": m.planned_rr,
                "realized_avg_win_r": m.realized_avg_win_r,
                "realized_avg_loss_r": m.realized_avg_loss_r,
                "expectancy_r": m.expectancy_r,
                "profit_factor": m.profit_factor,
                "net_pnl_inr": m.net_pnl_inr,
                "drawdown_pct": m.max_drawdown_pct,
                "cumulative_r": round(sum(m.daily_r_map.values()), 4),
            },
            "cost_breakdown": {
                "gross_pnl_inr": round(gross_sum, 2),
                "fees_inr": round(fees_sum, 2),
                "slippage_inr": round(slip_sum, 2),
                "net_pnl_inr": round(net_sum, 2),
                "cost_profile": self.config.cost_profile,
                "cost_version": self.cost_config.config_id,
            },
            "equity_curve": equity_curve,
            "trades": trades_desc,
            "evaluation": ev_dict,
        }

    def get_arena_snapshot(self, *, now_ist: datetime | None = None) -> dict[str, Any]:
        """Return complete 10-second UI read model covering all Arena slots and health."""
        ts_ist = self._normalize_ist(now_ist)
        today_iso = ts_ist.date().isoformat()
        with self._connect() as conn:
            paused_row = conn.execute("SELECT value FROM arena_meta WHERE key = 'arena_paused'").fetchone()
            arena_paused = bool(paused_row is not None and str(paused_row["value"]) == "1")
            last_candle_row = conn.execute(
                "SELECT MAX(value) AS ts FROM arena_meta WHERE key LIKE 'last_candle_ts:%'"
            ).fetchone()
            last_candle_ts = str(last_candle_row["ts"]) if (last_candle_row and last_candle_row["ts"]) else None

            slots = conn.execute(
                "SELECT * FROM arena_slots WHERE status != 'ARCHIVED' ORDER BY created_at_ist ASC"
            ).fetchall()
            champ_row = next((s for s in slots if s["role"] == "CHAMPION"), None)
            coin_row = next((s for s in slots if s["role"] == "COIN_TOSS"), None)
            shadow_row = next((s for s in slots if s["role"] == "SHADOW_RETAINED"), None)
            chall_rows = [s for s in slots if s["role"] == "CHALLENGER"]

            champ_trades = self._slot_trades(conn, str(champ_row["slot_id"])) if champ_row is not None else []
            coin_trades = self._slot_trades(conn, str(coin_row["slot_id"])) if coin_row is not None else []

            def _fmt_slot(slot_r: sqlite3.Row, trades: list[dict[str, Any]], *, eval_vs_champ: bool) -> dict[str, Any]:
                m = compute_slot_r_metrics(trades, starting_equity=float(slot_r["initial_equity"]), default_planned_rr=float(slot_r["planned_rr"]))
                ev_dict: dict[str, Any] | None = None
                if eval_vs_champ and champ_row is not None:
                    ev_dict = evaluate_arena_promotion(
                        champ_trades,
                        trades,
                        coin_trades,
                        challenger_id=str(slot_r["strategy_id"]),
                        is_benchmark_only=bool(slot_r["is_benchmark_only"]),
                        starting_equity=float(slot_r["initial_equity"]),
                        policy=self.promotion_policy,
                    ).to_dict()
                badge = (
                    "SUSPENDED"
                    if slot_r["status"] == "SUSPENDED"
                    else (ev_dict["status_badge"] if ev_dict is not None else ("CHAMPION" if slot_r["role"] == "CHAMPION" else str(slot_r["role"])))
                )
                return {
                    "slot_id": str(slot_r["slot_id"]),
                    "role": str(slot_r["role"]),
                    "strategy_id": str(slot_r["strategy_id"]),
                    "display_name": str(slot_r["display_name"]),
                    "strategy_version": str(slot_r["strategy_version"]),
                    "status": str(slot_r["status"]),
                    "suspend_reason": slot_r["suspend_reason"],
                    "initial_equity_inr": float(slot_r["initial_equity"]),
                    "cash_equity_inr": round(float(slot_r["cash_equity"]), 2),
                    "is_benchmark_only": bool(slot_r["is_benchmark_only"]),
                    "use_ml": bool(slot_r["use_ml"]),
                    "shadow_retention_until": slot_r["shadow_retention_until"],
                    "planned_rr": m.planned_rr,
                    "realized_avg_win_r": m.realized_avg_win_r,
                    "realized_avg_loss_r": m.realized_avg_loss_r,
                    "expectancy_r": m.expectancy_r,
                    "win_rate_pct": round(m.win_rate * 100.0, 2),
                    "today_realized_r": round(float(m.daily_r_map.get(today_iso, 0.0)), 4),
                    "cumulative_r": round(float(sum(m.daily_r_map.values())), 4),
                    "profit_factor": m.profit_factor,
                    "net_pnl_inr": m.net_pnl_inr,
                    "drawdown_pct": m.max_drawdown_pct,
                    "weeks_completed": (ev_dict["weeks_completed"] if ev_dict is not None else m.weeks_completed),
                    "trades_completed": (ev_dict["valid_trades"] if ev_dict is not None else m.valid_trades),
                    "gap_invalidated_count": m.gap_invalidated_count,
                    "bootstrap_win_prob": (ev_dict["bootstrap_win_prob"] if ev_dict is not None else None),
                    "four_week_preview": (
                        bool(ev_dict["read_only_4w_preview"])
                        if ev_dict is not None
                        else (m.active_days >= self.promotion_policy.early_progress_min_days)
                    ),
                    "status_badge": badge,
                    "reason": (slot_r["suspend_reason"] or (ev_dict["reason"] if ev_dict is not None else "Active")),
                    "evaluation": ev_dict,
                }

            events = [
                dict(e)
                for e in conn.execute(
                    "SELECT event_id, timestamp_ist, severity, event_type, slot_id, symbol, detail FROM system_events ORDER BY event_id DESC LIMIT 20"
                ).fetchall()
            ]
            history = [
                dict(h)
                for h in conn.execute(
                    "SELECT event_id, timestamp_ist, action, from_strategy_id, to_strategy_id, approved_by, reason, shadow_retention_until FROM champion_history ORDER BY rowid DESC LIMIT 20"
                ).fetchall()
            ]

            champ_snap = _fmt_slot(champ_row, champ_trades, eval_vs_champ=False) if champ_row is not None else None
            coin_snap = _fmt_slot(coin_row, coin_trades, eval_vs_champ=False) if coin_row is not None else None
            shadow_snap = (
                _fmt_slot(shadow_row, self._slot_trades(conn, str(shadow_row["slot_id"])), eval_vs_champ=False)
                if shadow_row is not None
                else None
            )
            chall_snaps = [
                _fmt_slot(c, self._slot_trades(conn, str(c["slot_id"])), eval_vs_champ=True)
                for c in chall_rows
            ]

            return {
                "server_time_ist": ts_ist.isoformat(),
                "arena_paused": arena_paused,
                "last_candle_ts_ist": last_candle_ts,
                "market_status": self._last_market_status,
                "data_status": self._last_data_status,
                "paper_only": True,
                "use_ml": False,
                "max_active_challengers": self.config.max_active_challengers,
                "champion": champ_snap,
                "challengers": chall_snaps,
                "coin_toss": coin_snap,
                "shadow_retained": shadow_snap,
                "champion_history": history,
                "system_events": events,
            }
