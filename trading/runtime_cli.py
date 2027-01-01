"""Command-line runtime boundary for STOCK_BOT modes.

This module gives the repository a real mode-aware entry point while preserving
the existing trading authorities.

Modes:
    CEO demo  - legacy orchestration demo.
    shadow    - real Upstox market-feed -> validation -> 5-minute candle path.
    paper     - authoritative Strategy -> Risk -> Paper execution on an explicit
                frozen strategy-ready dataset.
    readiness - fail-closed structural live-readiness report.
    live      - explicitly refuses live broker activation while repository
                live execution remains locked.

The runtime never fabricates model artifacts, readiness evidence, or broker
authorization.
"""

from __future__ import annotations

import argparse
import os
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import pandas as pd

from core.environment import load_environment

from execution.readiness import LiveReadinessGate, LiveReadinessInput
from execution.safety import IndependentSafetyGate, SafetyState
from market.candles.aggregator import CandleAggregator
from market.data.ingestion.providers.upstox.config import UpstoxFeedConfig
from market.data.ingestion.providers.upstox.feed import UpstoxMarketFeed
from market.data.ingestion.providers.upstox.generated import MarketDataFeedV3_pb2
from market.data.ingestion.providers.upstox.instrument_mapper import UpstoxInstrumentMapper
from market.data.metrics import DataQualityMetrics
from market.data.realtime_pipeline import RealtimeMarketDataPipeline
from market.data.validation import MarketEventValidator
from trading.paper.decision_loop import PaperDecisionLoop
from trading.paper.live_market_runtime import (
    LiveMarketPaperConfig,
    run_live_market_paper_session,
)
from trading.live.manual_review_runtime import (
    LiveManualReviewConfig,
    _load_runtime_instrument_mapper,
    run_live_manual_review,
)
from nse_universe.pipeline import NSECandidatePipeline
from nse_universe.portfolio import PortfolioCandidateGate, load_portfolio_snapshot
from portfolio.contracts import PortfolioLimits
from trading.live.multi_stock_runtime import (
    MultiStockManualReviewConfig,
    run_multi_stock_manual_review,
)


class RuntimeMode(str, Enum):
    """Supported STOCK_BOT runtime modes."""

    CEO_DEMO = "ceo-demo"
    SHADOW = "shadow"
    PAPER = "paper"
    READINESS = "readiness"
    LIVE_PAPER = "live-paper"
    LIVE_MANUAL_REVIEW = "live-review"
    LIVE_MULTI_STOCK_REVIEW = "live-review-multi"
    NSE_SCAN = "nse-scan"
    NSE_REVIEW = "nse-review"
    LIVE = "live"


@dataclass(frozen=True, slots=True)
class RuntimeConfig:
    """Validated configuration for one CLI invocation."""

    mode: RuntimeMode
    symbol: str = "RELIANCE"
    candles: int = 1
    input_path: Path | None = None
    quantity: float = 1.0
    price_column: str = "close"
    confirm_live: bool = False
    model_artifact: Path | None = None
    model_sha256: str | None = None
    model_version: str = "phase9-logistic-v1"
    benchmark_symbol: str = "NIFTY50"
    session_id: str = "VIRTUAL-INTRADAY-001"
    initial_equity: float = 100_000.0
    max_candles: int | None = None
    data_version: str | None = None
    feature_version: str | None = None
    operator_snapshot_path: Path | None = None
    symbols: tuple[str, ...] = ()
    scan_top: int = 20
    portfolio_snapshot: Path | None = None
    portfolio_max_positions: int | None = None
    portfolio_max_gross_exposure: float | None = None
    portfolio_max_symbol_exposure: float | None = None
    portfolio_max_sector_exposure: float | None = None

    def __post_init__(self) -> None:
        if not self.symbol.strip():
            raise ValueError("symbol must not be empty")
        if self.candles <= 0:
            raise ValueError("candles must be a positive integer")
        if self.quantity <= 0:
            raise ValueError("quantity must be positive")
        if not self.price_column.strip():
            raise ValueError("price_column must not be empty")
        if self.initial_equity <= 0:
            raise ValueError("initial_equity must be positive")
        if self.max_candles is not None and self.max_candles <= 0:
            raise ValueError("max_candles must be positive when supplied")
        if not self.benchmark_symbol.strip():
            raise ValueError("benchmark_symbol must not be empty")
        if not self.session_id.strip():
            raise ValueError("session_id must not be empty")


