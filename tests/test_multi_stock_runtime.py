"""Tests for the V1 multi-stock watchlist boundary."""

import json
from pathlib import Path

from monitoring.multi_stock_snapshot import MultiStockSnapshotWriter
from trading.runtime_cli import RuntimeMode, _config_from_args, build_parser
from trading.live.multi_stock_runtime import MultiStockManualReviewConfig


def test_runtime_parser_accepts_multi_stock_watchlist():
    args = build_parser().parse_args([
        "--mode",
        "live-review-multi",
        "--symbols",
        "reliance,itc,tcs,itc",
        "--benchmark-symbol",
        "NIFTY50",
        "--model-version",
        "phase9-logistic-v1",
    ])

    config = _config_from_args(args)

    assert config.mode is RuntimeMode.LIVE_MULTI_STOCK_REVIEW
    assert config.symbols == ("RELIANCE", "ITC", "TCS")


def test_multi_stock_config_normalizes_and_deduplicates():
    config = MultiStockManualReviewConfig(
        symbols=(" reliance ", "ITC", "itc"),
        benchmark_symbol="NIFTY50",
        model_artifact=Path("model.pkl"),
        model_sha256="0" * 64,
        model_version="phase9-logistic-v1",
        data_version="upstox-live-v1",
        feature_version="v1.0",
    )

    assert config.symbols == ("RELIANCE", "ITC")


def test_multi_stock_snapshot_initial_state_is_observation_only(tmp_path):
    path = tmp_path / "operator_snapshot.json"
    writer = MultiStockSnapshotWriter(
        path=path,
        symbols=("RELIANCE", "ITC"),
        benchmark_symbol="NIFTY50",
        model_version="phase9-logistic-v1",
        calibration_version="cal-v1",
        data_version="upstox-live-v1",
        feature_version="v1.0",
    )

    writer.write_initial()
    payload = json.loads(path.read_text(encoding="utf-8"))

    assert payload["authority"] == "OBSERVATION_ONLY"
    assert payload["views"]["scanner"]["rows"] == []
    assert payload["views"]["v1_signal"] is None
    assert payload["views"]["v1_signals"] == {}
    assert payload["execution"]["automated_execution"] is False
    assert payload["execution"]["broker_orders"] == 0
    assert payload["session"]["symbols"] == ["RELIANCE", "ITC"]
