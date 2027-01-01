"""Phase 1 tests for D5 offline candles_bridge over B1 tick schema."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from market_data.candles_bridge import (
    TickCandleBridge,
    build_candles_from_ticks,
    candles_sha256,
)

IST = ZoneInfo("Asia/Kolkata")


def _ms(h: int, m: int, s: int = 0, day: int = 10) -> int:
    return int(datetime(2026, 3, day, h, m, s, tzinfo=IST).timestamp() * 1000)


def _tick(
    *,
    symbol: str = "RELIANCE",
    ltp: float,
    ltq: float,
    vtt: int,
    ltt_ms: int | None,
    current_ts_ms: int,
    seq: int = 1,
    is_snapshot: bool = False,
) -> dict:
    return {
        "symbol": symbol,
        "instrument_key": "NSE_EQ|INE002A01018",
        "ltp": ltp,
        "ltq": ltq,
        "ltt_ms": ltt_ms,
        "cp": 2500.0,
        "vtt": vtt,
        "atp": ltp,
        "tbq": 1000,
        "tsq": 1000,
        "oi": None,
        "current_ts_ms": current_ts_ms,
        "recv_ts_wall_ns": current_ts_ms * 1_000_000,
        "conn_id": 0,
        "seq": seq,
        "is_snapshot": is_snapshot,
    }


def test_vtt_delta_trade_prints_dedupe_and_ltq_comparison() -> None:
    rows = [
        # Pre-market print ignored (< 09:15 IST)
        _tick(ltp=2490.0, ltq=50, vtt=100, ltt_ms=_ms(9, 14, 55), current_ts_ms=_ms(9, 14, 55), seq=1),
        # Opening print in 09:15: vtt == ltq == 100
        _tick(ltp=2500.0, ltq=100, vtt=100, ltt_ms=_ms(9, 15, 5), current_ts_ms=_ms(9, 15, 5), seq=2),
        # Depth-only update with unchanged vtt=100 and higher stale ltp -> must NOT count as trade print
        _tick(ltp=2599.0, ltq=100, vtt=100, ltt_ms=_ms(9, 15, 10), current_ts_ms=_ms(9, 15, 10), seq=3),
        # Exact duplicate (ltt_ms, ltp, vtt) with seq changed -> deduped
        _tick(ltp=2500.0, ltq=100, vtt=100, ltt_ms=_ms(9, 15, 5), current_ts_ms=_ms(9, 15, 12), seq=4, is_snapshot=True),
        # Genuine second print in 09:15: vtt jumps 100 -> 350 (delta 250, ltq reported 250)
        _tick(ltp=2505.0, ltq=250, vtt=350, ltt_ms=_ms(9, 15, 40), current_ts_ms=_ms(9, 15, 40), seq=5),
        # Next 1-min bucket 09:16 with ltt_ms missing -> falls back to current_ts_ms; intermediate print missed (vtt +300 while ltq=150)
        _tick(ltp=2502.0, ltq=150, vtt=650, ltt_ms=None, current_ts_ms=_ms(9, 16, 15), seq=6),
    ]
    res = build_candles_from_ticks(pd.DataFrame(rows), timeframes=(1, 5))
    c1 = res[1]
    assert len(c1) == 2

    # Bar 09:15: O=2500, H=2505 (NOT 2599!), volume=350 (100 + 250), ltq_volume=350
    b0 = c1.iloc[0]
    assert b0["timestamp"].hour == 9 and b0["timestamp"].minute == 15
    assert b0["high"] == pytest.approx(2505.0)
    assert b0["volume"] == pytest.approx(350.0)
    assert b0["ltq_volume"] == pytest.approx(350.0)
    assert b0["volume_unknown"] == False

    # Bar 09:16: vtt_volume=300, ltq_volume=150 (revealing 150 unobserved print), fallback recorded
    b1 = c1.iloc[1]
    assert b1["vtt_volume"] == pytest.approx(300.0)
    assert b1["ltq_volume"] == pytest.approx(150.0)
    assert b1["volume_diff"] == pytest.approx(150.0)
    assert b1["ts_source_fallback_count"] == 1

    # 5-min bar merges both into 09:15 IST bar (volume = 650)
    c5 = res[5]
    assert len(c5) == 1
    assert c5.iloc[0]["volume"] == pytest.approx(650.0)
    assert c5.iloc[0]["ltq_volume"] == pytest.approx(500.0)


def test_late_start_and_vtt_rollover_rules() -> None:
    rows = [
        # Late start at 09:32 with cumulative vtt=500_000 -> MUST NOT absorb 500_000; volume_unknown=True
        _tick(ltp=100.0, ltq=50, vtt=500_000, ltt_ms=_ms(9, 32, 10), current_ts_ms=_ms(9, 32, 10), seq=1, is_snapshot=True),
        _tick(ltp=101.0, ltq=120, vtt=500_120, ltt_ms=_ms(9, 32, 40), current_ts_ms=_ms(9, 32, 40), seq=2),
        # Next full bar 09:33 -> known exact volume
        _tick(ltp=102.0, ltq=80, vtt=500_200, ltt_ms=_ms(9, 33, 15), current_ts_ms=_ms(9, 33, 15), seq=3),
        # Rollover / counter decrease at 09:34 (vtt drops 500_200 -> 25) -> never negative, reset baseline, volume_unknown=True
        _tick(ltp=103.0, ltq=25, vtt=25, ltt_ms=_ms(9, 34, 5), current_ts_ms=_ms(9, 34, 5), seq=4),
        _tick(ltp=104.0, ltq=40, vtt=65, ltt_ms=_ms(9, 34, 30), current_ts_ms=_ms(9, 34, 30), seq=5),
    ]
    res_sparse = build_candles_from_ticks(pd.DataFrame(rows), timeframes=(1,), fill_pre_start_bars=False)[1]
    assert list(res_sparse["volume"]) == pytest.approx([120.0, 80.0, 40.0])
    assert list(res_sparse["volume_unknown"]) == [True, False, True]

    # When fill_pre_start_bars=True, bars 09:15..09:31 exist with volume_unknown=True and 0 volume
    res_grid = build_candles_from_ticks(pd.DataFrame(rows), timeframes=(1,), fill_pre_start_bars=True)[1]
    pre_bars = res_grid[res_grid["timestamp"].dt.minute < 32]
    assert len(pre_bars) == 17  # 09:15..09:31
    assert (pre_bars["volume"] == 0.0).all()
    assert pre_bars["volume_unknown"].all()


def test_live_streaming_vs_replay_hash_parity() -> None:
    rows = [
        _tick(ltp=2500.0, ltq=100, vtt=100, ltt_ms=_ms(9, 15, 1), current_ts_ms=_ms(9, 15, 1), seq=1),
        _tick(ltp=2503.0, ltq=200, vtt=300, ltt_ms=_ms(9, 15, 45), current_ts_ms=_ms(9, 15, 45), seq=2),
        _tick(ltp=2506.0, ltq=150, vtt=450, ltt_ms=_ms(9, 20, 10), current_ts_ms=_ms(9, 20, 10), seq=3),
    ]
    # Live path: feed tick-by-tick into TickCandleBridge
    live = TickCandleBridge(timeframes=(1, 5))
    for r in rows:
        live.process_tick(r)
    live.flush()
    live_dfs = live.to_dataframes()

    # Replay path: batch build_candles_from_ticks
    replay_dfs = build_candles_from_ticks(pd.DataFrame(rows), timeframes=(1, 5))

    for tf in (1, 5):
        assert candles_sha256(live_dfs[tf]) == candles_sha256(replay_dfs[tf])