def build_parser() -> argparse.ArgumentParser:
    """Build the public STOCK_BOT command-line interface."""
    parser = argparse.ArgumentParser(description="STOCK_BOT runtime entry point.")
    parser.add_argument(
        "--mode",
        choices=[mode.value for mode in RuntimeMode],
        default=RuntimeMode.CEO_DEMO.value,
        help="Runtime mode. Default preserves the legacy CEO demo.",
    )
    parser.add_argument("--symbol", help="Explicit symbol for the selected runtime.")
    parser.add_argument(
        "--candles",
        type=int,
        default=1,
        help="Completed 5-minute candles before shadow mode exits.",
    )
    parser.add_argument(
        "--input",
        dest="input_path",
        help="Frozen strategy-ready parquet for paper mode.",
    )
    parser.add_argument("--quantity", type=float, default=1.0)
    parser.add_argument("--price-column", default="close")
    parser.add_argument("--model-artifact", help="Verified Phase-9 Logistic artifact for live-paper mode.")
    parser.add_argument("--model-sha256", help="Expected SHA-256 identity of the model artifact.")
    parser.add_argument("--model-version", help="Explicit model version for the selected runtime.")
    parser.add_argument("--benchmark-symbol", help="Explicit benchmark symbol for the selected runtime.")
    parser.add_argument("--session-id", default="VIRTUAL-INTRADAY-001")
    parser.add_argument("--initial-equity", type=float, default=100_000.0)
    parser.add_argument("--max-candles", type=int)
    parser.add_argument("--data-version", help="Explicit data contract version for V1 manual-review mode.")
    parser.add_argument("--feature-version", help="Explicit feature contract version for V1 manual-review mode.")
    parser.add_argument("--operator-snapshot", help="Optional observation-only dashboard snapshot path for V1 manual-review mode.")
    parser.add_argument("--symbols", help="Comma-separated V1 watchlist. Defaults to STOCK_BOT_WATCHLIST or the single --symbol.")
    parser.add_argument("--scan-top", type=int, default=20, help="Number of whole-NSE candidates to retain before full V1 review.")
    parser.add_argument("--portfolio-snapshot", help="Explicit decision-time portfolio JSON for U07; no synthetic portfolio state is created.")
    parser.add_argument("--portfolio-max-positions", type=int)
    parser.add_argument("--portfolio-max-gross-exposure", type=float)
    parser.add_argument("--portfolio-max-symbol-exposure", type=float)
    parser.add_argument("--portfolio-max-sector-exposure", type=float)
    parser.add_argument(
        "--confirm-live",
        action="store_true",
        help="Request live mode; repository lock still applies.",
    )
    return parser


