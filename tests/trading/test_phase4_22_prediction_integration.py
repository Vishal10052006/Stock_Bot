"""Unit tests for Phase 4.22 Point-in-Time Prediction Engine Integration."""

from datetime import datetime, time, timezone
import json
from pathlib import Path
from zoneinfo import ZoneInfo
import pytest

from market.candles.models import Candle
from trading.decision.canonical_pipeline import CanonicalTradeDecision
from trading.observation.authoritative_pipeline import AuthoritativeMarketDataPipeline

IST = ZoneInfo("Asia/Kolkata")


@pytest.fixture
def test_pipeline(tmp_path: Path) -> AuthoritativeMarketDataPipeline:
    obs_dir = tmp_path / "obs_session"
    obs_dir.mkdir(parents=True)
    pipe = AuthoritativeMarketDataPipeline(
        session_id="SESSION-TEST-PHASE422",
        storage_dir=obs_dir,
        universe=("HDFCBANK", "BHARTIARTL", "NIFTY 50"),
    )
    return pipe


def test_c5_evaluates_window_and_universe_correctly(test_pipeline: AuthoritativeMarketDataPipeline) -> None:
    # 1. Bar outside C5 window (e.g. 09:30 IST)
    ts_early = datetime(2026, 11, 23, 9, 30, 0, tzinfo=IST)
    candle_early = Candle(
        symbol="HDFCBANK",
        exchange="NSE",
        timeframe_minutes=5,
        timestamp=ts_early,
        open=1500.0,
        high=1505.0,
        low=1498.0,
        close=1502.0,
        volume=10000.0,
    )
    test_pipeline._completed_candles.append(candle_early)
    test_pipeline._evaluate_candidate_parity(candle_early)

    rec = test_pipeline._parity_records[-1]
    c5_out = rec.candidate_outcomes["C5"]
    assert c5_out["is_eligible"] is False
    assert c5_out["reason"] == "OUTSIDE_C5_SESSION_WINDOW"

    # 2. Bar for symbol outside C5 universe (e.g. NIFTY 50 at 10:15 IST)
    ts_mid = datetime(2026, 11, 23, 10, 15, 0, tzinfo=IST)
    candle_nifty = Candle(
        symbol="NIFTY 50",
        exchange="NSE",
        timeframe_minutes=5,
        timestamp=ts_mid,
        open=24000.0,
        high=24020.0,
        low=23990.0,
        close=24010.0,
        volume=50000.0,
    )
    test_pipeline._completed_candles.append(candle_nifty)
    test_pipeline._evaluate_candidate_parity(candle_nifty)

    rec2 = test_pipeline._parity_records[-1]
    assert rec2.candidate_outcomes["C5"]["is_eligible"] is False
    assert rec2.candidate_outcomes["C5"]["reason"] == "SYMBOL_EXCLUDED_FROM_C5"


def test_c6_regime_filter_vetos_when_nifty_is_bear(test_pipeline: AuthoritativeMarketDataPipeline) -> None:
    # Simulate NIFTY open at 24,000, falling to 23,900 (-0.416% drop, which is <= -0.25% BEAR_TREND)
    ts_open = datetime(2026, 11, 23, 9, 15, 0, tzinfo=IST)
    nifty_open = Candle(
        symbol="NIFTY 50", exchange="NSE", timeframe_minutes=5, timestamp=ts_open,
        open=24000.0, high=24010.0, low=23980.0, close=23990.0, volume=10000.0
    )
    ts_mid = datetime(2026, 11, 23, 10, 30, 0, tzinfo=IST)
    nifty_drop = Candle(
        symbol="NIFTY 50", exchange="NSE", timeframe_minutes=5, timestamp=ts_mid,
        open=23930.0, high=23940.0, low=23890.0, close=23900.0, volume=20000.0
    )
    test_pipeline._completed_candles.extend([nifty_open, nifty_drop])

    # Now evaluate HDFCBANK candle at 10:30 IST
    hdfc_candle = Candle(
        symbol="HDFCBANK", exchange="NSE", timeframe_minutes=5, timestamp=ts_mid,
        open=1500.0, high=1510.0, low=1498.0, close=1508.0, volume=25000.0
    )
    test_pipeline._completed_candles.append(hdfc_candle)
    test_pipeline._evaluate_candidate_parity(hdfc_candle)

    rec = test_pipeline._parity_records[-1]
    c6_out = rec.candidate_outcomes["C6"]
    # If C5 was eligible or not, if C5 was not eligible, C6 is not eligible;
    # if C5 had a signal, C6 must veto with C6_BEAR_TREND_VETO
    if rec.candidate_outcomes["C5"]["is_eligible"]:
        assert c6_out["is_eligible"] is False
        assert c6_out["filter_veto"] == "C6_BEAR_TREND_VETO"
        assert c6_out["nifty_return_pct"] <= -0.25
    else:
        assert c6_out["is_eligible"] is False


