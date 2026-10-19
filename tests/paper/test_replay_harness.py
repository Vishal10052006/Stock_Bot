"""Comprehensive tests for Offline Replay Harness with Candle Exits (SB-PAPER-01.3.9)."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import numpy as np
import pandas as pd
import pytest

from trading.paper.lifecycle import TradeOutcome
from trading.paper.replay_harness import (
    OfflineReplayConfig,
    enrich_and_validate_ohlc,
    resolve_ohlcv_path,
    run_offline_replay,
)


def _make_strategy_row(
    timestamp: str,
    symbol: str,
    close: float,
    *,
    regime: str = "TREND_UP",
    regime_probability: float = 0.9,
    vwap_distance_pct: float = 0.5,
    rvol_20: float = 1.5,
    higher_high: bool = True,
    higher_low: bool = True,
    lower_low: bool = False,
    lower_high: bool = False,
    atr_14: float = 2.0,
    swing_high: float = 105.0,
    swing_low: float = 95.0,
    support_20: float = 94.0,
    resistance_20: float = 106.0,
) -> dict[str, object]:
    return {
        "timestamp": timestamp,
        "symbol": symbol,
        "close": close,
        "regime": regime,
        "regime_probability": regime_probability,
        "vwap_distance_pct": vwap_distance_pct,
        "rvol_20": rvol_20,
        "higher_high": higher_high,
        "higher_low": higher_low,
        "lower_low": lower_low,
        "lower_high": lower_high,
        "atr_14": atr_14,
        "swing_high": swing_high,
        "swing_low": swing_low,
        "support_20": support_20,
        "resistance_20": resistance_20,
    }


def _make_ohlc_row(
    timestamp: str,
    symbol: str,
    open_: float,
    high: float,
    low: float,
    close: float,
    volume: float = 1000.0,
) -> dict[str, object]:
    return {
        "timestamp": timestamp,
        "symbol": symbol,
        "open": open_,
        "high": high,
        "low": low,
        "close": close,
        "volume": volume,
    }


class TestReplayHarnessResolutionAndEnrichment:
    """Test suite for dataset lineage and OHLC enrichment."""

    def test_resolve_ohlcv_path_explicit_valid(self, tmp_path: Path) -> None:
        ohlc_file = tmp_path / "ohlc.parquet"
        ohlc_file.write_text("dummy", encoding="utf-8")
        resolved = resolve_ohlcv_path("strategy.parquet", explicit_ohlcv_path=ohlc_file)
        assert resolved == ohlc_file

    def test_resolve_ohlcv_path_explicit_missing(self, tmp_path: Path) -> None:
        with pytest.raises(FileNotFoundError, match="Explicit OHLCV file not found"):
            resolve_ohlcv_path("strategy.parquet", explicit_ohlcv_path=tmp_path / "missing.parquet")

    def test_resolve_ohlcv_path_via_manifest(self, tmp_path: Path) -> None:
        sr_file = tmp_path / "data.parquet"
        sr_file.write_text("sr", encoding="utf-8")
        ohlc_file = tmp_path / "actual_ohlc.parquet"
        ohlc_file.write_text("ohlc", encoding="utf-8")

        manifest = tmp_path / "data.parquet.manifest.json"
        manifest.write_text(
            json.dumps({"source": {"ohlcv_path": str(ohlc_file)}}),
            encoding="utf-8",
        )

        resolved = resolve_ohlcv_path(sr_file)
        assert resolved == ohlc_file

    def test_resolve_ohlcv_path_missing_manifest_raises(self, tmp_path: Path) -> None:
        sr_file = tmp_path / "no_manifest.parquet"
        sr_file.write_text("sr", encoding="utf-8")
        with pytest.raises(FileNotFoundError, match="Could not resolve OHLCV dataset"):
            resolve_ohlcv_path(sr_file)

    def test_enrich_and_validate_already_has_ohlc(self) -> None:
        df = pd.DataFrame([
            {
                **_make_strategy_row("2026-08-03 04:00:00+00:00", "RELIANCE", 100.0),
                "open": 99.0,
                "high": 101.0,
                "low": 98.5,
            }
        ])
        enriched = enrich_and_validate_ohlc(df)
        assert {"open", "high", "low", "close"}.issubset(enriched.columns)
        assert len(enriched) == 1

    def test_enrich_and_validate_joins_external_ohlc(self, tmp_path: Path) -> None:
        strat_df = pd.DataFrame([
            _make_strategy_row("2026-08-03 04:00:00+00:00", "RELIANCE", 100.0),
            _make_strategy_row("2026-08-03 04:05:00+00:00", "RELIANCE", 102.0),
        ])
        ohlc_df = pd.DataFrame([
            _make_ohlc_row("2026-08-03 04:00:00+00:00", "RELIANCE", 99.0, 101.0, 98.5, 100.0),
            _make_ohlc_row("2026-08-03 04:05:00+00:00", "RELIANCE", 100.5, 103.0, 100.0, 102.0),
        ])
        ohlc_path = tmp_path / "external_ohlc.parquet"
        ohlc_df.to_parquet(ohlc_path)

        enriched = enrich_and_validate_ohlc(strat_df, ohlcv_path=ohlc_path)
        assert len(enriched) == 2
        assert list(enriched["open"]) == [99.0, 100.5]
        assert list(enriched["high"]) == [101.0, 103.0]

    def test_enrich_and_validate_rejects_invalid_high_low(self) -> None:
        df = pd.DataFrame([
            {
                **_make_strategy_row("2026-08-03 04:00:00+00:00", "RELIANCE", 100.0),
                "open": 99.0,
                "high": 97.0,  # invalid: high < open
                "low": 96.0,
            }
        ])
        with pytest.raises(ValueError, match="high price must be greater than or equal to open"):
            enrich_and_validate_ohlc(df)

    def test_enrich_and_validate_rejects_negative_prices(self) -> None:
        df = pd.DataFrame([
            {
                **_make_strategy_row("2026-08-03 04:00:00+00:00", "RELIANCE", 100.0),
                "open": -10.0,
                "high": 101.0,
                "low": -20.0,
            }
        ])
        with pytest.raises(ValueError, match="positive finite values"):
            enrich_and_validate_ohlc(df)


class TestReplayExecutionAndAccounting:
    """Test suite for replay execution, candle exits, and ledger reconciliation."""

    def test_replay_captures_target_exit(self, tmp_path: Path) -> None:
        # 1. Entry candidate at 04:00 (TREND_UP)
        # Entry price: 100.0, stop distance: ~2.0 (atr_14 = 2.0). Stop ~98.0, Target ~103.0.
        # 2. Candle at 04:05 hits target (high 104.0)
        rows = [
            {
                **_make_strategy_row("2026-08-03 04:00:00+00:00", "RELIANCE", 100.0),
                "open": 99.5,
                "high": 100.5,
                "low": 99.0,
            },
            {
                **_make_strategy_row("2026-08-03 04:05:00+00:00", "RELIANCE", 104.5, regime="NO_TRADE"),
                "open": 100.0,
                "high": 105.0,  # Hits target
                "low": 99.8,
            },
        ]
        df = pd.DataFrame(rows)
        sr_path = tmp_path / "replay_data.parquet"
        df.to_parquet(sr_path)

        config = OfflineReplayConfig(
            strategy_ready_path=sr_path,
            allow_resize=True,
            initial_equity=100_000.0,
        )
        result = run_offline_replay(config)

        assert result.metrics.orders_count == 1
        assert result.metrics.filled_orders_count == 1
        assert result.metrics.completed_trades == 1
        assert result.metrics.win_count == 1
        assert result.metrics.loss_count == 0
        assert result.metrics.exit_reasons.get("TARGET") == 1
        assert result.metrics.net_pnl > 0
        assert result.metrics.ending_equity == pytest.approx(100_000.0 + result.metrics.net_pnl, rel=1e-4)

    def test_replay_captures_stop_loss_exit(self, tmp_path: Path) -> None:
        # Long entry at 100.0, stop at 98.0.
        # Candle at 04:05 hits stop (low 97.0).
        rows = [
            {
                **_make_strategy_row("2026-08-03 04:00:00+00:00", "RELIANCE", 100.0),
                "open": 99.5,
                "high": 100.5,
                "low": 99.0,
            },
            {
                **_make_strategy_row("2026-08-03 04:05:00+00:00", "RELIANCE", 97.5, regime="NO_TRADE"),
                "open": 99.5,
                "high": 99.8,
                "low": 97.0,  # Hits stop
            },
        ]
        df = pd.DataFrame(rows)
        sr_path = tmp_path / "replay_sl.parquet"
        df.to_parquet(sr_path)

        config = OfflineReplayConfig(
            strategy_ready_path=sr_path,
            allow_resize=True,
            initial_equity=100_000.0,
        )
        result = run_offline_replay(config)

        assert result.metrics.completed_trades == 1
        assert result.metrics.win_count == 0
        assert result.metrics.loss_count == 1
        assert result.metrics.exit_reasons.get("STOP_LOSS") == 1
        assert result.metrics.net_pnl < 0
        assert result.metrics.ending_equity == pytest.approx(100_000.0 + result.metrics.net_pnl, rel=1e-4)

    def test_replay_multi_trade_re_entry_after_settlement(self, tmp_path: Path) -> None:
        # Trade 1 entered at 04:00, exited at 04:05 via TARGET.
        # Trade 2 entered at 04:10, exited at 04:15 via STOP_LOSS.
        rows = [
            # 1. First trade entry
            {
                **_make_strategy_row("2026-08-03 04:00:00+00:00", "RELIANCE", 100.0),
                "open": 99.5, "high": 100.5, "low": 99.0,
            },
            # 2. First trade target exit
            {
                **_make_strategy_row("2026-08-03 04:05:00+00:00", "RELIANCE", 104.5, regime="NO_TRADE"),
                "open": 100.0, "high": 105.0, "low": 99.8,
            },
            # 3. Second trade entry
            {
                **_make_strategy_row("2026-08-03 04:10:00+00:00", "RELIANCE", 103.5),
                "open": 103.0, "high": 104.0, "low": 102.5,
            },
            # 4. Second trade stop loss exit
            {
                **_make_strategy_row("2026-08-03 04:15:00+00:00", "RELIANCE", 100.0, regime="NO_TRADE"),
                "open": 103.0, "high": 103.2, "low": 99.5,
            },
        ]
        df = pd.DataFrame(rows)
        sr_path = tmp_path / "replay_multi.parquet"
        df.to_parquet(sr_path)

        config = OfflineReplayConfig(
            strategy_ready_path=sr_path,
            allow_resize=True,
            initial_equity=100_000.0,
        )
        result = run_offline_replay(config)

        assert result.metrics.orders_count == 2
        assert result.metrics.filled_orders_count == 2
        assert result.metrics.completed_trades == 2
        assert result.metrics.win_count == 1
        assert result.metrics.loss_count == 1
        assert result.metrics.exit_reasons == {"STOP_LOSS": 1, "TARGET": 1}
        assert len(result.outcomes) == 2

    def test_replay_auto_finalize_session_close(self, tmp_path: Path) -> None:
        # Trade entered at 04:00 and still open at end of session.
        # Should be auto-finalized at SESSION_CLOSE.
        rows = [
            {
                **_make_strategy_row("2026-08-03 04:00:00+00:00", "RELIANCE", 100.0),
                "open": 99.5, "high": 100.5, "low": 99.0,
            },
            {
                **_make_strategy_row("2026-08-03 04:05:00+00:00", "RELIANCE", 100.5, regime="NO_TRADE"),
                "open": 100.0, "high": 101.0, "low": 99.8,
            },
        ]
        df = pd.DataFrame(rows)
        sr_path = tmp_path / "replay_close.parquet"
        df.to_parquet(sr_path)

        config = OfflineReplayConfig(
            strategy_ready_path=sr_path,
            allow_resize=True,
            initial_equity=100_000.0,
            auto_finalize=True,
        )
        result = run_offline_replay(config)

        assert result.metrics.completed_trades == 1
        assert result.metrics.exit_reasons.get("SESSION_CLOSE") == 1
        assert result.metrics.open_positions_end == 0


class TestReplaySerializationAndCLI:
    """Test suite for result serialization, markdown generation, and CLI runner."""

    def test_result_to_dict_and_markdown(self, tmp_path: Path) -> None:
        rows = [
            {
                **_make_strategy_row("2026-08-03 04:00:00+00:00", "RELIANCE", 100.0),
                "open": 99.5, "high": 100.5, "low": 99.0,
            },
            {
                **_make_strategy_row("2026-08-03 04:05:00+00:00", "RELIANCE", 104.0, regime="NO_TRADE"),
                "open": 100.0, "high": 105.0, "low": 99.8,
            },
        ]
        df = pd.DataFrame(rows)
        sr_path = tmp_path / "test_serialize.parquet"
        df.to_parquet(sr_path)

        config = OfflineReplayConfig(strategy_ready_path=sr_path, allow_resize=True)
        result = run_offline_replay(config)

        data = result.to_dict()
        assert data["run_id"] == result.run_id
        assert data["funnel"]["closed_trades"] == 1
        assert "performance" in data
        assert "outcomes" in data

        md = result.to_markdown()
        assert "# STOCK_BOT — Offline Replay Harness Report" in md
        assert "TARGET" in md
        assert "RELIANCE" in md

    def test_cli_execution_with_reports(self, tmp_path: Path) -> None:
        rows = [
            {
                **_make_strategy_row("2026-08-03 04:00:00+00:00", "RELIANCE", 100.0),
                "open": 99.5, "high": 100.5, "low": 99.0,
            },
            {
                **_make_strategy_row("2026-08-03 04:05:00+00:00", "RELIANCE", 104.0, regime="NO_TRADE"),
                "open": 100.0, "high": 105.0, "low": 99.8,
            },
        ]
        df = pd.DataFrame(rows)
        sr_path = tmp_path / "cli_input.parquet"
        df.to_parquet(sr_path)

        out_json = tmp_path / "report.json"
        out_md = tmp_path / "report.md"

        cmd = [
            sys.executable,
            "scripts/trading/run_offline_replay_harness.py",
            "--input", str(sr_path),
            "--output", str(out_json),
            "--markdown-report", str(out_md),
            "--allow-resize",
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
        assert proc.returncode == 0
        assert out_json.is_file()
        assert out_md.is_file()

        report_json = json.loads(out_json.read_text(encoding="utf-8"))
        assert report_json["funnel"]["closed_trades"] == 1


class TestEmpiricalDatasetReplayVerification:
    """Empirical golden replay tests on strategy_ready_20260803_20260915_v2.parquet."""

    def test_golden_dataset_baseline_exposure_cap(self) -> None:
        sr_file = Path("data/paper/strategy_ready_20260803_20260915_v2.parquet")
        if not sr_file.is_file():
            pytest.skip("Golden dataset not present")

        # allow_resize=False: exactly 1 trade approved and filled (TCS SHORT), stopped out
        config = OfflineReplayConfig(
            strategy_ready_path=sr_file,
            allow_resize=False,
            initial_equity=100_000.0,
        )
        result = run_offline_replay(config)
        assert result.metrics.total_rows == 22850
        assert result.metrics.signals_count == 144
        assert result.metrics.filled_orders_count == 1
        assert result.metrics.completed_trades == 1
        assert result.outcomes[0].symbol == "TCS"
        assert result.outcomes[0].exit_reason == "STOP_LOSS"

    def test_golden_dataset_resized_candidate_multi_trade_capture(self) -> None:
        sr_file = Path("data/paper/strategy_ready_20260803_20260915_v2.parquet")
        if not sr_file.is_file():
            pytest.skip("Golden dataset not present")

        # allow_resize=True: multi-trade capture with take-profit / stop-loss settlements
        config = OfflineReplayConfig(
            strategy_ready_path=sr_file,
            allow_resize=True,
            initial_equity=100_000.0,
        )
        result = run_offline_replay(config)
        assert result.metrics.total_rows == 22850
        assert result.metrics.signals_count == 144
        assert result.metrics.filled_orders_count == 27
        assert result.metrics.completed_trades == 27
        assert result.metrics.win_count > 0
        assert result.metrics.loss_count > 0
        assert "TARGET" in result.metrics.exit_reasons
        assert "STOP_LOSS" in result.metrics.exit_reasons
        assert "SESSION_CLOSE" in result.metrics.exit_reasons
        assert result.metrics.symbols_traded["HDFCBANK"] > 0
        assert result.metrics.symbols_traded["AXISBANK"] > 0
        assert result.metrics.symbols_traded["ICICIBANK"] > 0
        assert result.metrics.symbols_traded["INFY"] > 0
        assert result.metrics.symbols_traded["LT"] > 0
