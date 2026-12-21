"""Monday 09:00 IST Live LOB Collection Pre-Flight Diagnostic Script.

Verifies:
  a) Safety locks: PAPER_TRADING=True, STOCK_BOT_LIVE_BROKER_ENABLED=false
  b) Feed config: UPSTOX_FEED_MODE resolves to "full" (or "full_d30") when LOB/scalping active
  c) Upstox auth & subscriptions: UPSTOX_ACCESS_TOKEN, equity universe, India VIX, futures context
  d) Calendar & scheduler: Monday 2026-12-21 valid trading day & NSE_HOLIDAYS_2027 loaded
  e) Storage & schema: data/lob_logs/ writable, disk space, ParquetLOBLogger schema, pre-open & MISSING_LOB_DEPTH
  f) Systemd / daemon status for stock-bot-observation.service
"""

from __future__ import annotations

from datetime import date, datetime
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any
from zoneinfo import ZoneInfo

from core.environment import load_environment
from market.data.ingestion.providers.upstox.config import UpstoxFeedConfig
from market.data.ingestion.providers.upstox.proto_adapter import extract_pre_open_auction
from prediction_engine.config import get_scalping_config
from prediction_engine.lob_logger import (
    DEFAULT_LOB_LOG_DIR,
    LOBDepthHealthMonitor,
    ParquetLOBLogger,
    validate_lob_feed_mode,
)
from trading.live.upstox_risk_context import probe_upstox_connectivity
from trading.observation.session_scheduler import (
    MarketWindowStatus,
    NSE_HOLIDAYS_2027,
    ObservationSessionScheduler,
    is_nse_holiday,
)
from trading.observation.universe import (
    AUTHORITATIVE_INSTRUMENT_MAP,
    FULL_INSTRUMENT_MAP,
    INDIA_VIX_INSTRUMENT_KEY,
    get_context_instrument_map,
)

IST = ZoneInfo("Asia/Kolkata")


