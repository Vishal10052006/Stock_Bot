"""Tests for the V1 multi-stock watchlist boundary."""

import json
from pathlib import Path
from types import SimpleNamespace

import pandas as pd

from trading.strategy.models import StrategyDirection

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
    assert payload["views"]["final_trade_setup"]["status"] == "WAIT"
    assert payload["execution"]["automated_execution"] is False
    assert payload["execution"]["broker_orders"] == 0
    assert payload["session"]["symbols"] == ["RELIANCE", "ITC"]


def test_snapshot_selected_setup_follows_final_candidate_not_latest_observation(tmp_path):
    path = tmp_path / "operator_snapshot.json"
    writer = MultiStockSnapshotWriter(
        path=path,
        symbols=("AAA", "BBB"),
        benchmark_symbol="NIFTY50",
        model_version="phase9-logistic-v1",
        calibration_version="cal-v1",
        data_version="upstox-live-v1",
        feature_version="v1.0",
    )

    class Signal:
        def __init__(self, symbol):
            self.symbol = symbol
            self.timestamp = pd.Timestamp("2026-10-04T10:00:00Z")
            self.valid_until = pd.Timestamp("2026-10-04T10:05:00Z")
            self.signal = SimpleNamespace(value="BUY")
            self.confidence = 0.8
            self.entry = 100.0
            self.stop_loss = 98.0
            self.target = 104.0
            self.risk_reward = 2.0
            self.signal_id = f"V1-{symbol}"
            self.authority = "MANUAL_REAL_MONEY_REVIEW"

        def as_dict(self):
            return {
                "symbol": self.symbol,
                "timestamp": self.timestamp.isoformat(),
                "valid_until": self.valid_until.isoformat(),
                "signal": "BUY",
                "confidence": self.confidence,
                "entry": self.entry,
                "stop_loss": self.stop_loss,
                "target": self.target,
                "risk_reward": self.risk_reward,
                "signal_id": self.signal_id,
                "authority": self.authority,
                "broker_execution": False,
                "fingerprint": f"fp-{self.symbol}",
            }

    def record(symbol, timestamp):
        prediction = SimpleNamespace(
            probabilities=pd.DataFrame([{
                "LONG_SUCCESS": 0.8,
                "SHORT_SUCCESS": 0.1,
                "NO_EDGE": 0.1,
            }]),
            timestamp=pd.Timestamp(timestamp),
            predicted_class="LONG_SUCCESS",
            model_version="phase9-logistic-v1",
            calibration_version="cal-v1",
        )
        strategy = SimpleNamespace(
            direction=StrategyDirection.LONG,
            rationale="test",
            strategy_version="STRAT-v1",
        )
        decision = SimpleNamespace(
            prediction=prediction,
            strategy=strategy,
            risk_status="APPROVED",
            risk_reason="approved",
            manual_execution_status="PENDING_MANUAL_BUY_SELL",
            trade_id=f"T-{symbol}",
        )
        candle = SimpleNamespace(symbol=symbol, close=100.0)
        signal = Signal(symbol)
        signal.timestamp = pd.Timestamp(timestamp)
        signal.valid_until = signal.timestamp + pd.Timedelta(minutes=5)
        return decision, candle, signal

    writer._records["AAA"] = record("AAA", "2026-10-04T10:00:00Z")
    writer._records["BBB"] = record("BBB", "2026-10-04T10:05:00Z")
    writer.final_candidate_result = {
        "status": "VALID_SETUP",
        "selected": {"symbol": "AAA"},
        "eligible": [{"symbol": "AAA"}],
        "evaluations": [],
    }

    writer._write_payload()
    payload = json.loads(path.read_text(encoding="utf-8"))

    assert payload["v1_signal"]["symbol"] == "AAA"
    assert payload["views"]["v1_signal"]["symbol"] == "AAA"
    assert payload["market"]["symbol"] == "BBB"
    assert payload["final_trade_setup"]["status"] == "VALID_SETUP"
    assert payload["final_trade_setup"]["symbol"] == "AAA"
    assert payload["final_trade_setup"]["entry"] == 100.0
    assert payload["final_trade_setup"]["stop_loss"] == 98.0
    assert payload["final_trade_setup"]["target"] == 104.0
    assert payload["final_trade_setup"]["risk_reward"] == 2.0
