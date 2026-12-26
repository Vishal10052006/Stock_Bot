"""End-to-end & mock tick-replay verification for the Full-Auto Scalping & Prediction Engine."""

from __future__ import annotations

from datetime import datetime
from http.server import ThreadingHTTPServer
import json
import threading
import time
import urllib.request
from zoneinfo import ZoneInfo

import numpy as np
import pyarrow.parquet as pq
import pytest

from execution.navia_executor import (
    NaviaExecutor,
    NaviaKillSwitchActiveError,
    NaviaRateLimitError,
)
from prediction_engine.backtest_audit import (
    run_purged_walk_forward_audit,
    train_scalping_predictor,
)
from prediction_engine.config import ScalpingConfig, get_scalping_config
from prediction_engine.features import (
    RobustZScoreNorm,
    build_feature_dataframe,
    is_blocked_ist_window,
)
from prediction_engine.labeling import PurgedWalkForwardCV, compute_triple_barrier_labels
from prediction_engine.lob_logger import ParquetLOBLogger
from prediction_engine.models import ScalpingSignal
from prediction_engine.shadow_lob_trainer import (
    load_parquet_lob_dataframe,
    train_shadow_lob_model,
)
from trading.market_structure.microstructure_engine import DepthLevel, NormalizedTick
from trading.scalping_manager import ScalpingLifecycleManager

IST = ZoneInfo("Asia/Kolkata")


def _ist_ms(hour: int, minute: int, second: int = 0) -> int:
    dt = datetime(2026, 12, 18, hour, minute, second, tzinfo=IST)
    return int(dt.timestamp() * 1000)


