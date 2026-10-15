"""Historical 5-minute market data ingestion CLI for Upstox V3.

This script manages resumable, integrity-checked historical candle downloads
for canonical equity and index instruments in STOCK_BOT V1.

Safety rules:
- Strictly recommendation/research infrastructure; zero broker order placement.
- Atomic partition persistence with schema, timestamp, and price validation.
- Missing periods are tracked as gaps; synthetic bars are never fabricated.
- Prior manifests are preserved to maintain an immutable audit trail.
- Structural integrity checks do not constitute proof of zero look-ahead bias
  or trading edge.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from enum import Enum
import gzip
import hashlib
import json
import logging
import os
from pathlib import Path
import random
import sys
import time as time_module
from typing import Any, Mapping, Sequence
from zoneinfo import ZoneInfo

import pandas as pd
import requests

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

try:
    from dotenv import load_dotenv

    load_dotenv(REPO_ROOT / ".env")
except ImportError:
    pass

from market.candles.models import Candle
from market.data.historical.adapters.upstox import (
    DEFAULT_HISTORICAL_URL,
    UpstoxHistoricalDataError,
    UpstoxHistoricalMarketDataProvider,
)
from market.data.historical.calendar import MarketSessionCalendar
from market.data.historical.models import HistoricalDataRequest
from market.data.historical.nse_calendar import NSETradingCalendar
from market.data.ingestion.providers.upstox.instrument_mapper import (
    UpstoxInstrumentMapper,
)
from market.data.context.sector_registry import (
    DEFAULT_UPSTOX_INDEX_INSTRUMENT_KEYS,
)

logger = logging.getLogger("download_upstox_history")

DEFAULT_OUTPUT_DIR = Path("data/historical_5m")
DEFAULT_RATE_LIMIT_RPS = 4.0
DEFAULT_MAX_RETRIES = 3
DEFAULT_TIMEFRAME_MINUTES = 5

DEFAULT_SYMBOLS = (
    "NIFTY50",
    "RELIANCE",
    "HDFCBANK",
    "INFY",
    "TCS",
    "ICICIBANK",
    "SBIN",
    "BHARTIARTL",
    "ITC",
    "LT",
)


class ResolutionStatus(str, Enum):
    """Instrument identity resolution outcome."""

    RESOLVED = "RESOLVED"
    UNRESOLVED_CORPORATE_ACTION = "UNRESOLVED_CORPORATE_ACTION"
    NOT_FOUND = "NOT_FOUND"


@dataclass(frozen=True, slots=True)
class InstrumentResolution:
    """Canonical instrument resolution result."""

    symbol: str
    instrument_key: str | None
    status: ResolutionStatus
    isin: str | None = None
    warning: str | None = None


def _lookup_in_upstox_reference(
    symbol: str,
    reference_path: Path,
) -> tuple[str | None, str | None]:
    """Search offline Upstox NSE instrument reference cache."""
    if not reference_path.exists():
        return None, None

    normalized = symbol.strip().upper()
    try:
        with gzip.open(reference_path, "rt", encoding="utf-8") as handle:
            records = json.load(handle)
    except Exception as exc:
        logger.warning("Could not read reference file %s: %s", reference_path, exc)
        return None, None

    if not isinstance(records, list):
        return None, None

    for item in records:
        if not isinstance(item, dict):
            continue
        if item.get("segment") == "NSE_EQ" and item.get("instrument_type") == "EQ":
            ts = str(item.get("trading_symbol", "")).strip().upper()
            if ts == normalized:
                key = str(item.get("instrument_key", "")).strip()
                isin = str(item.get("isin", "")).strip()
                if key:
                    return key, isin or None

    return None, None


def resolve_instrument(
    symbol: str,
    *,
    custom_map: Mapping[str, str] | None = None,
    reference_path: Path | str | None = None,
) -> InstrumentResolution:
    """Resolve symbol to canonical Upstox instrument key with corporate-action safety."""
    normalized = symbol.strip().upper()
    if not normalized:
        raise ValueError("Symbol must not be empty")

    # Critical corporate action: TATAMOTORS demerger
    if normalized in ("TATAMOTORS", "TATAMOTORS.NS"):
        return InstrumentResolution(
            symbol=normalized,
            instrument_key=None,
            status=ResolutionStatus.UNRESOLVED_CORPORATE_ACTION,
            warning=(
                "TATAMOTORS underwent a 2026 demerger into TMPV (Passenger Vehicles, "
                "ISIN INE155A01022) and TMCV (Commercial Vehicles, ISIN INE1TAE01010). "
                "Continuous historical price continuity cannot be established without "
                "synthetic adjustments. Explicitly specify TMPV or TMCV, or provide "
                "explicit point-in-time corporate action parameters."
            ),
        )

    if normalized == "TMPV":
        return InstrumentResolution(
            symbol="TMPV",
            instrument_key="NSE_EQ|INE155A01022",
            status=ResolutionStatus.RESOLVED,
            isin="INE155A01022",
            warning="Post-demerger series for Tata Motors Passenger Vehicles.",
        )

    if normalized == "TMCV":
        return InstrumentResolution(
            symbol="TMCV",
            instrument_key="NSE_EQ|INE1TAE01010",
            status=ResolutionStatus.RESOLVED,
            isin="INE1TAE01010",
            warning="Post-demerger series for Tata Motors Commercial Vehicles.",
        )

    # Benchmark index
    if normalized in ("NIFTY50", "NIFTY 50", "NIFTY", "^NSEI"):
        return InstrumentResolution(
            symbol=normalized,
            instrument_key="NSE_INDEX|Nifty 50",
            status=ResolutionStatus.RESOLVED,
        )

    # Sector indices
    if normalized in DEFAULT_UPSTOX_INDEX_INSTRUMENT_KEYS:
        return InstrumentResolution(
            symbol=normalized,
            instrument_key=DEFAULT_UPSTOX_INDEX_INSTRUMENT_KEYS[normalized],
            status=ResolutionStatus.RESOLVED,
        )

    # Custom mapping override
    if custom_map and normalized in custom_map:
        return InstrumentResolution(
            symbol=normalized,
            instrument_key=custom_map[normalized],
            status=ResolutionStatus.RESOLVED,
        )

    # Offline Upstox reference master
    ref_file = (
        Path(reference_path)
        if reference_path
        else REPO_ROOT / "data/reference/upstox/NSE.json.gz"
    )
    if ref_file.exists():
        found_key, isin = _lookup_in_upstox_reference(normalized, ref_file)
        if found_key:
            return InstrumentResolution(
                symbol=normalized,
                instrument_key=found_key,
                status=ResolutionStatus.RESOLVED,
                isin=isin,
            )

    return InstrumentResolution(
        symbol=normalized,
        instrument_key=None,
        status=ResolutionStatus.NOT_FOUND,
        warning=f"No verified Upstox instrument key found for symbol: {normalized}",
    )


class RateLimitedRetrySession:
    """HTTP session wrapper providing rate-limiting and bounded retries."""

    def __init__(
        self,
        *,
        rate_limit_rps: float = DEFAULT_RATE_LIMIT_RPS,
        max_retries: int = DEFAULT_MAX_RETRIES,
        base_backoff_seconds: float = 0.5,
        session: Any = None,
        sleeper: Any = time_module.sleep,
        clock: Any = time_module.monotonic,
    ) -> None:
        self.rate_limit_rps = max(0.1, float(rate_limit_rps))
        self.min_interval = 1.0 / self.rate_limit_rps
        self.max_retries = max(0, int(max_retries))
        self.base_backoff = base_backoff_seconds
        self._session = session or requests.Session()
        self._sleeper = sleeper
        self._clock = clock
        self._last_request_time = 0.0

    def _throttle(self) -> None:
        now = self._clock()
        elapsed = now - self._last_request_time
        if elapsed < self.min_interval:
            self._sleeper(self.min_interval - elapsed)
        self._last_request_time = self._clock()

    def get(self, url: str, *, headers: Mapping[str, str], timeout: float) -> Any:
        """Execute GET with rate limiting and bounded retry logic."""
        last_exception: Exception | None = None

        for attempt in range(self.max_retries + 1):
            self._throttle()

            try:
                response = self._session.get(url, headers=headers, timeout=timeout)
            except requests.RequestException as exc:
                last_exception = exc
                if attempt == self.max_retries:
                    raise
                backoff = min(
                    60.0,
                    self.base_backoff * (2**attempt) + random.uniform(0.05, 0.25),
                )
                logger.warning(
                    "Network error on %s (attempt %d/%d): %s. Backing off %.2fs",
                    url,
                    attempt + 1,
                    self.max_retries + 1,
                    exc,
                    backoff,
                )
                self._sleeper(backoff)
                continue

            # Non-retryable client errors: permanent auth or parameter errors
            if response.status_code in (400, 401, 403, 404):
                return response

            # Throttling response (HTTP 429)
            if response.status_code == 429:
                if attempt == self.max_retries:
                    return response
                retry_after = response.headers.get("Retry-After")
                if retry_after:
                    try:
                        delay = min(60.0, float(retry_after))
                    except ValueError:
                        delay = min(
                            60.0,
                            self.base_backoff * (2**attempt)
                            + random.uniform(0.1, 0.5),
                        )
                else:
                    delay = min(
                        60.0,
                        self.base_backoff * (2**attempt)
                        + random.uniform(0.1, 0.5),
                    )
                logger.warning(
                    "Rate limit hit (429) on %s. Retrying in %.2fs",
                    url,
                    delay,
                )
                self._sleeper(delay)
                continue

            # Server errors (5xx)
            if response.status_code in (500, 502, 503, 504):
                if attempt == self.max_retries:
                    return response
                backoff = min(
                    60.0,
                    self.base_backoff * (2**attempt) + random.uniform(0.1, 0.5),
                )
                logger.warning(
                    "Server error %d on %s. Retrying in %.2fs",
                    response.status_code,
                    url,
                    backoff,
                )
                self._sleeper(backoff)
                continue

            return response

        if last_exception:
            raise last_exception
        raise RuntimeError(f"Request failed after {self.max_retries} retries: {url}")


def get_month_chunks(
    start_date: date,
    end_date: date,
) -> list[tuple[str, date, date]]:
    """Split a date range into chronological monthly partition windows."""
    if end_date < start_date:
        raise ValueError("end_date must not be before start_date")

    chunks: list[tuple[str, date, date]] = []
    current = start_date

    while current <= end_date:
        year = current.year
        month = current.month
        if month == 12:
            next_month = date(year + 1, 1, 1)
        else:
            next_month = date(year, month + 1, 1)

        month_end = next_month - timedelta(days=1)
        chunk_end = min(end_date, month_end)
        partition_name = f"{year:04d}_{month:02d}"
        chunks.append((partition_name, current, chunk_end))
        current = next_month

    return chunks


@dataclass(frozen=True, slots=True)
class PartitionValidationResult:
    """Outcome of validating candles in a partition."""

    is_valid: bool
    row_count: int
    duplicate_count: int
    gap_count: int
    start_timestamp: str | None = None
    end_timestamp: str | None = None
    error_message: str | None = None
    warnings: tuple[str, ...] = ()


def validate_candles_dataframe(
    df: pd.DataFrame,
    *,
    symbol: str,
    chunk_start: date,
    chunk_end: date,
    calendar: MarketSessionCalendar,
) -> PartitionValidationResult:
    """Validate schema, monotonicity, OHLC prices, alignment, and record session gaps."""
    expected_cols = {"timestamp", "symbol", "open", "high", "low", "close", "volume"}
    missing_cols = expected_cols - set(df.columns)
    if missing_cols:
        return PartitionValidationResult(
            is_valid=False,
            row_count=len(df),
            duplicate_count=0,
            gap_count=0,
            error_message=f"Missing required columns: {sorted(missing_cols)}",
        )

    if df.empty:
        # Check if there were any trading days in this period
        has_trading_day = False
        cur = chunk_start
        while cur <= chunk_end:
            if calendar.is_trading_day(cur):
                has_trading_day = True
                break
            cur += timedelta(days=1)

        if has_trading_day:
            return PartitionValidationResult(
                is_valid=True,
                row_count=0,
                duplicate_count=0,
                gap_count=0,
                warnings=("No candle data returned for trading period.",),
            )
        return PartitionValidationResult(
            is_valid=True,
            row_count=0,
            duplicate_count=0,
            gap_count=0,
            warnings=("No trading sessions scheduled in requested window.",),
        )

    # Timestamp verification
    timestamps = pd.to_datetime(df["timestamp"], utc=True)
    if timestamps.isna().any():
        return PartitionValidationResult(
            is_valid=False,
            row_count=len(df),
            duplicate_count=0,
            gap_count=0,
            error_message="Timestamp column contains NaT or null values",
        )

    # Monotonicity and duplicates
    duplicate_count = int(timestamps.duplicated().sum())
    if duplicate_count > 0:
        return PartitionValidationResult(
            is_valid=False,
            row_count=len(df),
            duplicate_count=duplicate_count,
            gap_count=0,
            error_message=f"Found {duplicate_count} duplicate timestamps",
        )

    if not timestamps.is_monotonic_increasing:
        return PartitionValidationResult(
            is_valid=False,
            row_count=len(df),
            duplicate_count=0,
            gap_count=0,
            error_message="Timestamps are not strictly monotonically increasing",
        )

    # 5-minute alignment check
    invalid_align = (timestamps.dt.minute % 5 != 0) | (timestamps.dt.second != 0) | (timestamps.dt.microsecond != 0)
    if invalid_align.any():
        bad_examples = timestamps[invalid_align].head(3).tolist()
        return PartitionValidationResult(
            is_valid=False,
            row_count=len(df),
            duplicate_count=0,
            gap_count=0,
            error_message=f"Timestamps not aligned to 5-minute boundaries. Examples: {bad_examples}",
        )

    # Price validations
    for col in ("open", "high", "low", "close"):
        if (df[col] <= 0).any() or df[col].isna().any():
            return PartitionValidationResult(
                is_valid=False,
                row_count=len(df),
                duplicate_count=0,
                gap_count=0,
                error_message=f"Non-positive or NaN values detected in {col}",
            )

    if (df["high"] < df["low"]).any():
        return PartitionValidationResult(
            is_valid=False,
            row_count=len(df),
            duplicate_count=0,
            gap_count=0,
            error_message="High price strictly lower than Low price detected",
        )

    max_oc = df[["open", "close"]].max(axis=1)
    if (df["high"] < max_oc).any():
        return PartitionValidationResult(
            is_valid=False,
            row_count=len(df),
            duplicate_count=0,
            gap_count=0,
            error_message="High price less than max(open, close) detected",
        )

    min_oc = df[["open", "close"]].min(axis=1)
    if (df["low"] > min_oc).any():
        return PartitionValidationResult(
            is_valid=False,
            row_count=len(df),
            duplicate_count=0,
            gap_count=0,
            error_message="Low price greater than min(open, close) detected",
        )

    if (df["volume"] < 0).any() or df["volume"].isna().any():
        return PartitionValidationResult(
            is_valid=False,
            row_count=len(df),
            duplicate_count=0,
            gap_count=0,
            error_message="Negative or NaN volume detected",
        )

    # Session gap tally (gaps recorded, never synthetic filled)
    actual_timestamps_set = set(timestamps)
    gap_count = 0
    cur_date = chunk_start
    while cur_date <= chunk_end:
        if calendar.is_trading_day(cur_date):
            expected = calendar.expected_timestamps(cur_date, timedelta(minutes=5))
            expected_utc = {ts.astimezone(timezone.utc) for ts in expected}
            missing_in_session = expected_utc - actual_timestamps_set
            gap_count += len(missing_in_session)
        cur_date += timedelta(days=1)

    start_iso = timestamps.iloc[0].isoformat()
    end_iso = timestamps.iloc[-1].isoformat()

    return PartitionValidationResult(
        is_valid=True,
        row_count=len(df),
        duplicate_count=0,
        gap_count=gap_count,
        start_timestamp=start_iso,
        end_timestamp=end_iso,
    )


def write_partition_atomic(
    df: pd.DataFrame,
    output_path: Path,
) -> str:
    """Atomically write DataFrame to Parquet and return SHA-256 fingerprint."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = output_path.with_suffix(
        f".tmp_{hashlib.md5(os.urandom(16)).hexdigest()[:8]}.parquet"
    )

    try:
        df.to_parquet(temp_path, index=False, engine="pyarrow")

        # Verify read-back
        verify_df = pd.read_parquet(temp_path)
        if len(verify_df) != len(df):
            raise IOError(
                f"Row count mismatch on read-back: expected {len(df)}, got {len(verify_df)}"
            )

        hasher = hashlib.sha256()
        with open(temp_path, "rb") as f:
            while chunk := f.read(65536):
                hasher.update(chunk)
        sha256_hash = hasher.hexdigest()

        os.replace(temp_path, output_path)
        return sha256_hash
    finally:
        if temp_path.exists():
            try:
                temp_path.unlink()
            except OSError:
                pass


