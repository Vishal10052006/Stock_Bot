"""IST session lifecycle controller for Phase 1 raw market-data capture.

Guarantees:
- Enforces ``Asia/Kolkata`` session schedule (auto-start before 09:00 IST,
  stop after 15:35 IST), skips NSE holidays, and handles SIGTERM/SIGINT
  cleanly by flushing the final batch before exit.
- Writes ``data/health/date=YYYY-MM-DD/session_health.json`` atomically in live
  mode; in ``--dry-run`` mode, writes nothing permanent and prints a summary.

Does not guarantee:
- Live trading or order execution (strictly forbidden).
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import date, datetime, time as dt_time
import logging
from pathlib import Path
import signal
import tempfile
from typing import Any, Callable, Mapping
from zoneinfo import ZoneInfo

from market_data.recorder.auth import get_authorized_websocket_uri, redact_secret
from market_data.recorder.calendar import check_nse_trading_day
from market_data.recorder.client import ReconnectPolicy, UpstoxRawRecorderClient
from market_data.recorder.universe_loader import (
    DEFAULT_MARKETCALLS_DIR,
    DEFAULT_NIFTY50_LEDGER_PATH,
    DEFAULT_UPSTOX_MASTER_PATH,
    resolve_recorder_universe,
    save_symbol_key_map,
)
from market_data.recorder.writer import (
    DEFAULT_FLUSH_BATCH_ROWS,
    DEFAULT_FLUSH_INTERVAL_SECONDS,
    DEFAULT_QUEUE_MAXSIZE,
    RawFrameWriter,
    atomic_write_json,
)

logger = logging.getLogger(__name__)
IST = ZoneInfo("Asia/Kolkata")


@dataclass(frozen=True, slots=True)
class RecorderSessionConfig:
    """Configuration for one IST recording session."""

    session_date: date
    universe: str = "nifty50"
    data_root: Path = Path("data")
    group_modes: Mapping[str, str] | None = None
    max_connections: int = 2
    max_keys_per_connection: int = 500
    queue_maxsize: int = DEFAULT_QUEUE_MAXSIZE
    flush_batch_rows: int = DEFAULT_FLUSH_BATCH_ROWS
    flush_interval_seconds: float = DEFAULT_FLUSH_INTERVAL_SECONDS
    start_time_ist: dt_time = dt_time(9, 0)
    stop_time_ist: dt_time = dt_time(15, 35)
    dry_run: bool = False
    dry_run_seconds: float = 60.0
    skip_holidays: bool = True
    use_upstox_holiday_api: bool = True
    ledger_path: Path = DEFAULT_NIFTY50_LEDGER_PATH
    marketcalls_dir: Path = DEFAULT_MARKETCALLS_DIR
    upstox_master_path: Path = DEFAULT_UPSTOX_MASTER_PATH


async def _wait_until_ist(
    target_time: dt_time,
    session_date: date,
    stop_event: asyncio.Event,
    *,
    now_ist_fn: Callable[[], datetime] = lambda: datetime.now(IST),
) -> None:
    target_dt = datetime.combine(session_date, target_time, tzinfo=IST)
    while not stop_event.is_set():
        now = now_ist_fn()
        remaining = (target_dt - now).total_seconds()
        if remaining <= 0:
            return
        sleep_s = min(1.0, remaining)
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=sleep_s)
        except asyncio.TimeoutError:
            pass


async def _stop_at_deadline(
    stop_dt_ist: datetime,
    stop_event: asyncio.Event,
    *,
    now_ist_fn: Callable[[], datetime] = lambda: datetime.now(IST),
) -> None:
    while not stop_event.is_set():
        remaining = (stop_dt_ist - now_ist_fn()).total_seconds()
        if remaining <= 0:
            stop_event.set()
            return
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=min(1.0, remaining))
        except asyncio.TimeoutError:
            pass


async def run_recording_session(
    config: RecorderSessionConfig,
    *,
    authorize_fn: Callable[[], str] | None = None,
    reconnect_policy: ReconnectPolicy | None = None,
    now_ist_fn: Callable[[], datetime] = lambda: datetime.now(IST),
    install_signal_handlers: bool = True,
    external_stop_event: asyncio.Event | None = None,
    holiday_http_get: Any = None,
) -> dict[str, Any]:
    """Run one complete recording session (live or dry-run) and return health summary."""
    date_str = config.session_date.isoformat()
    if config.skip_holidays and not config.dry_run:
        day_check = check_nse_trading_day(
            config.session_date,
            use_upstox_api=config.use_upstox_holiday_api,
            http_get=holiday_http_get,
        )
        if not day_check.is_trading_day:
            summary = {
                "date": date_str,
                "universe": config.universe,
                "status": "SKIPPED_NON_TRADING_DAY",
                "reason": day_check.holiday_description,
                "source": day_check.source,
                "frames": 0,
                "bytes": 0,
                "drops": 0,
            }
            health_path = config.data_root / "health" / f"date={date_str}" / "session_health.json"
            atomic_write_json(health_path, summary)
            return summary

    plan = resolve_recorder_universe(
        universe=config.universe,
        as_of_date=config.session_date,
        group_modes=config.group_modes,
        max_connections=config.max_connections,
        max_keys_per_connection=config.max_keys_per_connection,
        ledger_path=config.ledger_path,
        marketcalls_dir=config.marketcalls_dir,
        upstox_master_path=config.upstox_master_path,
        require_complete=True,
    )

    stop_event = external_stop_event or asyncio.Event()
    loop = asyncio.get_running_loop()
    installed_sigs: list[int] = []
    writer_ref: list[RawFrameWriter] = []

    def _on_signal(signame: str) -> None:
        logger.warning("Received %s; initiating graceful flush and shutdown", signame)
        if writer_ref:
            writer_ref[0].record_event(
                conn_id=-1,
                event_type="sigterm_flush",
                detail=f"signal={signame}",
            )
        stop_event.set()

    if install_signal_handlers:
        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                loop.add_signal_handler(sig, _on_signal, sig.name)
                installed_sigs.append(sig)
            except (NotImplementedError, RuntimeError):
                pass

    temp_ctx = tempfile.TemporaryDirectory() if config.dry_run else None
    effective_root = Path(temp_ctx.name) if temp_ctx is not None else config.data_root
    raw_root = effective_root / "raw"

    try:
        if not config.dry_run:
            save_symbol_key_map(plan, raw_root / f"date={date_str}" / "symbol_key_map.json")

        writer = RawFrameWriter(
            raw_root=raw_root,
            session_date=date_str,
            instrument_key_to_symbol=plan.instrument_key_to_symbol(),
            queue_maxsize=config.queue_maxsize,
            flush_batch_rows=config.flush_batch_rows,
            flush_interval_seconds=config.flush_interval_seconds,
        )
        writer_ref.append(writer)
        writer.start()

        start_ist = now_ist_fn().isoformat()

        if not config.dry_run:
            await _wait_until_ist(
                config.start_time_ist,
                config.session_date,
                stop_event,
                now_ist_fn=now_ist_fn,
            )

        if not stop_event.is_set():
            client = UpstoxRawRecorderClient(
                connections=plan.connections,
                writer=writer,
                authorize_fn=authorize_fn or get_authorized_websocket_uri,
                reconnect_policy=reconnect_policy,
            )
            if config.dry_run:
                stop_deadline = datetime.fromtimestamp(
                    now_ist_fn().timestamp() + float(config.dry_run_seconds),
                    tz=IST,
                )
            else:
                stop_deadline = datetime.combine(
                    config.session_date,
                    config.stop_time_ist,
                    tzinfo=IST,
                )

            deadline_task = asyncio.create_task(
                _stop_at_deadline(stop_deadline, stop_event, now_ist_fn=now_ist_fn)
            )
            try:
                await client.run(stop_event)
            finally:
                deadline_task.cancel()
                await asyncio.gather(deadline_task, return_exceptions=True)

        writer.stop()
        end_ist = now_ist_fn().isoformat()
        health = writer.health_snapshot(universe=plan.universe)
        health.update(
            {
                "status": "DRY_RUN_COMPLETE" if config.dry_run else "SESSION_COMPLETE",
                "dry_run": bool(config.dry_run),
                "start_time_ist": start_ist,
                "end_time_ist": end_ist,
                "universe_effective_date": plan.effective_date,
                "horizon_clamped": plan.horizon_clamped,
                "resolved_instruments": len(plan.entries),
                "connection_shards": len(plan.connections),
            }
        )

        if not config.dry_run:
            health_path = config.data_root / "health" / f"date={date_str}" / "session_health.json"
            atomic_write_json(health_path, health)

        return health
    except Exception as exc:
        logger.error("Session failed: %s", redact_secret(str(exc)))
        raise
    finally:
        for sig in installed_sigs:
            try:
                loop.remove_signal_handler(sig)
            except Exception:
                pass
        if temp_ctx is not None:
            temp_ctx.cleanup()
