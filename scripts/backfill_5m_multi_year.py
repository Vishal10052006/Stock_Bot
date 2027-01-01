#!/usr/bin/env python3
"""Resumable Point-in-Time 5m Historical Backfill from Upstox V3 (Step 2).

Guarantees:
- Supports ``--universe {pilot11,nifty50,nifty100}`` resolving unique historical
  PIT constituents (survivorship-bias free) from the vendored
  ``marketcalls/india-index-pit-universe`` snapshot via
  ``market/data/historical/point_in_time_universe.py`` and ISIN-first lookup in
  ``data/reference/upstox/NSE.json.gz``, plus ``NSE_INDEX|Nifty 50``.
- Strictly respects Upstox V3 Historical Candle API constraints:
  * ``/v3/historical-candle/{instrument_key}/minutes/5/{to_date}/{from_date}``
  * ``<= 28`` calendar days per request (under Upstox's 1-month cap for 1-15m bars)
  * Local IPv4 transport (``httpx.HTTPTransport(local_address="0.0.0.0")``)
  * Multi-window token-bucket rate pacing (<=4 req/s, <=400 req/min, <=1,800 req/30 min)
  * Exponential backoff on HTTP 429 / 5xx / transient transport errors
- Resumable per-symbol checkpoint cache under
  ``.stock_bot_runtime/backfill_cache/<universe>_5m/<SYMBOL>.parquet`` + ``.meta.json``.
- Read-only ``--probe-only`` mode checks 3 representative symbols across earliest
  (2022-01-01..2022-01-31) and latest (2026-07-01..2026-07-17) windows without writing data.
- Fail-closed quality cleaning (quarantines bad OHLC/volume/non-finite rows, removes
  duplicates, enforces Asia/Kolkata tz-awareness and chronological monotonicity), causal
  corporate-action attachment (``adj_*``, ``is_corp_action_ex_date``), and deterministic
  SHA-256 dataset manifest generation.
- Never overwrites legacy ``data/paper/ohlcv_5m_20220101_20261208.parquet``, never
  substitutes daily candles for missing 5m bars, and never reads/prints secret tokens.
"""

from __future__ import annotations

import argparse
from collections import deque
from dataclasses import dataclass
import datetime as dt
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import sys
import time
from typing import Any, Callable, Mapping, Sequence
from urllib.parse import quote
from zoneinfo import ZoneInfo

import httpx
import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from market.data.historical.corporate_actions_engine import (
    DEFAULT_CIRCULARS_DIR,
    attach_causal_corp_action_context_to_5m,
)
from market.data.historical.point_in_time_universe import (
    _DEFAULT_UPSTOX_MASTER_PATH,
    _load_upstox_identity_map,
    _load_vendored_pit_module,
    resolve_symbol_isin,
)
from scripts.run_phase2_backtest_scheduler import load_dev_end_date
from trading.observation.universe import FULL_11_INSTRUMENT_UNIVERSE, FULL_INSTRUMENT_MAP

IST = ZoneInfo("Asia/Kolkata")
LEGACY_RAW_OUT_PATH = REPO_ROOT / "data/paper/ohlcv_5m_20220101_20261208.parquet"
RAW_OUT_PATH = LEGACY_RAW_OUT_PATH
READY_OUT_PATH = REPO_ROOT / "data/paper/strategy_ready_5m_20220101_20261208.parquet"
DEFAULT_OUTPUT_DIR = REPO_ROOT / "data/paper"
DEFAULT_CACHE_ROOT = REPO_ROOT / ".stock_bot_runtime/backfill_cache"

UPSTOX_HIST_V3_BASE = "https://api.upstox.com/v3/historical-candle"
BENCHMARK_SYMBOL = "NIFTY 50"
BENCHMARK_KEY = "NSE_INDEX|Nifty 50"
MAX_CHUNK_DAYS = 28

_SAFE_FILE_RE = re.compile(r"[^A-Za-z0-9._-]+")
_OHLCV_COLS = ["timestamp", "symbol", "open", "high", "low", "close", "volume"]
_RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("Backfill5mMultiYear")


def _safe_cache_stem(symbol: str) -> str:
    return _SAFE_FILE_RE.sub("_", str(symbol).strip().upper()).strip("_") or "UNKNOWN"


