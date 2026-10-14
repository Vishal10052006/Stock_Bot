"""Automated mock-based tests for Upstox historical data downloader CLI."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
import json
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from market.candles.models import Candle
from market.data.historical.adapters.upstox import (
    UpstoxHistoricalDataError,
    UpstoxHistoricalMarketDataProvider,
)
from market.data.historical.models import HistoricalDataRequest
from market.data.historical.nse_calendar import NSETradingCalendar
from scripts.data.download_upstox_history import (
    DownloaderEngine,
    InstrumentResolution,
    RateLimitedRetrySession,
    ResolutionStatus,
    build_manifest_record,
    get_month_chunks,
    main,
    parse_args,
    resolve_instrument,
    save_manifest_with_history,
    validate_candles_dataframe,
    verify_existing_partition,
    write_partition_atomic,
)


class MockHttpResponse:
    """Mock HTTP response double for network isolation."""

    def __init__(
        self,
        status_code: int = 200,
        payload: Any = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.status_code = status_code
        self._payload = payload or {"status": "success", "data": {"candles": []}}
        self.headers = headers or {}

    @property
    def ok(self) -> bool:
        return 200 <= self.status_code < 400

    def json(self) -> Any:
        return self._payload


def make_sample_candles(
    symbol: str,
    session_date: date,
    count: int = 5,
    base_price: float = 100.0,
) -> list[Candle]:
    """Generate canonical 5-minute Candle test fixtures."""
    kolkata = ZoneInfo("Asia/Kolkata")
    start_dt = datetime.combine(session_date, time(9, 15), tzinfo=kolkata)

    bars = []
    for i in range(count):
        ts = start_dt + timedelta(minutes=5 * i)
        bars.append(
            Candle(
                symbol=symbol,
                exchange="NSE",
                timeframe_minutes=5,
                timestamp=ts,
                open=base_price + i,
                high=base_price + i + 2.0,
                low=base_price + i - 1.0,
                close=base_price + i + 1.0,
                volume=1000.0 + i * 50,
            )
        )
    return bars


def make_sample_df(
    symbol: str,
    session_date: date,
    count: int = 5,
    base_price: float = 100.0,
) -> pd.DataFrame:
    """Generate DataFrame fixture matching canonical Candle schema."""
    bars = make_sample_candles(symbol, session_date, count, base_price)
    rows = [
        {
            "timestamp": b.timestamp.astimezone(timezone.utc),
            "symbol": b.symbol,
            "open": b.open,
            "high": b.high,
            "low": b.low,
            "close": b.close,
            "volume": b.volume,
        }
        for b in bars
    ]
    df = pd.DataFrame(rows)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    return df


# ---------------------------------------------------------------------------
# 1. CLI Parsing & Dry-Run Tests
# ---------------------------------------------------------------------------


def test_cli_argument_parsing_defaults():
    args = parse_args(["--start-date", "2026-08-01", "--end-date", "2026-08-31"])
    assert args.start_date == "2026-08-01"
    assert args.end_date == "2026-08-31"
    assert args.timeframe_minutes == 5
    assert args.rate_limit_rps == 4.0
    assert args.max_retries == 3
    assert not args.dry_run
    assert "RELIANCE" in args.symbols


def test_cli_dry_run_zero_network_calls(capsys):
    exit_code = main(
        [
            "--dry-run",
            "--symbols",
            "NIFTY50,RELIANCE,TATAMOTORS,TMPV",
            "--start-date",
            "2026-08-01",
            "--end-date",
            "2026-09-15",
        ]
    )
    assert exit_code == 0
    captured = capsys.readouterr()
    assert "=== DRY RUN HISTORICAL INGESTION PLAN ===" in captured.out
    plan = json.loads(
        captured.out.split("=== DRY RUN HISTORICAL INGESTION PLAN ===")[1]
    )
    assert plan["symbols_count"] == 4
    assert plan["month_chunks"] == ["2026_08", "2026_09"]

    # Verify corporate action handling in dry run
    actions_by_symbol = {a["symbol"]: a for a in plan["planned_actions"]}
    assert actions_by_symbol["TATAMOTORS"]["status"] == "UNRESOLVED_CORPORATE_ACTION"
    assert len(actions_by_symbol["TATAMOTORS"]["partitions"]) == 0
    assert actions_by_symbol["TMPV"]["status"] == "RESOLVED"
    assert len(actions_by_symbol["TMPV"]["partitions"]) == 2


# ---------------------------------------------------------------------------
# 2. Date Chunking Tests
# ---------------------------------------------------------------------------


def test_get_month_chunks_single_partial_month():
    chunks = get_month_chunks(date(2026, 8, 5), date(2026, 8, 20))
    assert len(chunks) == 1
    assert chunks[0] == ("2026_08", date(2026, 8, 5), date(2026, 8, 20))


def test_get_month_chunks_across_year_boundary():
    chunks = get_month_chunks(date(2025, 11, 15), date(2026, 2, 10))
    assert len(chunks) == 4
    assert chunks[0] == ("2025_11", date(2025, 11, 15), date(2025, 11, 30))
    assert chunks[1] == ("2025_12", date(2025, 12, 1), date(2025, 12, 31))
    assert chunks[2] == ("2026_01", date(2026, 1, 1), date(2026, 1, 31))
    assert chunks[3] == ("2026_02", date(2026, 2, 1), date(2026, 2, 10))


def test_get_month_chunks_invalid_order_raises():
    with pytest.raises(ValueError, match="end_date must not be before start_date"):
        get_month_chunks(date(2026, 8, 20), date(2026, 8, 5))


# ---------------------------------------------------------------------------
# 3. Instrument Resolution & Corporate Actions Tests
# ---------------------------------------------------------------------------


def test_resolve_instrument_benchmark_and_sector():
    res_bench = resolve_instrument("NIFTY50")
    assert res_bench.status is ResolutionStatus.RESOLVED
    assert res_bench.instrument_key == "NSE_INDEX|Nifty 50"

    res_sector = resolve_instrument("NIFTY_BANK")
    assert res_sector.status is ResolutionStatus.RESOLVED
    assert res_sector.instrument_key == "NSE_INDEX|Nifty Bank"


def test_resolve_instrument_corporate_action_tatamotors():
    res = resolve_instrument("TATAMOTORS")
    assert res.status is ResolutionStatus.UNRESOLVED_CORPORATE_ACTION
    assert res.instrument_key is None
    assert "2026 demerger" in res.warning

    # Explicit post-demerger series resolution
    res_pv = resolve_instrument("TMPV")
    assert res_pv.status is ResolutionStatus.RESOLVED
    assert res_pv.instrument_key == "NSE_EQ|INE155A01022"
    assert res_pv.isin == "INE155A01022"

    res_cv = resolve_instrument("TMCV")
    assert res_cv.status is ResolutionStatus.RESOLVED
    assert res_cv.instrument_key == "NSE_EQ|INE1TAE01010"
    assert res_cv.isin == "INE1TAE01010"


def test_resolve_instrument_unknown_symbol():
    res = resolve_instrument("UNKNOWN_TICKER_999")
    assert res.status is ResolutionStatus.NOT_FOUND
    assert res.instrument_key is None


# ---------------------------------------------------------------------------
# 4. Rate Limiting & Bounded Retry Tests
# ---------------------------------------------------------------------------


def test_rate_limited_session_throttles():
    sleep_calls = []
    fake_time = [100.0]

    def mock_sleep(seconds: float):
        sleep_calls.append(seconds)
        fake_time[0] += seconds

    def mock_clock():
        return fake_time[0]

    mock_http = MagicMock()
    mock_http.get.return_value = MockHttpResponse(200)

    session = RateLimitedRetrySession(
        rate_limit_rps=4.0,  # 0.25s interval
        session=mock_http,
        sleeper=mock_sleep,
        clock=mock_clock,
    )

    # First call: no prior request, zero sleep
    session.get("http://example.test", headers={}, timeout=5.0)
    assert len(sleep_calls) == 0

    # Second call immediately after: should sleep 0.25s
    session.get("http://example.test", headers={}, timeout=5.0)
    assert len(sleep_calls) == 1
    assert sleep_calls[0] == pytest.approx(0.25)


def test_rate_limited_session_retries_on_429_with_retry_after():
    sleep_calls = []
    mock_http = MagicMock()
    mock_http.get.side_effect = [
        MockHttpResponse(429, headers={"Retry-After": "2.5"}),
        MockHttpResponse(200),
    ]

    session = RateLimitedRetrySession(
        rate_limit_rps=100.0,
        max_retries=2,
        session=mock_http,
        sleeper=sleep_calls.append,
        clock=lambda: 100.0,
    )

    resp = session.get("http://example.test", headers={}, timeout=5.0)
    assert resp.status_code == 200
    assert 2.5 in sleep_calls
    assert mock_http.get.call_count == 2


def test_rate_limited_session_retries_on_503_and_backs_off():
    sleep_calls = []
    mock_http = MagicMock()
    mock_http.get.side_effect = [
        MockHttpResponse(503),
        MockHttpResponse(503),
        MockHttpResponse(200),
    ]

    session = RateLimitedRetrySession(
        rate_limit_rps=100.0,
        max_retries=3,
        base_backoff_seconds=0.1,
        session=mock_http,
        sleeper=sleep_calls.append,
        clock=lambda: 100.0,
    )

    resp = session.get("http://example.test", headers={}, timeout=5.0)
    assert resp.status_code == 200
    assert mock_http.get.call_count == 3
    assert len(sleep_calls) >= 2


def test_rate_limited_session_fails_fast_on_permanent_client_errors():
    sleep_calls = []
    mock_http = MagicMock()
    mock_http.get.return_value = MockHttpResponse(401)

    session = RateLimitedRetrySession(
        rate_limit_rps=100.0,
        max_retries=3,
        session=mock_http,
        sleeper=sleep_calls.append,
        clock=lambda: 100.0,
    )

    resp = session.get("http://example.test", headers={}, timeout=5.0)
    assert resp.status_code == 401
    # 401 Unauthorized should NOT be retried
    assert mock_http.get.call_count == 1


# ---------------------------------------------------------------------------
# 5. Data Validation & Hygiene Tests
# ---------------------------------------------------------------------------


def test_validation_passes_valid_dataframe():
    calendar = NSETradingCalendar()
    session_date = date(2026, 8, 3)  # Monday
    df = make_sample_df("RELIANCE", session_date, count=5)

    result = validate_candles_dataframe(
        df,
        symbol="RELIANCE",
        chunk_start=session_date,
        chunk_end=session_date,
        calendar=calendar,
    )
    assert result.is_valid
    assert result.row_count == 5
    assert result.duplicate_count == 0
    # Expected regular session has 75 candles, 5 present -> 70 gaps recorded
    assert result.gap_count == 70


def test_validation_fails_on_duplicate_timestamps():
    calendar = NSETradingCalendar()
    session_date = date(2026, 8, 3)
    df = make_sample_df("RELIANCE", session_date, count=3)
    # Duplicate the second row
    df = pd.concat([df, df.iloc[[1]]]).sort_values("timestamp")

    result = validate_candles_dataframe(
        df,
        symbol="RELIANCE",
        chunk_start=session_date,
        chunk_end=session_date,
        calendar=calendar,
    )
    assert not result.is_valid
    assert result.duplicate_count == 1
    assert "duplicate timestamps" in result.error_message


def test_validation_fails_on_unaligned_timestamps():
    calendar = NSETradingCalendar()
    session_date = date(2026, 8, 3)
    df = make_sample_df("RELIANCE", session_date, count=3)
    # Tamper timestamp to 09:17 (not divisible by 5)
    df.loc[1, "timestamp"] = df.loc[1, "timestamp"] + timedelta(minutes=2)

    result = validate_candles_dataframe(
        df,
        symbol="RELIANCE",
        chunk_start=session_date,
        chunk_end=session_date,
        calendar=calendar,
    )
    assert not result.is_valid
    assert "aligned to 5-minute" in result.error_message


def test_validation_fails_on_invalid_ohlc_relationships():
    calendar = NSETradingCalendar()
    session_date = date(2026, 8, 3)

    # High < Low
    df_hl = make_sample_df("RELIANCE", session_date, count=2)
    df_hl.loc[0, "high"] = 90.0
    df_hl.loc[0, "low"] = 110.0
    res_hl = validate_candles_dataframe(
        df_hl,
        symbol="RELIANCE",
        chunk_start=session_date,
        chunk_end=session_date,
        calendar=calendar,
    )
    assert not res_hl.is_valid
    assert "strictly lower" in res_hl.error_message

    # High < Open
    df_ho = make_sample_df("RELIANCE", session_date, count=2)
    df_ho.loc[0, "open"] = 120.0
    df_ho.loc[0, "high"] = 110.0
    res_ho = validate_candles_dataframe(
        df_ho,
        symbol="RELIANCE",
        chunk_start=session_date,
        chunk_end=session_date,
        calendar=calendar,
    )
    assert not res_ho.is_valid
    assert "max(open, close)" in res_ho.error_message

    # Negative volume
    df_vol = make_sample_df("RELIANCE", session_date, count=2)
    df_vol.loc[0, "volume"] = -10.0
    res_vol = validate_candles_dataframe(
        df_vol,
        symbol="RELIANCE",
        chunk_start=session_date,
        chunk_end=session_date,
        calendar=calendar,
    )
    assert not res_vol.is_valid
    assert "Negative" in res_vol.error_message


# ---------------------------------------------------------------------------
# 6. Atomic Write & Partition Verification Tests
# ---------------------------------------------------------------------------


def test_write_partition_atomic_creates_valid_parquet(tmp_path: Path):
    session_date = date(2026, 8, 3)
    df = make_sample_df("RELIANCE", session_date, count=5)
    out_file = tmp_path / "RELIANCE" / "2026_08.parquet"

    sha = write_partition_atomic(df, out_file)
    assert out_file.exists()
    assert isinstance(sha, str) and len(sha) == 64

    # Verify no leftover temporary files
    parent_files = list(out_file.parent.glob("*.tmp*"))
    assert len(parent_files) == 0

    read_back = pd.read_parquet(out_file)
    assert len(read_back) == 5


def test_verify_existing_partition_resumes_valid(tmp_path: Path):
    calendar = NSETradingCalendar()
    session_date = date(2026, 8, 3)
    df = make_sample_df("RELIANCE", session_date, count=5)
    out_file = tmp_path / "RELIANCE" / "2026_08.parquet"
    write_partition_atomic(df, out_file)

    is_valid, val, sha = verify_existing_partition(
        out_file,
        symbol="RELIANCE",
        chunk_start=session_date,
        chunk_end=session_date,
        calendar=calendar,
    )
    assert is_valid
    assert val is not None
    assert val.row_count == 5
    assert sha is not None


def test_verify_existing_partition_rejects_corrupted(tmp_path: Path):
    calendar = NSETradingCalendar()
    session_date = date(2026, 8, 3)
    out_file = tmp_path / "RELIANCE" / "2026_08.parquet"
    out_file.parent.mkdir(parents=True)
    out_file.write_text("corrupted bytes")

    is_valid, val, sha = verify_existing_partition(
        out_file,
        symbol="RELIANCE",
        chunk_start=session_date,
        chunk_end=session_date,
        calendar=calendar,
    )
    assert not is_valid
    assert val is None
    assert sha is None


# ---------------------------------------------------------------------------
# 7. Engine Ingestion & Manifest Integrity Tests
# ---------------------------------------------------------------------------


def test_downloader_engine_mock_run_and_manifest_history(tmp_path: Path):
    session_date = date(2026, 8, 3)
    bars = make_sample_candles("RELIANCE", session_date, count=10)

    mock_provider = MagicMock(spec=UpstoxHistoricalMarketDataProvider)
    mock_provider.get_bars.return_value = bars

    engine = DownloaderEngine(
        provider=mock_provider,
        # Keep the unit test hermetic: instrument resolution must not depend on
        # the optional local Upstox reference-master file being present in CI.
        instrument_map={"RELIANCE": "NSE_EQ|INE002A01018"},
        output_dir=tmp_path,
        rate_limit_rps=100.0,
    )

    # First run: downloads and writes manifest
    manifest_1 = engine.run(
        symbols=["RELIANCE"],
        start_date=session_date,
        end_date=session_date,
    )
    assert manifest_1["summary"]["total_partitions"] == 1
    assert manifest_1["summary"]["total_rows"] == 10
    assert manifest_1["summary"]["failed_partitions"] == 0

    manifest_file = tmp_path / "manifest.json"
    assert manifest_file.exists()

    # Second run: should resume from disk without querying provider
    mock_provider.get_bars.reset_mock()
    manifest_2 = engine.run(
        symbols=["RELIANCE"],
        start_date=session_date,
        end_date=session_date,
    )
    mock_provider.get_bars.assert_not_called()
    assert (
        manifest_2["partitions"]["RELIANCE"][0]["reused_from_cache"] is True
    )

    # Check that prior manifest history is preserved in manifests/ directory
    history_files = list((tmp_path / "manifests").glob("manifest_*.json"))
    assert len(history_files) >= 1

