"""Step 2 Certification Tests: PIT 5m Backfill, Checkpointing, Quality, Manifest & Dev Cap."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import numpy as np
import pandas as pd
import pytest

from scripts import backfill_5m_multi_year as bf
from scripts.run_phase2_backtest_scheduler import load_dev_end_date
from scripts.run_phase3_phase4_dev_eval import compute_dataset_sha256, load_development_5m_ohlcv

IST = ZoneInfo("Asia/Kolkata")


def test_build_date_chunks_respects_28_day_cap_and_continuity() -> None:
    start = dt.date(2022, 1, 1)
    end = dt.date(2022, 4, 15)
    chunks = bf.build_date_chunks(start, end)
    assert len(chunks) == 4
    assert chunks[0][0] == "2022-01-01"
    assert chunks[-1][1] == "2022-04-15"

    prev_end: dt.date | None = None
    for f_s, t_s in chunks:
        fd = dt.date.fromisoformat(f_s)
        td = dt.date.fromisoformat(t_s)
        span_days = (td - fd).days + 1
        assert 1 <= span_days <= 28
        if prev_end is not None:
            assert fd == prev_end + dt.timedelta(days=1)
        prev_end = td

    with pytest.raises(ValueError, match="max_chunk_days"):
        bf.build_date_chunks(start, end, max_chunk_days=29)


def test_rate_pacer_and_429_exponential_backoff() -> None:
    # Deterministic fake clock + sleep recorder verifying 4 req/s and 1800/30m pacing
    now = [0.0]
    sleeps: list[float] = []

    def fake_clock() -> float:
        return now[0]

    def fake_sleep(sec: float) -> None:
        sleeps.append(sec)
        now[0] += sec

    pacer = bf.MultiWindowRatePacer(
        max_per_sec=4.0,
        max_per_min=400,
        max_per_30min=1800,
        clock_fn=fake_clock,
        sleep_fn=fake_sleep,
    )
    assert pacer.acquire() == 0.0
    wait2 = pacer.acquire()
    assert wait2 == pytest.approx(0.25)

    calls = {"n": 0}
    retry_sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        assert "/v3/historical-candle/" in str(request.url)
        assert "/minutes/5/2022-01-28/2022-01-01" in str(request.url)
        if calls["n"] == 1:
            return httpx.Response(429, headers={"Retry-After": "1.2"}, text="rate limited")
        if calls["n"] == 2:
            return httpx.Response(429, text="rate limited")
        return httpx.Response(
            200,
            json={
                "status": "success",
                "data": {
                    "candles": [
                        ["2022-01-03T09:15:00+05:30", 100.0, 102.0, 99.5, 101.0, 12000],
                    ]
                },
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        res = bf.fetch_upstox_5m_chunk(
            client,
            "RELIANCE",
            "NSE_EQ|INE002A01018",
            "2022-01-01",
            "2022-01-28",
            pacer=pacer,
            max_retries=4,
            backoff_base_sec=1.0,
            sleep_fn=retry_sleeps.append,
        )

    assert res.ok is True
    assert res.status_code == 200
    assert res.attempts == 3
    assert len(res.candles) == 1
    assert retry_sleeps[0] == pytest.approx(1.2)  # Retry-After honored
    assert retry_sleeps[1] == pytest.approx(2.0)  # exponential backoff 1.0 * 2^1


def test_resumable_per_symbol_checkpoint_cache_skips_completed(tmp_path: Path) -> None:
    requested_keys: list[str] = []
    fail_tcs_once = {"flag": True}

    def handler(request: httpx.Request) -> httpx.Response:
        url_s = str(request.url)
        if "INE002A01018" in url_s:
            requested_keys.append("RELIANCE")
            return httpx.Response(
                200,
                json={"data": {"candles": [["2022-01-03T09:15:00+05:30", 2400.0, 2410.0, 2395.0, 2405.0, 5000]]}},
            )
        if "INE467B01029" in url_s:
            requested_keys.append("TCS")
            if fail_tcs_once["flag"]:
                return httpx.Response(503, text="temporary outage")
            return httpx.Response(
                200,
                json={"data": {"candles": [["2022-01-03T09:15:00+05:30", 3700.0, 3710.0, 3690.0, 3705.0, 3000]]}},
            )
        return httpx.Response(404)

    imap = {
        "RELIANCE": "NSE_EQ|INE002A01018",
        "TCS": "NSE_EQ|INE467B01029",
    }
    cache_dir = tmp_path / "cache"

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        df1, stats1 = bf.fetch_universe_with_checkpoints(
            client,
            imap,
            dt.date(2022, 1, 1),
            dt.date(2022, 1, 10),
            cache_dir=cache_dir,
            max_retries=0,
        )
        assert "RELIANCE" in stats1["fetched_symbols"]
        assert "TCS" in stats1["failed_symbols"]
        assert len(df1) == 1
        assert (cache_dir / "RELIANCE.meta.json").is_file()
        assert not (cache_dir / "TCS.meta.json").is_file()

        # Resume run: RELIANCE must be skipped (0 HTTP requests), TCS re-fetched and cached
        requested_keys.clear()
        fail_tcs_once["flag"] = False
        df2, stats2 = bf.fetch_universe_with_checkpoints(
            client,
            imap,
            dt.date(2022, 1, 1),
            dt.date(2022, 1, 10),
            cache_dir=cache_dir,
            max_retries=0,
        )
        assert requested_keys == ["TCS"]
        assert stats2["skipped_cached_symbols"] == ["RELIANCE"]
        assert stats2["fetched_symbols"] == ["TCS"]
        assert stats2["failed_symbols"] == {}
        assert set(df2["symbol"].unique()) == {"RELIANCE", "TCS"}


def test_quality_cleaning_quarantines_bad_candles_and_deduplicates() -> None:
    raw = pd.DataFrame(
        [
            # Valid rows (including out-of-order and duplicate)
            {"timestamp": "2024-10-28T09:20:00+05:30", "symbol": "RELIANCE", "open": 1300.0, "high": 1310.0, "low": 1295.0, "close": 1305.0, "volume": 1000.0},
            {"timestamp": "2024-10-28T09:15:00+05:30", "symbol": "RELIANCE", "open": 1290.0, "high": 1302.0, "low": 1288.0, "close": 1299.0, "volume": 900.0},
            # Duplicate of 09:15 (last kept)
            {"timestamp": "2024-10-28T09:15:00+05:30", "symbol": "RELIANCE", "open": 1290.0, "high": 1303.0, "low": 1288.0, "close": 1300.0, "volume": 950.0},
            # Bad: high < close
            {"timestamp": "2024-10-28T09:25:00+05:30", "symbol": "RELIANCE", "open": 1300.0, "high": 1301.0, "low": 1295.0, "close": 1305.0, "volume": 500.0},
            # Bad: low <= 0
            {"timestamp": "2024-10-28T09:30:00+05:30", "symbol": "RELIANCE", "open": 1300.0, "high": 1305.0, "low": 0.0, "close": 1302.0, "volume": 500.0},
            # Bad: negative volume
            {"timestamp": "2024-10-28T09:35:00+05:30", "symbol": "RELIANCE", "open": 1300.0, "high": 1305.0, "low": 1295.0, "close": 1302.0, "volume": -10.0},
            # Bad: NaN close
            {"timestamp": "2024-10-28T09:40:00+05:30", "symbol": "RELIANCE", "open": 1300.0, "high": 1305.0, "low": 1295.0, "close": np.nan, "volume": 100.0},
            # Bad: low > min(open, close)
            {"timestamp": "2024-10-28T09:45:00+05:30", "symbol": "RELIANCE", "open": 1300.0, "high": 1305.0, "low": 1301.0, "close": 1302.0, "volume": 100.0},
        ]
    )

    clean, q = bf.validate_clean_and_adjust_5m(raw)
    assert q["dropped_bad_candle_count"] == 5
    assert q["duplicate_rows_removed"] == 1
    assert len(clean) == 2
    assert str(clean["timestamp"].dt.tz) == "Asia/Kolkata"
    assert clean["timestamp"].is_monotonic_increasing
    assert clean.iloc[0]["close"] == pytest.approx(1300.0)  # dedup kept last
    assert {"adj_open", "adj_high", "adj_low", "adj_close", "adj_volume", "is_corp_action_ex_date"}.issubset(clean.columns)
    assert bool(clean.iloc[0]["is_corp_action_ex_date"]) is True  # Verified RELIANCE bonus ex-date 2024-10-28

    # Naive timestamps must fail closed
    naive = raw.iloc[:1].copy()
    naive["timestamp"] = "2024-10-28 09:15:00"
    with pytest.raises(ValueError, match="naive timestamps"):
        bf.validate_clean_and_adjust_5m(naive)


def test_deterministic_manifest_sha256_and_ca_attachment(tmp_path: Path) -> None:
    raw = pd.DataFrame(
        [
            {"timestamp": pd.Timestamp("2024-10-25 09:15:00+05:30"), "symbol": "RELIANCE", "open": 2650.0, "high": 2660.0, "low": 2640.0, "close": 2655.0, "volume": 10000.0},
            {"timestamp": pd.Timestamp("2024-10-28 09:15:00+05:30"), "symbol": "RELIANCE", "open": 1330.0, "high": 1340.0, "low": 1320.0, "close": 1335.0, "volume": 20000.0},
            {"timestamp": pd.Timestamp("2024-10-28 09:15:00+05:30"), "symbol": "NIFTY 50", "open": 24300.0, "high": 24350.0, "low": 24250.0, "close": 24320.0, "volume": 0.0},
        ]
    )
    clean1, q1 = bf.validate_clean_and_adjust_5m(raw)
    clean2, q2 = bf.validate_clean_and_adjust_5m(raw)
    p1 = tmp_path / "run1.parquet"
    p2 = tmp_path / "run2.parquet"
    bf._atomic_write_parquet(clean1, p1)
    bf._atomic_write_parquet(clean2, p2)

    dev_cap = load_dev_end_date()
    m1 = bf.build_dataset_manifest(
        clean1,
        parquet_path=p1,
        universe="nifty50",
        requested_from_date=dt.date(2024, 10, 25),
        requested_to_date=dt.date(2024, 10, 28),
        dev_end_date_cap=dev_cap,
        includes_holdout_vault_only=False,
        quality=q1,
    )
    m2 = bf.build_dataset_manifest(
        clean2,
        parquet_path=p2,
        universe="nifty50",
        requested_from_date=dt.date(2024, 10, 25),
        requested_to_date=dt.date(2024, 10, 28),
        dev_end_date_cap=dev_cap,
        includes_holdout_vault_only=False,
        quality=q2,
    )

    assert m1["dataset_sha256"] == m2["dataset_sha256"]
    assert m1["dataset_sha256"] == compute_dataset_sha256(p1)
    assert m1["universe"] == "nifty50"
    assert m1["symbol_count"] == 2
    assert m1["symbols"] == ["NIFTY 50", "RELIANCE"]
    assert m1["total_rows"] == 3
    assert m1["ca_adjusted"] is True
    assert m1["daily_fallback_used"] is False
    assert m1["dev_end_date_cap"] == dev_cap
    assert "RELIANCE" in m1["per_symbol_min_ts"] and "RELIANCE" in m1["per_symbol_max_ts"]

    # Verify PIT resolution on vendored dataset covers historical members honestly
    n50_map, n50_unres = bf.resolve_universe_instruments("nifty50", dt.date(2022, 1, 1), dt.date.fromisoformat(dev_cap))
    n100_map, n100_unres = bf.resolve_universe_instruments("nifty100", dt.date(2022, 1, 1), dt.date.fromisoformat(dev_cap))
    assert "NIFTY 50" in n50_map and len(n50_map) >= 50
    assert "NIFTY 50" in n100_map and len(n100_map) >= 100
    assert isinstance(n50_unres, list) and isinstance(n100_unres, list)

    # Raw OHLCV preserved untouched alongside adj_*
    rel_ex = clean1[(clean1["symbol"] == "RELIANCE") & (clean1["trading_date"] == "2024-10-28")].iloc[0]
    assert rel_ex["close"] == pytest.approx(1335.0)
    assert bool(rel_ex["is_corp_action_ex_date"]) is True


def test_dev_eval_loader_strictly_strips_rows_after_dev_end(tmp_path: Path) -> None:
    dev_cap = load_dev_end_date()
    assert dev_cap == "2026-07-17"

    mixed = pd.DataFrame(
        [
            {"timestamp": pd.Timestamp("2026-07-15 09:15:00+05:30"), "symbol": "RELIANCE", "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.5, "volume": 1000.0},
            {"timestamp": pd.Timestamp("2026-07-17 15:25:00+05:30"), "symbol": "RELIANCE", "open": 101.0, "high": 102.0, "low": 100.0, "close": 101.5, "volume": 1000.0},
            # Post-cap Holdout rows that MUST be stripped
            {"timestamp": pd.Timestamp("2026-07-20 09:15:00+05:30"), "symbol": "RELIANCE", "open": 102.0, "high": 103.0, "low": 101.0, "close": 102.5, "volume": 1000.0},
            {"timestamp": pd.Timestamp("2026-12-01 09:15:00+05:30"), "symbol": "RELIANCE", "open": 110.0, "high": 111.0, "low": 109.0, "close": 110.5, "volume": 1000.0},
        ]
    )
    pq = tmp_path / "mixed.parquet"
    mixed.to_parquet(pq, index=False)

    dev_df = load_development_5m_ohlcv(pq)
    assert len(dev_df) == 2
    max_d = str(dev_df["timestamp"].dt.tz_convert(IST).dt.strftime("%Y-%m-%d").max())
    assert max_d == "2026-07-17"

    with pytest.raises(PermissionError, match="crosses sequestered boundary"):
        load_development_5m_ohlcv(pq, dev_end_date="2026-07-20")

    # Legacy file guard & holdout-vault guard on backfill CLI
    with pytest.raises(PermissionError, match="exceeds dev_end cap"):
        bf.main(["--universe", "nifty50", "--to-date", "2026-08-01"])

    with pytest.raises(PermissionError, match="Refusing to overwrite legacy"):
        bf.main(["--universe", "pilot11", "--output-parquet", str(bf.LEGACY_RAW_OUT_PATH)])

    assert not (Path("experiments/holdout_consumed.json")).exists()
