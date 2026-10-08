"""Multi-stock V1 real-market manual-review runtime.

One Upstox connection feeds a configured watchlist. Each completed candle is
then evaluated through an independent canonical V1 orchestrator so causal
history, prediction, strategy, risk and review state remain symbol-specific.
Broker execution remains disabled.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping
from datetime import timedelta
from pathlib import Path

import pandas as pd

from market.bot.orchestrator import MarketBot, MarketBotConfig
from market.candles.aggregator import CandleAggregator
from market.data.ingestion.providers.upstox.config import UpstoxFeedConfig
from market.data.ingestion.providers.upstox.feed import UpstoxMarketFeed
from market.data.ingestion.providers.upstox.generated import MarketDataFeedV3_pb2
from market.data.ingestion.providers.upstox.instrument_mapper import UpstoxInstrumentMapper
from market.data.metrics import DataQualityMetrics
from market.data.realtime_pipeline import RealtimeMarketDataPipeline
from market.data.validation import MarketEventValidator
from ml.prediction.artifacts import load_phase9_logistic_bundle
from multi_stock.scanner import StockScannerStore
from research.live.runtime import LiveResearchCache, LiveResearchRuntime
from trading.live.canonical_live_orchestrator import (
    CanonicalLiveReviewConfig,
    CanonicalLiveReviewOrchestrator,
)
from trading.live.upstox_risk_context import LiveRiskContextUnavailable
from trading.live.manual_review_runtime import (
    _load_live_research_providers,
    _load_live_risk_context_provider,
    _load_runtime_instrument_mapper,
)
from trading.paper.upstox_history import UpstoxHistoryProvider
from trading.risk.engine import RiskEngine

from monitoring.multi_stock_snapshot import MultiStockSnapshotWriter
from nse_universe.handoff import NSEFinalHandoff


@dataclass(frozen=True, slots=True)
class MultiStockManualReviewConfig:
    """Configuration for one local multi-stock V1 review session."""

    symbols: tuple[str, ...]
    benchmark_symbol: str
    model_artifact: Path
    model_sha256: str
    model_version: str
    data_version: str
    feature_version: str
    instrument_map: Mapping[str, str] | None = None
    nse_candidates: tuple[dict[str, object], ...] = ()
    portfolio_gate: dict[str, object] | None = None
    max_candles: int | None = None
    operator_snapshot_path: Path | None = None

    def __post_init__(self) -> None:
        normalized = tuple(
            dict.fromkeys(
                symbol.strip().upper()
                for symbol in self.symbols
                if symbol.strip()
            )
        )
        if not normalized:
            raise ValueError("at least one watchlist symbol is required")
        object.__setattr__(self, "symbols", normalized)
        if not self.benchmark_symbol.strip():
            raise ValueError("benchmark_symbol must not be empty")
        if not self.model_artifact:
            raise ValueError("model_artifact must be supplied")
        object.__setattr__(
            self,
            "nse_candidates",
            tuple(dict(item) for item in self.nse_candidates),
        )
        if len(self.model_sha256) != 64:
            raise ValueError("model_sha256 must be a SHA-256 hex digest")
        if self.max_candles is not None and self.max_candles <= 0:
            raise ValueError("max_candles must be positive when supplied")


def _benchmark_history_provider(
    history: UpstoxHistoryProvider,
    symbol: str,
    cutoff: pd.Timestamp,
) -> pd.DataFrame:
    historical = history.frame(symbol, cutoff, include_cutoff=True)
    intraday = history.intraday_frame(symbol, target_timestamp=cutoff)
    if intraday.empty:
        combined = historical
    else:
        cutoff_utc = pd.Timestamp(cutoff).tz_convert("UTC")
        intraday = intraday.loc[
            intraday["timestamp"] <= cutoff_utc
        ].copy()
        combined = pd.concat([historical, intraday], ignore_index=True)
    if combined.empty:
        return combined
    combined["timestamp"] = pd.to_datetime(
        combined["timestamp"],
        utc=True,
        errors="raise",
    )
    combined = combined.sort_values("timestamp", kind="stable")
    combined = combined.drop_duplicates(
        ["timestamp", "symbol"],
        keep="last",
    )
    return combined.reset_index(drop=True)


def build_multi_stock_runtime(config: MultiStockManualReviewConfig):
    """Build one shared feed and one canonical orchestrator per stock."""
    mapper = (
        UpstoxInstrumentMapper(dict(config.instrument_map))
        if config.instrument_map is not None
        else _load_runtime_instrument_mapper()
    )
    for symbol in config.symbols:
        mapper.instrument_key(symbol)
    mapper.instrument_key(config.benchmark_symbol)

    feed = UpstoxMarketFeed(
        UpstoxFeedConfig.from_env(),
        mapper,
        protobuf_module=MarketDataFeedV3_pb2,
    )
    pipeline = RealtimeMarketDataPipeline(
        feed=feed,
        validator=MarketEventValidator(),
        aggregator=CandleAggregator(timeframe_minutes=5),
        metrics=DataQualityMetrics(),
    )

    model, preprocessor, calibrator, manifest = load_phase9_logistic_bundle(
        config.model_artifact,
        expected_sha256=config.model_sha256,
    )
    if manifest.model_version != config.model_version:
        raise ValueError(
            "model artifact version does not match runtime model_version"
        )
    if manifest.provenance.model_family != "logistic":
        raise ValueError(
            "V1 manual-review runtime requires a logistic Phase-9 artifact"
        )
    if not manifest.provenance.calibration_version:
        raise ValueError(
            "V1 manual-review runtime requires a calibrated Phase-9 artifact"
        )

    history = UpstoxHistoryProvider.from_env(mapper)
    market_bot = MarketBot(
        MarketBotConfig(
            benchmark=config.benchmark_symbol,
            data_version=config.data_version,
            feature_version=config.feature_version,
        )
    )
    research_cache = LiveResearchCache(
        providers=_load_live_research_providers(),
        retention=timedelta(days=7),
    )
    research_runtime = LiveResearchRuntime(
        cache=research_cache,
        symbols=config.symbols,
        poll_interval=timedelta(seconds=30),
        lookback=timedelta(hours=24),
    )
    risk_context_provider = _load_live_risk_context_provider()
    scanner_store = StockScannerStore()
    portfolio_approved: dict[str, bool] = {symbol: False for symbol in config.symbols}
    if config.portfolio_gate is not None:
        for item in config.portfolio_gate.get("approved", ()):
            candidate = item.get("candidate", {}) if isinstance(item, dict) else {}
            symbol = str(candidate.get("symbol", "")).strip().upper()
            if symbol in portfolio_approved:
                portfolio_approved[symbol] = True
    final_handoff = NSEFinalHandoff(
        config.nse_candidates,
        portfolio_approved=portfolio_approved,
    )
    snapshot_writer = MultiStockSnapshotWriter(
        path=config.operator_snapshot_path,
        symbols=config.symbols,
        benchmark_symbol=config.benchmark_symbol,
        model_version=config.model_version,
        calibration_version=manifest.provenance.calibration_version,
        data_version=config.data_version,
        feature_version=config.feature_version,
        require_live_account_context=True,
        nse_candidates=config.nse_candidates,
        portfolio_gate=config.portfolio_gate,
        final_candidate_result=final_handoff.result().as_dict(),
    )
    snapshot_writer.write_initial()

    orchestrators = {}
    for symbol in config.symbols:
        def stock_history_provider(cutoff, _symbol=symbol):
            return history.candles(_symbol, cutoff)

        def research_provider(cutoff, _symbol=symbol):
            return research_cache.build_analysis_context(
                symbol=_symbol,
                as_of=cutoff.to_pydatetime(),
            )

        def benchmark_provider(cutoff, _benchmark=config.benchmark_symbol):
            return _benchmark_history_provider(history, _benchmark, cutoff)

        def benchmark_context_provider(cutoff, benchmark_frame):
            return market_bot.build(
                benchmark_data=benchmark_frame,
                provenance={"provider": "upstox-historical-v3+intraday-v3"},
            )

        def decision_observer(
            decision,
            candle,
            _scanner=scanner_store,
            _snapshot=snapshot_writer,
            _handoff=final_handoff,
        ):
            _scanner.observe(decision, price=float(candle.close))
            final_result = _handoff.observe(decision, candle)
            evaluation = next(
                (
                    item
                    for item in final_result.evaluations
                    if item.candidate.symbol.strip().upper()
                    == str(candle.symbol).strip().upper()
                ),
                None,
            )
            gates = getattr(evaluation, "gates", {}) if evaluation is not None else {}
            _snapshot.observe(decision, candle, gates=gates)
            _snapshot.set_final_candidate_result(final_result)

        orchestrators[symbol] = CanonicalLiveReviewOrchestrator(
            decision_observer=decision_observer,
            market_data=pipeline,
            market_bot=market_bot,
            model=model,
            preprocessor=preprocessor,
            calibrator=calibrator,
            risk_engine=RiskEngine(),
            benchmark_history_provider=benchmark_provider,
            benchmark_context_provider=benchmark_context_provider,
            history_provider=stock_history_provider,
            config=CanonicalLiveReviewConfig(
                symbol=symbol,
                model_version=config.model_version,
                data_version=config.data_version,
                feature_version=config.feature_version,
                target_version=manifest.provenance.target_version,
                calibration_version=manifest.provenance.calibration_version,
                target_trades=1,
            ),
            research_context_provider=research_provider,
            research_runtime=None,
            risk_context_provider=risk_context_provider,
        )

    return (
        pipeline,
        research_runtime,
        orchestrators,
        scanner_store,
        snapshot_writer,
    )


def run_multi_stock_manual_review(
    config: MultiStockManualReviewConfig,
) -> int:
    """Run one Upstox stream for the whole V1 watchlist."""
    (
        pipeline,
        research_runtime,
        orchestrators,
        scanner_store,
        _snapshot_writer,
    ) = build_multi_stock_runtime(config)

    print("=" * 72)
    print("STOCK BOT — V1 MULTI-STOCK REAL-MARKET MANUAL REVIEW")
    print("=" * 72)
    print(f"Watchlist           : {', '.join(config.symbols)}")
    print(f"Benchmark           : {config.benchmark_symbol}")
    print("Market data         : Upstox realtime (one shared connection)")
    print("Timeframe           : 5 minutes")
    print("Decision authority  : HUMAN REVIEW")
    print("Execution           : MANUAL BUY/SELL ONLY")
    print("Broker orders       : 0")
    print("=" * 72)

    produced = 0
    research_runtime.start()
    pipeline.start(config.symbols)
    try:
        for candle in pipeline.run():
            orchestrator = orchestrators.get(candle.symbol.strip().upper())
            if orchestrator is None:
                continue
            try:
                orchestrator.process_candle(candle)
            except LiveRiskContextUnavailable as exc:
                # Risk/account truth is a hard gate. Never turn an unavailable
                # broker observation into a recommendation and never crash the
                # whole review with an unhandled traceback.
                print(
                    "[NSE-REVIEW] BLOCKED — authoritative live account/risk "
                    f"context unavailable: {exc}"
                )
                print("[NSE-REVIEW] No canonical BUY/SELL emitted; execution remains locked.")
                return 2
            produced += 1
            if (
                config.max_candles is not None
                and produced >= config.max_candles
            ):
                break
    finally:
        pipeline.stop()
        research_runtime.stop()

    print("-" * 72)
    print(f"Completed candles   : {produced}")
    print(f"Stocks observed     : {len(scanner_store.rows)}")
    print("Broker orders       : 0")
    print("=" * 72)
    return 0


__all__ = [
    "MultiStockManualReviewConfig",
    "build_multi_stock_runtime",
    "run_multi_stock_manual_review",
]
