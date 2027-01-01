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
- Reads ``dev_end`` dynamically from experiments/holdout_split.json and hard-enforces
  ``trading_date <= dev_end_date`` (asserted before any backtest runs) so Holdout
  bars are never evaluated. Preserves PAPER_TRADING=True / STOCK_BOT_LIVE_BROKER_ENABLED=false.
- Dispatches HYPO-PHASE4-* hypotheses through alpha/features.py + alpha/playbooks.py
  and fails loudly with UNWIRED_HYPOTHESIS_ERROR on unknown signal builders.
- Skips already-evaluated hypotheses on identical data snapshots unless --force is set.
- Atomically writes immutable JSON + Markdown health summaries under
  .stock_bot_runtime/backtest_health/latest_phase2_health.{json,md}.
"""

from __future__ import annotations

import os

# Pin native thread pools BEFORE numerical / DataFrame imports (respecting systemd overrides)
for _env_key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "POLARS_MAX_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_env_key, "2")
os.environ["STOCK_BOT_LIVE_BROKER_ENABLED"] = "false"
os.environ["PAPER_TRADING"] = "True"

import argparse
from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
import gc
import json
import logging
from pathlib import Path
import sys
from typing import Any, Callable, Sequence
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import polars as pl

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from alpha.features import build_phase3_causal_features
from alpha.playbooks import generate_phase4_playbooks
from alpha.router import (
    PHASE4_PLAYBOOK_IDS,
    attach_causal_nifty_alignment,
    route_phase4_playbooks,
)
from backtesting.costs import CostConfig
from backtesting.engine import FillTimingMode
from backtesting.fills import FillConfig
from edge_validation.gate import EdgeGate
from edge_validation.models import EdgeState, EdgeStatus, GateRules, ValidationRun, canonical_strategy_id
from edge_validation.runner import (
    apply_playbook_target_rr_override,
    compute_validation_fingerprint,
    current_git_commit,
    dataset_content_hash,
    run_phase2_validation,
)
from edge_validation.store import EdgeValidationStore
from market.data.historical.nse_calendar import NSETradingCalendar, is_nse_market_guard_active
from research.hypothesis.models import HypothesisStatus, StrategyHypothesis
from research.hypothesis.store import (
    DEFAULT_HYPOTHESIS_STORE_PATH,
    HypothesisStore,
    UnregisteredHypothesisError,
)
from research.hypothesis.variant_queue import (
    DEFAULT_VARIANT_QUEUE_PATH,
    BoundedVariantQueue,
    VariantQueuePolicyError,
    WeeklyQuotaExceededError,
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
DEFAULT_HOLDOUT_SPLIT_PATH = REPO_ROOT / "experiments" / "holdout_split.json"
DEFAULT_DATASET_PATH = REPO_ROOT / "data" / "paper" / "ohlcv_5m_20220101_20261208.parquet"
DEFAULT_OHLCV_PATH = REPO_ROOT / "data" / "paper" / "ohlcv_5m_20220101_20261208.parquet"
DEFAULT_PHASE4_CACHE_DIR = REPO_ROOT / ".stock_bot_runtime" / "cache"


def resolve_default_pit_dataset_path() -> Path:
    """Prefer the 62-stock PIT Nifty 50 parquet dataset when present, else fall back to DEFAULT_OHLCV_PATH."""
    paper_dir = REPO_ROOT / "data" / "paper"
    pit_candidates = sorted(paper_dir.glob("ohlcv_5m_nifty50_pit_*.parquet"))
    if pit_candidates:
        return pit_candidates[-1]
    n50_candidates = sorted(paper_dir.glob("ohlcv_5m_nifty50_*.parquet"))
    if n50_candidates:
        return n50_candidates[-1]
    return DEFAULT_OHLCV_PATH

_BASELINE_STRATEGIES: frozenset[str] = frozenset(
    {
        "BaselineStrategy_v1.0",
        "TrendBreakoutStrategy",
        "baseline_trend_v1",
        "BaselineStrategy",
    }
)

_PB_COL_MAP: dict[str, tuple[str, ...]] = {
    "M1_ORB_WIDE": ("m1_orb_wide_dir", "m1_orb_wide_sl_bps", "m1_orb_wide_tp_bps"),
    "M1_VWAP_MR_RANGE": ("m1_vwap_mr_dir", "m1_vwap_mr_sl_bps", "m1_vwap_mr_tp_bps"),
    "M1_GAP_AND_GO": ("m1_gap_and_go_dir", "m1_gap_and_go_sl_bps", "m1_gap_and_go_tp_bps"),
    "M1_PDH_PDL_SWEEP": ("m1_pdh_pdl_sweep_dir", "m1_pdh_pdl_sweep_sl_bps", "m1_pdh_pdl_sweep_tp_bps"),
    "PHASE4_ROUTED": (
        "playbook_dir",
        "playbook_stop_bps",
        "playbook_target_bps",
        "playbook_trail_atr_mult",
        "playbook_eod_minute",
        "playbook_name",
    ),
}

_BASE_KEEP_COLS: tuple[str, ...] = (
    "timestamp",
    "symbol",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "adj_open",
    "adj_high",
    "adj_low",
    "adj_close",
    "adj_volume",
    "is_corp_action_ex_date",
    "adjustment_factor",
    "regime",
    "regime_probability",
    "higher_high",
    "higher_low",
    "lower_low",
    "lower_high",
    "vwap_distance_pct",
    "rvol_20",
    "atr_14",
    "atr_14_causal",
)


class UnwiredHypothesisError(RuntimeError):
    """Raised when a hypothesis references an unknown or unwired signal builder."""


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


def load_dev_end_date(holdout_split_path: Path | str | None = None) -> str:
    """Read the inclusive Development cutoff date from experiments/holdout_split.json."""
    split_path = Path(holdout_split_path or DEFAULT_HOLDOUT_SPLIT_PATH)
    if not split_path.is_file():
        raise FileNotFoundError(f"Holdout split boundary file missing: {split_path}")
    payload = json.loads(split_path.read_text(encoding="utf-8"))
    raw = str(payload.get("dev_end") or "").strip()
    if not raw:
        raise ValueError(f"Missing 'dev_end' field in {split_path}")
    # Validate strict YYYY-MM-DD date format
    parsed = date.fromisoformat(raw[:10])
    return parsed.isoformat()


def enforce_dev_date_cap(
    df: pd.DataFrame,
    *,
    dev_end_date: str,
    max_dev_timestamp: str | None = None,
) -> tuple[pd.DataFrame, str]:
    """Filter bars strictly to trading_date <= dev_end_date and assert compliance (avoiding redundant deep copies)."""
    if df.empty:
        return df.copy(deep=False), ""

    ts = pd.to_datetime(df["timestamp"])
    already_ist = ts.dt.tz is not None and str(ts.dt.tz) == str(_IST)
    ts_ist = ts if already_ist else (ts.dt.tz_localize(_IST) if ts.dt.tz is None else ts.dt.tz_convert(_IST))

    trading_dates = ts_ist.dt.strftime("%Y-%m-%d")
    mask = trading_dates <= str(dev_end_date)

    if max_dev_timestamp:
        cutoff = pd.Timestamp(max_dev_timestamp)
        if cutoff.tzinfo is None:
            cutoff = cutoff.tz_localize(_IST)
        else:
            cutoff = cutoff.tz_convert(_IST)
        if cutoff.strftime("%Y-%m-%d") > str(dev_end_date):
            raise PermissionError(
                f"Requested max_dev_timestamp={max_dev_timestamp!r} exceeds dev_end_date={dev_end_date!r}"
            )
        mask &= ts_ist <= cutoff

    if bool(mask.all()):
        filtered = df if already_ist else df.copy(deep=False)
        if not already_ist:
            filtered["timestamp"] = ts_ist
        max_bar_date = str(trading_dates.max())
    else:
        filtered = df.loc[mask].copy(deep=False)
        if filtered.empty:
            return filtered, ""
        if not already_ist:
            filtered["timestamp"] = ts_ist.loc[mask]
        max_bar_date = str(trading_dates.loc[mask].max())

    assert max_bar_date <= dev_end_date, (
        f"Holdout leakage blocked: max_bar_date={max_bar_date} > dev_end_date={dev_end_date}"
    )
    return filtered, max_bar_date


def _downcast_float64_to_float32(df: pd.DataFrame) -> pd.DataFrame:
    """Downcast OHLCV/feature float64 columns to float32 to cut RSS ~50% (PnL/equity stays float64)."""
    for col in df.columns:
        if df[col].dtype == np.float64:
            df[col] = df[col].astype(np.float32)
    return df


def _resolve_matching_phase4_cache(
    eff_cache_dir: Path,
    *,
    ds_sha: str,
    dev_end_date: str,
    source_path: Path | None = None,
) -> Path | None:
    end_tag = dev_end_date.replace("-", "")
    if ds_sha:
        exact = sorted(eff_cache_dir.glob(f"phase4_dev_playbooks_{ds_sha[:12]}_*_{end_tag}.parquet"))
        if exact:
            return exact[-1]
    if source_path is None or source_path.resolve() == DEFAULT_OHLCV_PATH.resolve():
        legacy = eff_cache_dir / f"phase4_dev_playbooks_20220101_{end_tag}.parquet"
        if legacy.is_file():
            return legacy
    return None


def _load_parquet_dev_slice(
    parquet_path: Path,
    *,
    columns: Sequence[str] | None,
    dev_end_date: str,
    max_dev_timestamp: str | None = None,
) -> tuple[pd.DataFrame, str]:
    """Read only required columns and filter <= dev_end_date via PyArrow before Pandas conversion."""
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    pf = pq.ParquetFile(parquet_path)
    schema = pf.schema_arrow
    schema_names = list(schema.names)
    keep_cols = [c for c in dict.fromkeys(columns) if c in schema_names] if columns is not None else schema_names
    if "timestamp" in schema_names and "timestamp" not in keep_cols:
        keep_cols.append("timestamp")

    cutoff_utc = pd.Timestamp(f"{dev_end_date}T23:59:59+05:30").tz_convert("UTC").to_pydatetime()
    ts_field = schema.field("timestamp") if "timestamp" in schema_names else None
    has_trading_date = "trading_date" in keep_cols

    chunks: list[pa.Table] = []
    for rg_idx in range(pf.num_row_groups):
        tbl = pf.read_row_group(rg_idx, columns=keep_cols)
        if tbl.num_rows == 0:
            continue
        if has_trading_date:
            mask = pc.less_equal(pc.cast(tbl["trading_date"], pa.string()), pa.scalar(str(dev_end_date)))
            tbl = tbl.filter(mask)
        elif ts_field is not None and pa.types.is_timestamp(ts_field.type):
            cutoff_val = pa.scalar(cutoff_utc, type=pa.timestamp("us", tz="UTC"))
            if ts_field.type.tz:
                cutoff_val = pc.cast(cutoff_val, ts_field.type)
            else:
                cutoff_val = pa.scalar(pd.Timestamp(f"{dev_end_date}T23:59:59").to_pydatetime(), type=ts_field.type)
            tbl = tbl.filter(pc.less_equal(tbl["timestamp"], cutoff_val))
        if tbl.num_rows == 0:
            continue
        # Downcast Float64 OHLCV/feature columns to Float32 in Arrow before Pandas transfer
        new_cols = []
        new_names = []
        for idx, field in enumerate(tbl.schema):
            col_arr = tbl.column(idx)
            if pa.types.is_float64(field.type):
                col_arr = pc.cast(col_arr, pa.float32())
            new_cols.append(col_arr)
            new_names.append(field.name)
        chunks.append(pa.Table.from_arrays(new_cols, names=new_names))
        del tbl

    if not chunks:
        return pd.DataFrame(columns=keep_cols), ""
    full_tbl = pa.concat_tables(chunks, promote_options="default")
    del chunks
    pdf = full_tbl.to_pandas(self_destruct=True)
    del full_tbl
    gc.collect()
    return enforce_dev_date_cap(pdf, dev_end_date=dev_end_date, max_dev_timestamp=max_dev_timestamp)


def _read_mem_available_gb() -> float:
    meminfo = Path("/proc/meminfo")
    if meminfo.is_file():
        for line in meminfo.read_text(encoding="utf-8").splitlines():
            if line.startswith("MemAvailable:"):
                kb = float(line.split()[1])
                return kb / (1024.0 * 1024.0)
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
        f"- **Development Cap:** `dev_end_date_cap={payload.get('dev_end_date_cap')}`, `max_bar_date={payload.get('max_bar_date') or 'N/A'}`",
        f"- **Thread Pins:** `OMP={payload['thread_pins']['OMP_NUM_THREADS']}`, `OPENBLAS={payload['thread_pins']['OPENBLAS_NUM_THREADS']}`, `POLARS={payload['thread_pins']['POLARS_MAX_THREADS']}`",
        f"- **Compute Headroom:** `avail_ram={payload['headroom']['available_ram_gb']} GiB`, `load_per_cpu={payload['headroom']['load_per_cpu']}`",
        f"- **Safety Locks:** `PAPER_TRADING={payload['safety']['PAPER_TRADING']}`, `STOCK_BOT_LIVE_BROKER_ENABLED={payload['safety']['STOCK_BOT_LIVE_BROKER_ENABLED']}`, `holdout_untouched={payload['safety']['holdout_untouched']}`",
        "",
        "| Hypothesis ID | Decision | Entries | Days | Max Date | Net Exp (bps) | PF | WFE (%) | PBO | DSR |",
        "| --- | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for item in payload.get("results", []):
        lines.append(
            f"| `{item['hypothesis_id']}` | **{item['decision']}** | {item['entries']} | {item['days']} | "
            f"{item.get('max_bar_date') or '—'} | {item['net_expectancy_bps']:.2f} | {item['profit_factor']:.3f} | "
            f"{item['wfe_pct'] if item['wfe_pct'] is not None else 'N/A'} | "
            f"{item['cpcv_pbo'] if item['cpcv_pbo'] is not None else 'N/A'} | "
            f"{item['dsr'] if item['dsr'] is not None else 'N/A'} |"
        )
    if not payload.get("results"):
        lines.append("| — | — | 0 | 0 | — | 0.00 | 0.000 | — | — | — |")
    vq = payload.get("variant_queue")
    if isinstance(vq, dict):
        lines.extend(
            [
                "",
                "## Bounded Weekly Variant Queue",
                "",
                f"- **ISO Week:** `{vq.get('iso_week')}` (`{vq.get('weekly_used')}/{vq.get('weekly_cap')}` auto-generated)",
                f"- **Queue Paused:** `{vq.get('queue_paused')}`",
                f"- **Counts:** `pending={vq.get('pending_count')}`, `interrupted={vq.get('interrupted_count')}`, `completed={vq.get('completed_count')}`",
            ]
        )
    return "\n".join(lines) + "\n"


def _write_health_summary(health_dir: Path, payload: dict[str, Any]) -> tuple[Path, Path]:
    json_path = health_dir / "latest_phase2_health.json"
    md_path = health_dir / "latest_phase2_health.md"
    _atomic_write_text(json_path, json.dumps(payload, indent=2, sort_keys=True) + "\n")
    _atomic_write_text(md_path, _render_health_markdown(payload))
    return json_path, md_path


def _resolve_hypothesis_dispatch(hypo: StrategyHypothesis) -> tuple[str, str | None]:
    """Identify the registered signal builder for a hypothesis or fail loudly."""
    spec = dict(hypo.signal_spec or {})
    pb_raw = str(spec.get("playbook_id") or "").strip()
    strat_raw = str(spec.get("strategy_id") or "").strip()
    supported_pbs = set(PHASE4_PLAYBOOK_IDS) | {"PHASE4_ROUTED"}

    if pb_raw:
        if pb_raw in supported_pbs:
            return "phase4_playbook", pb_raw
        raise UnwiredHypothesisError(
            f"Unsupported playbook_id={pb_raw!r} on hypothesis {hypo.hypothesis_id!r}"
        )

    if hypo.hypothesis_id.startswith("HYPO-PHASE4-"):
        if strat_raw in supported_pbs:
            return "phase4_playbook", strat_raw
        raise UnwiredHypothesisError(
            f"Missing valid Phase 4 playbook_id/strategy_id on {hypo.hypothesis_id!r} (strategy_id={strat_raw!r})"
        )

    if strat_raw in supported_pbs:
        return "phase4_playbook", strat_raw

    if strat_raw in _BASELINE_STRATEGIES:
        return "baseline", None

    raise UnwiredHypothesisError(
        f"UNWIRED_HYPOTHESIS_ERROR: hypothesis={hypo.hypothesis_id!r} strategy_id={strat_raw!r} has no registered signal builder"
    )


def _prepare_phase4_matrix(
    raw_df: pd.DataFrame,
    *,
    dev_end_date: str,
    include_routed: bool = False,
) -> tuple[pd.DataFrame, str]:
    """Build strictly causal Phase 3+4 matrix on Dev-capped 5m OHLCV bars."""
    capped_df, max_bar_date = enforce_dev_date_cap(raw_df, dev_end_date=dev_end_date)
    if capped_df.empty:
        return capped_df, ""

    # Already computed? Assert Dev date boundary and return cleanly.
    has_all_pb_cols = all(f"{c}" in capped_df.columns for c in ("m1_orb_wide_dir", "m1_vwap_mr_dir", "m1_gap_and_go_dir", "m1_pdh_pdl_sweep_dir"))
    if has_all_pb_cols and (not include_routed or "playbook_dir" in capped_df.columns):
        return capped_df, max_bar_date

    sym_u = capped_df["symbol"].astype(str).str.strip().str.upper()
    bench_df = capped_df[sym_u.isin({"NIFTY 50", "NIFTY_50", "NIFTY50"})].copy()
    eq_df = capped_df[~sym_u.isin({"NIFTY 50", "NIFTY_50", "NIFTY50"})].copy()
    if eq_df.empty:
        eq_df = capped_df.copy()

    feat_df = build_phase3_causal_features(
        eq_df,
        include_corporate_actions=True,
        attach_screener=True,
        attach_regime=True,
    )
    feat_with_nifty = attach_causal_nifty_alignment(feat_df, benchmark_df=bench_df if not bench_df.empty else None)
    pb_df = generate_phase4_playbooks(feat_with_nifty)
    if include_routed:
        pb_df = route_phase4_playbooks(pb_df)

    if "regime" not in pb_df.columns:
        pb_df["regime"] = np.where(
            pd.to_numeric(pb_df.get("vwap_distance_pct", 0.0), errors="coerce").fillna(0.0) >= 0.0,
            "TREND_UP",
            "TREND_DOWN",
        )
    if "regime_probability" not in pb_df.columns:
        pb_df["regime_probability"] = 0.80

    pb_capped, final_max_date = enforce_dev_date_cap(pb_df, dev_end_date=dev_end_date)
    return pb_capped, final_max_date


def _load_dev_dataset(
    dataset_path: Path,
    *,
    ohlcv_path: Path | None = None,
    dev_end_date: str,
    max_dev_timestamp: str | None = None,
) -> tuple[pd.DataFrame, str]:
    if not dataset_path.is_file():
        raise FileNotFoundError(f"Development dataset not found: {dataset_path}")
    df = pd.read_parquet(dataset_path)
    capped_df, max_bar_date = enforce_dev_date_cap(
        df,
        dev_end_date=dev_end_date,
        max_dev_timestamp=max_dev_timestamp,
    )
    if ohlcv_path is not None and ohlcv_path.is_file() and "volume" not in capped_df.columns:
        ohlcv_raw = pd.read_parquet(ohlcv_path, columns=["timestamp", "symbol", "open", "high", "low", "volume"])
        ohlcv_capped, _ = enforce_dev_date_cap(
            ohlcv_raw,
            dev_end_date=dev_end_date,
            max_dev_timestamp=max_dev_timestamp,
        )
        capped_df = capped_df.merge(ohlcv_capped, on=["timestamp", "symbol"], how="left")
        capped_df, max_bar_date = enforce_dev_date_cap(capped_df, dev_end_date=dev_end_date)
    return capped_df, max_bar_date


def _slice_phase4_playbook_df(pb_base_df: pd.DataFrame, *, playbook_id: str) -> pd.DataFrame:
    keep_base = [c for c in _BASE_KEEP_COLS if c in pb_base_df.columns]
    pb_cols = [c for c in _PB_COL_MAP.get(playbook_id, ()) if c in pb_base_df.columns]
    return pb_base_df[keep_base + pb_cols]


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


def _snapshot_cache_key(
    *,
    hypothesis_id: str,
    strategy_id: str,
    policy_version: str,
    dataset_hash: str,
    cost_config_id: str,
    slippage_config_id: str,
    rules_version: str,
) -> str:
    return "|".join(
        [
            hypothesis_id,
            strategy_id,
            policy_version,
            dataset_hash,
            cost_config_id,
            slippage_config_id,
            rules_version,
        ]
    )


def _find_cached_run_for_snapshot(
    *,
    estore: EdgeValidationStore,
    health_dir: Path,
    hypothesis_id: str,
    strategy_id: str,
    policy_version: str,
    dataset_hash: str,
    max_bar_ts_utc: str,
    dev_end_date: str,
    cost_profile: str,
    cost_config_id: str,
    slippage_config_id: str,
    fill_timing_mode: str,
    fill_delay_bars: int,
    sizing_policy: str,
    cap_frac: float,
    max_conc: int,
    rules_version: str,
) -> ValidationRun | None:
    """Find an existing non-zero, non-Holdout run matching this exact data snapshot."""
    fp = compute_validation_fingerprint(
        dataset_hash=dataset_hash,
        cost_config_id=cost_config_id,
        slippage_config_id=slippage_config_id,
        fill_timing_mode=fill_timing_mode,
        fill_delay_bars=fill_delay_bars,
        policy_version=f"{policy_version}:{sizing_policy}:{cap_frac}:{max_conc}",
        spec_version="1.1",
        code_commit=current_git_commit(),
        rules_version=rules_version,
    )
    exact = estore.latest_by_fingerprint(fp, strategy_id=strategy_id, policy_version=policy_version)
    if exact is not None and int(exact.entries) > 0:
        exact_date = pd.Timestamp(exact.data_as_of).tz_convert(_IST).strftime("%Y-%m-%d")
        if exact_date <= dev_end_date:
            return exact

    snap_index_path = health_dir / "evaluated_snapshots.json"
    snap_key = _snapshot_cache_key(
        hypothesis_id=hypothesis_id,
        strategy_id=strategy_id,
        policy_version=policy_version,
        dataset_hash=dataset_hash,
        cost_config_id=cost_config_id,
        slippage_config_id=slippage_config_id,
        rules_version=rules_version,
    )
    recorded_run_id: str | None = None
    if snap_index_path.is_file():
        try:
            snap_map = json.loads(snap_index_path.read_text(encoding="utf-8"))
            if isinstance(snap_map, dict) and snap_key in snap_map:
                recorded_run_id = str(snap_map[snap_key])
            elif isinstance(snap_map, dict) and any(k.startswith(f"{hypothesis_id}|{strategy_id}|{policy_version}|") for k in snap_map):
                # Same hypothesis already registered with a DIFFERENT dataset hash -> do not reuse stale legacy run
                return None
        except Exception:
            pass

    try:
        runs = estore.load_runs(strategy_id=strategy_id, policy_version=policy_version)
    except Exception:
        return None

    for candidate in reversed(runs):
        if int(candidate.entries) <= 0 or candidate.error:
            continue
        if candidate.hypothesis_id != hypothesis_id:
            continue
        cand_date = pd.Timestamp(candidate.data_as_of).tz_convert(_IST).strftime("%Y-%m-%d")
        if cand_date > dev_end_date:
            continue
        if recorded_run_id is not None:
            if candidate.run_id == recorded_run_id:
                return candidate
            continue
        if (
            candidate.data_as_of == max_bar_ts_utc
            and candidate.cost_profile == cost_profile
            and candidate.slippage_source == slippage_config_id
            and candidate.rules_version == rules_version
        ):
            return candidate
    return None


def _record_evaluated_snapshot(health_dir: Path, snap_key: str, run_id: str) -> None:
    snap_index_path = health_dir / "evaluated_snapshots.json"
    snap_map: dict[str, str] = {}
    if snap_index_path.is_file():
        try:
            raw = json.loads(snap_index_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                snap_map = {str(k): str(v) for k, v in raw.items()}
        except Exception:
            snap_map = {}
    snap_map[snap_key] = run_id
    _atomic_write_text(snap_index_path, json.dumps(snap_map, indent=2, sort_keys=True) + "\n")


def _result_from_run(
    *,
    hypothesis_id: str,
    run: ValidationRun,
    status: Any,
    max_bar_date: str,
    skipped_already_evaluated: bool = False,
) -> dict[str, Any]:
    return {
        "hypothesis_id": hypothesis_id,
        "run_id": run.run_id,
        "state": status.state.value,
        "decision": status.decision,
        "reason": status.reason,
        "entries": int(run.entries),
        "days": int(run.days),
        "max_bar_date": max_bar_date,
        "net_expectancy_per_entry": round(float(run.net_expectancy_per_entry), 4),
        "net_expectancy_bps": round(float(run.net_expectancy_bps or 0.0), 4),
        "ci_lower_bps": run.ci_lower_bps,
        "profit_factor": run.profit_factor,
        "wfe_pct": run.wfe_pct,
        "cpcv_pbo": run.cpcv_pbo,
        "dsr": run.dsr,
        "beats_null": bool(run.beats_null),
        "beats_shifted_placebo": bool(run.beats_shifted_placebo),
        "ambiguous_bar_count": int(run.ambiguous_bar_count),
        "ambiguous_bar_rate": float(run.ambiguous_bar_rate),
        "fill_mode_expectancy_gap_bps": run.fill_mode_expectancy_gap_bps,
        "skipped_already_evaluated": skipped_already_evaluated,
    }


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
    holdout_split_path: Path | str | None = None,
    phase4_cache_dir: Path | str | None = None,
    max_dev_timestamp: str | None = None,
    min_available_ram_gb: float = 1.5,
    max_load_per_cpu: float = 0.85,
    headroom_checker: Callable[..., ComputeHeadroomStatus] | None = None,
    null_replications: int | None = None,
    force: bool = False,
    calendar: NSETradingCalendar | None = None,
    dataframe_override: pd.DataFrame | None = None,
    rules: GateRules | None = None,
    rules_profile: str | None = None,
    variant_queue_path: Path | str | None = None,
) -> dict[str, Any]:
    """Execute one guarded Phase 2 backtest validation cycle."""
    now_val = now_ist or datetime.now(_IST)
    if now_val.tzinfo is None:
        now_val = now_val.replace(tzinfo=_IST)
    else:
        now_val = now_val.astimezone(_IST)

    dev_end_date = load_dev_end_date(holdout_split_path)
    eff_health_dir = Path(health_dir or DEFAULT_HEALTH_DIR)
    eff_ledger = Path(trial_ledger_path or TRIAL_LEDGER_PATH)
    eff_cache_dir = Path(phase4_cache_dir or DEFAULT_PHASE4_CACHE_DIR)
    hstore = HypothesisStore(hypothesis_store_path or DEFAULT_HYPOTHESIS_STORE_PATH)
    estore = EdgeValidationStore(edge_store_dir)
    rules_obj = rules or (
        GateRules.from_profile(rules_profile)
        if rules_profile is not None
        else GateRules.from_json()
    )
    vq = BoundedVariantQueue(
        variant_queue_path or DEFAULT_VARIANT_QUEUE_PATH,
        hypothesis_store=hstore,
    )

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
        "dev_end_date_cap": dev_end_date,
        "max_bar_date": None,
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
        "variant_queue": vq.status_snapshot(now_ist=now_val),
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

    # Fail loudly BEFORE writing any bogus 0-entry trials if any hypothesis lacks a wired builder
    dispatch_plan: list[tuple[StrategyHypothesis, str, str | None]] = []
    for hypo in selected:
        try:
            kind, playbook_id = _resolve_hypothesis_dispatch(hypo)
        except UnwiredHypothesisError as exc:
            err_msg = str(exc)
            logger.error("%s", err_msg)
            payload = {
                **base_payload,
                "status": "UNWIRED_HYPOTHESIS_ERROR",
                "reason": err_msg,
                "results": [
                    {
                        "hypothesis_id": hypo.hypothesis_id,
                        "run_id": None,
                        "state": "UNWIRED_HYPOTHESIS_ERROR",
                        "decision": "UNWIRED_HYPOTHESIS_ERROR",
                        "reason": err_msg,
                        "entries": 0,
                        "days": 0,
                        "max_bar_date": None,
                        "net_expectancy_per_entry": 0.0,
                        "net_expectancy_bps": 0.0,
                        "ci_lower_bps": 0.0,
                        "profit_factor": 0.0,
                        "wfe_pct": None,
                        "cpcv_pbo": None,
                        "dsr": None,
                        "beats_null": False,
                        "beats_shifted_placebo": False,
                        "ambiguous_bar_count": 0,
                        "ambiguous_bar_rate": 0.0,
                        "fill_mode_expectancy_gap_bps": 0.0,
                        "skipped_already_evaluated": False,
                    }
                ],
            }
            _write_health_summary(eff_health_dir, payload)
            return payload
        dispatch_plan.append((hypo, kind, playbook_id))

    phase4_matrix_cache: dict[tuple[str, bool], tuple[pd.DataFrame, str]] = {}
    results: list[dict[str, Any]] = []
    observed_max_dates: list[str] = []

    for hypo, kind, playbook_id in dispatch_plan:
        spec = dict(hypo.signal_spec)
        cutoff = str(spec.get("max_dev_timestamp") or max_dev_timestamp or "") or None

        if dataframe_override is not None:
            raw_capped, max_bar_date = enforce_dev_date_cap(
                dataframe_override,
                dev_end_date=dev_end_date,
                max_dev_timestamp=cutoff,
            )
            if kind == "phase4_playbook":
                assert playbook_id is not None
                df_eval, max_bar_date = _prepare_phase4_matrix(
                    raw_capped,
                    dev_end_date=dev_end_date,
                    include_routed=(playbook_id == "PHASE4_ROUTED"),
                )
                df_eval = _slice_phase4_playbook_df(df_eval, playbook_id=playbook_id)
            else:
                df_eval = raw_capped
        elif kind == "phase4_playbook":
            assert playbook_id is not None
            explicit_ds = spec.get("dataset_path") or dataset_path
            cache_pq = eff_cache_dir / f"phase4_dev_playbooks_20220101_{dev_end_date.replace('-', '')}.parquet"
            include_routed = playbook_id == "PHASE4_ROUTED"
            cache_key = (str(explicit_ds or cache_pq), include_routed)
            if cache_key in phase4_matrix_cache:
                pb_base_df, max_bar_date = phase4_matrix_cache[cache_key]
            elif explicit_ds is None and cutoff is None and cache_pq.is_file():
                cached_raw = pd.read_parquet(cache_pq)
                pb_base_df, max_bar_date = enforce_dev_date_cap(cached_raw, dev_end_date=dev_end_date)
                if include_routed and "playbook_dir" not in pb_base_df.columns:
                    pb_base_df = route_phase4_playbooks(pb_base_df)
                phase4_matrix_cache[cache_key] = (pb_base_df, max_bar_date)
            else:
                src_p = Path(str(explicit_ds or ohlcv_path or DEFAULT_OHLCV_PATH))
                raw_capped, max_bar_date = _load_dev_dataset(
                    src_p,
                    ohlcv_path=Path(str(spec.get("ohlcv_path") or ohlcv_path or DEFAULT_OHLCV_PATH)),
                    dev_end_date=dev_end_date,
                    max_dev_timestamp=cutoff,
                )
                pb_base_df, max_bar_date = _prepare_phase4_matrix(
                    raw_capped,
                    dev_end_date=dev_end_date,
                    include_routed=include_routed,
                )
                phase4_matrix_cache[cache_key] = (pb_base_df, max_bar_date)
            df_eval = _slice_phase4_playbook_df(pb_base_df, playbook_id=playbook_id)
        else:
            ds_p = Path(str(spec.get("dataset_path") or dataset_path or DEFAULT_DATASET_PATH))
            ohlcv_p = Path(str(spec.get("ohlcv_path") or ohlcv_path or DEFAULT_OHLCV_PATH))
            df_eval, max_bar_date = _load_dev_dataset(
                ds_p,
                ohlcv_path=ohlcv_p,
                dev_end_date=dev_end_date,
                max_dev_timestamp=cutoff,
            )

        if max_bar_date:
            assert max_bar_date <= dev_end_date, (
                f"Holdout leakage blocked before backtest: {max_bar_date} > {dev_end_date}"
            )
            observed_max_dates.append(max_bar_date)

        if kind == "phase4_playbook" and "target_reward_risk" in spec:
            df_eval = apply_playbook_target_rr_override(
                df_eval,
                playbook_id=playbook_id,
                target_reward_risk=float(spec["target_reward_risk"]),
            )

        eff_strategy_id = canonical_strategy_id(str(spec.get("strategy_id") or playbook_id or "BaselineStrategy_v1.0"))
        eff_policy_version = str(spec.get("policy_version") or ("phase4_v1" if kind == "phase4_playbook" else "structure_atr_v1.1"))
        eff_timing = FillTimingMode(str(spec.get("fill_timing_mode", "NEXT_BAR_OPEN")))
        eff_delay = int(spec.get("fill_delay_bars", 0))
        eff_sizing_policy = str(spec.get("sizing_policy") or "advisory_clamped_v1")
        eff_cap_frac = float(spec.get("advisory_position_cap_fraction", 0.75))
        eff_max_conc = int(spec.get("advisory_max_concurrent_positions", 1))
        eff_equity = float(spec.get("starting_equity", 20_000.0 if kind == "phase4_playbook" else 100_000.0))
        eff_cost = CostConfig.for_profile(hypo.cost_preset or rules_obj.cost_profile)
        eff_fill = FillConfig.from_conservative_tier(
            tier=hypo.slippage_tier or rules_obj.slippage_tier,
            notional_inr=eff_equity,
        )

        # Skip re-evaluation on identical data snapshot unless --force is passed
        ds_hash = dataset_content_hash(df_eval) if not df_eval.empty else ""
        max_bar_ts_utc = (
            pd.to_datetime(df_eval["timestamp"], utc=True).max().isoformat()
            if not df_eval.empty
            else ""
        )
        eff_cost_profile = str(hypo.cost_preset or rules_obj.cost_profile)
        snap_key = _snapshot_cache_key(
            hypothesis_id=hypo.hypothesis_id,
            strategy_id=eff_strategy_id,
            policy_version=eff_policy_version,
            dataset_hash=ds_hash,
            cost_config_id=eff_cost.config_id,
            slippage_config_id=eff_fill.config_id,
            rules_version=rules_obj.rules_version,
        )

        if not force and not df_eval.empty:
            cached = _find_cached_run_for_snapshot(
                estore=estore,
                health_dir=eff_health_dir,
                hypothesis_id=hypo.hypothesis_id,
                strategy_id=eff_strategy_id,
                policy_version=eff_policy_version,
                dataset_hash=ds_hash,
                max_bar_ts_utc=max_bar_ts_utc,
                dev_end_date=dev_end_date,
                cost_profile=eff_cost_profile,
                cost_config_id=eff_cost.config_id,
                slippage_config_id=eff_fill.config_id,
                fill_timing_mode=eff_timing.value,
                fill_delay_bars=eff_delay,
                sizing_policy=eff_sizing_policy,
                cap_frac=eff_cap_frac,
                max_conc=eff_max_conc,
                rules_version=rules_obj.rules_version,
            )
            if cached is not None:
                _record_evaluated_snapshot(eff_health_dir, snap_key, cached.run_id)
                gate = EdgeGate(store=estore, rules=rules_obj)
                failures = gate._candidate_failures(cached)
                if not failures and not cached.error and cached.calendar_ok:
                    cached_status = gate.status(eff_strategy_id, eff_policy_version)
                else:
                    cached_status = EdgeStatus(
                        strategy_id=eff_strategy_id,
                        policy_version=eff_policy_version,
                        state=EdgeState.REJECTED,
                        run_id=cached.run_id,
                        valid_as_of=cached.data_as_of,
                        fingerprint=cached.fingerprint,
                        rules_version=rules_obj.rules_version,
                        reason=f"Rejected (never reached CANDIDATE): {'; '.join(failures) if failures else (cached.error or 'CALENDAR_FAIL')}",
                    )
                logger.info(
                    "Skipping already-evaluated hypothesis %s on identical Dev snapshot (%s, entries=%d).",
                    hypo.hypothesis_id,
                    cached.run_id,
                    cached.entries,
                )
                results.append(
                    _result_from_run(
                        hypothesis_id=hypo.hypothesis_id,
                        run=cached,
                        status=cached_status,
                        max_bar_date=max_bar_date,
                        skipped_already_evaluated=True,
                    )
                )
                continue

        default_train_ratio = 0.50 if kind == "phase4_playbook" else 0.60
        default_allow_gaps = True if kind == "phase4_playbook" else False
        run, status = run_phase2_validation(
            df_eval,
            hypothesis_id=hypo.hypothesis_id,
            hypothesis_store_path=hstore.path,
            store=estore,
            rules=rules_obj,
            trial_ledger_path=eff_ledger,
            starting_equity=eff_equity,
            folds=int(spec.get("folds", 5)),
            train_ratio=float(spec.get("train_ratio", default_train_ratio)),
            allow_internal_gaps=bool(spec.get("allow_internal_gaps", default_allow_gaps)),
            null_replications=null_replications,
            force=force,
        )
        if not df_eval.empty:
            _record_evaluated_snapshot(eff_health_dir, snap_key, run.run_id)
        results.append(
            _result_from_run(
                hypothesis_id=hypo.hypothesis_id,
                run=run,
                status=status,
                max_bar_date=max_bar_date,
                skipped_already_evaluated=False,
            )
        )

    payload = {
        **base_payload,
        "max_bar_date": max(observed_max_dates) if observed_max_dates else None,
        "status": "COMPLETED",
        "reason": f"Evaluated/verified {len(results)} pre-registered Phase 2 hypothesis/es (dev <= {dev_end_date}).",
        "results": results,
    }
    _write_health_summary(eff_health_dir, payload)
    return payload


def _find_existing_trial_record(
    trial_ledger_path: Path,
    *,
    hypothesis_id: str,
    dataset_sha256: str | None = None,
) -> dict[str, Any] | None:
    """Return latest trial ledger entry for hypothesis_id (matching dataset_sha256 when provided)."""
    if not trial_ledger_path.is_file():
        return None
    match: dict[str, Any] | None = None
    for raw_line in trial_ledger_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if rec.get("hypothesis_id") != hypothesis_id:
            continue
        if dataset_sha256 and rec.get("dataset_sha256") and rec.get("dataset_sha256") != dataset_sha256:
            continue
        match = rec
    return match


def _compute_file_sha256_fast(path: Path) -> str:
    import hashlib

    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def run_variant_queue_cycle(
    *,
    now_ist: datetime | None = None,
    ignore_market_guard: bool = False,
    offline_test: bool = False,
    variant_queue_path: Path | str | None = None,
    hypothesis_store_path: Path | str | None = None,
    edge_store_dir: Path | str | None = None,
    trial_ledger_path: Path | str | None = None,
    health_dir: Path | str | None = None,
    dataset_path: Path | str | None = None,
    ohlcv_path: Path | str | None = None,
    holdout_split_path: Path | str | None = None,
    phase4_cache_dir: Path | str | None = None,
    min_available_ram_gb: float = 1.5,
    max_load_per_cpu: float = 0.85,
    headroom_checker: Callable[..., ComputeHeadroomStatus] | None = None,
    null_replications: int | None = None,
    rules: GateRules | None = None,
    rules_profile: str = "v1",
    max_jobs: int = 2,
    calendar: NSETradingCalendar | None = None,
    dataframe_override: pd.DataFrame | None = None,
) -> dict[str, Any]:
    """Process PENDING / INTERRUPTED bounded variant-queue jobs with crash-safe resume & Dev lock."""
    now_val = now_ist or datetime.now(_IST)
    if now_val.tzinfo is None:
        now_val = now_val.replace(tzinfo=_IST)
    else:
        now_val = now_val.astimezone(_IST)

    dev_end_date = load_dev_end_date(holdout_split_path)
    eff_health_dir = Path(health_dir or DEFAULT_HEALTH_DIR)
    eff_ledger = Path(trial_ledger_path or TRIAL_LEDGER_PATH)
    eff_cache_dir = Path(phase4_cache_dir or DEFAULT_PHASE4_CACHE_DIR)
    hstore = HypothesisStore(hypothesis_store_path or DEFAULT_HYPOTHESIS_STORE_PATH)
    estore = EdgeValidationStore(edge_store_dir)
    rules_obj = rules or GateRules.from_profile(rules_profile)
    if rules_obj.use_ml:
        raise ValueError("Phase 5 ML must remain parked (use_ml=False) in variant queue scheduler")

    vq = BoundedVariantQueue(variant_queue_path or DEFAULT_VARIANT_QUEUE_PATH, hypothesis_store=hstore)
    recovered_ids = vq.recover_interrupted_jobs(now_ist=now_val)
    if recovered_ids:
        logger.warning("Recovered %d interrupted variant queue job(s): %s", len(recovered_ids), recovered_ids)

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

    def _base_payload() -> dict[str, Any]:
        return {
            "generated_at_ist": now_val.isoformat(),
            "generated_at_utc": now_val.astimezone(timezone.utc).isoformat(),
            "dev_end_date_cap": dev_end_date,
            "rules_version": rules_obj.rules_version,
            "use_ml": False,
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
            "variant_queue": vq.status_snapshot(now_ist=now_val),
        }

    if guard_active:
        payload = {**_base_payload(), "status": "DEFERRED_MARKET_HOURS", "reason": guard_reason, "max_bar_date": None, "results": []}
        _write_health_summary(eff_health_dir, payload)
        return payload

    if not headroom.ok:
        payload = {**_base_payload(), "status": "DEFERRED_LOW_HEADROOM", "reason": headroom.reason, "max_bar_date": None, "results": []}
        _write_health_summary(eff_health_dir, payload)
        return payload

    if vq.is_paused():
        payload = {
            **_base_payload(),
            "status": "QUEUE_PAUSED",
            "reason": "Variant queue is paused; resume before processing jobs.",
            "max_bar_date": None,
            "results": [],
        }
        _write_health_summary(eff_health_dir, payload)
        return payload

    # Resolve source dataset / precomputed Phase 4 cache lazily (avoid duplicating 5M rows in RAM)
    src_file = Path(dataset_path or ohlcv_path or resolve_default_pit_dataset_path()) if dataframe_override is None else None
    raw_capped: pd.DataFrame | None = None
    raw_max_date = ""
    matched_cache_pq: Path | None = None
    if dataframe_override is not None:
        raw_capped, raw_max_date = enforce_dev_date_cap(dataframe_override, dev_end_date=dev_end_date)
        ds_sha = dataset_content_hash(raw_capped) if not raw_capped.empty else ""
    else:
        assert src_file is not None
        ds_sha = _compute_file_sha256_fast(src_file)
        matched_cache_pq = _resolve_matching_phase4_cache(
            eff_cache_dir,
            ds_sha=ds_sha,
            dev_end_date=dev_end_date,
            source_path=src_file,
        )
        if matched_cache_pq is not None:
            logger.info("Using precomputed Phase 4 cache slice: %s (sha12=%s)", matched_cache_pq.name, ds_sha[:12])
    if raw_max_date:
        assert raw_max_date <= dev_end_date, f"Holdout leakage blocked: {raw_max_date} > {dev_end_date}"

    results: list[dict[str, Any]] = []
    observed_max_dates: list[str] = []

    def _job_now() -> datetime:
        return datetime.now(_IST) if now_ist is None else now_val

    for _ in range(max(0, int(max_jobs))):
        if vq.is_paused():
            break
        job = vq.next_runnable_job()
        if job is None:
            break

        job_id = str(job["job_id"])
        hypo_id = str(job["hypothesis_id"])
        was_interrupted = job.get("status") == "INTERRUPTED"

        # Enforce hard non-ML / non-benchmark / Dev-only invariants
        if bool(job.get("use_ml", False)):
            raise VariantQueuePolicyError(f"Blocked job {job_id}: use_ml=True is forbidden")
        if bool(job.get("is_benchmark_only", False)):
            raise VariantQueuePolicyError(f"Blocked job {job_id}: is_benchmark_only=True is forbidden")
        if bool(job.get("holdout_allowed", False)):
            raise VariantQueuePolicyError(f"Blocked job {job_id}: holdout_allowed=True is forbidden")

        # Crash-safe resume: if job died after appending trial_ledger row, finish without duplicating row
        if was_interrupted:
            prior = _find_existing_trial_record(
                eff_ledger,
                hypothesis_id=hypo_id,
                dataset_sha256=ds_sha or None,
            )
            if prior is not None:
                vq.mark_completed(
                    job_id,
                    trial_id=str(prior.get("trial_id") or ""),
                    decision=str(prior.get("decision") or "REJECTED"),
                    reason="RESUMED_FROM_EXISTING_TRIAL_LEDGER",
                    dataset_sha256=str(prior.get("dataset_sha256") or ds_sha),
                    max_bar_date=raw_max_date,
                    now_ist=_job_now(),
                )
                results.append(
                    {
                        "hypothesis_id": hypo_id,
                        "job_id": job_id,
                        "display_name": job.get("display_name"),
                        "run_id": prior.get("trial_id"),
                        "state": str(prior.get("status") or prior.get("decision") or "REJECTED"),
                        "decision": str(prior.get("decision") or "REJECTED"),
                        "reason": "RESUMED_FROM_EXISTING_TRIAL_LEDGER",
                        "entries": int(prior.get("oos_trades", 0)),
                        "days": int(prior.get("oos_days", 0)),
                        "max_bar_date": raw_max_date,
                        "net_expectancy_bps": float(prior.get("net_expectancy_bps", 0.0)),
                        "profit_factor": float(prior.get("profit_factor", 0.0)),
                        "wfe_pct": prior.get("wfe_pct"),
                        "cpcv_pbo": prior.get("pbo"),
                        "dsr": prior.get("dsr"),
                        "skipped_already_evaluated": True,
                        "resumed_without_duplicate": True,
                    }
                )
                if raw_max_date:
                    observed_max_dates.append(raw_max_date)
                continue

        vq.mark_running(job_id, now_ist=_job_now())
        df_eval: pd.DataFrame | None = None
        try:
            hypo = hstore.require_registered(hypo_id)
            spec = dict(hypo.signal_spec)
            kind, playbook_id = _resolve_hypothesis_dispatch(hypo)
            if kind == "phase4_playbook":
                assert playbook_id is not None
                req_cols = list(_BASE_KEEP_COLS) + list(_PB_COL_MAP.get(playbook_id, ()))
                if matched_cache_pq is not None and dataframe_override is None:
                    df_eval, max_bar_date = _load_parquet_dev_slice(
                        matched_cache_pq,
                        columns=req_cols,
                        dev_end_date=dev_end_date,
                    )
                    if playbook_id == "PHASE4_ROUTED" and "playbook_dir" not in df_eval.columns:
                        df_eval = route_phase4_playbooks(df_eval)
                        df_eval = _slice_phase4_playbook_df(df_eval, playbook_id=playbook_id)
                else:
                    if raw_capped is None:
                        assert src_file is not None
                        raw_cols = ["timestamp", "symbol", "open", "high", "low", "close", "volume", "trading_date", "adjustment_factor", "is_corp_action_ex_date", "adj_open", "adj_high", "adj_low", "adj_close", "adj_volume"]
                        raw_capped, raw_max_date = _load_parquet_dev_slice(
                            src_file,
                            columns=raw_cols,
                            dev_end_date=dev_end_date,
                        )
                    pb_full, max_bar_date = _prepare_phase4_matrix(
                        raw_capped,
                        dev_end_date=dev_end_date,
                        include_routed=(playbook_id == "PHASE4_ROUTED"),
                    )
                    df_eval = _downcast_float64_to_float32(_slice_phase4_playbook_df(pb_full, playbook_id=playbook_id).copy(deep=False))
                    del pb_full
                    gc.collect()
            else:
                if raw_capped is None:
                    assert src_file is not None
                    raw_capped, raw_max_date = _load_parquet_dev_slice(
                        src_file,
                        columns=list(_BASE_KEEP_COLS),
                        dev_end_date=dev_end_date,
                    )
                df_eval, max_bar_date = raw_capped, raw_max_date

            if max_bar_date:
                assert max_bar_date <= dev_end_date, f"Holdout leakage blocked: {max_bar_date} > {dev_end_date}"
                observed_max_dates.append(max_bar_date)

            if kind == "phase4_playbook" and "target_reward_risk" in spec:
                df_eval = apply_playbook_target_rr_override(
                    df_eval,
                    playbook_id=playbook_id,
                    target_reward_risk=float(spec["target_reward_risk"]),
                )

            eff_equity = float(spec.get("starting_equity", 20_000.0))
            eff_max_conc = int(spec.get("advisory_max_concurrent_positions", 1))
            eff_pos_cap = float(spec.get("advisory_position_cap_fraction", 0.75))
            run, status = run_phase2_validation(
                df_eval,
                hypothesis_id=hypo.hypothesis_id,
                hypothesis_store_path=hstore.path,
                store=estore,
                rules=rules_obj,
                trial_ledger_path=eff_ledger,
                starting_equity=eff_equity,
                folds=int(spec.get("folds", 5)),
                train_ratio=float(spec.get("train_ratio", 0.50)),
                advisory_position_cap_fraction=eff_pos_cap,
                advisory_max_concurrent_positions=eff_max_conc,
                null_replications=null_replications,
                dataset_hash_override=ds_sha,
                allow_internal_gaps=bool(spec.get("allow_internal_gaps", True)),
                force=True,
            )
            vq.mark_completed(
                job_id,
                trial_id=run.run_id,
                decision=status.decision,
                reason=status.reason,
                dataset_sha256=ds_sha,
                max_bar_date=max_bar_date,
                now_ist=_job_now(),
            )
            row = _result_from_run(
                hypothesis_id=hypo_id,
                run=run,
                status=status,
                max_bar_date=max_bar_date,
                skipped_already_evaluated=False,
            )
            row["job_id"] = job_id
            row["display_name"] = job.get("display_name")
            row["resumed_without_duplicate"] = False
            results.append(row)
        except Exception as exc:
            vq.mark_failed(job_id, reason=str(exc), now_ist=_job_now())
            logger.exception("Variant queue job %s (%s) failed: %s", job_id, hypo_id, exc)
            raise
        finally:
            if df_eval is not None and df_eval is not raw_capped:
                del df_eval
            gc.collect()

    final_status = "QUEUE_PAUSED" if vq.is_paused() else "COMPLETED"
    payload = {
        **_base_payload(),
        "max_bar_date": max(observed_max_dates) if observed_max_dates else (raw_max_date or None),
        "status": final_status,
        "reason": f"Processed {len(results)} variant queue job(s) (dev <= {dev_end_date}, use_ml=False).",
        "results": results,
    }
    _write_health_summary(eff_health_dir, payload)
    return payload


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Phase 2 Automated Walk-Forward & CPCV Scheduler")
    parser.add_argument("--hypothesis-id", default=None, help="Specific pre-registered hypothesis_id to evaluate")
    parser.add_argument("--hypothesis-store", default=None, help="Override hypothesis_registry.jsonl path")
    parser.add_argument("--variant-queue-path", default=None, help="Override variant_queue.json path")
    parser.add_argument("--edge-store-dir", default=None, help="Override EdgeValidationStore directory")
    parser.add_argument("--trial-ledger", default=None, help="Override experiments/trial_ledger.jsonl path")
    parser.add_argument("--health-dir", default=None, help="Override backtest health summary directory")
    parser.add_argument("--dataset", default=None, help="Override Development parquet dataset path")
    parser.add_argument("--ohlcv", default=None, help="Override OHLCV companion parquet path")
    parser.add_argument("--holdout-split", default=None, help="Override experiments/holdout_split.json path")
    parser.add_argument("--rules-profile", choices=("v1", "v2"), default="v1")
    parser.add_argument("--process-variant-queue", action="store_true", help="Process pending/interrupted bounded weekly variant queue jobs")
    parser.add_argument("--enqueue-auto-variant", default=None, help="Enqueue one bounded auto-generated variant for template ID or display alias")
    parser.add_argument("--pause-queue", action="store_true", help="Persist queue_paused=True and exit")
    parser.add_argument("--resume-queue", action="store_true", help="Persist queue_paused=False and exit")
    parser.add_argument("--max-jobs-per-run", "--max-queue-jobs", dest="max_jobs_per_run", type=int, default=2, help="Max queued jobs to execute per cycle (default: 2)")
    parser.add_argument("--max-dev-timestamp", default=None, help="Development slice upper timestamp cutoff")
    parser.add_argument("--min-ram-gb", type=float, default=1.5, help="Minimum available host RAM (GiB)")
    parser.add_argument("--max-load-per-cpu", type=float, default=0.85, help="Max 1m load avg per CPU core")
    parser.add_argument("--null-reps", type=int, default=None, help="Override Monte Carlo null replications")
    parser.add_argument("--force", action="store_true", help="Force re-evaluation even if snapshot was already evaluated")
    parser.add_argument("--offline-test", action="store_true", help="Isolated test flag bypassing IST market-hours check")
    parser.add_argument("--ignore-market-guard", action="store_true", help="Bypass 08:55-15:40 IST market-hours guard")
    parser.add_argument("--lock-file", default=None, help="Path to single-instance fcntl lock file")
    args = parser.parse_args(argv)

    hstore = HypothesisStore(args.hypothesis_store or DEFAULT_HYPOTHESIS_STORE_PATH)
    vq = BoundedVariantQueue(args.variant_queue_path or DEFAULT_VARIANT_QUEUE_PATH, hypothesis_store=hstore)
    eff_health_dir = Path(args.health_dir or DEFAULT_HEALTH_DIR)

    if args.pause_queue or args.resume_queue:
        snap = vq.set_paused(bool(args.pause_queue and not args.resume_queue))
        print(json.dumps({"status": "QUEUE_PAUSED" if snap["queue_paused"] else "QUEUE_RESUMED", "variant_queue": snap}, indent=2))
        return 0

    if args.enqueue_auto_variant:
        try:
            job = vq.enqueue_variant(args.enqueue_auto_variant, source="auto_queue")
            print(json.dumps({"status": "ENQUEUED", "job": job, "variant_queue": vq.status_snapshot()}, indent=2))
            return 0
        except (WeeklyQuotaExceededError, VariantQueuePolicyError) as exc:
            print(json.dumps({"status": "REJECTED", "error": str(exc), "variant_queue": vq.status_snapshot()}, indent=2), file=sys.stderr)
            return 4

    lock = SingleInstanceLock(Path(args.lock_file or DEFAULT_PHASE2_LOCK_PATH))
    if not lock.acquire():
        logger.warning("Another Phase 2 scheduler instance holds the lock; exiting cleanly (0).")
        return 0

    try:
        if args.process_variant_queue:
            summary = run_variant_queue_cycle(
                ignore_market_guard=args.ignore_market_guard,
                offline_test=args.offline_test,
                variant_queue_path=args.variant_queue_path,
                hypothesis_store_path=args.hypothesis_store,
                edge_store_dir=args.edge_store_dir,
                trial_ledger_path=args.trial_ledger,
                health_dir=eff_health_dir,
                dataset_path=args.dataset,
                ohlcv_path=args.ohlcv,
                holdout_split_path=args.holdout_split,
                min_available_ram_gb=args.min_ram_gb,
                max_load_per_cpu=args.max_load_per_cpu,
                null_replications=args.null_reps,
                rules_profile=args.rules_profile,
                max_jobs=args.max_jobs_per_run,
            )
        else:
            summary = run_scheduler_once(
                ignore_market_guard=args.ignore_market_guard,
                offline_test=args.offline_test,
                hypothesis_id=args.hypothesis_id,
                hypothesis_store_path=args.hypothesis_store,
                edge_store_dir=args.edge_store_dir,
                trial_ledger_path=args.trial_ledger,
                health_dir=eff_health_dir,
                dataset_path=args.dataset,
                ohlcv_path=args.ohlcv,
                holdout_split_path=args.holdout_split,
                max_dev_timestamp=args.max_dev_timestamp,
                min_available_ram_gb=args.min_ram_gb,
                max_load_per_cpu=args.max_load_per_cpu,
                null_replications=args.null_reps,
                force=args.force,
                rules_profile=args.rules_profile,
                variant_queue_path=args.variant_queue_path,
            )
        print(json.dumps(summary, indent=2, sort_keys=True))
        if summary.get("status") == "UNWIRED_HYPOTHESIS_ERROR":
            return 3
        return 0
    except UnregisteredHypothesisError as exc:
        logger.error("Pre-registration enforcement blocked run: %s", exc)
        print(json.dumps({"status": "REJECTED_UNREGISTERED", "error": str(exc)}, indent=2), file=sys.stderr)
        return 2
    finally:
        lock.release()


if __name__ == "__main__":
    raise SystemExit(main())