def _make_synthetic_ticks(n: int = 320, start_hour: int = 10, start_min: int = 0) -> list[NormalizedTick]:
    rng = np.random.default_rng(42)
    base_ms = _ist_ms(start_hour, start_min, 0)
    price = 2500.0
    ticks: list[NormalizedTick] = []
    vtt = 100_000.0
    for i in range(n):
        # Create alternating momentum bursts so Triple-Barrier finds BUY & SHORT setups
        drift = 0.0006 if (i // 25) % 2 == 0 else -0.0005
        price = max(100.0, price * (1.0 + drift + float(rng.normal(0.0, 0.0004))))
        ltq = float(rng.integers(10, 250))
        vtt += ltq
        spread = 0.25
        bids = tuple(
            DepthLevel(price=round(price - spread * (lvl + 0.5), 2), qty=float(120 + lvl * 30), orders=3)
            for lvl in range(5)
        )
        asks = tuple(
            DepthLevel(price=round(price + spread * (lvl + 0.5), 2), qty=float(100 + lvl * 25), orders=2)
            for lvl in range(5)
        )
        ticks.append(
            NormalizedTick(
                symbol="RELIANCE",
                timestamp_ms=base_ms + i * 5_000,
                ltp=round(price, 2),
                ltq=ltq,
                vtt=vtt,
                bids=bids,
                asks=asks,
            )
        )
    return ticks


def test_safety_default_paper_trading_true(monkeypatch):
    monkeypatch.delenv("PAPER_TRADING", raising=False)
    cfg = get_scalping_config()
    assert cfg.paper_trading is True


def test_parquet_lob_logger_and_shadow_dl(tmp_path):
    ticks = _make_synthetic_ticks(80)
    logger = ParquetLOBLogger(base_dir=tmp_path, flush_interval_sec=0.2, flush_batch_size=32)
    logger.enqueue_ticks(ticks)
    written = logger.flush()
    logger.stop()

    assert written == 80
    parquet_files = list(tmp_path.rglob("*.parquet"))
    assert len(parquet_files) == 1
    table = pq.read_table(parquet_files[0])
    assert table.num_rows == 80
    assert "bid_p_1" in table.column_names and "ask_q_5" in table.column_names

    df = load_parquet_lob_dataframe([tmp_path])
    rep_deep = train_shadow_lob_model(df, architecture="deeplob", seq_len=10, epochs=2, batch_size=16)
    rep_tlob = train_shadow_lob_model(df, architecture="tlob", seq_len=10, epochs=2, batch_size=16)
    assert rep_deep.samples > 0 and np.isfinite(rep_deep.final_loss)
    assert rep_tlob.samples > 0 and np.isfinite(rep_tlob.final_loss)


def test_features_regime_filter_and_zero_leakage_norm():
    assert is_blocked_ist_window(_ist_ms(9, 17))[0] is True
    assert is_blocked_ist_window(_ist_ms(12, 15)) == (True, "MIDDAY_CHOP_1130_1330")
    assert is_blocked_ist_window(_ist_ms(15, 12))[0] is True
    assert is_blocked_ist_window(_ist_ms(10, 30))[0] is False
    assert is_blocked_ist_window(_ist_ms(14, 0))[0] is False

    ticks = _make_synthetic_ticks(120)
    df = build_feature_dataframe(ticks)
    assert "ofi_l1_l5_weighted" in df.columns
    assert "vwap_dist_pct" in df.columns

    X_train = df[["ofi_l1_l5_weighted", "bid_ask_imbalance", "vwap_dist_pct"]].iloc[:80]
    X_test = df[["ofi_l1_l5_weighted", "bid_ask_imbalance", "vwap_dist_pct"]].iloc[80:]
    norm = RobustZScoreNorm(clip=3.0).fit(X_train)
    z_test = norm.transform(X_test)
    assert np.all(z_test <= 3.0) and np.all(z_test >= -3.0)


def test_triple_barrier_purged_cv_and_2stage_latency():
    ticks = _make_synthetic_ticks(260)
    df = build_feature_dataframe(ticks)
    tb = compute_triple_barrier_labels(df)
    assert len(tb.labels) == len(df)

    cv = PurgedWalkForwardCV(n_splits=3, embargo_bars=10, min_train_size=80)
    ts = df["timestamp_ms"].to_numpy()
    for tr, te in cv.split(ts, tb.exit_ts_ms):
        assert np.all(tb.exit_ts_ms[tr] < ts[te[0]])

    audit = run_purged_walk_forward_audit(df, n_splits=3, min_train_size=80)
    assert audit.total_folds >= 1

    predictor = train_scalping_predictor(df)
    predictor.predict_tick(ticks[-2])  # Warm up sklearn/joblib predictors before measuring per-tick latency
    sig = predictor.predict_tick(ticks[-1])
    assert sig.latency_ms < 50.0
    assert sig.side in {"BUY", "SHORT", "NO_TRADE"}


def test_navia_guardrails_25_mod_cap_and_rate_limit():
    cfg = ScalpingConfig(paper_trading=True, max_orders_per_sec=10, max_modifications_per_order=25)
    ex = NaviaExecutor(config=cfg)
    ex.update_quote("RELIANCE", 2500.0, 2499.8, 2500.2)
    sl_ord = ex.place_order(symbol="RELIANCE", side="SELL", qty=10, order_type="SL-M", price=2490.0, trigger_price=2490.0)

    # 25 modifications allowed; 26th must raise NaviaRateLimitError
    for i in range(25):
        # Reset per-sec bucket in test so we test the 25-mod cap specifically
        ex._order_timestamps.clear()
        ex.modify_order(sl_ord.order_id, new_price=2490.0 + i * 0.1, new_trigger_price=2490.0 + i * 0.1)

    ex._order_timestamps.clear()
    with pytest.raises(NaviaRateLimitError):
        ex.modify_order(sl_ord.order_id, new_price=2495.0)


def test_mock_tick_replay_auto_target_and_hold_runner_and_overrides():
    cfg = ScalpingConfig(paper_trading=True, meta_prob_threshold=0.62)
    ex = NaviaExecutor(config=cfg)
    mgr = ScalpingLifecycleManager(executor=ex, config=cfg, notifier=lambda _: None)

    t0 = _ist_ms(10, 15, 0)
    # 1. Scenario A: Full-auto entry -> Auto-Target hit -> cancels SL leg
    sig1 = ScalpingSignal(
        symbol="TCS",
        timestamp_ms=t0,
        side="BUY",
        meta_prob=0.71,
        stage1_conf=0.68,
        ltp=4000.0,
        bid1=3999.5,
        ask1=4000.0,
        atr_pct=0.002,
        regime_blocked=False,
        block_reason=None,
        reasons=("L1-L5 OFI buy pressure (+120.0)", "Book imbalance +24.0%"),
        latency_ms=1.2,
    )
    trade1 = mgr.on_signal(sig1)
    assert trade1 is not None
    assert trade1.target_price == pytest.approx(4000.0 * 1.0045, rel=1e-4)

    # Tick hits +0.46% -> Auto-Target fills & SL order is cancelled
    closed1 = mgr.on_tick("TCS", 4018.5, t0 + 60_000, 4018.0, 4019.0)
    assert len(closed1) == 1
    assert closed1[0].exit_reason == "AUTO_TARGET_HIT"
    assert closed1[0].net_pnl_inr > 0
    orders = {o["order_id"]: o for o in ex.get_orderbook()}
    assert orders[trade1.sl_order_id]["status"] == "CANCELLED"
    assert orders[trade1.target_order_id]["status"] == "FILLED"

    # 2. Scenario B: Manual HOLD (Runner Mode) -> breakeven at +0.30% -> 0.15% trail -> exit
    t1 = t0 + 120_000
    sig2 = ScalpingSignal(
        symbol="INFY",
        timestamp_ms=t1,
        side="BUY",
        meta_prob=0.66,
        stage1_conf=0.62,
        ltp=1500.0,
        bid1=1499.8,
        ask1=1500.0,
        atr_pct=0.0015,
        regime_blocked=False,
        block_reason=None,
        reasons=("CVD slope rising (+45.0)",),
        latency_ms=0.9,
    )
    trade2 = mgr.on_signal(sig2)
    assert trade2 is not None
    hold_res = mgr.override_hold(trade2.trade_id, ts_ms=t1 + 5_000)
    assert hold_res["ok"] is True
    assert trade2.runner_mode is True
    assert trade2.target_price is None

    # Move +0.32% (1504.80) -> Hard SL moves to breakeven (1500.0)
    mgr.on_tick("INFY", 1504.80, t1 + 30_000, 1504.5, 1505.0)
    assert trade2.breakeven_armed is True
    assert trade2.hard_sl == pytest.approx(1500.0, rel=1e-4)

    # Move +0.50% (1507.50) -> Hard SL trails by 0.15% step (1502.25)
    mgr.on_tick("INFY", 1507.50, t1 + 60_000, 1507.0, 1508.0)
    assert trade2.hard_sl >= 1502.0

    # Pullback hits trailing SL -> exits with profit
    closed2 = mgr.on_tick("INFY", trade2.hard_sl - 0.1, t1 + 90_000, trade2.hard_sl - 0.2, trade2.hard_sl)
    assert len(closed2) == 1
    assert closed2[0].exit_reason == "TRAILING_SL_HIT"
    assert closed2[0].net_pnl_inr > 0

    # 3. Scenario C: KILL SWITCH flattens active positions & blocks new entries
    t2 = t1 + 120_000
    sig3 = ScalpingSignal(
        symbol="SBIN",
        timestamp_ms=t2,
        side="SHORT",
        meta_prob=0.69,
        stage1_conf=0.65,
        ltp=800.0,
        bid1=800.0,
        ask1=800.2,
        atr_pct=0.002,
        regime_blocked=False,
        block_reason=None,
        reasons=("L1-L5 OFI sell pressure (-90.0)",),
        latency_ms=1.0,
    )
    trade3 = mgr.on_signal(sig3)
    assert trade3 is not None
    flattened = mgr.trigger_kill_switch("TEST_KILL", ts_ms=t2 + 10_000)
    assert len(flattened) == 1
    assert ex.kill_switch_active is True
    assert mgr.on_signal(sig3) is None
    with pytest.raises(NaviaKillSwitchActiveError):
        ex.place_order(symbol="SBIN", side="BUY", qty=1, order_type="MARKET", price=800.0)


def test_maahi_dashboard_scalping_api_endpoints():
    from desktop.server import DesktopHandler
    from trading.scalping_manager import get_global_scalping_manager

    mgr = get_global_scalping_manager()
    server = ThreadingHTTPServer(("127.0.0.1", 0), DesktopHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/scalping/state", timeout=3.0) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert "guardrails" in data and "audit" in data
            assert data["guardrails"]["mode_label"] == "PAPER MODE"
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/scalping/watchlist", timeout=3.0) as resp_wl:
            assert resp_wl.status == 200
            wl_data = json.loads(resp_wl.read().decode("utf-8"))
            assert "stocks_in_play" in wl_data and "nifty_regime" in wl_data
    finally:
        server.shutdown()
        server.server_close()


def test_watchlist_selector_daily_cap_and_cooldown():
    from prediction_engine.universe import PreOpenMetric, WatchlistSelector

    sel = WatchlistSelector(ScalpingConfig(live_watchlist_size=5))
    sel.update_nifty(24500.0, 24400.0)
    assert sel.get_nifty_regime() == "BULLISH"

    metrics = [
        PreOpenMetric("RELIANCE", opening_volume=500_000, avg_20d_opening_volume=100_000, prev_close=2500, ltp=2530, bid1=2529.8, ask1=2530.0, vwap=2510),
        PreOpenMetric("TCS", opening_volume=100_000, avg_20d_opening_volume=100_000, prev_close=4000, ltp=4005, bid1=4004.5, ask1=4005.0, vwap=4000),
        PreOpenMetric("ADANIENT", opening_volume=900_000, avg_20d_opening_volume=100_000, prev_close=3000, ltp=3200, bid1=3199.0, ask1=3200.0, vwap=3100),  # >5% gap excluded
        PreOpenMetric("INFY", opening_volume=300_000, avg_20d_opening_volume=100_000, prev_close=1500, ltp=1515, bid1=1514.9, ask1=1515.0, vwap=1505),
        PreOpenMetric("HDFCBANK", opening_volume=250_000, avg_20d_opening_volume=100_000, prev_close=1600, ltp=1610, bid1=1609.8, ask1=1610.0, vwap=1602),
        PreOpenMetric("ICICIBANK", opening_volume=200_000, avg_20d_opening_volume=100_000, prev_close=1200, ltp=1206, bid1=1205.8, ask1=1206.0, vwap=1201),
        PreOpenMetric("SBIN", opening_volume=180_000, avg_20d_opening_volume=100_000, prev_close=800, ltp=805, bid1=804.8, ask1=805.0, vwap=801),
    ]
    selected = sel.rank_and_select(metrics, top_n=5)
    syms = [e.symbol for e in selected]
    assert len(selected) == 5
    assert "RELIANCE" == syms[0]
    assert "ADANIENT" not in syms

    # Enforce 10/day cap & 15-min cooldown in ScalpingLifecycleManager
    cfg = ScalpingConfig(paper_trading=True, max_trades_per_day=2, per_symbol_cooldown_minutes=15, max_open_positions=5)
    ex = NaviaExecutor(config=cfg)
    mgr = ScalpingLifecycleManager(executor=ex, config=cfg, notifier=lambda _: None)
    mgr.update_nifty_state(24500.0, 24400.0)
    t0 = _ist_ms(10, 0, 0)
    s_rel = ScalpingSignal("RELIANCE", t0, "BUY", 0.72, 0.70, 2530.0, 2529.8, 2530.0, 0.002, False, None, ("OFI",), 1.0, vwap=2510.0)
    tr1 = mgr.on_signal(s_rel)
    assert tr1 is not None
    mgr.override_exit_now(tr1.trade_id, ts_ms=t0 + 60_000)

    # Within 15-min cooldown -> blocked
    s_rel_cd = ScalpingSignal("RELIANCE", t0 + 5 * 60_000, "BUY", 0.72, 0.70, 2531.0, 2530.8, 2531.0, 0.002, False, None, ("OFI",), 1.0, vwap=2510.0)
    assert mgr.on_signal(s_rel_cd) is None

    # Different symbol succeeds (trade 2 of 2)
    s_infy = ScalpingSignal("INFY", t0 + 6 * 60_000, "BUY", 0.72, 0.70, 1515.0, 1514.8, 1515.0, 0.002, False, None, ("OFI",), 1.0, vwap=1505.0)
    assert mgr.on_signal(s_infy) is not None

    # 3rd trade on same day hits max_trades_per_day=2 -> blocked
    s_tcs = ScalpingSignal("TCS", t0 + 7 * 60_000, "BUY", 0.72, 0.70, 4005.0, 4004.8, 4005.0, 0.002, False, None, ("OFI",), 1.0, vwap=4000.0)
    assert mgr.on_signal(s_tcs) is None


def test_automated_feature_pruning_persistence_and_lob_auto_switch(tmp_path):
    from prediction_engine.backtest_audit import load_audit_dataset
    from prediction_engine.models import ScalpingPredictor

    ticks = _make_synthetic_ticks(200)
    df = build_feature_dataframe(ticks)
    # Zero out ofi_l4 and ofi_l5 so LightGBM assigns 0.0 gain and prunes them
    df["ofi_l4"] = 0.0
    df["ofi_l5"] = 0.0

    predictor = train_scalping_predictor(df)
    assert "ofi_l4" in predictor.pruned_features
    assert "ofi_l5" in predictor.pruned_features
    assert "ofi_l4" not in predictor.selected_features

    pkl_path = predictor.save(tmp_path / "scalping_predictor.pkl")
    loaded = ScalpingPredictor.load(pkl_path)
    assert loaded.selected_features == predictor.selected_features
    assert loaded.pruned_features == predictor.pruned_features
    sig = loaded.predict_tick(ticks[-1])
    assert sig.side in {"BUY", "SHORT", "NO_TRADE"}

    # Auto-switch: <3 LOB days -> falls back to ohlcv
    _, _, is_5m, resolved = load_audit_dataset(source="auto", lob_dir=tmp_path / "empty_lob", max_bars_per_symbol=50)
    assert resolved == "ohlcv" and is_5m is True

    # Auto-switch: >=3 LOB days -> selects lob with 15-min barrier (is_5m=False)
    lob_dir = tmp_path / "lob_logs"
    for day_str in ("2026-12-16", "2026-12-17", "2026-12-18"):
        logger = ParquetLOBLogger(base_dir=lob_dir)
        # Shift tick timestamps into each day directory
        day_dt = datetime.strptime(day_str, "%Y-%m-%d").replace(hour=10, minute=0, tzinfo=IST)
        base_ms = int(day_dt.timestamp() * 1000)
        day_ticks = [
            NormalizedTick(
                symbol=t.symbol,
                timestamp_ms=base_ms + idx * 5_000,
                ltp=t.ltp,
                ltq=t.ltq,
                vtt=t.vtt,
                bids=t.bids,
                asks=t.asks,
            )
            for idx, t in enumerate(ticks[:20])
        ]
        logger.enqueue_ticks(day_ticks)
        logger.flush()
        logger.stop()

    _, _, is_5m_lob, resolved_lob = load_audit_dataset(source="auto", lob_dir=lob_dir)
    assert resolved_lob == "lob" and is_5m_lob is False