def _config_from_args(args: argparse.Namespace) -> RuntimeConfig:
    """Translate argparse output into immutable runtime configuration."""
    mode = RuntimeMode(args.mode)
    missing_identity = []
    if not args.symbol or not args.symbol.strip():
        missing_identity.append("symbol")
    if not args.benchmark_symbol or not args.benchmark_symbol.strip():
        missing_identity.append("benchmark-symbol")
    if not args.model_version or not args.model_version.strip():
        missing_identity.append("model-version")
    if mode is RuntimeMode.LIVE_MANUAL_REVIEW and missing_identity:
        raise ValueError(
            "live-review requires explicit runtime identity: "
            + ", ".join(missing_identity)
        )

    symbol = args.symbol.strip().upper() if args.symbol and args.symbol.strip() else "RELIANCE"
    benchmark_symbol = (
        args.benchmark_symbol.strip().upper()
        if args.benchmark_symbol and args.benchmark_symbol.strip()
        else "NIFTY50"
    )
    model_version = (
        args.model_version.strip()
        if args.model_version and args.model_version.strip()
        else "phase9-logistic-v1"
    )
    raw_symbols = args.symbols or os.getenv("STOCK_BOT_WATCHLIST", "")
    if raw_symbols.strip():
        symbols = tuple(dict.fromkeys(
            item.strip().upper()
            for item in raw_symbols.split(",")
            if item.strip()
        ))
    else:
        symbols = (symbol,)

    return RuntimeConfig(
        mode=mode,
        symbol=symbol,
        candles=args.candles,
        input_path=Path(args.input_path) if args.input_path else None,
        quantity=args.quantity,
        price_column=args.price_column,
        confirm_live=args.confirm_live,
        model_artifact=Path(args.model_artifact) if args.model_artifact else None,
        model_sha256=args.model_sha256,
        model_version=model_version,
        benchmark_symbol=benchmark_symbol,
        session_id=args.session_id.strip(),
        initial_equity=args.initial_equity,
        max_candles=args.max_candles,
        data_version=args.data_version,
        feature_version=args.feature_version,
        operator_snapshot_path=Path(args.operator_snapshot) if args.operator_snapshot else None,
        symbols=symbols,
        scan_top=args.scan_top,
        portfolio_snapshot=Path(args.portfolio_snapshot) if args.portfolio_snapshot else None,
        portfolio_max_positions=args.portfolio_max_positions,
        portfolio_max_gross_exposure=args.portfolio_max_gross_exposure,
        portfolio_max_symbol_exposure=args.portfolio_max_symbol_exposure,
        portfolio_max_sector_exposure=args.portfolio_max_sector_exposure,
    )


def run_ceo_demo() -> int:
    """Preserve the historical CEO demo behind an explicit runtime mode."""
    import asyncio
    from core.ceo import CEO

    async def _run() -> None:
        ceo = CEO()
        for index in range(3):
            print(f"\nRUN {index + 1}")
            await ceo.act("analyze stock: RELIANCE")

    asyncio.run(_run())
    return 0


def run_shadow(config: RuntimeConfig) -> int:
    """Run Upstox feed -> validation -> 5-minute aggregation without orders."""
    feed_config = UpstoxFeedConfig.from_env()
    mapper = UpstoxInstrumentMapper.from_env()
    feed = UpstoxMarketFeed(
        feed_config,
        mapper,
        protobuf_module=MarketDataFeedV3_pb2,
    )
    pipeline = RealtimeMarketDataPipeline(
        feed=feed,
        validator=MarketEventValidator(),
        aggregator=CandleAggregator(timeframe_minutes=5),
        metrics=DataQualityMetrics(),
    )
    produced = 0
    try:
        print("=" * 72)
        print("STOCK BOT — SHADOW MODE")
        print("=" * 72)
        print(f"Symbol              : {config.symbol}")
        print("Timeframe            : 5 minutes")
        print("Broker orders        : DISABLED")
        print("Purpose              : live market-data observation")
        print("=" * 72)
        pipeline.start([config.symbol])
        for candle in pipeline.run():
            produced += 1
            print(
                f"[SHADOW] {candle.symbol} {candle.timestamp.isoformat()} "
                f"O={candle.open} H={candle.high} L={candle.low} "
                f"C={candle.close} V={candle.volume}"
            )
            if produced >= config.candles:
                break
        snapshot = pipeline.metrics.snapshot()
        print("-" * 72)
        print(f"Completed candles   : {produced}")
        print(f"Events received     : {snapshot.events_received}")
        print(f"Events accepted     : {snapshot.events_accepted}")
        print(f"Events rejected     : {snapshot.events_rejected}")
        print(f"Connection failures : {snapshot.connection_failures}")
        print(f"Reconnect attempts  : {snapshot.reconnect_attempts}")
        print(f"Missing-data gaps   : {snapshot.missing_data_gaps}")
        print("-" * 72)
        return 0 if produced >= config.candles else 1
    finally:
        pipeline.stop()


