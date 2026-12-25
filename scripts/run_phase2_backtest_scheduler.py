#!/usr/bin/env python3
"""Phase 2 Automated Post-Market / Idle Walk-Forward + CPCV Scheduler.

Guarantees:
- Never runs during NSE market capture hours (08:55-15:40 IST on NSE trading days)
  unless an explicit --offline-test or --ignore-market-guard flag is supplied.
- Enforces host idle headroom (MemAvailable RAM floor & 1-min load ceiling)
  before running heavy Walk-Forward + CPCV validation.
- Pins OMP_NUM_THREADS=4, OPENBLAS_NUM_THREADS=4, and POLARS_MAX_THREADS=4.
- Rejects unregistered / ad-hoc evaluations: requires pre-registration in
  .stock_bot_runtime/hypotheses/hypothesis_registry.jsonl.
- Never opens or evaluates experiments/holdout_split.json and enforces
  PAPER_TRADING=True / STOCK_BOT_LIVE_BROKER_ENABLED=false.
- Atomically writes immutable JSON + Markdown health summaries under
  .stock_bot_runtime/backtest_health/latest_phase2_health.{json,md}.
"""

from __future__ import annotations

import os

# Pin native thread pools BEFORE numerical / DataFrame imports
for _env_key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "POLARS_MAX_THREADS", "MKL_NUM_THREADS"):
    os.environ[_env_key] = "4"
os.environ["STOCK_BOT_LIVE_BROKER_ENABLED"] = "false"
os.environ["PAPER_TRADING"] = "True"

import argparse
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import sys
from typing import Any, Callable, Sequence
from zoneinfo import ZoneInfo

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from edge_validation.models import GateRules
from edge_validation.runner import run_phase2_validation
from edge_validation.store import EdgeValidationStore
from market.data.historical.nse_calendar import NSETradingCalendar, is_nse_market_guard_active
from research.hypothesis.models import HypothesisStatus, StrategyHypothesis
from research.hypothesis.store import (
    DEFAULT_HYPOTHESIS_STORE_PATH,
    HypothesisStore,
    UnregisteredHypothesisError,
)
from scripts.run_autonomous_learning_daemon import SingleInstanceLock
from validation.suite import TRIAL_LEDGER_PATH

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("stock_bot.phase2_scheduler")

_IST = ZoneInfo("Asia/Kolkata")
DEFAULT_HEALTH_DIR = REPO_ROOT / ".stock_bot_runtime" / "backtest_health"
DEFAULT_PHASE2_LOCK_PATH = REPO_ROOT / ".stock_bot_runtime" / "locks" / "phase2_backtest_scheduler.lock"
DEFAULT_DATASET_PATH = REPO_ROOT / "data" / "paper" / "strategy_ready_5m_20220101_20261208.parquet"
DEFAULT_OHLCV_PATH = REPO_ROOT / "data" / "paper" / "ohlcv_5m_20220101_20261208.parquet"


@dataclass(frozen=True, slots=True)
class ComputeHeadroomStatus:
    ok: bool
    available_ram_gb: float
    min_available_ram_gb: float
    load_avg_1m: float
    cpu_count: int
    load_per_cpu: float
    max_load_per_cpu: float
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _read_mem_available_gb() -> float:
    meminfo = Path("/proc/meminfo")
    if meminfo.is_file():
        for line in meminfo.read_text(encoding="utf-8").splitlines():
            if line.startswith("MemAvailable:"):
                kb = float(line.split()[1])
                return kb / (1024.0 * 1024.0)
    # POSIX fallback via sysconf
    try:
        pages = os.sysconf("SC_AVPHYS_PAGES")
        page_sz = os.sysconf("SC_PAGE_SIZE")
        if pages > 0 and page_sz > 0:
            return float(pages * page_sz) / float(1024 ** 3)
    except Exception:
        pass
    return 0.0


