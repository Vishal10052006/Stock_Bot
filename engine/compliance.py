"""SEBI / NSE 2026 Retail Algo Pre-Flight Compliance Verifier (NSE/INSP/77559).

Verifies before session activation:
1. IPv4 egress matches whitelisted primary/secondary static IP (``HOST_PUBLIC_IP`` /
   ``HOST_SECONDARY_PUBLIC_IP``).
2. Client order rate ceiling <= 8.0 OPS (headroom below NSE 10 OPS unregistered cap).
3. Order modification limit <= 25 modifications per order.
4. Plain MARKET orders disabled (``no_plain_market_orders == True``; marketable limits only).
5. Tech-savvy client undertaking confirmation metadata recorded cleanly.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from typing import Any, Callable, Sequence
from zoneinfo import ZoneInfo

from engine.adapters.base import run_pre_market_self_check

IST = ZoneInfo("Asia/Kolkata")
DEFAULT_COMPLIANCE_LOG_PATH = Path(".stock_bot_runtime/compliance/preflight_log.jsonl")


@dataclass(frozen=True, slots=True)
class ComplianceConfig:
    allowed_static_ips: tuple[str, ...] = ()
    ops_limit: float = 8.0
    max_mods_per_order: int = 25
    no_plain_market_orders: bool = True
    sebi_tech_savvy_undertaking_confirmed: bool = False
    circular_ref: str = "NSE/INSP/77559"

    @classmethod
    def from_env(cls) -> "ComplianceConfig":
        ips: list[str] = []
        for k in ("HOST_PUBLIC_IP", "HOST_SECONDARY_PUBLIC_IP", "ALLOWED_STATIC_IPS"):
            raw = os.environ.get(k, "").strip()
            if raw:
                for tok in raw.split(","):
                    t = tok.strip()
                    if t and t not in ips:
                        ips.append(t)
        raw_undertaking = os.environ.get("SEBI_TECH_SAVVY_UNDERTAKING_CONFIRMED", "false").strip().lower()
        return cls(
            allowed_static_ips=tuple(ips),
            sebi_tech_savvy_undertaking_confirmed=raw_undertaking in {"1", "true", "yes", "on"},
        )


@dataclass(frozen=True, slots=True)
class CompliancePreflightReport:
    ok: bool
    checked_at_utc: str
    circular_ref: str
    egress_ip: str
    static_ip_ok: bool
    ops_limit_ok: bool
    max_mods_ok: bool
    no_plain_market_ok: bool
    sebi_tech_savvy_undertaking_confirmed: bool
    token_valid: bool
    ist_synced: bool
    failed_checks: tuple[str, ...]
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def run_sebi_nse_2026_preflight(
    config: ComplianceConfig | None = None,
    *,
    egress_ip_fetcher: Callable[[], str] | None = None,
    token_validator: Callable[[], bool] | None = None,
    now_ts: datetime | None = None,
    log_path: str | Path | None = DEFAULT_COMPLIANCE_LOG_PATH,
    require_undertaking: bool = False,
) -> CompliancePreflightReport:
    """Execute SEBI/NSE 2026 retail algo compliance pre-flight and persist audit log."""
    cfg = config or ComplianceConfig.from_env()
    ts_now = now_ts or datetime.now(IST)

    base = run_pre_market_self_check(
        allowed_static_ips=cfg.allowed_static_ips,
        egress_ip_fetcher=egress_ip_fetcher,
        token_validator=token_validator,
        now_ts=ts_now,
    )

    failed: list[str] = []
    static_ok = True
    if not base.ok and (base.reason.startswith("STATIC_IP_MISMATCH") or base.reason.startswith("EGRESS_IP_CHECK_FAILED")):
        static_ok = False
        failed.append(base.reason)
    if not base.ist_synced:
        failed.append("IST_TIMEZONE_NOT_SYNCED")
    if not base.token_valid:
        failed.append(base.reason if "TOKEN" in base.reason else "DAILY_TOKEN_INVALID")

    ops_ok = 0.0 < float(cfg.ops_limit) <= 8.0
    if not ops_ok:
        failed.append(f"OPS_LIMIT_EXCEEDS_8_HEADROOM({cfg.ops_limit})")

    mods_ok = 1 <= int(cfg.max_mods_per_order) <= 25
    if not mods_ok:
        failed.append(f"MAX_MODS_EXCEEDS_25({cfg.max_mods_per_order})")

    no_mkt_ok = bool(cfg.no_plain_market_orders)
    if not no_mkt_ok:
        failed.append("PLAIN_MARKET_ORDERS_MUST_BE_DISABLED")

    undertaking_ok = bool(cfg.sebi_tech_savvy_undertaking_confirmed)
    if require_undertaking and not undertaking_ok:
        failed.append("SEBI_TECH_SAVVY_UNDERTAKING_UNCONFIRMED")

    all_ok = len(failed) == 0
    rep = CompliancePreflightReport(
        ok=all_ok,
        checked_at_utc=datetime.now(timezone.utc).isoformat(),
        circular_ref=cfg.circular_ref,
        egress_ip=base.egress_ip,
        static_ip_ok=static_ok,
        ops_limit_ok=ops_ok,
        max_mods_ok=mods_ok,
        no_plain_market_ok=no_mkt_ok,
        sebi_tech_savvy_undertaking_confirmed=undertaking_ok,
        token_valid=base.token_valid,
        ist_synced=base.ist_synced,
        failed_checks=tuple(failed),
        reason="SEBI_NSE_2026_COMPLIANCE_OK" if all_ok else "; ".join(failed),
    )

    if log_path is not None:
        p = Path(log_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rep.to_dict(), sort_keys=True) + "\n")

    return rep


__all__ = [
    "ComplianceConfig",
    "CompliancePreflightReport",
    "DEFAULT_COMPLIANCE_LOG_PATH",
    "run_sebi_nse_2026_preflight",
]