def _load_paper_rows(config: RuntimeConfig) -> pd.DataFrame:
    """Load an explicit frozen strategy-ready paper dataset."""
    if config.input_path is None:
        raise ValueError(
            "paper mode requires --input pointing to a frozen strategy-ready parquet"
        )
    if not config.input_path.exists():
        raise FileNotFoundError(
            f"paper input does not exist: {config.input_path}"
        )
    rows = pd.read_parquet(config.input_path)
    required = {
        "timestamp",
        "symbol",
        "close",
        "regime",
        "regime_probability",
        "vwap_distance_pct",
        "rvol_20",
        "higher_high",
        "higher_low",
        "lower_low",
        "lower_high",
    }
    missing = sorted(required - set(rows.columns))
    if missing:
        raise ValueError(
            f"paper input is missing required strategy columns: {missing}"
        )
    if rows.empty:
        raise ValueError("paper input is empty")
    rows = rows.copy()
    rows["timestamp"] = pd.to_datetime(
        rows["timestamp"], utc=True, errors="raise"
    )
    rows["symbol"] = rows["symbol"].astype(str).str.strip().str.upper()
    if rows.duplicated(["timestamp", "symbol"]).any():
        raise ValueError(
            "paper input contains duplicate timestamp/symbol observations"
        )
    if not rows["timestamp"].is_monotonic_increasing:
        raise ValueError(
            "paper input must already be chronological; refusing to reorder"
        )
    return rows


def run_paper(config: RuntimeConfig) -> int:
    """Run Strategy -> Risk -> PaperTradingRuntime on explicit rows."""
    rows = _load_paper_rows(config)
    result = PaperDecisionLoop().run(
        rows,
        price_column=config.price_column,
        quantity=config.quantity,
    )
    orders = result.orders
    filled = sum(order.status.value == "FILLED" for order in orders)
    print("=" * 72)
    print("STOCK BOT — PAPER MODE")
    print("=" * 72)
    print(f"Input rows          : {len(rows):,}")
    print(f"Decision steps      : {len(result.steps):,}")
    print(f"Paper orders        : {len(orders):,}")
    print(f"Filled paper orders : {filled:,}")
    print(f"Run ID              : {result.run_id}")
    print("Broker orders       : DISABLED")
    print("=" * 72)
    return 0


def run_live_paper(config: RuntimeConfig) -> int:
    """Run the real Upstox market feed through the virtual paper account."""
    if config.model_artifact is None:
        raise ValueError("live-paper mode requires --model-artifact")
    if not config.model_sha256:
        raise ValueError("live-paper mode requires --model-sha256")
    return run_live_market_paper_session(
        LiveMarketPaperConfig(
            symbol=config.symbol,
            benchmark_symbol=config.benchmark_symbol,
            model_artifact=config.model_artifact,
            model_sha256=config.model_sha256,
            model_version=config.model_version,
            session_id=config.session_id,
            initial_equity=config.initial_equity,
            max_candles=config.max_candles,
        )
    )


def run_live_manual_review_mode(config: RuntimeConfig) -> int:
    """Run the V1 real-market manual-review runtime without a paper account."""
    if config.model_artifact is None:
        raise ValueError("live-review mode requires --model-artifact")
    if not config.model_sha256:
        raise ValueError("live-review mode requires --model-sha256")
    if not config.data_version:
        raise ValueError("live-review mode requires --data-version")
    if not config.feature_version:
        raise ValueError("live-review mode requires --feature-version")

    return run_live_manual_review(
        LiveManualReviewConfig(
            symbol=config.symbol,
            benchmark_symbol=config.benchmark_symbol,
            model_artifact=config.model_artifact,
            model_sha256=config.model_sha256,
            model_version=config.model_version,
            data_version=config.data_version,
            feature_version=config.feature_version,
            max_candles=config.max_candles,
            operator_snapshot_path=config.operator_snapshot_path,
        )
    )


def run_live_multi_stock_review_mode(config: RuntimeConfig) -> int:
    """Run the shared-feed V1 manual-review watchlist without broker execution."""
    if config.model_artifact is None:
        raise ValueError("live-review-multi mode requires --model-artifact")
    if not config.model_sha256:
        raise ValueError("live-review-multi mode requires --model-sha256")
    if not config.data_version:
        raise ValueError("live-review-multi mode requires --data-version")
    if not config.feature_version:
        raise ValueError("live-review-multi mode requires --feature-version")

    return run_multi_stock_manual_review(
        MultiStockManualReviewConfig(
            symbols=config.symbols,
            benchmark_symbol=config.benchmark_symbol,
            model_artifact=config.model_artifact,
            model_sha256=config.model_sha256,
            model_version=config.model_version,
            data_version=config.data_version,
            feature_version=config.feature_version,
            max_candles=config.max_candles,
            operator_snapshot_path=config.operator_snapshot_path,
        )
    )


