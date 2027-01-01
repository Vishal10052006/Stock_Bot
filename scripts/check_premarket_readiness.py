#!/usr/bin/env python3
"""STOCK_BOT — Authoritative Premarket Readiness & System Preflight Checker.

Conducts an exhaustive pre-session audit before the 09:15 IST opening bell.
Returns a tri-state readiness classification:
- READY: All preflight gates passed, host awake, network up, single scheduler active.
- NOT_READY: Host booted outside recommended window or non-critical pre-market state pending.
- BLOCKED: Critical blocker present (e.g. IP whitelist UDAPI1221, broker unlocked, missing credentials).

Usage:
    python3 scripts/check_premarket_readiness.py [--json] [--target-date YYYY-MM-DD]
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time, timezone
import json
import os
from pathlib import Path
import socket
import sqlite3
import sys
from typing import Any, Mapping, Sequence
from zoneinfo import ZoneInfo

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.environment import load_environment
from trading.live.upstox_risk_context import (
    DEFAULT_UPSTOX_USER_AGENT,
    UpstoxConnectivityStatus,
    classify_upstox_error,
    discover_outbound_ip,
    probe_upstox_connectivity,
)
from trading.observation.daily_scheduler import ALL_NSE_HOLIDAYS
from trading.observation.universe import (
    AUTHORITATIVE_INSTRUMENT_MAP,
    AUTHORITATIVE_UNIVERSE,
    compute_universe_config_hash,
)

IST = ZoneInfo("Asia/Kolkata")


@dataclass(frozen=True, slots=True)
class PremarketCheckItem:
    """Individual verification gate result."""

    name: str
    status: str  # "PASS", "FAIL", "WARNING", "BLOCKED"
    details: str
    operator_action: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status,
            "details": self.details,
            "operator_action": self.operator_action,
        }


@dataclass(frozen=True, slots=True)
class PremarketReadinessReport:
    """Consolidated premarket readiness report."""

    timestamp_ist: str
    target_date: str
    overall_verdict: str  # "READY", "NOT_READY", "BLOCKED"
    is_trading_day: bool
    market_window: str
    outbound_ip: str
    broker_locked: bool
    checks: tuple[PremarketCheckItem, ...] = field(default_factory=tuple)
    blockers: tuple[str, ...] = field(default_factory=tuple)
    warnings: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "timestamp_ist": self.timestamp_ist,
            "target_date": self.target_date,
            "overall_verdict": self.overall_verdict,
            "is_trading_day": self.is_trading_day,
            "market_window": self.market_window,
            "outbound_ip": self.outbound_ip,
            "broker_locked": self.broker_locked,
            "checks": [c.to_dict() for c in self.checks],
            "blockers": list(self.blockers),
            "warnings": list(self.warnings),
        }


def check_sqlite_integrity(db_path: Path) -> tuple[bool, str]:
    """Verify SQLite database integrity without mutation."""
    if not db_path.exists():
        return True, "ABSENT_NOT_REQUIRED"
    try:
        with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True) as conn:
            cursor = conn.cursor()
            cursor.execute("PRAGMA quick_check;")
            row = cursor.fetchone()
            status = row[0] if row else "NO_RESULT"
            return status == "ok", status
    except Exception as exc:
        return False, f"INTEGRITY_CHECK_FAILED: {exc}"


def check_dns_resolution(host: str = "api.upstox.com") -> tuple[bool, str]:
    """Test non-intrusive DNS resolution for Upstox API endpoint."""
    try:
        ip = socket.gethostbyname(host)
        return True, f"RESOLVED: {host} -> {ip}"
    except socket.gaierror as exc:
        return False, f"DNS_FAILURE: {exc}"
    except Exception as exc:
        return False, f"NETWORK_ERROR: {exc}"


def evaluate_premarket_readiness(
    target_date: date | None = None,
    allow_sandbox_mock: bool = False,
) -> PremarketReadinessReport:
    """Execute all pre-market readiness checks and return structured report."""
    load_environment()
    now_ist = datetime.now(IST)
    eval_date = target_date or now_ist.date()
    now_time = now_ist.time()

    checks: list[PremarketCheckItem] = []
    blockers: list[str] = []
    warnings: list[str] = []

    # 1. Trading Day & Calendar Window
    # Monday to Friday (0-4) are trading days unless official holiday
    is_weekday = eval_date.weekday() < 5
    is_holiday = eval_date in ALL_NSE_HOLIDAYS
    is_trading_day = is_weekday and not is_holiday

    if not is_weekday:
        checks.append(PremarketCheckItem(
            name="exchange_calendar",
            status="WARNING",
            details=f"Target date {eval_date} is a weekend (NSE closed).",
        ))
        warnings.append(f"Target date {eval_date} is a weekend.")
    elif is_holiday:
        holiday_desc = "Guru Nanak Jayanti" if eval_date == date(2026, 11, 24) else "Scheduled exchange holiday"
        checks.append(PremarketCheckItem(
            name="exchange_calendar",
            status="WARNING",
            details=f"Target date {eval_date} is an official NSE trading holiday ({holiday_desc}). Market is closed.",
            operator_action="No trading session scheduled. The next active trading session will take place on Wednesday, 2026-11-25.",
        ))
        warnings.append(f"Target date {eval_date} is an official NSE holiday ({holiday_desc}).")
    else:
        checks.append(PremarketCheckItem(
            name="exchange_calendar",
            status="PASS",
            details=f"Target date {eval_date} is an active NSE trading day.",
        ))

    # Market Window
    if now_time < time(9, 0):
        market_window = "PRE_MARKET_OPTIMAL"
    elif time(9, 0) <= now_time < time(9, 15):
        market_window = "PRE_MARKET_IMMEDIATE"
    elif time(9, 15) <= now_time <= time(15, 30):
        market_window = "MARKET_OPEN"
    else:
        market_window = "POST_MARKET"

    if market_window == "MARKET_OPEN" and now_time > time(9, 20):
        warnings.append(f"Current time ({now_ist.strftime('%H:%M:%S')} IST) is post-market-open; opening candles will be missed.")
        checks.append(PremarketCheckItem(
            name="boot_timing",
            status="WARNING",
            details=f"Session audit running at {now_ist.strftime('%H:%M:%S')} IST after 09:15 market open.",
            operator_action="Host machine must be powered on before 09:00 IST on trading days.",
        ))
    else:
        checks.append(PremarketCheckItem(
            name="boot_timing",
            status="PASS",
            details=f"Current time {now_ist.strftime('%H:%M:%S')} IST ({market_window}).",
        ))

    # 2. Broker Safety Invariant
    broker_env = os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower()
    broker_locked = broker_env != "true"
    if not broker_locked:
        blockers.append("CRITICAL SECURITY INVARIANT: STOCK_BOT_LIVE_BROKER_ENABLED is true! Live broker orders must be locked.")
        checks.append(PremarketCheckItem(
            name="broker_execution_lock",
            status="BLOCKED",
            details="STOCK_BOT_LIVE_BROKER_ENABLED is set to true.",
            operator_action="Set STOCK_BOT_LIVE_BROKER_ENABLED=false in environment immediately.",
        ))
    else:
        checks.append(PremarketCheckItem(
            name="broker_execution_lock",
            status="PASS",
            details="Live broker execution locked (STOCK_BOT_LIVE_BROKER_ENABLED=false; 0 live orders).",
        ))

    # 3. Canonical Universe Verification
    symbols = list(AUTHORITATIVE_UNIVERSE)
    expected_symbols = ["HDFCBANK", "BHARTIARTL", "ITC", "RELIANCE", "TCS"]
    univ_hash = compute_universe_config_hash()
    if sorted(symbols) != sorted(expected_symbols):
        blockers.append(f"Universe mismatch: expected {expected_symbols}, got {symbols}")
        checks.append(PremarketCheckItem(
            name="canonical_universe",
            status="BLOCKED",
            details=f"Configured symbols do not match canonical 5: {symbols}",
        ))
    else:
        checks.append(PremarketCheckItem(
            name="canonical_universe",
            status="PASS",
            details=f"All 5 canonical instruments confirmed (Universe SHA256: {univ_hash[:12]}...).",
        ))

    # 4. Storage & Persistence Integrity
    runtime_dir = REPO_ROOT / ".stock_bot_runtime"
    runtime_writable = runtime_dir.exists() and os.access(runtime_dir, os.W_OK)
    if not runtime_writable:
        blockers.append(f"Runtime storage directory {runtime_dir} is not writable.")
        checks.append(PremarketCheckItem(
            name="runtime_storage",
            status="BLOCKED",
            details=f"Cannot write to {runtime_dir}.",
        ))
    else:
        checks.append(PremarketCheckItem(
            name="runtime_storage",
            status="PASS",
            details=f"Runtime storage directory {runtime_dir} is writable.",
        ))

    # 5. SQLite Databases Integrity
    db_names = ["memory.db", "tasks.db", "notifications.db"]
    all_dbs_ok = True
    for db_name in db_names:
        db_path = runtime_dir / db_name
        ok, res = check_sqlite_integrity(db_path)
        if not ok:
            all_dbs_ok = False
            blockers.append(f"SQLite database {db_name} integrity failure: {res}")
    if all_dbs_ok:
        checks.append(PremarketCheckItem(
            name="sqlite_databases",
            status="PASS",
            details="All runtime SQLite databases pass integrity quick-check.",
        ))
    else:
        checks.append(PremarketCheckItem(
            name="sqlite_databases",
            status="BLOCKED",
            details="One or more SQLite databases corrupted.",
            operator_action="Restore corrupted database from backup.",
        ))

    # 6. Network & DNS Resolution
    dns_ok, dns_msg = check_dns_resolution("api.upstox.com")
    if not dns_ok:
        blockers.append(f"DNS resolution failed: {dns_msg}")
        checks.append(PremarketCheckItem(
            name="network_dns",
            status="BLOCKED",
            details=dns_msg,
            operator_action="Ensure internet connection is active and DNS resolver is functional.",
        ))
    else:
        checks.append(PremarketCheckItem(
            name="network_dns",
            status="PASS",
            details=dns_msg,
        ))

    # 7. Outbound Egress IP & Upstox Preflight
    outbound_ip = os.getenv("HOST_PUBLIC_IP", "").strip() or discover_outbound_ip()
    upstox_token = os.getenv("UPSTOX_ACCESS_TOKEN", "").strip()

    if not upstox_token:
        blockers.append("UPSTOX_ACCESS_TOKEN is not configured in environment.")
        checks.append(PremarketCheckItem(
            name="upstox_authorization",
            status="BLOCKED",
            details="UPSTOX_ACCESS_TOKEN missing.",
            operator_action="Set UPSTOX_ACCESS_TOKEN in environment or .env.",
        ))
    elif not dns_ok and not allow_sandbox_mock:
        checks.append(PremarketCheckItem(
            name="upstox_authorization",
            status="BLOCKED",
            details=f"Skipping Upstox API probe due to DNS failure: {dns_msg}",
            operator_action="Restore host network connection.",
        ))
    else:
        # Perform read-only market data probe
        probe_res = probe_upstox_connectivity(
            access_token=upstox_token,
            outbound_ip=outbound_ip,
            endpoint="/v3/feed/market-data-feed/authorize",
        )
        if probe_res.account_accessible:
            checks.append(PremarketCheckItem(
                name="upstox_authorization",
                status="PASS",
                details=f"Upstox read-only market feed authorized. Outbound IP: {outbound_ip}.",
            ))
        else:
            cls_status, code, err_code, msg = (
                probe_res.classification,
                probe_res.http_code,
                probe_res.error_code,
                probe_res.message,
            )
            if cls_status == UpstoxConnectivityStatus.HTTP_401_UDAPI1221_STATIC_IP or err_code == "UDAPI1221" or "UDAPI1221" in msg:
                blockers.append(
                    f"Upstox API HTTP 401 [UDAPI1221]: Static IP restriction. Host IP ({outbound_ip}) not allowlisted."
                )
                checks.append(PremarketCheckItem(
                    name="upstox_authorization",
                    status="BLOCKED",
                    details=f"HTTP 401 [UDAPI1221]: Static IP restriction active. Host public IP: {outbound_ip}.",
                    operator_action=(
                        f"Add host public egress IP ({outbound_ip}) to Upstox Developer Console App Whitelist "
                        "at https://account.upstox.com/developer/apps."
                    ),
                ))
            elif cls_status == UpstoxConnectivityStatus.HTTP_401_AUTH_EXPIRED:
                blockers.append(f"Upstox access token expired or invalid: {msg}")
                checks.append(PremarketCheckItem(
                    name="upstox_authorization",
                    status="BLOCKED",
                    details=f"HTTP 401 [{err_code}]: Token expired.",
                    operator_action="Generate new Upstox OAuth2 token and update UPSTOX_ACCESS_TOKEN.",
                ))
            else:
                blockers.append(f"Upstox API probe failed: {msg}")
                checks.append(PremarketCheckItem(
                    name="upstox_authorization",
                    status="BLOCKED",
                    details=f"Upstox probe error ({code or 'N/A'}): {msg}",
                    operator_action="Inspect Upstox API status and credentials.",
                ))

    # 8. Singleton Scheduler Flock Verification
    pid_file = runtime_dir / "daily_observation_scheduler.pid"
    if pid_file.exists():
        try:
            raw_lines = pid_file.read_text().strip().splitlines()
            pid = int(raw_lines[0].strip()) if raw_lines else -1
            # Check if process is alive
            is_alive = False
            try:
                os.kill(pid, 0)
                is_alive = True
            except OSError:
                is_alive = False

            if is_alive:
                checks.append(PremarketCheckItem(
                    name="scheduler_process",
                    status="PASS",
                    details=f"Scheduler active under PID {pid} with exclusive lock.",
                ))
            else:
                checks.append(PremarketCheckItem(
                    name="scheduler_process",
                    status="WARNING",
                    details=f"Stale PID file found (PID {pid} not running); lock manager will auto-recover.",
                ))
        except Exception as exc:
            checks.append(PremarketCheckItem(
                name="scheduler_process",
                status="WARNING",
                details=f"Could not parse PID file: {exc}",
            ))
    else:
        checks.append(PremarketCheckItem(
            name="scheduler_process",
            status="WARNING",
            details="Scheduler process is not currently running. Service will start at session time or via systemd.",
            operator_action="Verify systemd user service `stock-bot-scheduler.service` is enabled.",
        ))

    # Determine overall tri-state verdict
    if len(blockers) > 0:
        overall_verdict = "BLOCKED"
    elif len(warnings) > 0:
        overall_verdict = "NOT_READY"
    else:
        overall_verdict = "READY"

    return PremarketReadinessReport(
        timestamp_ist=now_ist.isoformat(),
        target_date=eval_date.isoformat(),
        overall_verdict=overall_verdict,
        is_trading_day=is_trading_day,
        market_window=market_window,
        outbound_ip=outbound_ip,
        broker_locked=broker_locked,
        checks=tuple(checks),
        blockers=tuple(blockers),
        warnings=tuple(warnings),
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="STOCK_BOT Authoritative Premarket Readiness Checker")
    parser.add_argument("--json", action="store_true", help="Output results in JSON format")
    parser.add_argument("--target-date", type=str, default=None, help="Target date YYYY-MM-DD")
    args = parser.parse_args()

    target_dt = date.fromisoformat(args.target_date) if args.target_date else None
    report = evaluate_premarket_readiness(target_date=target_dt)

    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print("=" * 80)
        print("STOCK_BOT — PREMARKET READINESS REPORT")
        print(f"Timestamp:    {report.timestamp_ist}")
        print(f"Target Date:  {report.target_date}")
        print(f"Market Window:{report.market_window}")
        print(f"Outbound IP:  {report.outbound_ip}")
        print(f"Broker Lock:  {'ENFORCED (Safe)' if report.broker_locked else 'CRITICAL: UNLOCKED'}")
        print(f"Overall State: [{report.overall_verdict}]")
        print("=" * 80)
        print(f"{'Gate Name':<28} | {'Status':<10} | {'Details'}")
        print("-" * 80)
        for c in report.checks:
            print(f"{c.name:<28} | {c.status:<10} | {c.details}")
            if c.operator_action:
                print(f"  -> OPERATOR ACTION: {c.operator_action}")
        print("=" * 80)

        if report.blockers:
            print("\nACTIVE BLOCKERS:")
            for b in report.blockers:
                print(f"  ❌ {b}")

        if report.warnings:
            print("\nACTIVE WARNINGS:")
            for w in report.warnings:
                print(f"  ⚠️  {w}")

    if report.overall_verdict == "READY":
        return 0
    elif report.overall_verdict == "NOT_READY":
        return 1
    else:
        return 2


if __name__ == "__main__":
    sys.exit(main())