def verify_existing_partition(
    file_path: Path,
    *,
    symbol: str,
    chunk_start: date,
    chunk_end: date,
    calendar: MarketSessionCalendar,
) -> tuple[bool, PartitionValidationResult | None, str | None]:
    """Check if an existing partition is complete, valid, and covers requested range."""
    if not file_path.exists():
        return False, None, None

    try:
        df = pd.read_parquet(file_path)
    except Exception as exc:
        logger.warning("Existing partition unreadable at %s: %s", file_path, exc)
        return False, None, None

    validation = validate_candles_dataframe(
        df,
        symbol=symbol,
        chunk_start=chunk_start,
        chunk_end=chunk_end,
        calendar=calendar,
    )

    if not validation.is_valid:
        logger.warning(
            "Existing partition invalid at %s: %s",
            file_path,
            validation.error_message,
        )
        return False, validation, None

    # Coverage check: partition must cover chunk dates if data exists
    if not df.empty:
        ts = pd.to_datetime(df["timestamp"], utc=True)
        # Convert min/max timestamps to Asia/Kolkata date
        min_date = ts.min().tz_convert("Asia/Kolkata").date()
        max_date = ts.max().tz_convert("Asia/Kolkata").date()

        # If requested chunk has trading days before min_date or after max_date,
        # the partition is partial and must be re-fetched.
        cur = chunk_start
        while cur < min_date:
            if calendar.is_trading_day(cur):
                logger.info(
                    "Existing partition %s misses early dates (%s < %s); re-fetching.",
                    file_path,
                    cur,
                    min_date,
                )
                return False, validation, None
            cur += timedelta(days=1)

        cur = max_date + timedelta(days=1)
        while cur <= chunk_end:
            if calendar.is_trading_day(cur):
                logger.info(
                    "Existing partition %s misses late dates (%s > %s); re-fetching.",
                    file_path,
                    cur,
                    max_date,
                )
                return False, validation, None
            cur += timedelta(days=1)

    hasher = hashlib.sha256()
    with open(file_path, "rb") as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
    sha256_hash = hasher.hexdigest()

    return True, validation, sha256_hash