def check_compute_headroom(
    *,
    min_available_ram_gb: float = 1.5,
    max_load_per_cpu: float = 0.85,
    mem_reader: Callable[[], float] | None = None,
    load_reader: Callable[[], float] | None = None,
    cpu_count_fn: Callable[[], int | None] | None = None,
) -> ComputeHeadroomStatus:
    """Verify host has sufficient free RAM and idle CPU headroom to avoid swap thrashing."""
    avail_gb = float((mem_reader or _read_mem_available_gb)())
    load1 = float((load_reader or (lambda: os.getloadavg()[0]))())
    cpus = max(1, int((cpu_count_fn or os.cpu_count)() or 1))
    load_per_cpu = load1 / float(cpus)

    if avail_gb < float(min_available_ram_gb):
        return ComputeHeadroomStatus(
            ok=False,
            available_ram_gb=round(avail_gb, 3),
            min_available_ram_gb=float(min_available_ram_gb),
            load_avg_1m=round(load1, 3),
            cpu_count=cpus,
            load_per_cpu=round(load_per_cpu, 3),
            max_load_per_cpu=float(max_load_per_cpu),
            reason=f"LOW_AVAILABLE_RAM ({avail_gb:.2f} GiB < {min_available_ram_gb:.2f} GiB)",
        )
    if load_per_cpu > float(max_load_per_cpu):
        return ComputeHeadroomStatus(
            ok=False,
            available_ram_gb=round(avail_gb, 3),
            min_available_ram_gb=float(min_available_ram_gb),
            load_avg_1m=round(load1, 3),
            cpu_count=cpus,
            load_per_cpu=round(load_per_cpu, 3),
            max_load_per_cpu=float(max_load_per_cpu),
            reason=f"HIGH_CPU_LOAD ({load_per_cpu:.2f} > {max_load_per_cpu:.2f})",
        )
    return ComputeHeadroomStatus(
        ok=True,
        available_ram_gb=round(avail_gb, 3),
        min_available_ram_gb=float(min_available_ram_gb),
        load_avg_1m=round(load1, 3),
        cpu_count=cpus,
        load_per_cpu=round(load_per_cpu, 3),
        max_load_per_cpu=float(max_load_per_cpu),
        reason="HEADROOM_OK",
    )


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    tmp.replace(path)


