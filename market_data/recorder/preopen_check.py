"""08:55 IST pre-open health check for Phase 1 raw market-data recording.

Guarantees:
- Validates read-only safety lock (``STOCK_BOT_LIVE_BROKER_ENABLED != true``),
  Upstox access token validity via ``GET /v2/user/profile``, disk free space,
  NTP clock synchronization/offset, and universe instrument-key mapping.
- Emits a clear operator message on expired/missing token without ever logging
  or exposing credentials.
- Sends failure alerts through ``jarvis.tasks.notifications.TelegramBotSink``
  (with secrets redacted) and returns non-zero on failure.

Does not guarantee:
- Token generation or OAuth login; tokens must be refreshed manually in ``.env``
  when expired.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
import logging
import os
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import time
from typing import Any, Callable
from zoneinfo import ZoneInfo

import requests

from jarvis.tasks.notifications import (
    Notification,
    NotificationSeverity,
    NotificationType,
    TelegramBotSink,
)
from market_data.recorder.auth import (
    UpstoxAuthorizationError,
    read_upstox_access_token,
    redact_secret,
)
from market_data.recorder.universe_loader import (
    DEFAULT_MARKETCALLS_DIR,
    DEFAULT_NIFTY50_LEDGER_PATH,
    DEFAULT_UPSTOX_MASTER_PATH,
    resolve_recorder_universe,
)

logger = logging.getLogger(__name__)
IST = ZoneInfo("Asia/Kolkata")
UPSTOX_PROFILE_URL = "https://api.upstox.com/v2/user/profile"
_NTP_EPOCH_DELTA = 2208988800


@dataclass(frozen=True, slots=True)
class CheckItemResult:
    name: str
    passed: bool
    detail: str
    warning: str | None = None


@dataclass(frozen=True, slots=True)
class PreopenCheckReport:
    timestamp_ist: str
    passed: bool
    checks: tuple[CheckItemResult, ...]
    alert_sent: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "timestamp_ist": self.timestamp_ist,
            "passed": self.passed,
            "alert_sent": self.alert_sent,
            "checks": [
                {
                    "name": c.name,
                    "passed": c.passed,
                    "detail": c.detail,
                    "warning": c.warning,
                }
                for c in self.checks
            ],
        }


def default_ntp_offset_ms(
    server: str = "pool.ntp.org",
    *,
    timeout_seconds: float = 3.0,
) -> float:
    """Measure system clock offset vs NTP in milliseconds (positive = local ahead)."""
    try:
        packet = b"\x1b" + 47 * b"\0"
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(timeout_seconds)
            t1 = time.time()
            sock.sendto(packet, (server, 123))
            data, _ = sock.recvfrom(1024)
            t4 = time.time()
        if len(data) < 48:
            raise RuntimeError("short NTP packet")
        tx_sec, tx_frac = struct.unpack("!2I", data[40:48])
        rx_sec, rx_frac = struct.unpack("!2I", data[32:40])
        t2 = (rx_sec - _NTP_EPOCH_DELTA) + (rx_frac / 2**32)
        t3 = (tx_sec - _NTP_EPOCH_DELTA) + (tx_frac / 2**32)
        offset_s = ((t2 - t1) + (t3 - t4)) / 2.0
        return -offset_s * 1000.0
    except Exception as udp_exc:
        # Fallback: verify OS NTP sync state via timedatectl when UDP 123 is blocked.
        try:
            proc = subprocess.run(
                ["timedatectl", "show", "-p", "NTPSynchronized", "--value"],
                capture_output=True,
                text=True,
                timeout=2.0,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip().lower() == "yes":
                return 0.0
        except Exception:
            pass
        raise RuntimeError(f"NTP probe failed: {udp_exc}") from udp_exc


def verify_upstox_token(
    *,
    timeout_seconds: float = 5.0,
    profile_url: str = UPSTOX_PROFILE_URL,
    http_get: Any = None,
    load_env: bool = False,
) -> CheckItemResult:
    """Validate ``UPSTOX_ACCESS_TOKEN`` via lightweight ``GET /v2/user/profile``."""
    try:
        token = read_upstox_access_token(load_env=load_env)
    except UpstoxAuthorizationError:
        return CheckItemResult(
            name="upstox_token",
            passed=False,
            detail="Upstox token invalid or expired: regenerate before 09:00 IST",
        )

    getter = http_get or requests.get
    try:
        resp = getter(
            profile_url,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
                "User-Agent": "Stock-Bot/1.0",
            },
            timeout=timeout_seconds,
        )
    except Exception as exc:
        safe_exc = redact_secret(str(exc), token)
        return CheckItemResult(
            name="upstox_token",
            passed=False,
            detail=f"Upstox profile check failed ({safe_exc})",
        )

    status = int(getattr(resp, "status_code", 0))
    if status in {401, 403}:
        return CheckItemResult(
            name="upstox_token",
            passed=False,
            detail="Upstox token invalid or expired: regenerate before 09:00 IST",
        )
    if status >= 400 or not getattr(resp, "ok", True):
        return CheckItemResult(
            name="upstox_token",
            passed=False,
            detail=f"Upstox profile endpoint returned HTTP {status}",
        )

    try:
        body = resp.json()
    except Exception:
        return CheckItemResult(
            name="upstox_token",
            passed=False,
            detail="Upstox profile endpoint returned invalid JSON",
        )

    if isinstance(body, dict) and str(body.get("status", "")).lower() == "success":
        return CheckItemResult(
            name="upstox_token",
            passed=True,
            detail="Upstox token verified via /v2/user/profile",
        )
    return CheckItemResult(
        name="upstox_token",
        passed=False,
        detail="Upstox token invalid or expired: regenerate before 09:00 IST",
    )


def _send_failure_telegram_alert(
    report_items: list[CheckItemResult],
    *,
    telegram_sink: TelegramBotSink | None = None,
) -> bool:
    sink = telegram_sink or TelegramBotSink.from_env()
    if sink is None:
        return False

    failed = [c for c in report_items if not c.passed]
    lines = ["Stock_Bot Phase 1 Pre-Open Check FAILED:"]
    for item in failed:
        lines.append(f"- {item.name}: {redact_secret(item.detail)}")
    body = redact_secret("\n".join(lines))

    notif = Notification(
        notification_id=f"PHASE1-PREOPEN-{int(time.time())}",
        notification_type=NotificationType.MARKET_ALERT,
        severity=NotificationSeverity.CRITICAL,
        title="Phase 1 Pre-Open Health Check FAILED",
        message=body,
        timestamp=datetime.now(IST),
        metadata={"telegram": True, "phase": "phase1_preopen"},
    )
    try:
        return bool(sink.deliver(notif))
    except Exception as exc:
        logger.error("Failed to send Telegram pre-open alert: %s", redact_secret(str(exc)))
        return False


def run_preopen_health_check(
    *,
    universe: str = "nifty50",
    as_of_date: date | None = None,
    data_root: Path | str = Path("data"),
    min_free_gb: float = 2.0,
    warn_free_gb: float = 10.0,
    max_clock_offset_ms: float = 2000.0,
    require_ntp: bool = True,
    http_get: Any = None,
    ntp_probe: Callable[[], float] | None = None,
    disk_usage_fn: Callable[[Path], Any] = shutil.disk_usage,
    telegram_sink: TelegramBotSink | None = None,
    ledger_path: Path | str = DEFAULT_NIFTY50_LEDGER_PATH,
    marketcalls_dir: Path | str = DEFAULT_MARKETCALLS_DIR,
    upstox_master_path: Path | str = DEFAULT_UPSTOX_MASTER_PATH,
) -> PreopenCheckReport:
    """Run all 08:55 IST pre-open readiness checks and alert via Telegram on failure."""
    now_ist = datetime.now(IST)
    target_date = as_of_date or now_ist.date()
    results: list[CheckItemResult] = []

    # 1. Read-only live broker safety lock
    broker_enabled = os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").strip().lower()
    if broker_enabled == "true":
        results.append(
            CheckItemResult(
                name="live_broker_lock",
                passed=False,
                detail="STOCK_BOT_LIVE_BROKER_ENABLED must be false in Phase 1",
            )
        )
    else:
        results.append(
            CheckItemResult(
                name="live_broker_lock",
                passed=True,
                detail="STOCK_BOT_LIVE_BROKER_ENABLED=false verified",
            )
        )

    # 2. Upstox token check
    results.append(verify_upstox_token(http_get=http_get))

    # 3. Disk space check
    check_path = Path(data_root)
    check_path.mkdir(parents=True, exist_ok=True)
    usage = disk_usage_fn(check_path)
    free_gb = float(usage.free) / (1024**3)
    disk_warn = None
    if free_gb < min_free_gb:
        results.append(
            CheckItemResult(
                name="disk_space",
                passed=False,
                detail=f"Insufficient free disk at {check_path}: {free_gb:.2f} GiB < {min_free_gb:.2f} GiB",
            )
        )
    else:
        if free_gb < warn_free_gb:
            disk_warn = f"Low disk warning at {check_path}: {free_gb:.2f} GiB < {warn_free_gb:.2f} GiB"
            logger.warning(disk_warn)
        results.append(
            CheckItemResult(
                name="disk_space",
                passed=True,
                detail=f"Free disk {free_gb:.2f} GiB (min={min_free_gb:.2f} GiB)",
                warning=disk_warn,
            )
        )

    # 4. NTP / clock offset check
    probe = ntp_probe or default_ntp_offset_ms
    try:
        offset_ms = float(probe())
        if abs(offset_ms) > max_clock_offset_ms:
            results.append(
                CheckItemResult(
                    name="ntp_clock",
                    passed=False,
                    detail=f"Clock offset {offset_ms:.1f} ms exceeds threshold +/-{max_clock_offset_ms:.1f} ms",
                )
            )
        else:
            results.append(
                CheckItemResult(
                    name="ntp_clock",
                    passed=True,
                    detail=f"Clock offset {offset_ms:.1f} ms within +/-{max_clock_offset_ms:.1f} ms",
                )
            )
    except Exception as exc:
        if require_ntp:
            results.append(
                CheckItemResult(
                    name="ntp_clock",
                    passed=False,
                    detail=f"NTP clock check failed: {exc}",
                )
            )
        else:
            results.append(
                CheckItemResult(
                    name="ntp_clock",
                    passed=True,
                    detail="NTP check skipped (non-required)",
                    warning=str(exc),
                )
            )

    # 5. Instrument-key mapping check
    try:
        plan = resolve_recorder_universe(
            universe=universe,
            as_of_date=target_date,
            ledger_path=ledger_path,
            marketcalls_dir=marketcalls_dir,
            upstox_master_path=upstox_master_path,
            require_complete=True,
        )
        results.append(
            CheckItemResult(
                name="instrument_mapping",
                passed=True,
                detail=(
                    f"Resolved {len(plan.entries)} keys for universe={plan.universe} "
                    f"(effective={plan.effective_date}, shards={len(plan.connections)})"
                ),
                warning=("; ".join(plan.warnings) if plan.warnings else None),
            )
        )
    except Exception as exc:
        results.append(
            CheckItemResult(
                name="instrument_mapping",
                passed=False,
                detail=f"Instrument mapping failed: {exc}",
            )
        )

    passed = all(c.passed for c in results)
    alert_sent = False
    if not passed:
        alert_sent = _send_failure_telegram_alert(results, telegram_sink=telegram_sink)

    return PreopenCheckReport(
        timestamp_ist=now_ist.isoformat(),
        passed=passed,
        checks=tuple(results),
        alert_sent=alert_sent,
    )
