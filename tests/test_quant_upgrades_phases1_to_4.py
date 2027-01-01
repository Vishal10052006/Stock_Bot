"""Unit tests for Phases 1–4 quantitative & systems upgrades."""

from __future__ import annotations

from datetime import date, datetime
import math
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest

from backtesting.cpcv import CombinatorialPurgedCV, compute_deflated_sharpe_ratio, compute_pbo
from execution.adapters.paper import PaperAdapterConfig, PaperBrokerAdapter
from execution.engine import OrderRequest, OrderSide, OrderType
from market.data.context.enrichment import enrich_delivery_context
from market.data.historical.adapters.nse_bhavcopy import NSEBhavcopyAdapter
from market.data.ingestion.providers.upstox.config import UpstoxFeedConfig
from market.data.ingestion.providers.upstox.proto_adapter import extract_pre_open_auction
from prediction_engine.config import ScalpingConfig
from prediction_engine.features import (
    FEATURE_NAMES,
    MicrostructureFeatureExtractor,
    PCAIntegratedOFIFitter,
    RobustZScoreNorm,
)
from prediction_engine.lob_logger import LOBDepthHealthMonitor, validate_lob_feed_mode
from prediction_engine.models import ScalpingPredictor, Stage1AlphaModel, Stage2MetaLabeler
from prediction_engine.shadow_adapters import ConceptDriftOnlineAdapter, KronosShadowAdapter
from prediction_engine.shadow_lob_trainer import build_lob_sequences
from trading.market_structure.microstructure_engine import DepthLevel, NormalizedTick
from trading.observation.session_scheduler import (
    MarketWindowStatus,
    NSE_HOLIDAYS_2027,
    ObservationSessionScheduler,
    is_nse_holiday,
)
from trading.risk.position_sizing import calculate_confidence_scaled_position_size

IST = ZoneInfo("Asia/Kolkata")


def test_upstox_feed_mode_defaults_to_full_when_scalping_active(monkeypatch):
    monkeypatch.setenv("UPSTOX_ACCESS_TOKEN", "tok")
    monkeypatch.delenv("UPSTOX_FEED_MODE", raising=False)
    cfg = UpstoxFeedConfig.from_env(scalping_active=True)
    assert cfg.mode == "full"
    with pytest.raises(ValueError, match="does not provide LOB depth"):
        validate_lob_feed_mode("ltpc", scalping_active=True)


def test_missing_lob_depth_blocks_after_15s_in_market_hours(tmp_path):
    incidents = []
    mon = LOBDepthHealthMonitor(
        max_zero_depth_seconds=15.0,
        incident_log_path=tmp_path / "inc.jsonl",
        on_incident=incidents.append,
    )
    t0 = int(datetime(2026, 11, 2, 10, 0, 0, tzinfo=IST).timestamp() * 1000)
    ok1, r1 = mon.record_tick(NormalizedTick(symbol="RELIANCE", timestamp_ms=t0, ltp=1400.0, ltq=10.0))
    assert ok1 and r1 is None

    # 16 seconds later with depth_count == 0 -> MISSING_LOB_DEPTH
    ok2, r2 = mon.record_tick(NormalizedTick(symbol="RELIANCE", timestamp_ms=t0 + 16_000, ltp=1400.0, ltq=10.0))
    assert not ok2 and r2 == "MISSING_LOB_DEPTH"
    assert len(incidents) == 1
    assert mon.is_blocked("RELIANCE") == (True, "MISSING_LOB_DEPTH")

    # Depth recovers -> unblocked
    ok3, r3 = mon.record_tick(
        NormalizedTick(
            symbol="RELIANCE",
            timestamp_ms=t0 + 17_000,
            ltp=1400.0,
            ltq=10.0,
            bids=(DepthLevel(1399.9, 100, 2),),
            asks=(DepthLevel(1400.1, 100, 2),),
        )
    )
    assert ok3 and r3 is None
    assert mon.is_blocked("RELIANCE") == (False, None)


