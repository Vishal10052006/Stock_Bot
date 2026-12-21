"""Unit tests for Phase 5 Pre-Market LOB Readiness Check, L2 Features & Passive Replay."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from alpha.lob_features import LobFeatureConfig, extract_causal_lob_features
from research.lob_passive_eval import PassiveEvalConfig, evaluate_passive_vs_taker_lob
from scripts.check_lob_capture_ready import run_lob_capture_readiness_check


def test_premarket_lob_readiness_check(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("HOST_PUBLIC_IP", "1.2.3.4")
    monkeypatch.setenv("UPSTOX_ACCESS_TOKEN", "dummy-token")
    monkeypatch.setenv("UPSTOX_FEED_MODE", "full")
    monkeypatch.setenv("NIFTY_FUT_INSTRUMENT_KEY", "NSE_FO|58875")

    ok_res = run_lob_capture_readiness_check(
        parquet_dir=tmp_path,
        min_free_gb=0.01,
        ip_fetcher=lambda: "1.2.3.4",
        upstox_checker=lambda _tok: (True, "OK"),
        service_checker=lambda: True,
    )
    assert ok_res.ready is True
    assert ok_res.feed_config_ok is True

    bad_res = run_lob_capture_readiness_check(
        parquet_dir=tmp_path,
        min_free_gb=0.01,
        ip_fetcher=lambda: "9.9.9.9",
        upstox_checker=lambda _tok: (False, "HTTP 401 UDAPI1221"),
        service_checker=lambda: False,
    )
    assert bad_res.ready is False
    assert bad_res.ip_ok is False
    assert bad_res.upstox_auth_ok is False


def test_lob_features_and_passive_limit_eval() -> None:
    rng = np.random.default_rng(11)
    ist = ZoneInfo("Asia/Kolkata")
    rows = []
    px = 2500.0
    for i in range(120):
        ts = datetime(2026, 12, 21, 9, 30, tzinfo=ist) + timedelta(seconds=i)
        px = px + float(rng.normal(0.0, 0.15))
        row = {"symbol": "RELIANCE", "event_ts": ts, "volume": 500.0}
        for lvl in range(1, 6):
            row[f"bid_p{lvl}"] = round(px - 0.05 * lvl, 2)
            row[f"ask_p{lvl}"] = round(px + 0.05 * lvl, 2)
            row[f"bid_q{lvl}"] = 100.0 * lvl
            row[f"ask_q{lvl}"] = 100.0 * lvl
        rows.append(row)

    feat_pl = extract_causal_lob_features(pd.DataFrame(rows), config=LobFeatureConfig(max_spread_bps=15.0))
    feat_pd = feat_pl.to_pandas()
    assert {"lob_ofi", "vpin_z", "kyle_lambda", "spread_bps", "microprice_bps", "nifty_fut_impulse_bps"}.issubset(feat_pd.columns)
    feat_pd["signal_dir"] = np.where(np.arange(len(feat_pd)) % 20 == 5, 1, 0)

    rep = evaluate_passive_vs_taker_lob(feat_pd, config=PassiveEvalConfig(paper_trading=True))
    assert rep.paper_trading is True
    assert rep.total_signals >= 5
    assert 0.0 <= rep.fill_rate_pct <= 100.0