def run_nse_scan(config: RuntimeConfig) -> int:
    """Scan the complete NSE equity universe and print ranked candidates."""
    if config.scan_top <= 0:
        raise ValueError("--scan-top must be positive")
    result = NSECandidatePipeline().run(refresh_universe=True)
    print("=" * 80)
    print("STOCK_BOT — WHOLE NSE EQUITY SCANNER")
    print("=" * 80)
    print(f"Universe            : {len(result.universe.instruments):,}")
    print(f"Tradable universe   : {result.tradable_count:,}")
    print(f"Quoted instruments  : {len(result.quotes):,}")
    print(f"Candidates           : {len(result.candidates):,}")
    print(f"Sector coverage      : {result.sector_coverage.mapped:,}/{result.sector_coverage.total:,} ({result.sector_coverage.ratio:.1%})")
    print("-" * 80)
    for candidate in result.candidates[: config.scan_top]:
        print(
            f"#{candidate.rank:02d} {candidate.symbol:<16} "
            f"{candidate.direction_hint:<7} "
            f"score={candidate.opportunity_score:.3f} "
            f"chg={candidate.change_pct * 100:+.2f}% "
            f"turnover=₹{candidate.turnover:,.0f} "
            f"sector={candidate.sector or 'UNAVAILABLE'} "
            f"sector_status={candidate.sector_status}"
        )
    print("-" * 80)
    print("Execution authority : HUMAN ONLY")
    print("Broker orders       : 0")
    return 0


def run_nse_review(config: RuntimeConfig) -> int:
    """Scan NSE, select top candidates, then enter the existing V1 runtime."""
    if config.scan_top <= 0:
        raise ValueError("--scan-top must be positive")
    if config.model_artifact is None or not config.model_sha256:
        raise ValueError("nse-review requires --model-artifact and --model-sha256")
    if not config.data_version or not config.feature_version:
        raise ValueError("nse-review requires --data-version and --feature-version")
    result = NSECandidatePipeline().run(refresh_universe=True)
    selected = result.candidates[: config.scan_top]
    if not selected:
        print("[NSE-REVIEW] BLOCKED: no candidates passed U01-U05 filters.")
        return 2

    if config.portfolio_snapshot is not None:
        snapshot = load_portfolio_snapshot(config.portfolio_snapshot)
        limits = PortfolioLimits(
            max_positions=config.portfolio_max_positions,
            max_gross_exposure_fraction=config.portfolio_max_gross_exposure,
            max_symbol_exposure_fraction=config.portfolio_max_symbol_exposure,
            max_sector_exposure_fraction=config.portfolio_max_sector_exposure,
        )
        gate = PortfolioCandidateGate(limits)
        gate_result = gate.evaluate(snapshot, selected)
        selected = gate_result.approved_candidates
        print(
            "[NSE-REVIEW] U07 portfolio gate: "
            f"{len(gate_result.approved)} approved / "
            f"{len(gate_result.rejected)} rejected"
        )
        for candidate, decision in gate_result.rejected:
            print(
                f"[U07 REJECT] {candidate.symbol:<16} "
                f"{decision.reason_code}: {decision.reason}"
            )
        if not selected:
            print("[NSE-REVIEW] BLOCKED: no candidates passed U07 portfolio gate.")
            return 2
    else:
        print(
            "[NSE-REVIEW] U07 portfolio gate: UNAVAILABLE "
            "(explicit --portfolio-snapshot not supplied); no portfolio approval claimed."
        )

    symbols = tuple(candidate.symbol for candidate in selected)
    instrument_map = _load_runtime_instrument_mapper().as_dict()
    instrument_map.update({candidate.symbol: candidate.instrument_key for candidate in selected})
    print("[NSE-REVIEW] U01-U05 selected:", ", ".join(symbols))
    return run_multi_stock_manual_review(
        MultiStockManualReviewConfig(
            symbols=symbols,
            benchmark_symbol=config.benchmark_symbol,
            model_artifact=config.model_artifact,
            model_sha256=config.model_sha256,
            model_version=config.model_version,
            data_version=config.data_version,
            feature_version=config.feature_version,
            max_candles=config.max_candles,
            operator_snapshot_path=config.operator_snapshot_path,
            instrument_map=instrument_map,
            nse_candidates=tuple(candidate.as_dict() for candidate in selected),
            portfolio_gate=(
                gate_result.as_dict()
                if config.portfolio_snapshot is not None
                else {
                    "status": "UNAVAILABLE",
                    "reason": "No explicit portfolio snapshot was supplied.",
                }
            ),
        )
    )