def build_manifest_record(
    *,
    output_dir: Path,
    requested_symbols: Sequence[str],
    start_date: date,
    end_date: date,
    timeframe_minutes: int,
    resolutions: Mapping[str, InstrumentResolution],
    partition_results: Mapping[str, list[dict[str, Any]]],
    corporate_warnings: Sequence[dict[str, Any]],
) -> dict[str, Any]:
    """Construct canonical manifest record."""
    total_rows = 0
    total_gaps = 0
    total_partitions = 0
    failed_partitions = 0

    for symbol_partitions in partition_results.values():
        for p in symbol_partitions:
            total_partitions += 1
            total_rows += p.get("row_count", 0)
            total_gaps += p.get("gap_count", 0)
            if p.get("validation_status") != "PASSED":
                failed_partitions += 1

    manifest = {
        "schema_version": "1.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "provider": "upstox",
        "timeframe_minutes": timeframe_minutes,
        "timezone_convention": "UTC (original session Asia/Kolkata)",
        "requested_symbols": list(requested_symbols),
        "requested_start_date": start_date.isoformat(),
        "requested_end_date": end_date.isoformat(),
        "disclaimer": (
            "Structural integrity verification does not constitute proof of zero "
            "look-ahead bias, absence of survivorship bias, or proof of a quantitative "
            "trading edge."
        ),
        "instrument_resolutions": {
            s: {
                "status": res.status.value,
                "instrument_key": res.instrument_key,
                "isin": res.isin,
                "warning": res.warning,
            }
            for s, res in resolutions.items()
        },
        "corporate_action_warnings": list(corporate_warnings),
        "partitions": partition_results,
        "summary": {
            "total_requested_symbols": len(requested_symbols),
            "total_partitions": total_partitions,
            "total_rows": total_rows,
            "total_gaps": total_gaps,
            "failed_partitions": failed_partitions,
        },
    }
    return manifest


