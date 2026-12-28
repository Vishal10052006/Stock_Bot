"""Decoupled 1-second background Execution & Risk Watchdog (Phase 6).

Runs on an independent daemon timer completely decoupled from WebSocket
``recv()`` and ``on_tick()`` callbacks so time-stops, 15:10/15:15 IST EOD
square-offs, VIX crisis flattens, WebSocket freeze detection, and broker
position reconciliation execute reliably even if the market-data feed stalls.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, time
import logging
import threading
import time as time_mod
from typing import Any, Callable
from zoneinfo import ZoneInfo

from market.data.historical.nse_calendar import NSETradingCalendar

IST = ZoneInfo("Asia/Kolkata")
logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class WatchdogConfig:
    """Timing and safety thresholds for ExecutionRiskWatchdog."""

    interval_sec: float = 1.0
    ws_stale_warn_sec: float = 30.0
    ws_stale_flatten_sec: float = 30.0
    flatten_on_ws_stale: bool = True
    ws_alert_window_start_ist: time = time(9, 16)  # 09:15 open + 60s grace
    ws_alert_window_end_ist: time = time(15, 30)
    ws_alert_startup_grace_sec: float = 60.0
    ws_stale_alert_cooldown_sec: float = 300.0
    eod_warn_ist: time = time(15, 10)
    eod_hard_flatten_ist: time = time(15, 15)
    flatten_at_1510_ist: bool = False
    reconcile_every_ticks: int = 5


@dataclass
class WatchdogStatus:
    """Mutable telemetry snapshot exported to health checks and Phase 7 UI."""

    running: bool = False
    ticks: int = 0
    last_eval_ts_ms: int = 0
    last_ws_heartbeat_ms: int = 0
    ws_stale_sec: float = 0.0
    ws_stale_alerted: bool = False
    eod_warned: bool = False
    eod_flattened: bool = False
    closed_by_watchdog: int = 0
    reconcile_runs: int = 0
    reconcile_mismatches: list[str] = field(default_factory=list)
    alerts: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "running": self.running,
            "ticks": self.ticks,
            "last_eval_ts_ms": self.last_eval_ts_ms,
            "last_ws_heartbeat_ms": self.last_ws_heartbeat_ms,
            "ws_stale_sec": round(self.ws_stale_sec, 2),
            "ws_stale_alerted": self.ws_stale_alerted,
            "eod_warned": self.eod_warned,
            "eod_flattened": self.eod_flattened,
            "closed_by_watchdog": self.closed_by_watchdog,
            "reconcile_runs": self.reconcile_runs,
            "reconcile_mismatches": list(self.reconcile_mismatches[-10:]),
            "alerts": list(self.alerts[-20:]),
        }


class ExecutionRiskWatchdog:
    """Independent 1-second supervisor for open positions, EOD square-off & WS health."""

    def __init__(
        self,
        *,
        manager: Any = None,
        executor: Any = None,
        rms: Any = None,
        config: WatchdogConfig | None = None,
        on_alert: Callable[[str], None] | None = None,
        clock_fn: Callable[[], datetime] | None = None,
        monotonic_fn: Callable[[], float] | None = None,
        calendar: NSETradingCalendar | None = None,
    ) -> None:
        self.manager = manager
        self.executor = executor if executor is not None else getattr(manager, "executor", None)
        self.rms = rms if rms is not None else getattr(self.executor, "rms", None)
        self.config = config or WatchdogConfig()
        self._on_alert = on_alert
        self._clock_fn = clock_fn or (lambda: datetime.now(IST))
        self._monotonic_fn = monotonic_fn or time_mod.monotonic
        self._boot_mono_sec: float = self._monotonic_fn()
        self._calendar = calendar or NSETradingCalendar()

        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self.status = WatchdogStatus()
        self._ws_stale_active: bool = False
        self._last_ws_stale_alert_ms: int = 0
        self._ws_stale_suppressed_count: int = 0

    def _is_ws_alert_window_open(self, dt_ist: datetime) -> bool:
        """Allow WS_FEED_STALE alerts only during regular NSE hours (09:16-15:30 IST, non-holiday) and past 60s boot grace."""
        if not self._calendar.is_trading_day(dt_ist.date()):
            return False
        t_ist = dt_ist.timetz().replace(tzinfo=None)
        if not (self.config.ws_alert_window_start_ist <= t_ist < self.config.ws_alert_window_end_ist):
            return False
        boot_elapsed = max(0.0, self._monotonic_fn() - self._boot_mono_sec)
        if boot_elapsed < self.config.ws_alert_startup_grace_sec:
            return False
        return True

    def _emit_alert(self, msg: str) -> None:
        logger.warning("WATCHDOG ALERT: %s", msg)
        with self._lock:
            if not self.status.alerts or self.status.alerts[-1] != msg:
                self.status.alerts.append(msg)
                if len(self.status.alerts) > 100:
                    self.status.alerts = self.status.alerts[-100:]
        if self._on_alert is not None:
            try:
                self._on_alert(msg)
            except Exception:
                logger.exception("Watchdog on_alert hook failed")

    def record_ws_heartbeat(self, ts_ms: int | None = None) -> None:
        incoming_ms = int(ts_ms) if ts_ms is not None else int(self._clock_fn().timestamp() * 1000)
        emit_recovery = False
        stale_sec = 0.0
        suppressed = 0
        warn_ms = int(max(0.0, self.config.ws_stale_warn_sec) * 1000.0)
        with self._lock:
            if incoming_ms > self.status.last_ws_heartbeat_ms:
                self.status.last_ws_heartbeat_ms = incoming_ms
            is_stale_timestamp = (
                ts_ms is not None
                and self.status.last_eval_ts_ms > 0
                and (self.status.last_eval_ts_ms - self.status.last_ws_heartbeat_ms) >= warn_ms
            )
            if not is_stale_timestamp:
                stale_sec = self.status.ws_stale_sec
                suppressed = self._ws_stale_suppressed_count
                if self._ws_stale_active:
                    emit_recovery = True
                self._ws_stale_active = False
                self._ws_stale_suppressed_count = 0
                self.status.ws_stale_sec = 0.0
                self.status.ws_stale_alerted = False
        if emit_recovery:
            suffix = f" (suppressed={suppressed})" if suppressed > 0 else ""
            self._emit_alert(f"WS_FEED_RECOVERED after {stale_sec:.1f}s{suffix}")

    def _flatten_all_positions(self, reason: str, now_ms: int) -> int:
        closed_count = 0
        if self.manager is not None and hasattr(self.manager, "active_trades"):
            with getattr(self.manager, "_lock", self._lock):
                open_trades = list(self.manager.active_trades.values())
            for trade in open_trades:
                try:
                    fallback_px = float(
                        getattr(trade, "live_ltp", 0.0)
                        or getattr(trade, "last_price", 0.0)
                        or trade.entry_price
                    )
                    if hasattr(self.manager, "_close_trade"):
                        with getattr(self.manager, "_lock", self._lock):
                            if trade.trade_id in self.manager.active_trades:
                                self.manager._close_trade(trade, fallback_px, reason, now_ms)
                                closed_count += 1
                except Exception as exc:
                    self._emit_alert(f"Watchdog close failed for {trade.symbol}: {exc}")
        return closed_count

    def reconcile_positions(self) -> list[str]:
        """Compare broker open positions against manager active trades and verify SL protection."""
        mismatches: list[str] = []
        broker_symbols: set[str] = set()
        if self.executor is not None and hasattr(self.executor, "get_positions"):
            try:
                for pos in self.executor.get_positions() or ():
                    qty = float(pos.get("qty", 0) or 0)
                    sym = str(pos.get("symbol", "")).strip().upper()
                    if sym and qty != 0:
                        broker_symbols.add(sym)
            except Exception as exc:
                mismatches.append(f"BROKER_RECONCILE_ERROR:{type(exc).__name__}")
                with self._lock:
                    self.status.reconcile_mismatches = mismatches
                self._emit_alert(f"Position reconciliation failed: {exc}")
                return mismatches

        local_trades: dict[str, Any] = {}
        if self.manager is not None and hasattr(self.manager, "active_trades"):
            with getattr(self.manager, "_lock", self._lock):
                for tr in self.manager.active_trades.values():
                    local_trades[tr.symbol] = tr
                    if not getattr(tr, "sl_order_id", ""):
                        mismatches.append(f"NAKED_POSITION_MISSING_SL:{tr.symbol}")

        orphan_broker = broker_symbols - set(local_trades.keys())
        for sym in sorted(orphan_broker):
            mismatches.append(f"ORPHAN_BROKER_POSITION:{sym}")

        with self._lock:
            self.status.reconcile_runs += 1
            self.status.reconcile_mismatches = mismatches
        for msg in mismatches:
            self._emit_alert(msg)
        return mismatches

    def evaluate_once(
        self,
        *,
        now_ms: int | None = None,
        now_dt: datetime | None = None,
        force_reconcile: bool = False,
    ) -> dict[str, Any]:
        """Run one deterministic watchdog cycle (safe inside tests & 1s timer thread)."""
        dt = (now_dt or self._clock_fn()).astimezone(IST)
        eval_ms = int(now_ms) if now_ms is not None else int(dt.timestamp() * 1000)

        with self._lock:
            self.status.ticks += 1
            self.status.last_eval_ts_ms = eval_ms
            tick_num = self.status.ticks
            hb_ms = self.status.last_ws_heartbeat_ms

        closed_reasons: list[str] = []

        # 1. Decoupled time-stop & manager timer evaluation (independent of on_tick)
        if self.manager is not None and hasattr(self.manager, "on_timer"):
            try:
                closed = self.manager.on_timer(eval_ms) or []
                closed_reasons.extend(c.exit_reason for c in closed)
            except Exception as exc:
                self._emit_alert(f"manager.on_timer error: {exc}")

        # 2. EOD 15:10 IST warning + mandatory 15:15 IST square-off
        t_ist = dt.time()
        if t_ist >= self.config.eod_warn_ist:
            with self._lock:
                already_warned = self.status.eod_warned
                self.status.eod_warned = True
            if not already_warned:
                self._emit_alert(f"EOD_SQUARE_OFF_WINDOW ({t_ist.strftime('%H:%M:%S')} IST)")
            if self.config.flatten_at_1510_ist:
                n = self._flatten_all_positions("WATCHDOG_1510_EOD_FLATTEN", eval_ms)
                if n > 0:
                    closed_reasons.extend(["WATCHDOG_1510_EOD_FLATTEN"] * n)

        if t_ist >= self.config.eod_hard_flatten_ist:
            n = self._flatten_all_positions("WATCHDOG_1515_EOD_SQUARE_OFF", eval_ms)
            with self._lock:
                if n > 0 or not self.status.eod_flattened:
                    self.status.eod_flattened = True
            if n > 0:
                self._emit_alert(f"MANDATORY_1515_IST_SQUARE_OFF closed={n}")
                closed_reasons.extend(["WATCHDOG_1515_EOD_SQUARE_OFF"] * n)

        # 3. RMS VIX crisis flatten check (> 30)
        if self.rms is not None and hasattr(self.rms, "should_flatten_all"):
            should_flat, rms_reason = self.rms.should_flatten_all(dt)
            if should_flat and "VIX" in rms_reason:
                n = self._flatten_all_positions(f"WATCHDOG_{rms_reason}", eval_ms)
                if n > 0:
                    self._emit_alert(f"VIX_CRISIS_FLATTEN closed={n}")
                    closed_reasons.extend([rms_reason] * n)

        # 4. WebSocket freeze / staleness detection
        has_open = bool(
            self.manager is not None
            and hasattr(self.manager, "active_trades")
            and len(self.manager.active_trades) > 0
        )
        if hb_ms > 0:
            stale_sec = max(0.0, (eval_ms - hb_ms) / 1000.0)
            with self._lock:
                self.status.ws_stale_sec = stale_sec
            if stale_sec >= self.config.ws_stale_warn_sec:
                if self._is_ws_alert_window_open(dt):
                    should_emit = False
                    suppressed = 0
                    cooldown_ms = int(max(0.0, self.config.ws_stale_alert_cooldown_sec) * 1000.0)
                    with self._lock:
                        can_send = (self._last_ws_stale_alert_ms <= 0) or (
                            (eval_ms - self._last_ws_stale_alert_ms) >= cooldown_ms
                        )
                        if can_send:
                            suppressed = self._ws_stale_suppressed_count
                            self._ws_stale_suppressed_count = 0
                            self._ws_stale_active = True
                            self._last_ws_stale_alert_ms = eval_ms
                            self.status.ws_stale_alerted = True
                            should_emit = True
                        else:
                            self._ws_stale_suppressed_count += 1
                    if should_emit:
                        suffix = f" (suppressed={suppressed})" if suppressed > 0 else ""
                        self._emit_alert(f"WS_FEED_STALE_{stale_sec:.1f}s{suffix}")
                if self.config.flatten_on_ws_stale and has_open and stale_sec >= self.config.ws_stale_flatten_sec:
                    n = self._flatten_all_positions("WATCHDOG_WS_STALE_FLATTEN", eval_ms)
                    if n > 0:
                        closed_reasons.extend(["WATCHDOG_WS_STALE_FLATTEN"] * n)

        # 5. Periodic broker position & protective SL reconciliation
        reconcile_mismatches: list[str] = []
        if force_reconcile or (
            self.config.reconcile_every_ticks > 0 and tick_num % self.config.reconcile_every_ticks == 0
        ):
            reconcile_mismatches = self.reconcile_positions()

        if closed_reasons:
            with self._lock:
                self.status.closed_by_watchdog += len(closed_reasons)

        return {
            "eval_ts_ms": eval_ms,
            "closed_count": len(closed_reasons),
            "closed_reasons": closed_reasons,
            "ws_stale_sec": self.status.ws_stale_sec,
            "reconcile_mismatches": reconcile_mismatches,
        }

    def _run_loop(self) -> None:
        interval = max(0.1, float(self.config.interval_sec))
        while not self._stop_event.wait(interval):
            try:
                self.evaluate_once()
            except Exception:
                logger.exception("ExecutionRiskWatchdog loop tick failed")

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self.status.running = True
            self._thread = threading.Thread(
                target=self._run_loop,
                name="ExecutionRiskWatchdog",
                daemon=True,
            )
            self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        with self._lock:
            self._stop_event.set()
            self.status.running = False
            thread = self._thread
            self._thread = None
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)
