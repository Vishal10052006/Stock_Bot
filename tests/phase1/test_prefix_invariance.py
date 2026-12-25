"""Phase 1 tests for D5 prefix-invariance, recursive warm-up, daily resets, and negative controls.

Verifies EVERY feature registered in ``market.indicators.engine.IndicatorEngine``
plus component functions across trend, momentum, volatility, volume, and structure:
1. Prefix invariance at >= 20 random cut points (including inside warm-up).
2. Warm-up & recursion convergence across history lengths N, 2N, 5N.
3. Multi-day daily-reset invariance across overnight gaps (VWAP, ORB, prev-day levels).
4. Negative controls (shift(-1), rolling(center=True), full-sample z-score) MUST be caught.
"""

from __future__ import annotations

from datetime import datetime, timedelta
import os
from pathlib import Path
import tempfile
from zoneinfo import ZoneInfo

from hypothesis import HealthCheck, given, settings, strategies as st
import numpy as np
import pandas as pd
import pytest

from backtesting.leakage_audit import (
    DECISION_WARMUP_TOLERANCE,
    FULL_CONVERGENCE_WARMUP_TOLERANCE,
    MIN_BOOTSTRAP_SESSIONS_5M,
    RECOMMENDED_BOOTSTRAP_SESSIONS_5M,
    audit_feature_prefix_invariance,
    audit_feature_warmup_convergence,
    leaky_negative_control_centered_rolling,
    leaky_negative_control_full_sample_zscore,
    leaky_negative_control_shift,
    warmup_bars_required,
)
from market.indicators.engine import FEATURE_WARMUP_REQUIREMENTS, IndicatorEngine

IST = ZoneInfo("Asia/Kolkata")
REPO_ROOT = Path(__file__).resolve().parents[2]
REAL_OHLCV_PATH = REPO_ROOT / "data" / "paper" / "ohlcv_5m_20220101_20261208.parquet"


@pytest.fixture(autouse=True, scope="module")
def _isolated_runtime_dir():
    """Keep IndicatorEngine receipts out of production .stock_bot_runtime/ and avoid 100k-line re-reads."""
    prev = os.environ.get("STOCK_BOT_RUNTIME_DIR")
    with tempfile.TemporaryDirectory(prefix="phase1_prefix_rt_") as tmp_dir:
        os.environ["STOCK_BOT_RUNTIME_DIR"] = tmp_dir
        try:
            yield
        finally:
            if prev is None:
                os.environ.pop("STOCK_BOT_RUNTIME_DIR", None)
            else:
                os.environ["STOCK_BOT_RUNTIME_DIR"] = prev

_RECURSIVE_FEATURES = {
    "ema_9",
    "ema_20",
    "ema_50",
    "rsi_14",
    "macd",
    "macd_signal",
    "macd_histogram",
    "atr_14",
}
_DAILY_RESET_FEATURES = {
    "vwap",
    "vwap_distance_pct",
    "opening_range_high",
    "opening_range_low",
    "opening_range_width",
    "previous_day_high",
    "previous_day_low",
}


def _make_ohlcv_from_returns(
    returns: list[float],
    volumes: list[float],
    *,
    bars_per_day: int = 75,
) -> pd.DataFrame:
    n = len(returns)
    start_day = datetime(2026, 9, 1, 9, 15, tzinfo=IST)
    ts: list[datetime] = []
    d_idx = 0
    in_day = 0
    for _ in range(n):
        ts.append(start_day + timedelta(days=d_idx, minutes=5 * in_day))
        in_day += 1
        if in_day >= bars_per_day:
            in_day = 0
            d_idx += 1

    closes = [1000.0]
    for r in returns[1:]:
        closes.append(max(10.0, closes[-1] * (1.0 + r)))
    close_arr = np.asarray(closes, dtype=float)
    open_arr = close_arr * (1.0 - 0.0005)
    high_arr = np.maximum(open_arr, close_arr) * 1.002
    low_arr = np.minimum(open_arr, close_arr) * 0.998
    return pd.DataFrame(
        {
            "timestamp": ts,
            "open": open_arr,
            "high": high_arr,
            "low": low_arr,
            "close": close_arr,
            "volume": np.asarray(volumes, dtype=float),
        }
    )


@st.composite
def synthetic_ohlcv_series(draw: st.DrawFn) -> pd.DataFrame:
    n = draw(st.integers(min_value=85, max_value=140))
    rets = draw(
        st.lists(
            st.floats(min_value=-0.025, max_value=0.025, allow_nan=False, allow_infinity=False),
            min_size=n,
            max_size=n,
        )
    )
    vols = draw(
        st.lists(
            st.floats(min_value=100.0, max_value=500_000.0, allow_nan=False, allow_infinity=False),
            min_size=n,
            max_size=n,
        )
    )
    return _make_ohlcv_from_returns(rets, vols)


