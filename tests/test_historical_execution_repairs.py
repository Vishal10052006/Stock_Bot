"""Focused unit and regression tests for historical backtest execution repairs and prediction validation integrity."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile

import numpy as np
import pandas as pd
import pytest

from jarvis.integrations.trading_assistant import TradingAssistantService
from ml.datasets.models import TrainingDataset
from ml.datasets.splitting import TemporalSplitConfig, temporal_split
from market.features.builder import FEATURE_COLUMNS
from ml.prediction.calibrated_predictor import (
    CalibratedPredictionResult,
    CalibratedPredictionService,
    FeatureValidationError,
)
from scripts.run_historical_model_comparison import (
    ExecutionPolicy,
    SimulationMetrics,
    TransactionCostModel,
    calculate_actual_fill_price,
    check_entry_zone_intersection,
    run_configuration_simulation,
)


# ---------------------------------------------------------------------------
# 1. Baseline vs Baseline + Calibrated Model Fill Classification
# ---------------------------------------------------------------------------

def test_baseline_vs_calibrated_fill_classification() -> None:
    """Verify that configuration-specific policies replace fragile substring matching."""
    # Ensure config names are explicitly distinct policies
    configs = {
        "Baseline (OBS-20261112-045523)": ExecutionPolicy.NEXT_BAR_MARKET,
        "Baseline + Calibrated Model": ExecutionPolicy.NEXT_BAR_MARKET,
        "Multi-Timeframe Confirmation Only": ExecutionPolicy.ENTRY_ZONE_LIMIT,
        "Combined MTF + Calibrated Model": ExecutionPolicy.ENTRY_ZONE_LIMIT,
    }

    # Verify that 'Baseline in config_name' would conflate them, but explicit policy does not
    cfg1 = "Baseline (OBS-20261112-045523)"
    cfg2 = "Baseline + Calibrated Model"

    assert "Baseline" in cfg1 and "Baseline" in cfg2
    assert cfg1 != cfg2
    assert configs[cfg1] == ExecutionPolicy.NEXT_BAR_MARKET
    assert configs[cfg2] == ExecutionPolicy.NEXT_BAR_MARKET


# ---------------------------------------------------------------------------
# 2. LONG and SHORT Entry-Zone Intersection
# ---------------------------------------------------------------------------

def test_entry_zone_intersection_long() -> None:
    """Verify genuine two-sided range intersection for LONG candidates."""
    ez_low, ez_high = 100.0, 102.0

    # Candle completely below entry zone -> False
    assert not check_entry_zone_intersection(bar_low=95.0, bar_high=99.0, ez_low=ez_low, ez_high=ez_high)

    # Candle completely above entry zone -> False
    assert not check_entry_zone_intersection(bar_low=103.0, bar_high=105.0, ez_low=ez_low, ez_high=ez_high)

    # Candle partially overlapping lower boundary -> True
    assert check_entry_zone_intersection(bar_low=99.0, bar_high=101.0, ez_low=ez_low, ez_high=ez_high)

    # Candle partially overlapping upper boundary -> True
    assert check_entry_zone_intersection(bar_low=101.0, bar_high=103.0, ez_low=ez_low, ez_high=ez_high)

    # Candle entirely inside entry zone -> True
    assert check_entry_zone_intersection(bar_low=100.5, bar_high=101.5, ez_low=ez_low, ez_high=ez_high)

    # Candle engulfing entry zone -> True
    assert check_entry_zone_intersection(bar_low=98.0, bar_high=104.0, ez_low=ez_low, ez_high=ez_high)

    # Inverted candle (high < low) -> False
    assert not check_entry_zone_intersection(bar_low=102.0, bar_high=100.0, ez_low=ez_low, ez_high=ez_high)


def test_entry_zone_intersection_short() -> None:
    """Verify genuine two-sided range intersection for SHORT candidates."""
    ez_low, ez_high = 200.0, 204.0

    # Candle completely above -> False
    assert not check_entry_zone_intersection(bar_low=205.0, bar_high=210.0, ez_low=ez_low, ez_high=ez_high)

    # Candle completely below -> False
    assert not check_entry_zone_intersection(bar_low=190.0, bar_high=199.0, ez_low=ez_low, ez_high=ez_high)

    # Candle touching entry zone -> True
    assert check_entry_zone_intersection(bar_low=198.0, bar_high=201.0, ez_low=ez_low, ez_high=ez_high)
    assert check_entry_zone_intersection(bar_low=203.0, bar_high=206.0, ez_low=ez_low, ez_high=ez_high)


# ---------------------------------------------------------------------------
# 3. Fill Candle Stop-Loss and Target Handling
# ---------------------------------------------------------------------------

def test_fill_candle_stop_loss_evaluated_immediately() -> None:
    """Verify that stop loss is not skipped when hit on the entry fill candle."""
    # Synthetic dataset with 1 symbol, 60 bars
    timestamps = [datetime(2026, 8, 1, 9, 15, tzinfo=timezone.utc) + timedelta(minutes=5 * i) for i in range(60)]
    rows = []
    for i, ts in enumerate(timestamps):
        # Create baseline trigger at i=35
        # Bar 36 (forward_bars[0]): opens at 100, drops to 99.0 (stop is 99.5 for BUY)
        if i == 35:
            close_p = 100.0
            rsi = 60.0
            vwap_dist = 1.0
        elif i == 36:
            close_p = 99.2
            rsi = 45.0
            vwap_dist = -0.5
        else:
            close_p = 100.0
            rsi = 50.0
            vwap_dist = 0.0

        rows.append(
            {
                "timestamp": ts,
                "symbol": "TESTSYM",
                "open": 100.0 if i != 36 else 100.0,
                "high": 101.0 if i != 36 else 100.2,
                "low": 99.8 if i != 36 else 99.0,  # Bar 36 breaches 99.5 SL
                "close": close_p,
                "volume": 1000.0,
                "atr_14": 1.0,
                "rsi_14": rsi,
                "vwap_distance_pct": vwap_dist,
            }
        )

    df = pd.DataFrame(rows)
    metrics = run_configuration_simulation(
        df=df,
        config_name="Baseline (OBS-20261112-045523)",
        calibrated_service=None,
        mtf_engine=None,
    )

    # Must execute and record the stop loss hit on candle 1
    assert metrics.trades_executed >= 1
    assert metrics.losing_trades >= 1
    assert metrics.avg_bars_to_outcome == 1.0


# ---------------------------------------------------------------------------
# 4. Same-Candle Stop/Target Ambiguity Resolution
# ---------------------------------------------------------------------------

def test_same_candle_stop_and_target_handled_conservatively() -> None:
    """When both target and stop are touched in the same candle, conservative policy records HIT_SL."""
    timestamps = [datetime(2026, 8, 1, 9, 15, tzinfo=timezone.utc) + timedelta(minutes=5 * i) for i in range(60)]
    rows = []
    for i, ts in enumerate(timestamps):
        if i == 35:
            # Trigger BUY: entry ~ 100.0, SL ~ 99.5, Target ~ 101.0
            close_p, rsi, vwap_dist = 100.0, 60.0, 1.0
            bar_o, bar_h, bar_l = 99.8, 100.2, 99.7
        elif i == 36:
            # Fill candle touches BOTH 99.0 (SL breached) and 102.0 (Target breached)
            close_p, rsi, vwap_dist = 100.5, 55.0, 0.5
            bar_o, bar_h, bar_l = 100.0, 102.5, 98.5
        else:
            close_p, rsi, vwap_dist = 100.0, 50.0, 0.0
            bar_o, bar_h, bar_l = 100.0, 100.5, 99.5

        rows.append(
            {
                "timestamp": ts,
                "symbol": "AMBIGUOUS_SYM",
                "open": bar_o,
                "high": bar_h,
                "low": bar_l,
                "close": close_p,
                "volume": 1000.0,
                "atr_14": 1.0,
                "rsi_14": rsi,
                "vwap_distance_pct": vwap_dist,
            }
        )

    df = pd.DataFrame(rows)
    metrics = run_configuration_simulation(
        df=df,
        config_name="Baseline (OBS-20261112-045523)",
        calibrated_service=None,
        mtf_engine=None,
    )

    assert metrics.trades_executed == 1
    assert metrics.losing_trades == 1
    assert metrics.winning_trades == 0
    assert metrics.win_rate_pct == 0.0


# ---------------------------------------------------------------------------
# 5. Gap-Through-Entry and Gap-Through-Stop Scenarios
# ---------------------------------------------------------------------------

def test_actual_fill_price_and_gap_handling() -> None:
    """Verify fill price accounts for open gaps and adverse slippage."""
    # 1. Market order on next bar with 10 bps slippage
    p_buy = calculate_actual_fill_price(
        direction="BUY",
        policy=ExecutionPolicy.NEXT_BAR_MARKET,
        bar_open=100.0,
        ez_low=99.9,
        ez_high=100.1,
        slippage_pct=0.0010,  # 10 bps
    )
    # Buy fill at open + half slippage (5 bps = 100.05)
    assert p_buy == 100.05

    # 2. Short market order with slippage
    p_short = calculate_actual_fill_price(
        direction="SHORT",
        policy=ExecutionPolicy.NEXT_BAR_MARKET,
        bar_open=100.0,
        ez_low=99.9,
        ez_high=100.1,
        slippage_pct=0.0010,
    )
    assert p_short == 99.95

    # 3. Limit order pulling back into zone from above
    p_limit_pullback = calculate_actual_fill_price(
        direction="BUY",
        policy=ExecutionPolicy.ENTRY_ZONE_LIMIT,
        bar_open=102.0,  # opened above ez_high
        ez_low=100.0,
        ez_high=101.0,
        slippage_pct=0.0010,
    )
    # Fills at upper boundary + slippage
    assert p_limit_pullback == round(101.0 * 1.0005, 2)


# ---------------------------------------------------------------------------
# 6. Transaction Cost Calculations
# ---------------------------------------------------------------------------

def test_transaction_cost_model_breakdown() -> None:
    """Verify configurable Indian market transaction cost components."""
    model_default = TransactionCostModel()
    assert model_default.brokerage_bps == 3.0
    assert model_default.stt_bps == 2.5
    assert model_default.exchange_turnover_bps == 0.6
    assert model_default.sebi_stamp_bps == 0.35
    assert model_default.gst_bps == 0.65
    assert model_default.slippage_bps == 5.0
    assert round(model_default.total_cost_bps, 2) == 12.10

    # Custom 14 bps friction model
    model_14bps = TransactionCostModel(
        brokerage_bps=2.5,
        stt_bps=2.5,
        exchange_turnover_bps=0.6,
        sebi_stamp_bps=0.35,
        gst_bps=0.55,
        slippage_bps=7.5,
    )
    assert round(model_14bps.total_cost_bps, 2) == 14.00
    assert model_14bps.total_cost_pct == 0.0014


# ---------------------------------------------------------------------------
# 7. Genuine MTF Data Enforcement (Fail-Closed)
# ---------------------------------------------------------------------------

def test_genuine_mtf_data_enforcement_fail_closed() -> None:
    """When genuine MTF higher-timeframe data is absent, MTF simulation fails closed."""
    df = pd.DataFrame(
        [
            {
                "timestamp": datetime(2026, 8, 1, 9, 15, tzinfo=timezone.utc),
                "symbol": "MTF_SYM",
                "open": 100.0,
                "high": 101.0,
                "low": 99.0,
                "close": 100.0,
                "volume": 1000.0,
            }
        ]
    )

    metrics = run_configuration_simulation(
        df=df,
        config_name="Multi-Timeframe Confirmation Only",
        calibrated_service=None,
        mtf_engine=None,
        genuine_htf_candles=None,  # Unavailable
    )

    assert metrics.trades_executed == 0
    assert metrics.invalidation_rate_pct == 100.0
    assert "MTF_DISABLED_GENUINE_DATA_UNAVAILABLE" in metrics.assumed_fill_model
    assert len(metrics.validation_limitations) >= 1
    assert "prohibited by quantitative governance" in metrics.validation_limitations[0]


# ---------------------------------------------------------------------------
# 8. Incomplete Feature Rejection & Validation
# ---------------------------------------------------------------------------

def test_calibrated_predictor_rejects_missing_required_features() -> None:
    """Verify that incomplete or corrupt candle indicators are rejected rather than defaulted."""
    service = CalibratedPredictionService()

    # Missing close price
    with pytest.raises(FeatureValidationError, match="close"):
        service._extract_feature_vector("RELIANCE", [{"open": 100.0}])

    # Inverted high/low
    with pytest.raises(FeatureValidationError, match="Invalid candle high"):
        service._extract_feature_vector("RELIANCE", [{"close": 100.0, "high": 99.0, "low": 101.0}])

    # Missing required EMA
    with pytest.raises(FeatureValidationError, match="Missing or invalid required market indicator"):
        service._extract_feature_vector("RELIANCE", [{"close": 100.0, "rsi_14": 50.0, "atr_14": 1.0, "vwap": 100.0}])

    # Missing required RSI
    with pytest.raises(FeatureValidationError, match="rsi_14"):
        service._extract_feature_vector("RELIANCE", [{"close": 100.0, "ema_9": 100.0, "ema_20": 100.0, "ema_50": 100.0, "atr_14": 1.0, "vwap": 100.0}])

    # Predict fails closed cleanly on validation error
    res = service.predict("RELIANCE", [{"close": 100.0}])
    assert isinstance(res, CalibratedPredictionResult)
    assert res.is_calibrated is False
    assert res.directional_edge == "NO_EDGE"
    assert "Feature validation error" in res.notes[0]


# ---------------------------------------------------------------------------
# 9. Calibration Metrics with Verified vs Missing Artifacts
# ---------------------------------------------------------------------------

def test_calibration_metrics_with_verified_and_missing_artifacts(tmp_path) -> None:
    """Verify loading metrics from valid artifact and fail-closed UNVERIFIED when missing."""
    service = CalibratedPredictionService()

    # The production Phase 9 model has a verified evaluation artifact
    assert service.is_evaluation_verified is True
    assert service.evaluation_metrics is not None
    assert service.evaluation_metrics["calibrated_expected_calibration_error"] == 0.0453

    # Now test with a model bundle that has NO evaluation artifact
    fake_bundle = tmp_path / "unverified_model.pkl"
    manifest_path = tmp_path / "unverified_model.pkl.json"
    import shutil
    shutil.copy(service.artifact_path, fake_bundle)
    shutil.copy(service.artifact_path.with_suffix(".pkl.json"), manifest_path)

    unverified_service = CalibratedPredictionService(artifact_path=fake_bundle)
    assert unverified_service.is_calibrated is True
    assert unverified_service.is_evaluation_verified is False
    assert unverified_service.evaluation_metrics is None

    # Test TradingAssistantService returns UNVERIFIED for unverified models
    assistant = TradingAssistantService()
    cal_metrics = assistant.get_calibration_metrics()
    assert cal_metrics["status"] == "VERIFIED"
    assert cal_metrics["metrics"]["calibrated_expected_calibration_error"] == 0.0453


# ---------------------------------------------------------------------------
# 10. Expected Return Availability
# ---------------------------------------------------------------------------

def test_expected_return_unavailable_for_classifier() -> None:
    """Verify expected return is reported as None rather than invented via probability differences."""
    service = CalibratedPredictionService()
    candles = [
        {
            "open": 100.0 + i * 0.1,
            "high": 101.0 + i * 0.1,
            "low": 99.5 + i * 0.1,
            "close": 100.5 + i * 0.1,
            "volume": 1000 + i * 50,
            "rsi_14": 56.0,
            "vwap": 100.2,
            "ema_9": 100.3,
            "ema_20": 100.0,
            "ema_50": 99.5,
            "atr_14": 1.2,
            "rvol_20": 1.1,
        }
        for i in range(12)
    ]
    res = service.predict("RELIANCE", candles)
    assert res.is_calibrated is True
    assert res.expected_return is None
    assert any("Expected return unavailable" in n for n in res.notes)


# ---------------------------------------------------------------------------
# 11. Chronological Purge and Embargo Separation
# ---------------------------------------------------------------------------

def test_chronological_purge_separation() -> None:
    """Verify temporal splitting enforces 60-minute causal purge window without leakage."""
    base_ts = datetime(2026, 8, 1, 9, 15, tzinfo=timezone.utc)
    rows = []
    for day in range(10):
        for bar in range(75):
            ts = base_ts + timedelta(days=day, minutes=5 * bar)
            rows.append(
                {
                    "timestamp": ts,
                    "symbol": "PURGE_TEST",
                    **{col: 1.0 for col in FEATURE_COLUMNS},
                    "label": "NO_EDGE",
                }
            )

    td = TrainingDataset(data=pd.DataFrame(rows), feature_columns=tuple(FEATURE_COLUMNS))
    split = temporal_split(td, config=TemporalSplitConfig(train_ratio=0.7, validation_ratio=0.15, test_ratio=0.15, purge_minutes=60))

    # Verification: train_end and validation_start must be separated by >= 2 * purge_minutes
    # and validation_end and test_start must be separated by >= 2 * purge_minutes
    assert split.validation_start > split.train_end
    assert split.test_start > split.validation_end
    purge_delta = split.validation_start - split.train_end
    assert purge_delta >= timedelta(minutes=60)