def test_nse_holidays_2027_calendar_lookup(tmp_path):
    assert date(2027, 1, 26) in NSE_HOLIDAYS_2027
    assert is_nse_holiday(date(2027, 1, 26))
    sched = ObservationSessionScheduler(storage_path=tmp_path / "sched.json")
    status, _ = sched.inspect_market_window(datetime(2027, 1, 26, 10, 0, tzinfo=IST))
    assert status == MarketWindowStatus.HOLIDAY


def test_pre_open_auction_extraction():
    payload = {
        "feeds": {
            "NSE_EQ|INE002A01018": {
                "fullFeed": {
                    "marketFF": {
                        "ltpc": {"ltp": 1400.0, "cp": 1380.0, "iep": 1405.0, "ieq": 50000, "iiqTotal": 12000, "ltt": 1700000000000},
                        "marketInfo": {"preOpenSessionStatus": "OPEN"},
                    }
                }
            }
        }
    }
    res = extract_pre_open_auction(payload)
    assert len(res) == 1
    assert res[0].iep == 1405.0
    assert res[0].ieq == 50000.0
    assert res[0].iiq_total == 12000.0
    assert res[0].pre_open_session_status == "OPEN"


def test_nse_delivery_t_minus_1_lag_zero_leakage():
    csv_text = "SYMBOL,SERIES,TTL_TRD_QNTY,DELIV_QTY,DELIV_PER\nRELIANCE,EQ,1000,600,60.0\n"
    rows = NSEBhavcopyAdapter.parse_sec_bhavdata_csv(csv_text, session_date=date(2026, 11, 2))
    assert len(rows) == 1 and rows[0].deliv_per == 60.0

    deliv_df = pd.DataFrame([
        {"session_date": date(2026, 11, 2), "symbol": "RELIANCE", "deliv_per": 60.0},
        {"session_date": date(2026, 11, 3), "symbol": "RELIANCE", "deliv_per": 80.0},
    ])
    obs = pd.DataFrame([
        {"timestamp": pd.Timestamp("2026-11-02 10:00:00", tz=IST), "symbol": "RELIANCE"},
        {"timestamp": pd.Timestamp("2026-11-03 10:00:00", tz=IST), "symbol": "RELIANCE"},
        {"timestamp": pd.Timestamp("2026-11-04 10:00:00", tz=IST), "symbol": "RELIANCE"},
    ])
    enriched = enrich_delivery_context(obs, delivery_df=deliv_df)
    assert pd.isna(enriched.loc[0, "deliv_per"])  # T=Nov 2 cannot see Nov 2 delivery!
    assert enriched.loc[1, "deliv_per"] == pytest.approx(60.0)  # Nov 3 sees Nov 2 (T-1)
    assert enriched.loc[2, "deliv_per"] == pytest.approx(80.0)  # Nov 4 sees Nov 3 (T-1)
    assert enriched.loc[2, "deliv_per_vs_5d_mean"] == pytest.approx(80.0 / 70.0)


def test_microstructure_features_and_pca_zero_leakage():
    rng = np.random.default_rng(7)
    train_mat = rng.normal(size=(100, 5))
    pca = PCAIntegratedOFIFitter().fit(train_mat)
    assert np.sum(np.abs(pca.weights_)) == pytest.approx(1.0, abs=1e-6)

    norm = RobustZScoreNorm(clip=3.0).fit(train_mat)
    out_z = norm.transform(np.array([[100.0, np.nan, -100.0, 0.0, np.inf]]))
    assert np.all(np.isfinite(out_z))
    assert np.all(np.abs(out_z) <= 3.0)

    ext = MicrostructureFeatureExtractor(vpin_bucket_volume=100.0, pca_fitter=pca)
    t0 = int(datetime(2026, 11, 2, 10, 0, 0, tzinfo=IST).timestamp() * 1000)
    f = None
    for i in range(12):
        tick = NormalizedTick(
            symbol="RELIANCE",
            timestamp_ms=t0 + i * 1000,
            ltp=1400.0 + i * 0.1,
            ltq=50.0,
            vtt=50.0 * (i + 1),
            bids=(DepthLevel(1399.9, 300.0, 3), DepthLevel(1399.8, 200.0, 2)),
            asks=(DepthLevel(1400.1, 100.0, 5), DepthLevel(1400.2, 200.0, 4)),
        )
        f = ext.process_tick(tick)["features"]

    assert f is not None
    for key in FEATURE_NAMES:
        assert key in f and math.isfinite(f[key])
    # avg_bid_order_size_l1 = 300/3 = 100, avg_ask_order_size_l1 = 100/5 = 20 -> log(5) > 0
    assert f["order_size_asymmetry_l1"] > 0.0
    # Stoikov microprice > mid because bid_q_1 (300) > ask_q_1 (100)
    assert f["microprice_vs_mid_bps"] > 0.0
    assert f["vpin_toxicity"] >= 0.0