@given(df=synthetic_ohlcv_series())
@settings(max_examples=8, deadline=None, suppress_health_check=[HealthCheck.too_slow])
def test_indicator_engine_prefix_invariance_hypothesis(df: pd.DataFrame) -> None:
    """Every feature in IndicatorEngine must match truncated-prefix evaluation at >= 20 cuts."""
    engine = IndicatorEngine()
    rng = np.random.default_rng(17)
    # Cover warm-up cuts (<50) plus steady-state cuts (>=50)
    warmup_cuts = sorted(int(i) for i in rng.choice(min(48, len(df)), size=10, replace=False))
    steady_cuts = sorted(int(i) for i in rng.choice(range(48, len(df)), size=12, replace=False))
    all_cuts = warmup_cuts + steady_cuts
    assert len(all_cuts) >= 20

    check = audit_feature_prefix_invariance(
        engine.calculate,
        df,
        cut_indices=all_cuts,
        rtol=1e-9,
        atol=1e-12,
    )
    assert check.passed, check.detail


def test_prefix_invariance_on_real_recorded_day_slice() -> None:
    """Run the prefix-invariance harness over real NSE 5-min bars if available."""
    if not REAL_OHLCV_PATH.is_file():
        pytest.skip("Real OHLCV parquet not present")

    raw = pd.read_parquet(REAL_OHLCV_PATH)
    sym = raw["symbol"].iloc[0]
    sub = raw[raw["symbol"] == sym].sort_values("timestamp").head(180).reset_index(drop=True)
    sub = sub[["timestamp", "open", "high", "low", "close", "volume"]].copy()

    engine = IndicatorEngine()
    check = audit_feature_prefix_invariance(
        engine.calculate,
        sub,
        n_cuts=25,
        seed=99,
        rtol=1e-9,
        atol=1e-12,
    )
    assert check.passed, check.detail


def test_daily_reset_features_and_overnight_gap_prefix_invariance() -> None:
    """Multi-day synthetic data with big overnight gaps must reset VWAP/ORB strictly per IST day."""
    rng = np.random.default_rng(2026)
    ts: list[datetime] = []
    opens, highs, lows, closes, vols = [], [], [], [], []
    base = 1500.0
    for day_offset, gap_mult in [(0, 1.0), (1, 1.06), (2, 0.94)]:
        base *= gap_mult
        px = base
        for b in range(75):
            ts.append(datetime(2026, 9, 1, 9, 15, tzinfo=IST) + timedelta(days=day_offset, minutes=5 * b))
            delta = float(rng.normal(0.0, 2.5))
            o = px
            c = max(10.0, px + delta)
            h = max(o, c) + 1.5
            lo = min(o, c) - 1.5
            opens.append(o)
            highs.append(h)
            lows.append(lo)
            closes.append(c)
            vols.append(float(rng.integers(5000, 50000)))
            px = c

    df = pd.DataFrame(
        {"timestamp": ts, "open": opens, "high": highs, "low": lows, "close": closes, "volume": vols}
    )
    engine = IndicatorEngine()
    # Select 24 cuts across Day 1, Day 2 (including open + ORB), Day 3
    cuts = sorted({0, 2, 3, 4, 25, 74, 75, 76, 77, 78, 80, 100, 149, 150, 151, 152, 153, 154, 175, 195, 210, 220, 223, 224})
    check = audit_feature_prefix_invariance(
        engine.calculate,
        df,
        cut_indices=cuts,
        rtol=1e-9,
        atol=1e-12,
    )
    assert check.passed, check.detail

    # Explicitly assert VWAP resets on Day 2 first bar (equal to Day 2 bar-0 typical price!)
    out = engine.calculate(df)
    tp_day2_bar0 = (df.loc[75, "high"] + df.loc[75, "low"] + df.loc[75, "close"]) / 3.0
    assert out.loc[75, "vwap"] == pytest.approx(tp_day2_bar0, rel=1e-9)
    assert out.loc[75, "previous_day_high"] == pytest.approx(float(df.iloc[:75]["high"].max()))
    assert out.loc[75, "previous_day_low"] == pytest.approx(float(df.iloc[:75]["low"].min()))


def test_recursive_warmup_convergence_n_2n_5n() -> None:
    """History lengths N=50, 2N=100, 5N=250 plus 500 must converge for all registered features."""
    rng = np.random.default_rng(123)
    total_n = 750  # 10 full 5m IST days (75 bars/day)
    ts: list[datetime] = []
    for d in range(10):
        for b in range(75):
            ts.append(datetime(2026, 8, 3, 9, 15, tzinfo=IST) + timedelta(days=d, minutes=5 * b))

    close = 1000.0 + np.cumsum(rng.normal(0, 3.0, total_n))
    df = pd.DataFrame(
        {
            "timestamp": ts,
            "open": close - 0.5,
            "high": close + 1.5,
            "low": close - 1.5,
            "close": close,
            "volume": rng.integers(1000, 50000, total_n).astype(float),
        }
    )
    engine = IndicatorEngine()
    # Check at N=50, 2N=100, 5N=250, and full-day multiples 150, 300, 600
    errs = audit_feature_warmup_convergence(
        engine.calculate,
        df,
        history_lengths=[50, 100, 150, 250, 500],
    )
    # Finite-window non-recursive, non-session features have exact 0.0 error at H=150 (>=2 days)
    all_cols = set(errs[150].keys())
    finite_cols = all_cols - _RECURSIVE_FEATURES - _DAILY_RESET_FEATURES
    for col in finite_cols:
        assert errs[150][col] <= 1e-9, f"Finite-window feature {col} drifted at H=150: {errs[150][col]}"

    # Recursive features must converge strictly N (50) -> 5N (250) -> H=500 (<1e-9)
    for col in _RECURSIVE_FEATURES:
        assert errs[250][col] < errs[50][col] + 1e-12
        assert errs[500][col] <= 1e-8, f"Recursive feature {col} did not converge by 500 bars: {errs[500][col]}"