def save_manifest_with_history(
    manifest: dict[str, Any],
    output_dir: Path,
) -> Path:
    """Save versioned manifest preserving prior audit history."""
    output_dir.mkdir(parents=True, exist_ok=True)
    manifests_history_dir = output_dir / "manifests"
    manifests_history_dir.mkdir(parents=True, exist_ok=True)

    manifest_file = output_dir / "manifest.json"

    # Archive previous manifest if present
    if manifest_file.exists():
        try:
            prev_data = json.loads(manifest_file.read_text(encoding="utf-8"))
            prev_ts = (
                prev_data.get("generated_at", "")
                .replace(":", "")
                .replace("-", "")
                .replace(".", "_")
            )
            if not prev_ts:
                prev_ts = str(int(time_module.time()))
            archive_path = manifests_history_dir / f"manifest_{prev_ts}.json"
            if not archive_path.exists():
                archive_path.write_text(
                    manifest_file.read_text(encoding="utf-8"), encoding="utf-8"
                )
        except Exception as exc:
            logger.warning("Could not archive existing manifest: %s", exc)

    # Write current versioned manifest
    current_ts = (
        manifest["generated_at"]
        .replace(":", "")
        .replace("-", "")
        .replace(".", "_")
    )
    versioned_path = manifests_history_dir / f"manifest_{current_ts}.json"
    manifest_json = json.dumps(manifest, indent=2)
    versioned_path.write_text(manifest_json, encoding="utf-8")

    # Atomic write to current manifest.json
    temp_manifest = manifest_file.with_suffix(".tmp.json")
    temp_manifest.write_text(manifest_json, encoding="utf-8")
    os.replace(temp_manifest, manifest_file)

    return manifest_file


