"""Non-blocking startup hook for Edge Gate continuous validation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import logging
import os
from pathlib import Path
import subprocess
import sys

from backtesting.costs import CostConfig
from backtesting.fills import FillConfig
from market.data.historical.nse_calendar import is_nse_market_guard_active

from .fingerprint import (
    compute_validation_fingerprint,
    current_git_commit,
    dataset_content_hash,
)
from .gate import EdgeGate
from .models import EdgeStatus, GateRules
from .store import EdgeValidationStore

logger = logging.getLogger(__name__)

def is_market_hours_ist(now: datetime | None = None) -> bool:
    """Return True if now falls within NSE market compute guard (08:55-15:40 IST on trading days)."""
    active, _ = is_nse_market_guard_active(now)
    return bool(active)


@dataclass(frozen=True, slots=True)
class StartupHookResult:
    """Immediate non-blocking result of startup_edge_validation."""

    cached_status: EdgeStatus
    launched_background_job: bool
    deferred_market_hours: bool
    cache_hit: bool
    pid: int | None = None


def startup_edge_validation(
    *,
    strategy_id: str = "BaselineStrategy_v1.0",
    policy_version: str = "structure_atr_v1.1",
    dataset_path: str | Path | None = None,
    store: EdgeValidationStore | None = None,
    rules: GateRules | None = None,
    now: datetime | None = None,
    timeout_seconds: int = 300,
    spawn_cmd: list[str] | None = None,
) -> StartupHookResult:
    """Load last EdgeStatus immediately and launch background validation if needed.

    Never blocks startup or UI. Skips if fingerprint cache matches. Defers heavy
    walk-forward during 09:15-15:30 IST.
    """
    store_obj = store or EdgeValidationStore()
    rules_obj = rules or GateRules.from_json()
    gate = EdgeGate(store=store_obj, rules=rules_obj)
    cached_status = gate.status(strategy_id, policy_version, now=now)

    if dataset_path is None or not Path(dataset_path).exists():
        return StartupHookResult(
            cached_status=cached_status,
            launched_background_job=False,
            deferred_market_hours=False,
            cache_hit=False,
        )

    cost_cfg = CostConfig.nse_intraday_upstox()
    slip_cfg = FillConfig.nse_intraday()
    fp = compute_validation_fingerprint(
        dataset_hash=dataset_content_hash(dataset_path),
        cost_config_id=cost_cfg.config_id,
        slippage_config_id=slip_cfg.config_id,
        fill_timing_mode="NEXT_BAR_OPEN",
        fill_delay_bars=0,
        policy_version=policy_version,
        spec_version="1.1",
        code_commit=current_git_commit(),
        rules_version=rules_obj.rules_version,
    )

    if store_obj.latest_by_fingerprint(fp, strategy_id=strategy_id, policy_version=policy_version) is not None:
        return StartupHookResult(
            cached_status=cached_status,
            launched_background_job=False,
            deferred_market_hours=False,
            cache_hit=True,
        )

    if is_market_hours_ist(now):
        logger.info("Deferring heavy Phase 2/EdgeValidation walk-forward until after 15:40 IST market close.")
        return StartupHookResult(
            cached_status=cached_status,
            launched_background_job=False,
            deferred_market_hours=True,
            cache_hit=False,
        )

    cmd = spawn_cmd or [
        sys.executable,
        "-m",
        "edge_validation",
        "run",
        "--strategy",
        strategy_id,
        "--policy",
        policy_version,
        "--dataset",
        str(dataset_path),
        "--timeout",
        str(int(timeout_seconds)),
    ]
    child_env = dict(os.environ)
    child_env.setdefault("OMP_NUM_THREADS", "4")
    child_env.setdefault("OPENBLAS_NUM_THREADS", "4")
    child_env.setdefault("POLARS_MAX_THREADS", "4")
    child_env["STOCK_BOT_LIVE_BROKER_ENABLED"] = "false"
    proc = subprocess.Popen(
        cmd,
        env=child_env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    return StartupHookResult(
        cached_status=cached_status,
        launched_background_job=True,
        deferred_market_hours=False,
        cache_hit=False,
        pid=proc.pid,
    )