def _render_health_markdown(payload: dict[str, Any]) -> str:
    lines = [
        "# Phase 2 Automated Backtest & Edge Gate Health Summary",
        "",
        f"- **Generated (IST):** `{payload['generated_at_ist']}`",
        f"- **Status:** `{payload['status']}` (`{payload['reason']}`)",
        f"- **Thread Pins:** `OMP={payload['thread_pins']['OMP_NUM_THREADS']}`, `OPENBLAS={payload['thread_pins']['OPENBLAS_NUM_THREADS']}`, `POLARS={payload['thread_pins']['POLARS_MAX_THREADS']}`",
        f"- **Compute Headroom:** `avail_ram={payload['headroom']['available_ram_gb']} GiB`, `load_per_cpu={payload['headroom']['load_per_cpu']}`",
        f"- **Safety Locks:** `PAPER_TRADING={payload['safety']['PAPER_TRADING']}`, `STOCK_BOT_LIVE_BROKER_ENABLED={payload['safety']['STOCK_BOT_LIVE_BROKER_ENABLED']}`, `holdout_untouched={payload['safety']['holdout_untouched']}`",
        "",
        "| Hypothesis ID | Decision | Entries | Days | Net Exp (bps) | PF | WFE (%) | PBO | DSR |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for item in payload.get("results", []):
        lines.append(
            f"| `{item['hypothesis_id']}` | **{item['decision']}** | {item['entries']} | {item['days']} | "
            f"{item['net_expectancy_bps']:.2f} | {item['profit_factor']:.3f} | "
            f"{item['wfe_pct'] if item['wfe_pct'] is not None else 'N/A'} | "
            f"{item['cpcv_pbo'] if item['cpcv_pbo'] is not None else 'N/A'} | "
            f"{item['dsr'] if item['dsr'] is not None else 'N/A'} |"
        )
    if not payload.get("results"):
        lines.append("| — | — | 0 | 0 | 0.00 | 0.000 | — | — | — |")
    return "\n".join(lines) + "\n"


def _write_health_summary(health_dir: Path, payload: dict[str, Any]) -> tuple[Path, Path]:
    json_path = health_dir / "latest_phase2_health.json"
    md_path = health_dir / "latest_phase2_health.md"
    _atomic_write_text(json_path, json.dumps(payload, indent=2, sort_keys=True) + "\n")
    _atomic_write_text(md_path, _render_health_markdown(payload))
    return json_path, md_path


def _load_dev_dataset(
    dataset_path: Path,
    *,
    ohlcv_path: Path | None = None,
    max_dev_timestamp: str | None = None,
) -> pd.DataFrame:
    if not dataset_path.is_file():
        raise FileNotFoundError(f"Development dataset not found: {dataset_path}")
    df = pd.read_parquet(dataset_path)
    if ohlcv_path is not None and ohlcv_path.is_file() and "volume" not in df.columns:
        ohlcv = pd.read_parquet(ohlcv_path, columns=["timestamp", "symbol", "open", "high", "low", "volume"])
        df = df.merge(ohlcv, on=["timestamp", "symbol"], how="left")
    if max_dev_timestamp:
        ts_utc = pd.to_datetime(df["timestamp"], utc=True)
        cutoff = pd.Timestamp(max_dev_timestamp)
        if cutoff.tzinfo is None:
            cutoff = cutoff.tz_localize("Asia/Kolkata")
        df = df.loc[ts_utc <= cutoff.tz_convert("UTC")].copy(deep=True)
    return df


def _select_pending_hypotheses(
    store: HypothesisStore,
    *,
    explicit_id: str | None = None,
) -> list[StrategyHypothesis]:
    if explicit_id is not None:
        return [store.require_registered(explicit_id)]

    pending: list[StrategyHypothesis] = []
    for h in store.list_all():
        if h.status in {HypothesisStatus.DRAFT, HypothesisStatus.VALIDATED} and bool(h.signal_spec):
            pending.append(h)
    return pending


def run_scheduler_once(
    *,
    now_ist: datetime | None = None,
    ignore_market_guard: bool = False,
    offline_test: bool = False,
    hypothesis_id: str | None = None,
    hypothesis_store_path: Path | str | None = None,
    edge_store_dir: Path | str | None = None,
    trial_ledger_path: Path | str | None = None,
    health_dir: Path | str | None = None,
    dataset_path: Path | str | None = None,
    ohlcv_path: Path | str | None = None,
    max_dev_timestamp: str | None = None,
    min_available_ram_gb: float = 1.5,
    max_load_per_cpu: float = 0.85,
    headroom_checker: Callable[..., ComputeHeadroomStatus] | None = None,
    null_replications: int | None = None,
    force: bool = True,
    calendar: NSETradingCalendar | None = None,
    dataframe_override: pd.DataFrame | None = None,
    rules: GateRules | None = None,
) -> dict[str, Any]:
    """Execute one guarded Phase 2 backtest validation cycle."""
    now_val = now_ist or datetime.now(_IST)
    if now_val.tzinfo is None:
        now_val = now_val.replace(tzinfo=_IST)
    else:
        now_val = now_val.astimezone(_IST)

    eff_health_dir = Path(health_dir or DEFAULT_HEALTH_DIR)
    eff_ledger = Path(trial_ledger_path or TRIAL_LEDGER_PATH)
    hstore = HypothesisStore(hypothesis_store_path or DEFAULT_HYPOTHESIS_STORE_PATH)
    estore = EdgeValidationStore(edge_store_dir)
    rules_obj = rules or GateRules.from_json()

    headroom = (headroom_checker or check_compute_headroom)(
        min_available_ram_gb=min_available_ram_gb,
        max_load_per_cpu=max_load_per_cpu,
    )
    bypass_market = bool(ignore_market_guard or offline_test)
    guard_active, guard_reason = (
        (False, "BYPASSED")
        if bypass_market
        else is_nse_market_guard_active(now_val, calendar=calendar)
    )

    holdout_consumed_exists = (REPO_ROOT / "experiments" / "holdout_consumed.json").exists()
    base_payload: dict[str, Any] = {
        "generated_at_ist": now_val.isoformat(),
        "generated_at_utc": now_val.astimezone(timezone.utc).isoformat(),
        "thread_pins": {
            "OMP_NUM_THREADS": os.environ.get("OMP_NUM_THREADS"),
            "OPENBLAS_NUM_THREADS": os.environ.get("OPENBLAS_NUM_THREADS"),
            "POLARS_MAX_THREADS": os.environ.get("POLARS_MAX_THREADS"),
        },
        "headroom": headroom.to_dict(),
        "safety": {
            "PAPER_TRADING": os.environ.get("PAPER_TRADING", "True"),
            "STOCK_BOT_LIVE_BROKER_ENABLED": os.environ.get("STOCK_BOT_LIVE_BROKER_ENABLED", "false"),
            "holdout_untouched": not holdout_consumed_exists,
        },
        "results": [],
    }

    if guard_active:
        payload = {
            **base_payload,
            "status": "DEFERRED_MARKET_HOURS",
            "reason": guard_reason,
        }
        _write_health_summary(eff_health_dir, payload)
        logger.info("Phase 2 scheduler deferred (%s): inside 08:55-15:40 IST live capture window.", guard_reason)
        return payload

    if not headroom.ok:
        payload = {
            **base_payload,
            "status": "DEFERRED_LOW_HEADROOM",
            "reason": headroom.reason,
        }
        _write_health_summary(eff_health_dir, payload)
        logger.warning("Phase 2 scheduler deferred due to compute headroom: %s", headroom.reason)
        return payload

    # Enforce strict pre-registration before running ANY validation
    selected = _select_pending_hypotheses(hstore, explicit_id=hypothesis_id)
    if not selected:
        payload = {
            **base_payload,
            "status": "NO_PENDING_HYPOTHESES",
            "reason": "No registered pending Phase 2 hypotheses found.",
        }
        _write_health_summary(eff_health_dir, payload)
        logger.info("Phase 2 scheduler idle: no pending registered hypotheses in %s.", hstore.path)
        return payload

    results: list[dict[str, Any]] = []
    for hypo in selected:
        spec = dict(hypo.signal_spec)
        ds_p = Path(str(spec.get("dataset_path") or dataset_path or DEFAULT_DATASET_PATH))
        ohlcv_p = Path(str(spec.get("ohlcv_path") or ohlcv_path or DEFAULT_OHLCV_PATH))
        cutoff = str(spec.get("max_dev_timestamp") or max_dev_timestamp or "") or None
        df = (
            dataframe_override.copy(deep=True)
            if dataframe_override is not None
            else _load_dev_dataset(ds_p, ohlcv_path=ohlcv_p, max_dev_timestamp=cutoff)
        )
        run, status = run_phase2_validation(
            df,
            hypothesis_id=hypo.hypothesis_id,
            hypothesis_store_path=hstore.path,
            store=estore,
            rules=rules_obj,
            trial_ledger_path=eff_ledger,
            folds=int(spec.get("folds", 5)),
            train_ratio=float(spec.get("train_ratio", 0.60)),
            null_replications=null_replications,
            force=force,
        )
        results.append(
            {
                "hypothesis_id": hypo.hypothesis_id,
                "run_id": run.run_id,
                "state": status.state.value,
                "decision": status.decision,
                "reason": status.reason,
                "entries": run.entries,
                "days": run.days,
                "net_expectancy_per_entry": round(run.net_expectancy_per_entry, 4),
                "net_expectancy_bps": round(float(run.net_expectancy_bps or 0.0), 4),
                "ci_lower_bps": run.ci_lower_bps,
                "profit_factor": run.profit_factor,
                "wfe_pct": run.wfe_pct,
                "cpcv_pbo": run.cpcv_pbo,
                "dsr": run.dsr,
                "beats_null": run.beats_null,
                "beats_shifted_placebo": run.beats_shifted_placebo,
                "ambiguous_bar_count": run.ambiguous_bar_count,
                "ambiguous_bar_rate": run.ambiguous_bar_rate,
                "fill_mode_expectancy_gap_bps": run.fill_mode_expectancy_gap_bps,
            }
        )

    payload = {
        **base_payload,
        "status": "COMPLETED",
        "reason": f"Evaluated {len(results)} pre-registered Phase 2 hypothesis/es.",
        "results": results,
    }
    _write_health_summary(eff_health_dir, payload)
    return payload


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Phase 2 Automated Walk-Forward & CPCV Scheduler")
    parser.add_argument("--hypothesis-id", default=None, help="Specific pre-registered hypothesis_id to evaluate")
    parser.add_argument("--hypothesis-store", default=None, help="Override hypothesis_registry.jsonl path")
    parser.add_argument("--edge-store-dir", default=None, help="Override EdgeValidationStore directory")
    parser.add_argument("--trial-ledger", default=None, help="Override experiments/trial_ledger.jsonl path")
    parser.add_argument("--health-dir", default=None, help="Override backtest health summary directory")
    parser.add_argument("--dataset", default=None, help="Override Development parquet dataset path")
    parser.add_argument("--ohlcv", default=None, help="Override OHLCV companion parquet path")
    parser.add_argument("--max-dev-timestamp", default=None, help="Development slice upper timestamp cutoff")
    parser.add_argument("--min-ram-gb", type=float, default=1.5, help="Minimum available host RAM (GiB)")
    parser.add_argument("--max-load-per-cpu", type=float, default=0.85, help="Max 1m load avg per CPU core")
    parser.add_argument("--null-reps", type=int, default=None, help="Override Monte Carlo null replications")
    parser.add_argument("--offline-test", action="store_true", help="Isolated test flag bypassing IST market-hours check")
    parser.add_argument("--ignore-market-guard", action="store_true", help="Bypass 08:55-15:40 IST market-hours guard")
    parser.add_argument("--lock-file", default=None, help="Path to single-instance fcntl lock file")
    args = parser.parse_args(argv)

    lock = SingleInstanceLock(Path(args.lock_file or DEFAULT_PHASE2_LOCK_PATH))
    if not lock.acquire():
        logger.warning("Another Phase 2 scheduler instance holds the lock; exiting cleanly (0).")
        return 0

    try:
        summary = run_scheduler_once(
            ignore_market_guard=args.ignore_market_guard,
            offline_test=args.offline_test,
            hypothesis_id=args.hypothesis_id,
            hypothesis_store_path=args.hypothesis_store,
            edge_store_dir=args.edge_store_dir,
            trial_ledger_path=args.trial_ledger,
            health_dir=args.health_dir,
            dataset_path=args.dataset,
            ohlcv_path=args.ohlcv,
            max_dev_timestamp=args.max_dev_timestamp,
            min_available_ram_gb=args.min_ram_gb,
            max_load_per_cpu=args.max_load_per_cpu,
            null_replications=args.null_reps,
        )
        print(json.dumps(summary, indent=2, sort_keys=True))
        return 0
    except UnregisteredHypothesisError as exc:
        logger.error("Pre-registration enforcement blocked run: %s", exc)
        print(json.dumps({"status": "REJECTED_UNREGISTERED", "error": str(exc)}, indent=2), file=sys.stderr)
        return 2
    finally:
        lock.release()


if __name__ == "__main__":
    raise SystemExit(main())