class DownloaderEngine:
    """Coordinates resolution, fetching, validation, and storage of historical candles."""

    def __init__(
        self,
        *,
        access_token: str | None = None,
        provider: UpstoxHistoricalMarketDataProvider | None = None,
        instrument_map: Mapping[str, str] | None = None,
        output_dir: Path | str = DEFAULT_OUTPUT_DIR,
        rate_limit_rps: float = DEFAULT_RATE_LIMIT_RPS,
        max_retries: int = DEFAULT_MAX_RETRIES,
        calendar: MarketSessionCalendar | None = None,
        session: Any = None,
        base_url: str = DEFAULT_HISTORICAL_URL,
    ) -> None:
        self.output_dir = Path(output_dir)
        self.rate_limit_rps = rate_limit_rps
        self.max_retries = max_retries
        self.calendar = calendar or NSETradingCalendar()
        self.custom_map = dict(instrument_map or {})
        self.base_url = base_url

        self.retry_session = RateLimitedRetrySession(
            rate_limit_rps=rate_limit_rps,
            max_retries=max_retries,
            session=session,
        )

        self._token = (access_token or os.getenv("UPSTOX_ACCESS_TOKEN", "")).strip()
        self._provider = provider

    def _get_provider(
        self,
        symbol: str,
        instrument_key: str,
    ) -> UpstoxHistoricalMarketDataProvider:
        if self._provider is not None:
            return self._provider

        if not self._token:
            raise ValueError(
                "UPSTOX_ACCESS_TOKEN is required for downloading historical candles. "
                "Supply --access-token or configure UPSTOX_ACCESS_TOKEN in environment."
            )

        mapper_dict = {symbol: instrument_key}
        mapper_dict.update(self.custom_map)
        mapper = UpstoxInstrumentMapper(mapper_dict)

        return UpstoxHistoricalMarketDataProvider(
            access_token=self._token,
            instrument_mapper=mapper,
            base_url=self.base_url,
            session=self.retry_session,
        )

    def plan_run(
        self,
        symbols: Sequence[str],
        start_date: date,
        end_date: date,
    ) -> dict[str, Any]:
        """Generate a dry-run execution plan without network requests."""
        chunks = get_month_chunks(start_date, end_date)
        resolutions = {
            s: resolve_instrument(s, custom_map=self.custom_map) for s in symbols
        }

        plan: dict[str, Any] = {
            "symbols_count": len(symbols),
            "date_range": f"{start_date} to {end_date}",
            "month_chunks": [c[0] for c in chunks],
            "output_directory": str(self.output_dir),
            "rate_limit_rps": self.rate_limit_rps,
            "max_retries": self.max_retries,
            "planned_actions": [],
        }

        for symbol in symbols:
            res = resolutions[symbol]
            action = {
                "symbol": symbol,
                "status": res.status.value,
                "instrument_key": res.instrument_key,
                "warning": res.warning,
                "partitions": [],
            }
            if res.status == ResolutionStatus.RESOLVED:
                for part_name, c_start, c_end in chunks:
                    part_file = self.output_dir / symbol / f"{part_name}.parquet"
                    exists, _, _ = verify_existing_partition(
                        part_file,
                        symbol=symbol,
                        chunk_start=c_start,
                        chunk_end=c_end,
                        calendar=self.calendar,
                    )
                    action["partitions"].append(
                        {
                            "partition": part_name,
                            "range": f"{c_start} to {c_end}",
                            "file_exists_and_valid": exists,
                            "planned_operation": "SKIP_CACHED" if exists else "FETCH_PROVIDER",
                        }
                    )
            plan["planned_actions"].append(action)

        return plan

    def run(
        self,
        symbols: Sequence[str],
        start_date: date,
        end_date: date,
        timeframe_minutes: int = DEFAULT_TIMEFRAME_MINUTES,
    ) -> dict[str, Any]:
        """Execute historical ingestion with resumption, validation, and manifest generation."""
        chunks = get_month_chunks(start_date, end_date)
        resolutions = {
            s: resolve_instrument(s, custom_map=self.custom_map) for s in symbols
        }

        partition_results: dict[str, list[dict[str, Any]]] = {}
        corporate_warnings: list[dict[str, Any]] = []

        kolkata_tz = ZoneInfo("Asia/Kolkata")

        for symbol in symbols:
            res = resolutions[symbol]
            partition_results[symbol] = []

            if res.warning:
                corporate_warnings.append(
                    {
                        "symbol": symbol,
                        "status": res.status.value,
                        "warning": res.warning,
                    }
                )

            if res.status != ResolutionStatus.RESOLVED or not res.instrument_key:
                logger.warning(
                    "Skipping %s due to resolution status %s: %s",
                    symbol,
                    res.status.value,
                    res.warning,
                )
                continue

            provider = self._get_provider(symbol, res.instrument_key)

            for part_name, c_start, c_end in chunks:
                target_file = self.output_dir / symbol / f"{part_name}.parquet"

                # 1. Check resumption
                is_valid, validation, sha = verify_existing_partition(
                    target_file,
                    symbol=symbol,
                    chunk_start=c_start,
                    chunk_end=c_end,
                    calendar=self.calendar,
                )

                if is_valid and validation is not None and sha is not None:
                    partition_results[symbol].append(
                        {
                            "partition": part_name,
                            "file_path": str(target_file.relative_to(self.output_dir)),
                            "sha256": sha,
                            "row_count": validation.row_count,
                            "duplicate_count": validation.duplicate_count,
                            "gap_count": validation.gap_count,
                            "start_timestamp": validation.start_timestamp,
                            "end_timestamp": validation.end_timestamp,
                            "validation_status": "PASSED",
                            "reused_from_cache": True,
                        }
                    )
                    continue

                # 2. Fetch from provider
                # Construct timestamps in Asia/Kolkata spanning full requested session days
                req_start = datetime.combine(c_start, time(0, 0), tzinfo=kolkata_tz)
                req_end = datetime.combine(
                    c_end + timedelta(days=1), time(0, 0), tzinfo=kolkata_tz
                )

                request = HistoricalDataRequest(
                    symbol=symbol,
                    exchange="NSE",
                    timeframe_minutes=timeframe_minutes,
                    start=req_start,
                    end=req_end,
                )

                try:
                    bars = provider.get_bars(request)
                except UpstoxHistoricalDataError as exc:
                    if "no historical candles" in str(exc).lower():
                        bars = ()
                    else:
                        logger.error(
                            "Failed to fetch %s [%s to %s]: %s",
                            symbol,
                            c_start,
                            c_end,
                            exc,
                        )
                        partition_results[symbol].append(
                            {
                                "partition": part_name,
                                "file_path": str(target_file.relative_to(self.output_dir)),
                                "validation_status": "FAILED_FETCH",
                                "error": str(exc),
                                "reused_from_cache": False,
                            }
                        )
                        continue
                except Exception as exc:
                    logger.error("Unexpected fetch error %s: %s", symbol, exc)
                    partition_results[symbol].append(
                        {
                            "partition": part_name,
                            "file_path": str(target_file.relative_to(self.output_dir)),
                            "validation_status": "FAILED_FETCH",
                            "error": str(exc),
                            "reused_from_cache": False,
                        }
                    )
                    continue

                # 3. Convert candles to DataFrame
                rows = []
                for b in bars:
                    utc_ts = b.timestamp.astimezone(timezone.utc)
                    rows.append(
                        {
                            "timestamp": utc_ts,
                            "symbol": symbol,
                            "open": float(b.open),
                            "high": float(b.high),
                            "low": float(b.low),
                            "close": float(b.close),
                            "volume": float(b.volume),
                        }
                    )

                df = pd.DataFrame(rows)
                if not df.empty:
                    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
                    df = df.sort_values("timestamp").reset_index(drop=True)

                # 4. Validate
                val = validate_candles_dataframe(
                    df,
                    symbol=symbol,
                    chunk_start=c_start,
                    chunk_end=c_end,
                    calendar=self.calendar,
                )

                if not val.is_valid:
                    logger.error(
                        "Validation failed for %s partition %s: %s",
                        symbol,
                        part_name,
                        val.error_message,
                    )
                    partition_results[symbol].append(
                        {
                            "partition": part_name,
                            "file_path": str(target_file.relative_to(self.output_dir)),
                            "validation_status": "FAILED_VALIDATION",
                            "error": val.error_message,
                            "reused_from_cache": False,
                        }
                    )
                    continue

                # 5. Atomic write
                sha256_hash = write_partition_atomic(df, target_file)

                partition_results[symbol].append(
                    {
                        "partition": part_name,
                        "file_path": str(target_file.relative_to(self.output_dir)),
                        "sha256": sha256_hash,
                        "row_count": val.row_count,
                        "duplicate_count": val.duplicate_count,
                        "gap_count": val.gap_count,
                        "start_timestamp": val.start_timestamp,
                        "end_timestamp": val.end_timestamp,
                        "validation_status": "PASSED",
                        "reused_from_cache": False,
                    }
                )

        manifest = build_manifest_record(
            output_dir=self.output_dir,
            requested_symbols=symbols,
            start_date=start_date,
            end_date=end_date,
            timeframe_minutes=timeframe_minutes,
            resolutions=resolutions,
            partition_results=partition_results,
            corporate_warnings=corporate_warnings,
        )

        save_manifest_with_history(manifest, self.output_dir)
        return manifest


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse command line arguments."""
    parser = argparse.ArgumentParser(
        description="Resumable, integrity-checked historical 5-minute data ingestion for STOCK_BOT V1."
    )
    parser.add_argument(
        "--symbols",
        type=str,
        default=",".join(DEFAULT_SYMBOLS),
        help="Comma-separated symbols to download (e.g. NIFTY50,RELIANCE,TCS).",
    )
    parser.add_argument(
        "--start-date",
        type=str,
        required=True,
        help="Start date in YYYY-MM-DD format (inclusive).",
    )
    parser.add_argument(
        "--end-date",
        type=str,
        required=True,
        help="End date in YYYY-MM-DD format (inclusive).",
    )
    parser.add_argument(
        "--timeframe-minutes",
        type=int,
        default=DEFAULT_TIMEFRAME_MINUTES,
        help="Candle timeframe in minutes (default: 5).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Directory to write Parquet partitions and manifests (default: data/historical_5m).",
    )
    parser.add_argument(
        "--rate-limit-rps",
        type=float,
        default=DEFAULT_RATE_LIMIT_RPS,
        help="Maximum requests per second to Upstox API (default: 4.0).",
    )
    parser.add_argument(
        "--max-retries",
        type=int,
        default=DEFAULT_MAX_RETRIES,
        help="Maximum retries for retryable HTTP errors (default: 3).",
    )
    parser.add_argument(
        "--access-token",
        type=str,
        default=None,
        help="Upstox API access token (falls back to UPSTOX_ACCESS_TOKEN env var).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Inspect plan, instruments, and chunks without executing network requests.",
    )

    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """Main CLI entrypoint."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    args = parse_args(argv)

    try:
        start_date = date.fromisoformat(args.start_date.strip())
        end_date = date.fromisoformat(args.end_date.strip())
    except ValueError as exc:
        print(f"Error parsing dates: {exc}", file=sys.stderr)
        return 2

    if end_date < start_date:
        print("Error: end-date cannot be earlier than start-date", file=sys.stderr)
        return 2

    symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    if not symbols:
        print("Error: at least one symbol must be specified", file=sys.stderr)
        return 2

    engine = DownloaderEngine(
        access_token=args.access_token,
        output_dir=args.output_dir,
        rate_limit_rps=args.rate_limit_rps,
        max_retries=args.max_retries,
    )

    if args.dry_run:
        plan = engine.plan_run(symbols, start_date, end_date)
        print("=== DRY RUN HISTORICAL INGESTION PLAN ===")
        print(json.dumps(plan, indent=2))
        return 0

    print(
        f"Starting historical ingestion: {len(symbols)} symbols from "
        f"{start_date} to {end_date} (timeframe={args.timeframe_minutes}m)"
    )

    manifest = engine.run(
        symbols=symbols,
        start_date=start_date,
        end_date=end_date,
        timeframe_minutes=args.timeframe_minutes,
    )

    summary = manifest.get("summary", {})
    print("=== INGESTION SUMMARY ===")
    print(json.dumps(summary, indent=2))
    print(f"Manifest written to: {args.output_dir / 'manifest.json'}")

    if summary.get("failed_partitions", 0) > 0:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