def run_readiness() -> int:
    """Print the current fail-closed live-readiness state."""
    gates = LiveReadinessInput(
        historical_data_validated=False,
        indicators_validated=False,
        features_leakage_safe=False,
        labels_validated=False,
        baseline_validated=False,
        model_validated=False,
        realistic_backtest_validated=False,
        leakage_audit_passed=False,
        oos_validated=False,
        walk_forward_validated=False,
        paper_evidence_validated=False,
        risk_controls_validated=False,
        monitoring_validated=False,
        kill_switch_validated=False,
        broker_integration_validated=False,
        reconciliation_validated=False,
        compliance_verified_current=False,
    )
    report = LiveReadinessGate().evaluate(gates)
    safety = IndependentSafetyGate().evaluate(
        SafetyState(live_execution_enabled=False)
    )
    print("=" * 72)
    print("STOCK BOT — LIVE READINESS")
    print("=" * 72)
    print(f"READY                : {report.ready}")
    print(f"SAFETY BLOCK         : {safety.block.value}")
    print(f"FAILED GATES         : {len(report.failed_gates)}")
    for gate in report.failed_gates:
        print(f"  - {gate}")
    print("-" * 72)
    print("Live broker execution: LOCKED")
    print("=" * 72)
    return 0 if report.ready and safety.allowed else 2


def run_live(config: RuntimeConfig) -> int:
    """Enter live mode without bypassing the repository lock."""
    if not config.confirm_live:
        print("[LIVE] BLOCKED: live mode requires explicit --confirm-live.")
        return 2
    print("=" * 72)
    print("STOCK BOT — LIVE MODE")
    print("=" * 72)
    print("LIVE ORDER SUBMISSION: LOCKED")
    print("Reason: current repository keeps live broker execution fail-closed.")
    print("Run `python main.py --mode readiness` to inspect blocked gates.")
    print("=" * 72)
    return 3


def dispatch(config: RuntimeConfig) -> int:
    """Dispatch exactly one runtime mode."""
    if config.mode is RuntimeMode.CEO_DEMO:
        return run_ceo_demo()
    if config.mode is RuntimeMode.SHADOW:
        return run_shadow(config)
    if config.mode is RuntimeMode.PAPER:
        return run_paper(config)
    if config.mode is RuntimeMode.LIVE_PAPER:
        return run_live_paper(config)
    if config.mode is RuntimeMode.LIVE_MANUAL_REVIEW:
        return run_live_manual_review_mode(config)
    if config.mode is RuntimeMode.LIVE_MULTI_STOCK_REVIEW:
        return run_live_multi_stock_review_mode(config)
    if config.mode is RuntimeMode.NSE_SCAN:
        return run_nse_scan(config)
    if config.mode is RuntimeMode.NSE_REVIEW:
        return run_nse_review(config)
    if config.mode is RuntimeMode.READINESS:
        return run_readiness()
    if config.mode is RuntimeMode.LIVE:
        return run_live(config)
    raise ValueError(f"unsupported runtime mode: {config.mode.value}")


def main(argv: list[str] | None = None) -> int:
    """Parse arguments and execute one runtime mode."""
    load_environment()
    args = build_parser().parse_args(argv)
    return dispatch(_config_from_args(args))


__all__ = [
    "RuntimeConfig",
    "RuntimeMode",
    "build_parser",
    "dispatch",
    "main",
    "run_ceo_demo",
    "run_live_market_paper_session",
    "run_nse_scan",
    "run_nse_review",
    "run_live_manual_review_mode",
    "run_live_multi_stock_review_mode",
    "run_live_paper",
    "run_live",
    "run_paper",
    "run_readiness",
    "run_shadow",
]