def test_net_cost_edge_gate_and_confidence_sizing():
    cfg = ScalpingConfig(
        use_atr_barriers=True,
        atr_sl_mult=1.2,
        atr_target_mult=2.2,
        min_tp_bps=10.0,
        net_edge_cost_mult=2.5,
        meta_prob_threshold=0.50,
    )
    # Build tiny predictor with constant high BUY prob
    rng = np.random.default_rng(1)
    X = rng.normal(size=(40, len(FEATURE_NAMES)))
    y = np.array([-1, 0, 1] * 13 + [1])
    norm = RobustZScoreNorm().fit(X)
    s1 = Stage1AlphaModel("lightgbm").fit(norm.transform(X), y)
    s1_probs = s1.predict_proba_aligned(norm.transform(X))
    s2 = Stage2MetaLabeler("sigmoid").fit(ScalpingPredictor.build_meta_features(norm.transform(X), s1_probs), np.ones(40, dtype=int))
    pred = ScalpingPredictor(norm, s1, s2, config=cfg)

    t0 = int(datetime(2026, 11, 2, 10, 0, 0, tzinfo=IST).timestamp() * 1000)
    feats = {name: 0.0 for name in FEATURE_NAMES}
    feats["spread_pct"] = 0.0020  # 20 bps live spread -> round-trip > 26 bps -> 2.5x > 65 bps
    sig = pred.predict_from_features(
        symbol="RELIANCE",
        timestamp_ms=t0,
        ltp=1400.0,
        bid1=1398.6,
        ask1=1401.4,
        atr_pct=0.0010,  # tp = 22 bps < 2.5 * ~26.5 bps
        regime_blocked=False,
        block_reason=None,
        features=feats,
    )
    assert sig.side == "NO_TRADE"
    assert sig.block_reason == "INSUFFICIENT_NET_EDGE"

    sized_low = calculate_confidence_scaled_position_size(
        available_equity=100_000.0, risk_per_trade=0.005, stop_distance=5.0, meta_prob=0.55
    )
    sized_high = calculate_confidence_scaled_position_size(
        available_equity=100_000.0, risk_per_trade=0.005, stop_distance=5.0, meta_prob=0.85
    )
    assert sized_high.quantity > sized_low.quantity > 0


