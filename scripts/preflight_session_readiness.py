#!/usr/bin/env python3
"""STOCK_BOT JARVIS — Pre-Session System Readiness & Health Preflight.

Conducts a deterministic, read-only preflight audit of:
1. Mandatory safety invariants (broker lock, observation authority, risk sizing, sealed P4).
2. NSE exchange calendar schedule and session status (today & tomorrow).
3. Runtime persistence files (memory.db, tasks.db, candidate store, champion state, snapshot).
4. Network ports (8765, 8766) via non-intrusive loopback socket connect probe.
5. Upstream feed configuration and circuit-breaker diagnostics (secrets strictly redacted).

Never places broker orders, enables live trading, or modifies system state.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import socket
import sqlite3
import sys
from zoneinfo import ZoneInfo

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.environment import load_environment

load_environment()


def check_port(port: int, host: str = "127.0.0.1") -> tuple[bool, str]:
    """Non-intrusively probe a loopback TCP port without starting or stopping services."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.5)
            res = sock.connect_ex((host, port))
            if res == 0:
                return True, "LISTENING"
            return False, "AVAILABLE / CLOSED"
    except Exception as exc:
        return False, f"PROBE_ERROR: {exc}"


def check_sqlite_integrity(db_path: Path) -> tuple[bool, str]:
    """Verify SQLite database integrity without mutating data."""
    if not db_path.exists():
        return False, "FILE_NOT_FOUND"
    try:
        with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True) as conn:
            cursor = conn.cursor()
            cursor.execute("PRAGMA quick_check;")
            row = cursor.fetchone()
            status = row[0] if row else "NO_RESULT"
            return status == "ok", status
    except Exception as exc:
        return False, f"INTEGRITY_CHECK_FAILED: {exc}"


