"""Deterministic run fingerprint tests."""
import pandas as pd

from market.bot.fingerprints import dataframe_fingerprint, run_fingerprint


def test_dataframe_fingerprint_is_independent_of_input_row_order():
    frame = pd.DataFrame({
        "timestamp": pd.date_range("2026-01-01", periods=3, tz="UTC"),
        "symbol": ["AAA", "BBB", "CCC"],
        "close": [10.0, 20.0, 30.0],
    })
    assert dataframe_fingerprint(frame) == dataframe_fingerprint(frame.sample(frac=1, random_state=4))


def test_run_fingerprint_changes_when_source_identity_changes():
    versions = {"market": "v1", "data": "d1", "features": "f1"}
    config = {"benchmark": "NIFTY"}
    first = run_fingerprint(versions=versions, config=config, source_fingerprints={"benchmark": "abc"})
    changed = run_fingerprint(versions=versions, config=config, source_fingerprints={"benchmark": "def"})
    assert first != changed


def test_market_context_contains_replay_fingerprints():
    import numpy as np
    from market.bot.orchestrator import MarketBot, MarketBotConfig

    timestamps = pd.date_range("2026-01-01", periods=40, freq="D", tz="UTC")
    close = 100.0 * np.cumprod(1.0 + np.full(40, 0.001))
    context = MarketBot(MarketBotConfig(benchmark="NIFTY", data_version="test")).build(
        benchmark_data=pd.DataFrame({"timestamp": timestamps, "close": close})
    )
    provenance = context.metadata.provenance
    assert len(provenance["run_fingerprint"]) == 64
    assert provenance["fingerprint_schema"] == "market-bot-fingerprint-v1"
    assert len(provenance["source_fingerprints"]["benchmark"]) == 64