def test_canonical_decisions_persisted_to_disk(test_pipeline: AuthoritativeMarketDataPipeline) -> None:
    ts_now = datetime(2026, 11, 23, 11, 0, 0, tzinfo=IST)
    candle = Candle(
        symbol="HDFCBANK",
        exchange="NSE",
        timeframe_minutes=5,
        timestamp=ts_now,
        open=1500.0,
        high=1505.0,
        low=1495.0,
        close=1500.0,
        volume=15000.0,
    )
    test_pipeline._completed_candles.append(candle)
    test_pipeline._evaluate_candidate_parity(candle)

    dec_file = test_pipeline.storage_dir / "canonical_decisions.jsonl"
    assert dec_file.exists()
    lines = [json.loads(l) for l in dec_file.read_text().splitlines() if l.strip()]
    assert len(lines) == 1
    dec = lines[0]
    assert dec["symbol"] == "HDFCBANK"
    assert "decision_id" in dec
    assert dec["direction"] in ("LONG", "SHORT", "NO_TRADE")
    assert "decision_status" in dec
    assert dec["live_broker_locked"] is True


def test_phase9_ml_inference_produces_non_fallback_probabilities(test_pipeline: AuthoritativeMarketDataPipeline) -> None:
    """With >= 21 warmup bars and NIFTY 50 context, real Phase 9 probabilities replace 0.333 fallback."""
    from datetime import timedelta

    base_ts = datetime(2026, 11, 26, 9, 15, 0, tzinfo=IST)
    for i in range(25):
        t = base_ts + timedelta(minutes=5 * i)
        nifty_c = Candle(
            symbol="NIFTY 50",
            exchange="NSE",
            timeframe_minutes=5,
            timestamp=t,
            open=25800.0 + i * 2.0,
            high=25810.0 + i * 2.0,
            low=25795.0 + i * 2.0,
            close=25805.0 + i * 2.0,
            volume=100000.0 + i * 500.0,
        )
        hdfc_c = Candle(
            symbol="HDFCBANK",
            exchange="NSE",
            timeframe_minutes=5,
            timestamp=t,
            open=850.0 + i * 0.5,
            high=852.0 + i * 0.5,
            low=849.0 + i * 0.5,
            close=851.0 + i * 0.5,
            volume=20000.0 + i * 300.0,
        )
        test_pipeline._completed_candles.extend([nifty_c, hdfc_c])

    test_pipeline._evaluate_candidate_parity(test_pipeline._completed_candles[-1])

    dec_file = test_pipeline.storage_dir / "canonical_decisions.jsonl"
    lines = [json.loads(l) for l in dec_file.read_text().splitlines() if l.strip()]
    last_dec = lines[-1]
    assert last_dec["symbol"] == "HDFCBANK"
    assert abs((last_dec["p_long"] + last_dec["p_short"] + last_dec["p_no_edge"]) - 1.0) < 1e-4
    assert not (last_dec["p_long"] == 0.333 and last_dec["p_short"] == 0.333 and last_dec["p_no_edge"] == 0.334)
