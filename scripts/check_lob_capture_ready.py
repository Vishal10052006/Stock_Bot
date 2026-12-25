"""Pre-Market L2 LOB Observation Readiness Check (08:45 IST).

Verifies:
1. Egress public IP matches HOST_PUBLIC_IP in .env
2. Upstox REST/WebSocket auth token health (flags HTTP 401 / UDAPI1221 static-IP mismatch)
3. UPSTOX_FEED_MODE=full and NIFTY_FUT (NSE_FO|58875) instrument mapping
4. stock-bot-observation.service active status + Parquet output dir disk space & write permissions
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import shutil
import subprocess
from typing import Any, Callable

import httpx

from core.environment import load_environment


@dataclass(frozen=True, slots=True)
class LobReadinessResult:
    ready: bool
    egress_ip: str
    expected_ip: str
    ip_ok: bool
    upstox_auth_ok: bool
    upstox_auth_detail: str
    feed_mode: str
    nifty_fut_key: str
    feed_config_ok: bool
    service_active: bool
    parquet_dir: str
    free_gb: float
    storage_ok: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _ipv4_httpx_client(*, timeout: float = 5.0) -> httpx.Client:
    """Create an httpx client pinned to local IPv4 (AF_INET) so ISP IPv6 cannot trigger UDAPI1221."""
    return httpx.Client(transport=httpx.HTTPTransport(local_address="0.0.0.0"), timeout=timeout)


def _default_fetch_ip() -> str:
    with _ipv4_httpx_client(timeout=5.0) as client:
        resp = client.get("https://api.ipify.org")
        resp.raise_for_status()
        return resp.text.strip()


def _default_check_upstox(token: str) -> tuple[bool, str]:
    if not token:
        return False, "UPSTOX_ACCESS_TOKEN missing in environment/.env"
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    try:
        with _ipv4_httpx_client(timeout=5.0) as client:
            r_prof = client.get("https://api.upstox.com/v2/user/profile", headers=headers)
            if r_prof.status_code == 401:
                body = r_prof.text
                if "UDAPI1221" in body:
                    return False, "HTTP 401 UDAPI1221: Static IP mismatch on Upstox API key"
                return False, "HTTP 401: UPSTOX_ACCESS_TOKEN expired/invalid; refresh daily OAuth token"
            r_prof.raise_for_status()

            r_ws = client.get(
                "https://api.upstox.com/v3/feed/market-data-feed/authorize",
                headers=headers,
            )
            if r_ws.status_code == 401:
                return False, "HTTP 401 on WS authorize endpoint"
            r_ws.raise_for_status()
            return True, "OK"
    except httpx.HTTPError as exc:
        return False, f"Upstox HTTP check failed: {exc}"


def _default_check_service(service_name: str = "stock-bot-observation.service") -> bool:
    try:
        for cmd in (
            ["systemctl", "--user", "is-active", "--quiet", service_name],
            ["systemctl", "is-active", "--quiet", service_name],
        ):
            res = subprocess.run(
                cmd,
                capture_output=True,
                timeout=3.0,
                check=False,
            )
            if res.returncode == 0:
                return True
        return False
    except Exception:
        return False


def run_lob_capture_readiness_check(
    *,
    parquet_dir: str | Path = "data/lob_logs",
    min_free_gb: float = 2.0,
    ip_fetcher: Callable[[], str] | None = None,
    upstox_checker: Callable[[str], tuple[bool, str]] | None = None,
    service_checker: Callable[[], bool] | None = None,
) -> LobReadinessResult:
    load_environment()
    expected_ip = os.environ.get("HOST_PUBLIC_IP", "").strip()
    token = os.environ.get("UPSTOX_ACCESS_TOKEN", "").strip()
    feed_mode = os.environ.get("UPSTOX_FEED_MODE", "").strip().lower()
    nifty_fut_key = os.environ.get("NIFTY_FUT_INSTRUMENT_KEY", "NSE_FO|58875").strip()

    try:
        egress_ip = (ip_fetcher or _default_fetch_ip)()
    except Exception:
        egress_ip = ""

    ip_ok = bool(egress_ip) and (not expected_ip or egress_ip == expected_ip)
    auth_ok, auth_detail = (upstox_checker or _default_check_upstox)(token)
    feed_config_ok = (feed_mode == "full") and (nifty_fut_key == "NSE_FO|58875")
    service_active = (service_checker or _default_check_service)()

    p_dir = Path(parquet_dir)
    p_dir.mkdir(parents=True, exist_ok=True)
    usage = shutil.disk_usage(p_dir)
    free_gb = round(usage.free / (1024 ** 3), 2)
    writable = os.access(p_dir, os.W_OK)
    storage_ok = writable and free_gb >= min_free_gb

    ready = bool(ip_ok and auth_ok and feed_config_ok and service_active and storage_ok)
    return LobReadinessResult(
        ready=ready,
        egress_ip=egress_ip,
        expected_ip=expected_ip,
        ip_ok=ip_ok,
        upstox_auth_ok=auth_ok,
        upstox_auth_detail=auth_detail,
        feed_mode=feed_mode or "UNSET",
        nifty_fut_key=nifty_fut_key,
        feed_config_ok=feed_config_ok,
        service_active=service_active,
        parquet_dir=str(p_dir),
        free_gb=free_gb,
        storage_ok=storage_ok,
    )


if __name__ == "__main__":
    result = run_lob_capture_readiness_check()
    print(json.dumps(result.to_dict(), indent=2))
    raise SystemExit(0 if result.ready else 1)