def test_cpcv_zero_overlap_dsr_pbo_and_passive_limit_sim():
    cpcv = CombinatorialPurgedCV(n_folds=5, n_test_folds=2, purge_bars=3, embargo_bars=4)
    splits = list(cpcv.split(100))
    assert len(splits) == 10
    for tr, te in splits:
        assert len(set(tr).intersection(set(te))) == 0
        # Ensure purge & embargo gaps around every test index
        for idx in te:
            assert not any(0 < (idx - t) <= 3 for t in tr)
            assert not any(0 < (t - idx) <= 4 for t in tr)

    dsr = compute_deflated_sharpe_ratio(np.array([0.01, 0.02, 0.015, 0.005, 0.02, 0.01]), n_trials=5)
    assert 0.0 <= dsr <= 1.0
    pbo = compute_pbo(
        np.array([[2.0, 1.0], [1.0, 2.0], [2.0, 1.0]]),
        np.array([[0.1, 0.5], [0.2, 0.8], [0.1, 0.4]]),
    )
    assert 0.0 <= pbo <= 1.0

    broker = PaperBrokerAdapter(PaperAdapterConfig(entry_order_style="PASSIVE_LIMIT_MICROPRICE"))
    ord_req = OrderRequest(
        client_order_id="P1",
        decision_id="DEC-1",
        symbol="RELIANCE",
        side=OrderSide.BUY,
        order_type=OrderType.LIMIT,
        quantity=10.0,
        limit_price=1400.0,
    )
    # Touch-only (1400.0) must NOT fill; strict cross-through (1399.90 <= 1400.0 - 0.05) fills
    ord_touch = OrderRequest(
        client_order_id="P_TOUCH",
        decision_id="DEC-TOUCH",
        symbol="RELIANCE",
        side=OrderSide.BUY,
        order_type=OrderType.LIMIT,
        quantity=10.0,
        limit_price=1400.0,
    )
    snap_touch = broker.simulate_passive_limit_entry(
        ord_touch,
        microprice=1400.0,
        future_prices_and_volumes=[(1400.0, 500.0), (1399.98, 500.0)],
        tick_size=0.05,
    )
    assert snap_touch.filled_quantity == 0.0

    snap = broker.simulate_passive_limit_entry(
        ord_req,
        microprice=1400.05,
        future_prices_and_volumes=[(1400.0, 5.0), (1399.90, 10.0)],
        tick_size=0.05,
    )
    assert snap.filled_quantity == 10.0
    assert broker.benchmark_stats["PASSIVE_LIMIT_MICROPRICE"].fill_rate == 0.5


def test_stage2_calibration_reduces_brier_and_ece_below_008():
    from sklearn.ensemble import HistGradientBoostingClassifier

    rng = np.random.default_rng(42)
    X_meta = rng.normal(size=(1200, 5))
    logits = 1.2 * X_meta[:, 0] - 0.8 * X_meta[:, 1]
    probs_true = 1.0 / (1.0 + np.exp(-logits))
    y_bin = (rng.random(1200) < probs_true).astype(np.int32)

    X_tr, y_tr = X_meta[:800], y_bin[:800]
    X_te, y_te = X_meta[800:], y_bin[800:]

    uncal = HistGradientBoostingClassifier(max_iter=100, learning_rate=0.05, max_depth=4, random_state=42).fit(X_tr, y_tr)
    p_uncal = uncal.predict_proba(X_te)[:, 1]
    brier_uncal, _ = Stage2MetaLabeler._compute_brier_and_ece(y_te, p_uncal)

    s2 = Stage2MetaLabeler("isotonic", random_state=42).fit(X_tr, y_tr)
    p_cal = s2.predict_proba(X_te)
    brier_cal, ece_cal = Stage2MetaLabeler._compute_brier_and_ece(y_te, p_cal)

    assert brier_cal <= brier_uncal
    assert ece_cal < 0.08


def test_shadow_hybrid_tlob_kronos_and_drift_adapter():
    df = pd.DataFrame({
        "timestamp_ms": [1700000000000 + i * 1000 for i in range(60)],
        "ltp": np.linspace(100.0, 102.0, 60),
        "bid_p_1": np.linspace(99.9, 101.9, 60),
        "ask_p_1": np.linspace(100.1, 102.1, 60),
        "bid_q_1": [100.0] * 60,
        "ask_q_1": [100.0] * 60,
    })
    X, y = build_lob_sequences(df, seq_len=10, all_features=True)
    assert X.shape[1:] == (10, 53)  # 20 LOB + 10 order_counts + 23 FEATURE_NAMES_V1

    kronos = KronosShadowAdapter("nonexistent/path")
    assert not kronos.enabled
    kp = kronos.predict_5m(pd.DataFrame({"close": [100.0]}))
    assert kp.kronos_upside_prob == 0.5

    drift = ConceptDriftOnlineAdapter(psi_threshold=0.20)
    res_no = drift.check_and_adapt(
        psi_value=0.10, X_recent=np.zeros((30, 4)), y_recent=np.zeros(30),
        X_val=np.zeros((10, 4)), y_val=np.zeros(10), baseline_val_acc=0.6,
    )
    assert not res_no.triggered and not res_no.promoted