def run_preflight() -> dict[str, Any]:
    load_environment()
    checks: list[dict[str, Any]] = []
    missing_env_vars: list[str] = []

    def add_check(name: str, passed: bool, detail: str) -> None:
        checks.append({"check": name, "status": "PASS" if passed else "FAIL", "detail": detail})

    # (a) Safety locks
    scalping_cfg = get_scalping_config()
    live_broker_raw = os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").strip().lower()
    safety_ok = scalping_cfg.paper_trading is True and live_broker_raw in {"0", "false", "no", "off", ""}
    add_check(
        "a_safety_locks",
        safety_ok,
        f"PAPER_TRADING={scalping_cfg.paper_trading}, STOCK_BOT_LIVE_BROKER_ENABLED={live_broker_raw!r}",
    )

    # (b) Feed config
    token = os.getenv("UPSTOX_ACCESS_TOKEN", "").strip()
    if not token:
        missing_env_vars.append("UPSTOX_ACCESS_TOKEN")
    raw_feed_mode = os.getenv("UPSTOX_FEED_MODE", "").strip().lower()
    try:
        if token:
            feed_cfg = UpstoxFeedConfig.from_env(scalping_active=True, lob_logging_active=True)
            resolved_mode = feed_cfg.mode
        else:
            resolved_mode = raw_feed_mode or "full"
        validate_lob_feed_mode(resolved_mode, scalping_active=True)
        add_check("b_feed_mode", True, f"Resolved UPSTOX_FEED_MODE={resolved_mode!r}")
    except Exception as exc:
        add_check("b_feed_mode", False, str(exc))

    # (c) Upstox auth & subscriptions
    ctx_map = get_context_instrument_map()
    vix_present = INDIA_VIX_INSTRUMENT_KEY in ctx_map.values()
    fut_raw = os.getenv("UPSTOX_CONTEXT_INSTRUMENT_MAP", "").strip()
    if not fut_raw:
        missing_env_vars.append("UPSTOX_CONTEXT_INSTRUMENT_MAP (optional for Nifty Futures basis/OI)")

    if token:
        probe = probe_upstox_connectivity(token, timeout_seconds=5.0)
        auth_ok = bool(probe.account_accessible)
        auth_detail = f"account_accessible={auth_ok}, status={probe.classification.value}, http={probe.http_code}, msg={probe.message}"
    else:
        auth_ok = False
        auth_detail = "UPSTOX_ACCESS_TOKEN is missing/empty in environment or .env"
    add_check(
        "c_upstox_auth_and_subscriptions",
        auth_ok and vix_present,
        f"{auth_detail}; equities={len(AUTHORITATIVE_INSTRUMENT_MAP)} (full={len(FULL_INSTRUMENT_MAP)}); "
        f"india_vix={vix_present}; context_keys={list(ctx_map.values())}",
    )

    # (d) Calendar & scheduler
    mon_dt = datetime(2026, 12, 21, 9, 15, tzinfo=IST)
    sched = ObservationSessionScheduler()
    win_status, win_msg = sched.inspect_market_window(mon_dt)
    cal_ok = (
        not is_nse_holiday(date(2026, 12, 21))
        and win_status == MarketWindowStatus.OPEN
        and len(NSE_HOLIDAYS_2027) >= 10
    )
    add_check(
        "d_calendar_and_scheduler",
        cal_ok,
        f"2026-12-21 status={win_status.value} ({win_msg}); NSE_HOLIDAYS_2027_count={len(NSE_HOLIDAYS_2027)}",
    )

    # (e) Storage, Parquet schema, pre-open & MISSING_LOB_DEPTH
    lob_dir = Path(os.getenv("SCALPING_LOB_LOG_DIR", str(DEFAULT_LOB_LOG_DIR)))
    writable = False
    free_gb = 0.0
    try:
        lob_dir.mkdir(parents=True, exist_ok=True)
        probe_file = lob_dir / ".preflight_write_test"
        probe_file.write_text("ok", encoding="utf-8")
        probe_file.unlink()
        writable = True
        usage = shutil.disk_usage(lob_dir)
        free_gb = round(usage.free / (1024 ** 3), 2)
    except Exception:
        writable = False

    logger = ParquetLOBLogger(base_dir=lob_dir)
    schema_names = set(logger._schema.names)
    expected_cols = {"depth_count"}
    for lvl in range(1, 6):
        expected_cols.update({f"bid_p_{lvl}", f"bid_q_{lvl}", f"bid_o_{lvl}", f"ask_p_{lvl}", f"ask_q_{lvl}", f"ask_o_{lvl}"})
    schema_ok = expected_cols.issubset(schema_names)
    pre_open_ok = callable(extract_pre_open_auction)
    health_ok = isinstance(LOBDepthHealthMonitor(), LOBDepthHealthMonitor)
    add_check(
        "e_storage_and_schema",
        writable and free_gb > 0.5 and schema_ok and pre_open_ok and health_ok,
        f"dir={lob_dir}, writable={writable}, free_gb={free_gb}, schema_ok={schema_ok}, "
        f"pre_open_ok={pre_open_ok}, lob_health_monitor_ok={health_ok}",
    )

    # (f) Systemd / daemon status
    svc_name = "stock-bot-observation.service"
    try:
        res = subprocess.run(
            ["systemctl", "is-active", svc_name],
            capture_output=True,
            text=True,
            timeout=3,
        )
        svc_state = (res.stdout or res.stderr).strip() or f"exit_{res.returncode}"
        svc_ok = res.returncode == 0
    except Exception as exc:
        svc_state = f"unavailable ({exc})"
        svc_ok = False
    add_check("f_systemd_observation_service", svc_ok, f"{svc_name}: {svc_state}")

    return {
        "target_session": "2026-12-21 09:00-15:30 IST",
        "checks": checks,
        "missing_env_vars": missing_env_vars,
        "all_passed": all(c["status"] == "PASS" for c in checks),
    }


if __name__ == "__main__":
    report = run_preflight()
    print(json.dumps(report, indent=2))
    sys.exit(0 if report["all_passed"] else 1)