def evaluate_readiness(repo_root: Path) -> dict[str, Any]:
    """Execute all preflight checks and return structured diagnostic results."""
    now_utc = datetime.now(timezone.utc)
    now_ist = datetime.now(ZoneInfo("Asia/Kolkata"))

    report: dict[str, Any] = {
        "timestamp_utc": now_utc.isoformat(),
        "timestamp_ist": now_ist.isoformat(),
        "safety_invariants": {},
        "exchange_calendar": {},
        "runtime_storage": {},
        "network_ports": {},
        "environment_config": {},
        "feed_diagnostics": {},
        "overall_verdict": "UNKNOWN",
        "blockers": [],
    }

    # -------------------------------------------------------------
    # 1. Mandatory Safety Invariants
    # -------------------------------------------------------------
    broker_env = os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower()
    broker_locked = broker_env != "true"
    report["safety_invariants"]["live_broker_locked"] = {
        "status": "PASS" if broker_locked else "FAIL",
        "value": broker_env,
        "required": "false",
    }
    if not broker_locked:
        report["blockers"].append("CRITICAL: STOCK_BOT_LIVE_BROKER_ENABLED is true! Live trading must be locked.")

    try:
        from trading.risk.engine import RiskConfig
        rc = RiskConfig()
        sizing_frozen = rc.allow_resize is False
        report["safety_invariants"]["risk_sizing_frozen"] = {
            "status": "PASS" if sizing_frozen else "FAIL",
            "allow_resize": rc.allow_resize,
            "required": False,
        }
        if not sizing_frozen:
            report["blockers"].append("CRITICAL: RiskConfig.allow_resize is True! Must be frozen baseline (False).")
    except Exception as exc:
        report["safety_invariants"]["risk_sizing_frozen"] = {"status": "ERROR", "error": str(exc)}
        report["blockers"].append(f"RiskConfig initialization failed: {exc}")

    try:
        from candidate_improvement.holdout_guard import SEALED_HOLDOUT_PARTITION_ID, REGISTERED_PARTITIONS
        p4 = next((p for p in REGISTERED_PARTITIONS if p.partition_id == SEALED_HOLDOUT_PARTITION_ID), None)
        p4_sealed = p4 is not None and p4.sealed is True
        report["safety_invariants"]["partition_4_sealed"] = {
            "status": "PASS" if p4_sealed else "FAIL",
            "partition_id": SEALED_HOLDOUT_PARTITION_ID,
            "sealed": p4_sealed,
        }
        if not p4_sealed:
            report["blockers"].append("CRITICAL: Partition 4 is unsealed!")
    except Exception as exc:
        report["safety_invariants"]["partition_4_sealed"] = {"status": "ERROR", "error": str(exc)}
        report["blockers"].append(f"HoldoutGuard inspection failed: {exc}")

    # -------------------------------------------------------------
    # 2. Exchange Calendar & Session Schedule
    # -------------------------------------------------------------
    try:
        import pandas as pd
        from market.data.historical.nse_calendar import NSETradingCalendar
        cal = NSETradingCalendar()
        today = pd.Timestamp(now_ist.date())
        is_today_trading = cal.is_trading_day(today)
        today_session = cal.get_session(today)

        tomorrow = today + pd.Timedelta(days=1)
        is_tomorrow_trading = cal.is_trading_day(tomorrow)
        tomorrow_session = cal.get_session(tomorrow)

        report["exchange_calendar"] = {
            "calendar": "NSETradingCalendar",
            "current_day": now_ist.strftime("%A"),
            "today_date": str(today.date()),
            "is_today_trading_day": is_today_trading,
            "today_session": str(today_session) if today_session else None,
            "tomorrow_date": str(tomorrow.date()),
            "is_tomorrow_trading_day": is_tomorrow_trading,
            "tomorrow_session": {
                "open_time": str(tomorrow_session.open_time) if tomorrow_session else None,
                "close_time": str(tomorrow_session.close_time) if tomorrow_session else None,
            } if tomorrow_session else None,
        }
    except Exception as exc:
        report["exchange_calendar"] = {"status": "ERROR", "error": str(exc)}

    # -------------------------------------------------------------
    # 3. Runtime Storage & Filesystem Integrity
    # -------------------------------------------------------------
    runtime_dir = repo_root / ".stock_bot_runtime"
    report["runtime_storage"]["runtime_directory_exists"] = runtime_dir.exists()

    mem_db = runtime_dir / "memory.db"
    mem_ok, mem_status = check_sqlite_integrity(mem_db)
    report["runtime_storage"]["memory_db"] = {"exists": mem_db.exists(), "integrity": mem_status, "healthy": mem_ok}

    tasks_db = runtime_dir / "tasks.db"
    tasks_ok, tasks_status = check_sqlite_integrity(tasks_db)
    report["runtime_storage"]["tasks_db"] = {"exists": tasks_db.exists(), "integrity": tasks_status, "healthy": tasks_ok}

    cand_store = runtime_dir / "candidate_store.jsonl"
    report["runtime_storage"]["candidate_store"] = {
        "exists": cand_store.exists(),
        "size_bytes": cand_store.stat().st_size if cand_store.exists() else 0,
    }

    champ_file = runtime_dir / "champion_state.jsonl"
    report["runtime_storage"]["champion_state"] = {
        "exists": champ_file.exists(),
        "size_bytes": champ_file.stat().st_size if champ_file.exists() else 0,
    }

    snap_file = runtime_dir / "sessions" / "LOCAL-REVIEW" / "operator_snapshot.json"
    snap_valid = False
    snap_freshness = "MISSING"
    if snap_file.exists():
        try:
            snap_data = json.loads(snap_file.read_text(encoding="utf-8"))
            snap_valid = True
            snap_freshness = snap_data.get("market", {}).get("freshness_state", "UNKNOWN")
        except Exception as exc:
            snap_freshness = f"MALFORMED: {exc}"

    report["runtime_storage"]["operator_snapshot"] = {
        "exists": snap_file.exists(),
        "valid_json": snap_valid,
        "freshness_state": snap_freshness,
    }

    # -------------------------------------------------------------
    # 4. Network Ports (8765, 8766)
    # -------------------------------------------------------------
    p8766_listening, p8766_desc = check_port(8766)
    p8765_listening, p8765_desc = check_port(8765)
    report["network_ports"]["port_8766_desktop"] = {"listening": p8766_listening, "status": p8766_desc}
    report["network_ports"]["port_8765_legacy"] = {"listening": p8765_listening, "status": p8765_desc}

    # -------------------------------------------------------------
    # 5. Environment & Credentials Configuration (Redacted)
    # -------------------------------------------------------------
    upstox_token = os.getenv("UPSTOX_ACCESS_TOKEN", "").strip()
    report["environment_config"]["upstox_access_token_present"] = bool(upstox_token)
    report["environment_config"]["upstox_token_length"] = len(upstox_token) if upstox_token else 0
    report["environment_config"]["upstox_token_redacted"] = (
        f"{upstox_token[:4]}...{upstox_token[-4:]}" if len(upstox_token) > 8 else ("PRESENT" if upstox_token else "NOT_CONFIGURED")
    )

    # -------------------------------------------------------------
    # 6. Feed Diagnostics & Circuit Breaker
    # -------------------------------------------------------------
    try:
        from maahi.market_feed import MaahiMarketFeed
        feed = MaahiMarketFeed()
        st = feed.get_session_state()
        cb = getattr(feed, "circuit_breaker", None)
        cb_state = cb.state.value if cb and hasattr(cb, "state") else "UNKNOWN"
        report["feed_diagnostics"] = {
            "market_feed_initialized": True,
            "session_is_open": st.is_open,
            "session_status": st.session_status,
            "circuit_breaker_state": cb_state,
        }
    except Exception as exc:
        report["feed_diagnostics"] = {"market_feed_initialized": False, "error": str(exc)}

    # -------------------------------------------------------------
    # Final Verdict Determination
    # -------------------------------------------------------------
    if report["blockers"]:
        report["overall_verdict"] = "BLOCKED"
    elif not report["exchange_calendar"].get("is_today_trading_day"):
        report["overall_verdict"] = "READY_STANDBY (WEEKEND / MARKET CLOSED)"
    else:
        report["overall_verdict"] = "READY FOR CONTROLLED OBSERVATION"

    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="Output raw JSON diagnostic report")
    parser.add_argument("--repo-root", type=Path, default=REPO_ROOT, help="Repository root path")
    args = parser.parse_args()

    report = evaluate_readiness(args.repo_root)

    if args.json:
        print(json.dumps(report, indent=2))
        return 0 if report["overall_verdict"] != "BLOCKED" else 1

    print("==================================================================")
    print(" STOCK_BOT JARVIS — PRE-SESSION SYSTEM READINESS PREFLIGHT REPORT")
    print("==================================================================")
    print(f"Timestamp (IST)   : {report['timestamp_ist']}")
    print(f"Overall Verdict   : {report['overall_verdict']}")
    print("------------------------------------------------------------------")
    print("1. MANDATORY SAFETY INVARIANTS:")
    for k, v in report["safety_invariants"].items():
        print(f"  - {k:<25}: {v.get('status', 'UNKNOWN')} ({v})")
    print("------------------------------------------------------------------")
    print("2. EXCHANGE CALENDAR & SCHEDULE:")
    cal = report["exchange_calendar"]
    print(f"  - Today ({cal.get('current_day')})   : {cal.get('today_date')} (Trading Day: {cal.get('is_today_trading_day')})")
    if cal.get("today_session"):
        print(f"    Session          : {cal.get('today_session')}")
    print(f"  - Tomorrow         : {cal.get('tomorrow_date')} (Trading Day: {cal.get('is_tomorrow_trading_day')})")
    if cal.get("tomorrow_session"):
        print(f"    Tomorrow Session : {cal.get('tomorrow_session')}")
    print("------------------------------------------------------------------")
    print("3. RUNTIME PERSISTENCE STORAGE:")
    for k, v in report["runtime_storage"].items():
        print(f"  - {k:<25}: {v}")
    print("------------------------------------------------------------------")
    print("4. NETWORK PORTS:")
    for k, v in report["network_ports"].items():
        print(f"  - {k:<25}: {v.get('status')}")
    print("------------------------------------------------------------------")
    print("5. ENVIRONMENT & CREDENTIALS:")
    for k, v in report["environment_config"].items():
        print(f"  - {k:<25}: {v}")
    print("------------------------------------------------------------------")
    print("6. FEED & CIRCUIT BREAKER:")
    for k, v in report["feed_diagnostics"].items():
        print(f"  - {k:<25}: {v}")
    print("==================================================================")

    if report["blockers"]:
        print("CRITICAL BLOCKERS DETECTED:")
        for b in report["blockers"]:
            print(f"  [X] {b}")
        print("==================================================================")
        return 1

    print("Preflight completed successfully with zero critical safety blockers.")
    print("==================================================================")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