def _compute_file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _atomic_write_parquet(df: pd.DataFrame, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.tmp.{os.getpid()}")
    df.to_parquet(tmp, index=False, compression="zstd")
    os.replace(tmp, target)


def _atomic_write_json(payload: Mapping[str, Any], target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.tmp.{os.getpid()}")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, target)


def load_token() -> str:
    """Read UPSTOX_ACCESS_TOKEN from env or .env without logging or printing it."""
    env_tok = os.environ.get("UPSTOX_ACCESS_TOKEN", "").strip()
    if env_tok:
        return env_tok
    env_file = REPO_ROOT / ".env"
    if not env_file.exists():
        return ""
    for line in env_file.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith("UPSTOX_ACCESS_TOKEN="):
            return stripped.split("=", 1)[1].strip().strip("'\"")
    return ""


def create_ipv4_httpx_client(token: str, *, timeout_seconds: float = 20.0) -> httpx.Client:
    """Create an httpx client pinned to local IPv4 (AF_INET) to avoid IPv6 UDAPI1221."""
    headers = {
        "Accept": "application/json",
        "Api-Version": "3.0",
        "User-Agent": "STOCK_BOT/1.0",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    transport = httpx.HTTPTransport(local_address="0.0.0.0")
    return httpx.Client(transport=transport, headers=headers, timeout=timeout_seconds)


class MultiWindowRatePacer:
    """Thread-safe-free deterministic token-bucket pacer across 1s, 60s, and 1800s windows."""

    def __init__(
        self,
        *,
        max_per_sec: float = 4.0,
        max_per_min: int = 400,
        max_per_30min: int = 1800,
        clock_fn: Callable[[], float] = time.monotonic,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        if max_per_sec <= 0 or max_per_min <= 0 or max_per_30min <= 0:
            raise ValueError("rate limits must be positive")
        self.min_interval = 1.0 / float(max_per_sec)
        self.max_per_min = int(max_per_min)
        self.max_per_30min = int(max_per_30min)
        self._clock = clock_fn
        self._sleep = sleep_fn
        self._last_ts: float | None = None
        self._win_60s: deque[float] = deque()
        self._win_1800s: deque[float] = deque()

    def _prune(self, now: float) -> None:
        cutoff_60 = now - 60.0
        cutoff_1800 = now - 1800.0
        while self._win_60s and self._win_60s[0] <= cutoff_60:
            self._win_60s.popleft()
        while self._win_1800s and self._win_1800s[0] <= cutoff_1800:
            self._win_1800s.popleft()

    def acquire(self) -> float:
        """Block until the next request respects 1s, 60s, and 30min caps; return wait seconds."""
        total_wait = 0.0
        while True:
            now = float(self._clock())
            self._prune(now)
            wait = 0.0
            if self._last_ts is not None:
                rem_sec = (self._last_ts + self.min_interval) - now
                if rem_sec > wait:
                    wait = rem_sec
            if len(self._win_60s) >= self.max_per_min:
                rem_min = (self._win_60s[0] + 60.0) - now
                if rem_min > wait:
                    wait = rem_min
            if len(self._win_1800s) >= self.max_per_30min:
                rem_30 = (self._win_1800s[0] + 1800.0) - now
                if rem_30 > wait:
                    wait = rem_30

            if wait <= 1e-9:
                self._last_ts = now
                self._win_60s.append(now)
                self._win_1800s.append(now)
                return total_wait

            self._sleep(wait)
            total_wait += wait


def build_date_chunks(
    start_date: dt.date,
    end_date: dt.date,
    *,
    max_chunk_days: int = MAX_CHUNK_DAYS,
) -> list[tuple[str, str]]:
    """Split [start_date, end_date] into inclusive chunks of <= 28 calendar days."""
    if start_date > end_date:
        raise ValueError(f"start_date {start_date} > end_date {end_date}")
    if not (1 <= int(max_chunk_days) <= MAX_CHUNK_DAYS):
        raise ValueError(f"max_chunk_days must be in [1, {MAX_CHUNK_DAYS}], got {max_chunk_days}")

    step = dt.timedelta(days=int(max_chunk_days) - 1)
    chunks: list[tuple[str, str]] = []
    cur = start_date
    while cur <= end_date:
        nxt = min(cur + step, end_date)
        chunks.append((cur.isoformat(), nxt.isoformat()))
        cur = nxt + dt.timedelta(days=1)
    return chunks


def resolve_universe_instruments(
    universe: str,
    start_date: dt.date,
    end_date: dt.date,
    *,
    upstox_master_path: Path | None = None,
) -> tuple[dict[str, str], list[dict[str, str]]]:
    """Resolve universe members (unique historical PIT constituents + NIFTY 50) to Upstox keys."""
    norm = universe.strip().lower()
    if norm == "pilot11":
        mapping = {sym: FULL_INSTRUMENT_MAP[sym] for sym in FULL_11_INSTRUMENT_UNIVERSE}
        return mapping, []
    if norm not in {"nifty50", "nifty100"}:
        raise ValueError(f"Unsupported universe: {universe!r} (expected pilot11, nifty50, or nifty100)")

    index_key = "NIFTY50" if norm == "nifty50" else "NIFTY100"
    pit = _load_vendored_pit_module()
    master_path = upstox_master_path or _DEFAULT_UPSTOX_MASTER_PATH
    upstox_by_isin = _load_upstox_identity_map(master_path)

    hist = pit.history(index_key, kind="monthly")
    if hist.empty:
        raise RuntimeError(f"Vendored PIT history empty for {index_key}")
    hist_dates = pd.to_datetime(hist["date"]).dt.date
    sub = hist[(hist_dates >= start_date) & (hist_dates <= end_date)]
    if sub.empty:
        raise RuntimeError(f"No PIT constituents found for {index_key} in [{start_date}, {end_date}]")

    unique_syms = sorted(
        {
            str(s).strip().upper()
            for s in sub["current_symbol"].dropna().tolist()
            if str(s).strip()
        }
    )

    resolved: dict[str, str] = {BENCHMARK_SYMBOL: BENCHMARK_KEY}
    unresolved: list[dict[str, str]] = []
    for sym in unique_syms:
        if sym in {BENCHMARK_SYMBOL, "NIFTY_50", "NIFTY50"}:
            continue
        isin_vals = (
            sub.loc[sub["current_symbol"].astype(str).str.upper() == sym, "isin"]
            .dropna()
            .astype(str)
            .str.strip()
            .str.upper()
        )
        isin_vals = isin_vals[(isin_vals != "") & (isin_vals != "NAN")]
        isin = str(isin_vals.iloc[-1]) if not isin_vals.empty else (resolve_symbol_isin(sym) or "")
        upstox_key = upstox_by_isin.get(isin) if isin else None
        if upstox_key:
            resolved[sym] = upstox_key
        elif sym in FULL_INSTRUMENT_MAP and FULL_INSTRUMENT_MAP[sym].startswith("NSE_EQ|"):
            resolved[sym] = FULL_INSTRUMENT_MAP[sym]
        else:
            unresolved.append(
                {
                    "symbol": sym,
                    "isin": isin,
                    "reason": "NO_CURRENT_UPSTOX_IDENTITY_BRIDGE",
                }
            )
    return resolved, unresolved


@dataclass(frozen=True, slots=True)
class ChunkFetchResult:
    candles: list[list[Any]]
    status_code: int
    ok: bool
    detail: str
    attempts: int


def fetch_upstox_5m_chunk(
    client: httpx.Client,
    symbol: str,
    instrument_key: str,
    from_date: str,
    to_date: str,
    *,
    pacer: MultiWindowRatePacer | None = None,
    max_retries: int = 4,
    backoff_base_sec: float = 1.5,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> ChunkFetchResult:
    """Fetch one <=28-day Upstox V3 5m historical-candle chunk with pacing & retry."""
    clean_key = quote(instrument_key, safe="")
    url = f"{UPSTOX_HIST_V3_BASE}/{clean_key}/minutes/5/{to_date}/{from_date}"

    last_code = 0
    last_detail = "unattempted"
    for attempt in range(max_retries + 1):
        if pacer is not None:
            pacer.acquire()
        try:
            resp = client.get(url)
            last_code = int(resp.status_code)
            if resp.status_code == 200:
                data = resp.json()
                candles = ((data.get("data") or {}).get("candles")) or []
                return ChunkFetchResult(
                    candles=list(candles),
                    status_code=200,
                    ok=True,
                    detail="OK",
                    attempts=attempt + 1,
                )
            if resp.status_code == 401:
                body = resp.text or ""
                if "UDAPI1221" in body:
                    return ChunkFetchResult([], 401, False, "HTTP 401 UDAPI1221: static IP mismatch", attempt + 1)
                return ChunkFetchResult([], 401, False, "HTTP 401: UPSTOX_ACCESS_TOKEN expired or invalid", attempt + 1)
            if resp.status_code in _RETRYABLE_STATUS:
                last_detail = f"HTTP {resp.status_code}"
                if attempt < max_retries:
                    retry_after = resp.headers.get("Retry-After", "").strip()
                    try:
                        delay = max(0.0, float(retry_after)) if retry_after else backoff_base_sec * (2 ** attempt)
                    except ValueError:
                        delay = backoff_base_sec * (2 ** attempt)
                    logger.warning("%s %s->%s %s; backing off %.2fs (attempt %d/%d)", symbol, from_date, to_date, last_detail, delay, attempt + 1, max_retries + 1)
                    sleep_fn(delay)
                    continue
                return ChunkFetchResult([], last_code, False, f"{last_detail} (retries exhausted)", attempt + 1)
            snippet = (resp.text or "")[:160].replace("\n", " ")
            return ChunkFetchResult([], last_code, False, f"HTTP {last_code}: {snippet}", attempt + 1)
        except httpx.RequestError as exc:
            last_code = 0
            last_detail = f"RequestError: {exc}"
            if attempt < max_retries:
                delay = backoff_base_sec * (2 ** attempt)
                logger.warning("%s %s->%s %s; backing off %.2fs (attempt %d/%d)", symbol, from_date, to_date, last_detail, delay, attempt + 1, max_retries + 1)
                sleep_fn(delay)
                continue
            return ChunkFetchResult([], 0, False, f"{last_detail} (retries exhausted)", attempt + 1)
    return ChunkFetchResult([], last_code, False, last_detail, max_retries + 1)


def _candles_to_df(symbol: str, raw_candles: Sequence[Sequence[Any]]) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for c in raw_candles:
        if len(c) < 6:
            continue
        rows.append(
            {
                "timestamp": c[0],
                "symbol": symbol,
                "open": float(c[1]),
                "high": float(c[2]),
                "low": float(c[3]),
                "close": float(c[4]),
                "volume": float(c[5]),
            }
        )
    if not rows:
        return pd.DataFrame(
            {
                "timestamp": pd.Series(dtype="datetime64[ns, Asia/Kolkata]"),
                "symbol": pd.Series(dtype="object"),
                "open": pd.Series(dtype="float64"),
                "high": pd.Series(dtype="float64"),
                "low": pd.Series(dtype="float64"),
                "close": pd.Series(dtype="float64"),
                "volume": pd.Series(dtype="float64"),
            }
        )
    df = pd.DataFrame(rows)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True).dt.tz_convert(IST)
    return df[_OHLCV_COLS]


def fetch_universe_with_checkpoints(
    client: httpx.Client,
    instrument_map: Mapping[str, str],
    start_date: dt.date,
    end_date: dt.date,
    *,
    cache_dir: Path,
    pacer: MultiWindowRatePacer | None = None,
    max_chunk_days: int = MAX_CHUNK_DAYS,
    max_retries: int = 4,
    backoff_base_sec: float = 1.5,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Fetch 5m OHLCV for all symbols with resumable atomic per-symbol checkpoint cache."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    chunks = build_date_chunks(start_date, end_date, max_chunk_days=max_chunk_days)
    frames: list[pd.DataFrame] = []
    skipped_cached: list[str] = []
    fetched_symbols: list[str] = []
    failed_symbols: dict[str, list[dict[str, Any]]] = {}

    for idx, (sym, ikey) in enumerate(sorted(instrument_map.items()), start=1):
        stem = _safe_cache_stem(sym)
        pq_path = cache_dir / f"{stem}.parquet"
        meta_path = cache_dir / f"{stem}.meta.json"

        # Resume cleanly if completed checkpoint matches exact bounds & key
        if pq_path.is_file() and meta_path.is_file():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                if (
                    meta.get("symbol") == sym
                    and meta.get("instrument_key") == ikey
                    and meta.get("start_date") == start_date.isoformat()
                    and meta.get("end_date") == end_date.isoformat()
                    and int(meta.get("failed_chunks", 1)) == 0
                ):
                    cached_df = pd.read_parquet(pq_path)
                    frames.append(cached_df)
                    skipped_cached.append(sym)
                    logger.info("[%d/%d] SKIP cached %s (%d rows)", idx, len(instrument_map), sym, len(cached_df))
                    continue
            except Exception as exc:
                logger.warning("Ignoring corrupt checkpoint for %s: %s", sym, exc)

        sym_candles: list[list[Any]] = []
        sym_failures: list[dict[str, Any]] = []
        for f_str, t_str in chunks:
            res = fetch_upstox_5m_chunk(
                client,
                sym,
                ikey,
                f_str,
                t_str,
                pacer=pacer,
                max_retries=max_retries,
                backoff_base_sec=backoff_base_sec,
                sleep_fn=sleep_fn,
            )
            if res.ok:
                sym_candles.extend(res.candles)
            else:
                sym_failures.append(
                    {"from_date": f_str, "to_date": t_str, "status_code": res.status_code, "detail": res.detail}
                )
                if res.status_code == 401:
                    failed_symbols[sym] = sym_failures
                    raise PermissionError(f"Aborted on {sym} ({f_str}..{t_str}): {res.detail}")

        sym_df = _candles_to_df(sym, sym_candles)
        if not sym_failures:
            _atomic_write_parquet(sym_df, pq_path)
            _atomic_write_json(
                {
                    "symbol": sym,
                    "instrument_key": ikey,
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                    "raw_rows": int(len(sym_df)),
                    "failed_chunks": 0,
                    "completed_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
                },
                meta_path,
            )
            fetched_symbols.append(sym)
            logger.info("[%d/%d] CACHED %s (%d raw bars, %d chunks)", idx, len(instrument_map), sym, len(sym_df), len(chunks))
        else:
            failed_symbols[sym] = sym_failures
            logger.error("[%d/%d] INCOMPLETE %s (%d failed chunks; NOT checkpointed)", idx, len(instrument_map), sym, len(sym_failures))

        if not sym_df.empty:
            frames.append(sym_df)

    combined = (
        pd.concat(frames, ignore_index=True)
        if frames
        else _candles_to_df("", ())
    )
    stats = {
        "chunks_per_symbol": len(chunks),
        "skipped_cached_symbols": skipped_cached,
        "fetched_symbols": fetched_symbols,
        "failed_symbols": failed_symbols,
    }
    return combined, stats


def validate_clean_and_adjust_5m(
    raw_df: pd.DataFrame,
    *,
    circulars_dir: str | Path = DEFAULT_CIRCULARS_DIR,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Fail-closed quality check, bad-candle quarantine, dedup, sort, and causal CA join."""
    if raw_df.empty:
        empty = attach_causal_corp_action_context_to_5m(
            pd.DataFrame(
                {
                    "timestamp": pd.Series(dtype="datetime64[ns, Asia/Kolkata]"),
                    "symbol": pd.Series(dtype="object"),
                    "open": pd.Series(dtype="float64"),
                    "high": pd.Series(dtype="float64"),
                    "low": pd.Series(dtype="float64"),
                    "close": pd.Series(dtype="float64"),
                    "volume": pd.Series(dtype="float64"),
                }
            ),
            circulars_dir=circulars_dir,
        )
        return empty, {
            "dropped_bad_candle_count": 0,
            "dropped_reasons": {},
            "duplicate_rows_removed": 0,
        }

    missing = set(_OHLCV_COLS) - set(raw_df.columns)
    if missing:
        raise ValueError(f"raw_df missing required OHLCV columns: {sorted(missing)}")

    work = raw_df[_OHLCV_COLS].copy()
    work["symbol"] = work["symbol"].astype(str).str.strip().str.upper()

    # Enforce strict tz-awareness (never silently guess timezone of naive timestamps)
    raw_ts = work["timestamp"]
    parsed_ts = pd.to_datetime(raw_ts, utc=False, errors="coerce")
    if parsed_ts.isna().any():
        bad_ts_count = int(parsed_ts.isna().sum())
        raise ValueError(f"Encountered {bad_ts_count} unparseable timestamp(s) in OHLCV data")
    if getattr(parsed_ts.dt, "tz", None) is None:
        raise ValueError("OHLCV timestamps must be timezone-aware (naive timestamps rejected)")
    work["timestamp"] = pd.to_datetime(raw_ts, utc=True).dt.tz_convert(IST)

    o = pd.to_numeric(work["open"], errors="coerce").to_numpy(dtype=np.float64)
    h = pd.to_numeric(work["high"], errors="coerce").to_numpy(dtype=np.float64)
    l = pd.to_numeric(work["low"], errors="coerce").to_numpy(dtype=np.float64)
    c = pd.to_numeric(work["close"], errors="coerce").to_numpy(dtype=np.float64)
    v = pd.to_numeric(work["volume"], errors="coerce").to_numpy(dtype=np.float64)

    m_nonfinite = ~(np.isfinite(o) & np.isfinite(h) & np.isfinite(l) & np.isfinite(c) & np.isfinite(v))
    m_nonpos = (o <= 0.0) | (h <= 0.0) | (l <= 0.0) | (c <= 0.0)
    m_high_lt = h < np.maximum(o, c)
    m_low_gt = l > np.minimum(o, c)
    m_neg_vol = v < 0.0
    m_bad = m_nonfinite | m_nonpos | m_high_lt | m_low_gt | m_neg_vol

    dropped_reasons = {
        "non_finite": int(m_nonfinite.sum()),
        "non_positive_price": int((~m_nonfinite & m_nonpos).sum()),
        "high_below_max_oc": int((~m_nonfinite & ~m_nonpos & m_high_lt).sum()),
        "low_above_min_oc": int((~m_nonfinite & ~m_nonpos & m_low_gt).sum()),
        "negative_volume": int((~m_nonfinite & m_neg_vol).sum()),
    }
    dropped_bad = int(m_bad.sum())

    clean = work.loc[~m_bad].copy()
    clean["open"] = o[~m_bad]
    clean["high"] = h[~m_bad]
    clean["low"] = l[~m_bad]
    clean["close"] = c[~m_bad]
    clean["volume"] = v[~m_bad]

    before_dedup = len(clean)
    clean = clean.drop_duplicates(subset=["symbol", "timestamp"], keep="last")
    dup_removed = int(before_dedup - len(clean))

    clean = clean.sort_values(["symbol", "timestamp"], kind="stable").reset_index(drop=True)

    # Fail-closed post-conditions
    assert clean.duplicated(subset=["symbol", "timestamp"]).sum() == 0, "Duplicate (symbol, timestamp) survived cleaning"
    assert str(clean["timestamp"].dt.tz) == "Asia/Kolkata", "Timestamps must remain Asia/Kolkata tz-aware"
    for sym, grp in clean.groupby("symbol", sort=False):
        if not grp["timestamp"].is_monotonic_increasing:
            raise AssertionError(f"Non-monotonic timestamps detected for {sym}")

    # Attach causal corporate actions (raw OHLCV preserved untouched alongside adj_*)
    adjusted = attach_causal_corp_action_context_to_5m(
        clean,
        circulars_dir=circulars_dir,
    )
    if "trading_date" in adjusted.columns:
        adjusted["trading_date"] = adjusted["trading_date"].astype(str)

    # Normalize timestamp precision deterministically for reproducible Parquet SHA-256
    adjusted["timestamp"] = adjusted["timestamp"].dt.as_unit("us")

    quality = {
        "dropped_bad_candle_count": dropped_bad,
        "dropped_reasons": dropped_reasons,
        "duplicate_rows_removed": dup_removed,
    }
    return adjusted, quality


def build_dataset_manifest(
    df: pd.DataFrame,
    *,
    parquet_path: Path,
    universe: str,
    requested_from_date: dt.date,
    requested_to_date: dt.date,
    dev_end_date_cap: str,
    includes_holdout_vault_only: bool,
    quality: Mapping[str, Any],
    unresolved_symbols: Sequence[Mapping[str, str]] = (),
) -> dict[str, Any]:
    """Build deterministic SHA-256 manifest JSON describing the cleaned 5m Parquet dataset."""
    per_sym_min: dict[str, str] = {}
    per_sym_max: dict[str, str] = {}
    per_sym_cnt: dict[str, int] = {}
    symbols: list[str] = []
    if not df.empty:
        symbols = sorted(df["symbol"].astype(str).str.upper().unique().tolist())
        for sym, grp in df.groupby("symbol", sort=True):
            s_key = str(sym).upper()
            per_sym_min[s_key] = pd.Timestamp(grp["timestamp"].min()).tz_convert(IST).isoformat()
            per_sym_max[s_key] = pd.Timestamp(grp["timestamp"].max()).tz_convert(IST).isoformat()
            per_sym_cnt[s_key] = int(len(grp))

    return {
        "schema_version": "1.0.0",
        "created_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "universe": str(universe).lower(),
        "parquet_path": str(parquet_path),
        "dataset_sha256": _compute_file_sha256(parquet_path),
        "symbol_count": len(symbols),
        "symbols": symbols,
        "unresolved_symbols": list(unresolved_symbols),
        "total_rows": int(len(df)),
        "per_symbol_row_count": per_sym_cnt,
        "per_symbol_min_ts": per_sym_min,
        "per_symbol_max_ts": per_sym_max,
        "dropped_bad_candle_count": int(quality.get("dropped_bad_candle_count", 0)),
        "dropped_reasons": dict(quality.get("dropped_reasons", {})),
        "duplicate_rows_removed": int(quality.get("duplicate_rows_removed", 0)),
        "ca_adjusted": True,
        "daily_fallback_used": False,
        "timezone": "Asia/Kolkata",
        "requested_from_date": requested_from_date.isoformat(),
        "requested_to_date": requested_to_date.isoformat(),
        "dev_end_date_cap": str(dev_end_date_cap),
        "includes_holdout_vault_only": bool(includes_holdout_vault_only),
    }


def _estimate_budget_minutes(n_symbols: int, n_chunks: int, *, safe_req_per_30min: int = 1800) -> dict[str, Any]:
    total_reqs = int(n_symbols * n_chunks)
    # Conservative pacing governed by 1,800 req / 30 min = 60 req/min
    est_minutes = total_reqs / (safe_req_per_30min / 30.0) if total_reqs > 0 else 0.0
    return {
        "symbols": int(n_symbols),
        "chunks_per_symbol": int(n_chunks),
        "estimated_requests": total_reqs,
        "estimated_minutes_at_1800_per_30m": round(est_minutes, 1),
    }


def run_depth_probe(
    client: httpx.Client,
    *,
    start_date: dt.date = dt.date(2022, 1, 1),
    end_date: dt.date = dt.date(2026, 7, 17),
    pacer: MultiWindowRatePacer | None = None,
) -> dict[str, Any]:
    """Read-only probe across 3 representative symbols for earliest & latest 5m availability."""
    probe_symbols = (
        (BENCHMARK_SYMBOL, BENCHMARK_KEY),
        ("RELIANCE", FULL_INSTRUMENT_MAP["RELIANCE"]),
        ("TCS", FULL_INSTRUMENT_MAP["TCS"]),
    )
    earliest_chunks = build_date_chunks(dt.date(2022, 1, 1), dt.date(2022, 1, 31), max_chunk_days=MAX_CHUNK_DAYS)
    latest_chunks = build_date_chunks(dt.date(2026, 7, 1), dt.date(2026, 7, 17), max_chunk_days=MAX_CHUNK_DAYS)

    results: list[dict[str, Any]] = []
    for sym, ikey in probe_symbols:
        for label, win_chunks in (("earliest_2022_01", earliest_chunks), ("latest_2026_07", latest_chunks)):
            bars: list[list[Any]] = []
            codes: list[int] = []
            details: list[str] = []
            for f_s, t_s in win_chunks:
                r = fetch_upstox_5m_chunk(client, sym, ikey, f_s, t_s, pacer=pacer, max_retries=2)
                codes.append(r.status_code)
                details.append(r.detail)
                if r.ok:
                    bars.extend(r.candles)
            ts_list = [str(b[0]) for b in bars if len(b) >= 6]
            results.append(
                {
                    "symbol": sym,
                    "instrument_key": ikey,
                    "window": label,
                    "status_codes": codes,
                    "details": details,
                    "candle_count": len(bars),
                    "min_ts": min(ts_list) if ts_list else None,
                    "max_ts": max(ts_list) if ts_list else None,
                }
            )

    full_chunks = len(build_date_chunks(start_date, end_date, max_chunk_days=MAX_CHUNK_DAYS))
    n50_map, n50_unres = resolve_universe_instruments("nifty50", start_date, end_date)
    n100_map, n100_unres = resolve_universe_instruments("nifty100", start_date, end_date)

    return {
        "probe_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "probe_windows": results,
        "budgets": {
            "nifty50": {
                **_estimate_budget_minutes(len(n50_map), full_chunks),
                "unresolved_count": len(n50_unres),
            },
            "nifty100": {
                **_estimate_budget_minutes(len(n100_map), full_chunks),
                "unresolved_count": len(n100_unres),
            },
        },
    }


def load_live_observation_sessions() -> pd.DataFrame:
    """Load all recorded live 5m bars from .stock_bot_runtime/production_observation/SESSION-*/."""
    obs_root = REPO_ROOT / ".stock_bot_runtime/production_observation"
    rows: list[dict[str, Any]] = []
    if not obs_root.exists():
        return _candles_to_df("", ())

    for path in sorted(obs_root.glob("SESSION-*/observation_candles.jsonl")):
        with path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                ts = rec.get("timestamp") or rec.get("candle_timestamp") or rec.get("start_time")
                sym = rec.get("symbol")
                if not ts or not sym:
                    continue
                rows.append(
                    {
                        "timestamp": ts,
                        "symbol": str(sym).strip().upper(),
                        "open": float(rec["open"]),
                        "high": float(rec["high"]),
                        "low": float(rec["low"]),
                        "close": float(rec["close"]),
                        "volume": float(rec.get("volume") or 0.0),
                    }
                )
    if not rows:
        return _candles_to_df("", ())
    df = pd.DataFrame(rows)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True).dt.tz_convert(IST)
    logger.info("Loaded %d live observation 5m bars across sessions", len(df))
    return df


def build_strategy_ready_features(ohlcv: pd.DataFrame) -> pd.DataFrame:
    """Compute causal intraday features matching legacy pilot11 strategy_ready format."""
    equities = ohlcv[ohlcv["symbol"] != BENCHMARK_SYMBOL].copy()
    equities = equities.sort_values(["symbol", "timestamp"]).reset_index(drop=True)
    equities["ist_date"] = equities["timestamp"].dt.tz_convert(IST).dt.date

    parts: list[pd.DataFrame] = []
    for _sym, grp in equities.groupby("symbol", sort=False):
        g = grp.copy()
        prev_close = g["close"].shift(1)
        tr = pd.concat(
            [
                g["high"] - g["low"],
                (g["high"] - prev_close).abs(),
                (g["low"] - prev_close).abs(),
            ],
            axis=1,
        ).max(axis=1)
        g["atr_14"] = tr.ewm(alpha=1.0 / 14.0, min_periods=14, adjust=False).mean()
        atr_pct = (g["atr_14"] / g["close"].replace(0, np.nan)) * 100.0

        tp = (g["high"] + g["low"] + g["close"]) / 3.0
        pv = tp * g["volume"]
        cum_pv = pv.groupby(g["ist_date"]).cumsum()
        cum_vol = g["volume"].groupby(g["ist_date"]).cumsum().replace(0, np.nan)
        vwap = cum_pv / cum_vol
        g["vwap_distance_pct"] = ((g["close"] - vwap) / vwap) * 100.0

        avg_vol_20 = g["volume"].shift(1).rolling(20, min_periods=5).mean().replace(0, np.nan)
        g["rvol_20"] = (g["volume"] / avg_vol_20).fillna(1.0).clip(0.0, 20.0)

        g["swing_high"] = g["high"].rolling(5, min_periods=1).max()
        g["swing_low"] = g["low"].rolling(5, min_periods=1).min()
        g["support_20"] = g["low"].rolling(20, min_periods=1).min()
        g["resistance_20"] = g["high"].rolling(20, min_periods=1).max()

        g["higher_high"] = (g["high"] > g["high"].shift(1)).fillna(False).astype("boolean")
        g["higher_low"] = (g["low"] > g["low"].shift(1)).fillna(False).astype("boolean")
        g["lower_low"] = (g["low"] < g["low"].shift(1)).fillna(False).astype("boolean")
        g["lower_high"] = (g["high"] < g["high"].shift(1)).fillna(False).astype("boolean")

        ema_fast = g["close"].ewm(span=8, adjust=False).mean()
        ema_slow = g["close"].ewm(span=21, adjust=False).mean()
        slope_pct = ((ema_fast - ema_slow) / ema_slow.replace(0, np.nan)) * 100.0
        vol_med = atr_pct.rolling(100, min_periods=20).median()

        regime = np.where(
            atr_pct > (vol_med * 1.35),
            "HIGH_VOLATILITY",
            np.where(
                atr_pct < (vol_med * 0.72),
                "LOW_VOLATILITY",
                np.where(
                    slope_pct > 0.22,
                    "TREND_UP",
                    np.where(slope_pct < -0.22, "TREND_DOWN", "RANGE"),
                ),
            ),
        )
        g["regime"] = pd.Series(regime, index=g.index, dtype="string")
        g["regime_probability"] = 0.85
        parts.append(g)

    out = pd.concat(parts, ignore_index=True)
    cols = [
        "timestamp",
        "symbol",
        "close",
        "regime",
        "regime_probability",
        "vwap_distance_pct",
        "rvol_20",
        "higher_high",
        "higher_low",
        "lower_low",
        "lower_high",
        "atr_14",
        "swing_high",
        "swing_low",
        "support_20",
        "resistance_20",
    ]
    out = out[cols].dropna(subset=["atr_14", "vwap_distance_pct"]).sort_values(["timestamp", "symbol"]).reset_index(drop=True)
    out["timestamp"] = out["timestamp"].dt.as_unit("us")
    return out


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    dev_end_default = load_dev_end_date()
    parser = argparse.ArgumentParser(description="Resumable PIT 5m historical backfill from Upstox V3")
    parser.add_argument("--universe", choices=("pilot11", "nifty50", "nifty100"), default="pilot11")
    parser.add_argument("--from-date", default="2022-01-01")
    parser.add_argument("--to-date", default=dev_end_default)
    parser.add_argument(
        "--include-holdout-vault-only",
        action="store_true",
        help="Permit storing raw bars past dev_end (NEVER evaluated by Dev runners).",
    )
    parser.add_argument(
        "--probe-only",
        action="store_true",
        help="Read-only 3-symbol depth probe across 2022-01 and 2026-07 windows; writes nothing.",
    )
    parser.add_argument("--chunk-days", type=int, default=MAX_CHUNK_DAYS)
    parser.add_argument("--max-retries", type=int, default=4)
    parser.add_argument("--cache-dir", default=None)
    parser.add_argument("--output-parquet", default=None)
    parser.add_argument("--output-manifest", default=None)
    parser.add_argument("--include-live-obs", action="store_true")
    parser.add_argument("--build-ready-features", action="store_true")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    os.environ["STOCK_BOT_LIVE_BROKER_ENABLED"] = "false"
    args = parse_args(argv)
    dev_end_cap = load_dev_end_date()
    start_d = dt.date.fromisoformat(str(args.from_date))
    end_d = dt.date.fromisoformat(str(args.to_date))

    if end_d.isoformat() > dev_end_cap and not args.include_holdout_vault_only:
        raise PermissionError(
            f"--to-date {end_d.isoformat()} exceeds dev_end cap {dev_end_cap}. "
            "Pass --include-holdout-vault-only only for raw cold-vault storage."
        )

    from_tag = start_d.strftime("%Y%m%d")
    to_tag = end_d.strftime("%Y%m%d")
    out_pq = Path(args.output_parquet) if args.output_parquet else (
        DEFAULT_OUTPUT_DIR / f"ohlcv_5m_{args.universe}_{from_tag}_{to_tag}.parquet"
    )
    if not args.probe_only and out_pq.resolve() == LEGACY_RAW_OUT_PATH.resolve():
        raise PermissionError(f"Refusing to overwrite legacy immutable dataset: {LEGACY_RAW_OUT_PATH}")

    token = load_token()
    if not token:
        logger.error("UPSTOX_ACCESS_TOKEN missing in environment/.env")
        return 1

    pacer = MultiWindowRatePacer(max_per_sec=4.0, max_per_min=400, max_per_30min=1800)

    if args.probe_only:
        with create_ipv4_httpx_client(token, timeout_seconds=15.0) as client:
            probe_report = run_depth_probe(client, start_date=start_d, end_date=end_d, pacer=pacer)
        print(json.dumps(probe_report, indent=2), flush=True)
        return 0

    out_manifest = Path(args.output_manifest) if args.output_manifest else out_pq.with_suffix(".manifest.json")
    cache_dir = Path(args.cache_dir) if args.cache_dir else (DEFAULT_CACHE_ROOT / f"{args.universe}_5m")

    instrument_map, unresolved = resolve_universe_instruments(args.universe, start_d, end_d)
    logger.info(
        "Universe=%s [%s..%s]: resolved=%d instruments (unresolved=%d), cache=%s",
        args.universe,
        start_d,
        end_d,
        len(instrument_map),
        len(unresolved),
        cache_dir,
    )

    with create_ipv4_httpx_client(token, timeout_seconds=20.0) as client:
        hist_df, fetch_stats = fetch_universe_with_checkpoints(
            client,
            instrument_map,
            start_d,
            end_d,
            cache_dir=cache_dir,
            pacer=pacer,
            max_chunk_days=args.chunk_days,
            max_retries=args.max_retries,
        )

    if args.include_live_obs:
        live_df = load_live_observation_sessions()
        raw_combined = pd.concat([hist_df, live_df], ignore_index=True) if not live_df.empty else hist_df
    else:
        raw_combined = hist_df

    adjusted_df, quality = validate_clean_and_adjust_5m(raw_combined)
    _atomic_write_parquet(adjusted_df, out_pq)

    manifest = build_dataset_manifest(
        adjusted_df,
        parquet_path=out_pq,
        universe=args.universe,
        requested_from_date=start_d,
        requested_to_date=end_d,
        dev_end_date_cap=dev_end_cap,
        includes_holdout_vault_only=bool(args.include_holdout_vault_only and end_d.isoformat() > dev_end_cap),
        quality=quality,
        unresolved_symbols=unresolved,
    )
    manifest["fetch_stats"] = {
        "chunks_per_symbol": fetch_stats["chunks_per_symbol"],
        "skipped_cached_count": len(fetch_stats["skipped_cached_symbols"]),
        "fetched_count": len(fetch_stats["fetched_symbols"]),
        "failed_symbol_count": len(fetch_stats["failed_symbols"]),
        "failed_symbols": fetch_stats["failed_symbols"],
    }
    _atomic_write_json(manifest, out_manifest)
    logger.info(
        "Wrote dataset=%s sha256=%s rows=%d symbols=%d dropped_bad=%d dedup=%d",
        out_pq,
        manifest["dataset_sha256"][:16],
        manifest["total_rows"],
        manifest["symbol_count"],
        manifest["dropped_bad_candle_count"],
        manifest["duplicate_rows_removed"],
    )
    logger.info("Wrote manifest=%s", out_manifest)

    if args.build_ready_features and not adjusted_df.empty:
        ready_df = build_strategy_ready_features(adjusted_df)
        ready_out = DEFAULT_OUTPUT_DIR / f"strategy_ready_5m_{args.universe}_{from_tag}_{to_tag}.parquet"
        if ready_out.resolve() == READY_OUT_PATH.resolve():
            raise PermissionError(f"Refusing to overwrite legacy ready dataset: {READY_OUT_PATH}")
        _atomic_write_parquet(ready_df, ready_out)
        logger.info("Wrote strategy-ready features: %s (%d rows)", ready_out, len(ready_df))

    return 1 if fetch_stats["failed_symbols"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
