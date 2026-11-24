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


def evaluate_readiness(repo_root: Path, allow_observation: bool = False) -> dict[str, Any]:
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
        "warnings": [],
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
        from datetime import timedelta
        from market.data.historical.nse_calendar import NSETradingCalendar
        cal = NSETradingCalendar()
        today = now_ist.date()
        is_today_trading = cal.is_trading_day(today)
        today_session = cal.get_session(today)

        tomorrow = today + timedelta(days=1)
        is_tomorrow_trading = cal.is_trading_day(tomorrow)
        tomorrow_session = cal.get_session(tomorrow)

        holiday_name = cal.get_holiday_name(today)

        report["exchange_calendar"] = {
            "calendar": "NSETradingCalendar",
            "current_day": now_ist.strftime("%A"),
            "today_date": str(today),
            "is_today_trading_day": is_today_trading,
            "holiday_name": holiday_name,
            "today_session": str(today_session) if today_session else None,
            "tomorrow_date": str(tomorrow),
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
    from trading.live.upstox_risk_context import (
        discover_outbound_ip,
        probe_upstox_connectivity,
        classify_upstox_error,
        UpstoxConnectivityStatus,
    )
    outbound_ip = os.getenv("HOST_PUBLIC_IP", "").strip() or discover_outbound_ip()
    report["environment_config"]["outbound_public_ip"] = outbound_ip
    report["environment_config"]["upstox_developer_console"] = "https://account.upstox.com/developer/apps"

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
    # 7. Live Risk Context & Account Access Diagnostics
    # -------------------------------------------------------------
    report["risk_context_diagnostics"] = {}
    if upstox_token:
        try:
            from trading.paper.live_market_runtime import _load_live_risk_context_provider
            risk_prov = _load_live_risk_context_provider()
            # Non-mutating read-only probe
            funds_resp = risk_prov.client.get(
                "/v3/user/get-funds-and-margin",
                headers={"Api-Version": "3.0"},
            )
            report["risk_context_diagnostics"] = {
                "account_accessible": True,
                "endpoint": "/v3/user/get-funds-and-margin",
                "status": "PASS",
                "classification": UpstoxConnectivityStatus.HTTP_200_OK.value,
                "outbound_ip": outbound_ip,
                "message": "Upstox read-only API access verified successfully",
                "developer_portal_url": "https://account.upstox.com/developer/apps",
            }
        except Exception as exc:
            cls_status, code, err_code, msg = classify_upstox_error(exc)
            diag_info: dict[str, Any] = {
                "account_accessible": False,
                "endpoint": "/v3/user/get-funds-and-margin",
                "status": "FAIL",
                "classification": cls_status.value,
                "http_code": code,
                "error_code": err_code,
                "error": str(exc),
                "message": msg,
                "outbound_ip": outbound_ip,
                "developer_portal_url": "https://account.upstox.com/developer/apps",
            }
            if cls_status == UpstoxConnectivityStatus.HTTP_401_UDAPI1221_STATIC_IP or "UDAPI1221" in str(exc):
                diag_info["error_code"] = "UDAPI1221"
                diag_info["diagnostic"] = "Upstox static-IP restriction active on account endpoints"
                diag_info["operator_action"] = (
                    "Update Developer App static IP allowlist at https://account.upstox.com/developer/apps "
                    f"with the host's current public egress IP ({outbound_ip})"
                )
            elif cls_status == UpstoxConnectivityStatus.HTTP_403_CLOUDFLARE_WAF:
                diag_info["diagnostic"] = "Cloudflare WAF blocked API request"
                diag_info["operator_action"] = "Verify User-Agent header (Stock-Bot/1.0) and network route"
            elif cls_status == UpstoxConnectivityStatus.HTTP_401_AUTH_EXPIRED:
                diag_info["diagnostic"] = "Upstox OAuth2 access token expired or invalid"
                diag_info["operator_action"] = "Regenerate Upstox OAuth2 token via authorized flow"
            elif cls_status == UpstoxConnectivityStatus.HTTP_429_RATE_LIMITED:
                diag_info["diagnostic"] = "Upstox API rate limit exceeded"
                diag_info["operator_action"] = "Back off requests to Upstox API"
            elif cls_status == UpstoxConnectivityStatus.HTTP_5XX_SERVICE_OUTAGE:
                diag_info["diagnostic"] = "Upstox upstream service outage or degradation (5xx)"
                diag_info["operator_action"] = "Wait for Upstox service recovery and check status.upstox.com"
            elif cls_status == UpstoxConnectivityStatus.NETWORK_OR_DNS_TIMEOUT:
                diag_info["diagnostic"] = "Network connectivity or DNS resolution failure"
                diag_info["operator_action"] = "Check host internet connectivity and DNS configuration"
            else:
                diag_info["diagnostic"] = f"Account access probe failed: {msg}"
                diag_info["operator_action"] = "Inspect Upstox API status and credentials"

            report["risk_context_diagnostics"] = diag_info
            if allow_observation and broker_locked and sizing_frozen and p4_sealed:
                report["warnings"].append(
                    f"Live risk-context account check unavailable ({exc}); running in observation/paper mode with live broker locked."
                )
            else:
                report["blockers"].append(f"Live risk-context account check failed: {exc}")
    else:
        report["risk_context_diagnostics"] = {
            "account_accessible": False,
            "status": "SKIPPED",
            "reason": "UPSTOX_ACCESS_TOKEN not present",
            "outbound_ip": outbound_ip,
            "developer_portal_url": "https://account.upstox.com/developer/apps",
        }
        if allow_observation and broker_locked and sizing_frozen and p4_sealed:
            report["warnings"].append(
                "UPSTOX_ACCESS_TOKEN not present; running in observation/paper mode with live broker locked."
            )
        else:
            report["blockers"].append("UPSTOX_ACCESS_TOKEN not present in environment")

    # -------------------------------------------------------------
    # Final Verdict Determination
    # -------------------------------------------------------------
    if report["blockers"]:
        report["overall_verdict"] = "BLOCKED"
    elif report["warnings"] and allow_observation:
        if not report["exchange_calendar"].get("is_today_trading_day"):
            report["overall_verdict"] = "READY_STANDBY (OBSERVATION / MARKET CLOSED)"
        else:
            report["overall_verdict"] = "READY FOR CONTROLLED OBSERVATION (PAPER FALLBACK)"
    elif not report["exchange_calendar"].get("is_today_trading_day"):
        report["overall_verdict"] = "READY_STANDBY (WEEKEND / MARKET CLOSED)"
    else:
        report["overall_verdict"] = "READY FOR CONTROLLED OBSERVATION"

    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="Output raw JSON diagnostic report")
    parser.add_argument("--repo-root", type=Path, default=REPO_ROOT, help="Repository root path")
    parser.add_argument(
        "--allow-observation",
        action="store_true",
        help="Allow launch in observation/paper mode even if live account risk probe fails (requires live broker locked)",
    )
    args = parser.parse_args()

    report = evaluate_readiness(args.repo_root, allow_observation=args.allow_observation)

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
    holiday_str = f" [Holiday: {cal.get('holiday_name')}]" if cal.get("holiday_name") else ""
    print(f"  - Today ({cal.get('current_day')})   : {cal.get('today_date')} (Trading Day: {cal.get('is_today_trading_day')}){holiday_str}")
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
    print("------------------------------------------------------------------")
    print("7. RISK CONTEXT & ACCOUNT ACCESS:")
    for k, v in report.get("risk_context_diagnostics", {}).items():
        print(f"  - {k:<25}: {v}")
    print("==================================================================")

    if report.get("warnings"):
        print("NON-BLOCKING OBSERVATION NOTICES:")
        for w in report["warnings"]:
            print(f"  [!] {w}")
        print("------------------------------------------------------------------")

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