def test_indicator_engine_and_feature_builder_prefix_invariance():
    from market.features.builder import FEATURE_COLUMNS, FEATURE_COLUMNS_V1_1, build_features
    from market.indicators.engine import IndicatorEngine

    rng = np.random.default_rng(123)
    rows = []
    for sym in ("RELIANCE", "INFY"):
        px = 1000.0
        for i in range(120):
            ts = pd.Timestamp("2026-11-02 09:15:00", tz=IST) + pd.Timedelta(minutes=5 * i)
            px = px * (1.0 + rng.normal(0.0, 0.002))
            hi = px * (1.0 + abs(rng.normal(0.0, 0.001)))
            lo = px * (1.0 - abs(rng.normal(0.0, 0.001)))
            rows.append({
                "timestamp": ts,
                "symbol": sym,
                "open": px,
                "high": max(hi, px),
                "low": min(lo, px),
                "close": px,
                "volume": float(rng.integers(1000, 10000)),
            })
    df_full = pd.DataFrame(rows)
    cutoff_ts = pd.Timestamp("2026-11-02 09:15:00", tz=IST) + pd.Timedelta(minutes=5 * 90)
    df_prefix = df_full[df_full["timestamp"] <= cutoff_ts].copy()

    eng = IndicatorEngine()
    ind_full = eng.calculate(df_full)
    ind_prefix = eng.calculate(df_prefix)

    for sym in ("RELIANCE", "INFY"):
        r_full = ind_full[(ind_full["symbol"] == sym) & (ind_full["timestamp"] == cutoff_ts)].iloc[0]
        r_pre = ind_prefix[(ind_prefix["symbol"] == sym) & (ind_prefix["timestamp"] == cutoff_ts)].iloc[0]
        for col in ind_full.columns:
            if col in ("timestamp", "symbol"):
                continue
            v1, v2 = r_full[col], r_pre[col]
            if pd.isna(v1) and pd.isna(v2):
                continue
            if isinstance(v1, (bool, np.bool_)):
                assert bool(v1) == bool(v2), f"Prefix mismatch on {col}"
            else:
                tol = 1e-9 * max(1.0, abs(float(v1)))
                assert abs(float(v1) - float(v2)) <= tol, f"Prefix mismatch on {col}: {v1} vs {v2}"

    # Verify build_features v1.0 and v1.1
    f_full_v1 = build_features(ind_full)
    f_pre_v1 = build_features(ind_prefix)
    for sym in ("RELIANCE", "INFY"):
        rf = f_full_v1[(f_full_v1["symbol"] == sym) & (f_full_v1["timestamp"] == cutoff_ts)].iloc[0]
        rp = f_pre_v1[(f_pre_v1["symbol"] == sym) & (f_pre_v1["timestamp"] == cutoff_ts)].iloc[0]
        for col in FEATURE_COLUMNS:
            v1, v2 = rf[col], rp[col]
            if pd.isna(v1) and pd.isna(v2):
                continue
            assert abs(float(v1) - float(v2)) <= 1e-9, f"v1.0 mismatch on {col}"

    f_full_v11 = build_features(ind_full, include_delivery=True)
    f_pre_v11 = build_features(ind_prefix, include_delivery=True)
    for col in FEATURE_COLUMNS_V1_1:
        assert col in f_full_v11.columns and col in f_pre_v11.columns


def test_calibrated_net_ev_gate_blocks_negative_ev():
    cfg = ScalpingConfig(min_ev_bps=3.0)
    # 45% win prob, 30 bps SL, 45 bps TP, 8.55 bps cost -> EV = 0.45*45 - 0.55*30 - 8.55 = -4.80 bps < 3.0
    ev_low = cfg.compute_net_ev_bps(0.45, 30.0, 45.0, 8.55)
    assert ev_low < cfg.min_ev_bps
    # 70% win prob, 30 bps SL, 55 bps TP, 8.55 bps cost -> EV = 0.70*55 - 0.30*30 - 8.55 = +20.95 bps >= 3.0
    ev_high = cfg.compute_net_ev_bps(0.70, 30.0, 55.0, 8.55)
    assert ev_high >= cfg.min_ev_bps