def test_negative_controls_catch_leaky_features() -> None:
    """Harness MUST catch shift(-1), rolling(center=True), and full-sample z-score."""
    df = _make_ohlcv_from_returns(
        [0.0] + [0.002 * ((-1) ** i) + 0.0003 * i for i in range(60)],
        [1000.0 + 10.0 * i for i in range(61)],
    )
    cuts = list(range(10, 55, 2))
    assert len(cuts) >= 20

    res_shift = audit_feature_prefix_invariance(leaky_negative_control_shift, df, cut_indices=cuts)
    assert res_shift.passed is False, "Harness failed to catch shift(-1) lookahead!"

    res_center = audit_feature_prefix_invariance(leaky_negative_control_centered_rolling, df, cut_indices=cuts)
    assert res_center.passed is False, "Harness failed to catch rolling(center=True) lookahead!"

    res_zscore = audit_feature_prefix_invariance(leaky_negative_control_full_sample_zscore, df, cut_indices=cuts)
    assert res_zscore.passed is False, "Harness failed to catch full-sample z-score leakage!"


def test_warmup_bars_required_policy_and_convergence() -> None:
    """Verify warmup_bars_required() covers all registered features and tolerances cleanly."""
    assert MIN_BOOTSTRAP_SESSIONS_5M == 4
    assert RECOMMENDED_BOOTSTRAP_SESSIONS_5M == 7
    assert len(FEATURE_WARMUP_REQUIREMENTS) == 38

    # Decision tolerance (1e-6) fits within 4 sessions (300 bars)
    # Full convergence tolerance (1e-9) fits within 7 sessions (525 bars)
    for feat in _RECURSIVE_FEATURES:
        req_dec = warmup_bars_required(feat, DECISION_WARMUP_TOLERANCE)
        req_full = warmup_bars_required(feat, FULL_CONVERGENCE_WARMUP_TOLERANCE)
        req_tight = warmup_bars_required(feat, 1e-12)
        assert 1 < req_dec <= 4 * 75
        assert req_full >= req_dec
        assert req_full <= 7 * 75
        assert req_tight >= req_full

    assert warmup_bars_required("previous_day_high", 1e-6) == 150
    assert warmup_bars_required("vwap", 1e-9) == 75
    assert warmup_bars_required("support_20", 1e-6) == 21
    assert warmup_bars_required("sma", 1e-9) == 20

    with pytest.raises(ValueError):
        warmup_bars_required("unknown_nonexistent_feature", 1e-6)
    with pytest.raises(ValueError):
        warmup_bars_required("ema_50", 0.0)

    # Empirical check on a 10-session synthetic series: required bar count meets tolerance
    rng = np.random.default_rng(7)
    total_n = 1000
    ts = [
        datetime(2026, 8, 3, 9, 15, tzinfo=IST) + timedelta(days=i // 75, minutes=5 * (i % 75))
        for i in range(total_n)
    ]
    close = 1000.0 + np.cumsum(rng.normal(0.2, 4.0, total_n))
    df = pd.DataFrame(
        {
            "timestamp": ts,
            "open": close - 0.5,
            "high": close + 1.8,
            "low": close - 1.8,
            "close": close,
            "volume": rng.integers(5000, 80000, total_n).astype(float),
        }
    )
    req_lengths = sorted(
        {warmup_bars_required(f, DECISION_WARMUP_TOLERANCE) for f in _RECURSIVE_FEATURES}
        | {warmup_bars_required(f, FULL_CONVERGENCE_WARMUP_TOLERANCE) for f in _RECURSIVE_FEATURES}
    )
    errs = audit_feature_warmup_convergence(IndicatorEngine().calculate, df, history_lengths=req_lengths)
    for feat in _RECURSIVE_FEATURES:
        h_dec = warmup_bars_required(feat, DECISION_WARMUP_TOLERANCE)
        h_full = warmup_bars_required(feat, FULL_CONVERGENCE_WARMUP_TOLERANCE)
        assert errs[h_dec][feat] <= DECISION_WARMUP_TOLERANCE
        assert errs[h_full][feat] <= FULL_CONVERGENCE_WARMUP_TOLERANCE
