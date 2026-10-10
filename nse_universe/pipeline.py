"""U01-U05 orchestration and U07 portfolio-aware final selection."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from .filters import TradabilityPolicy, filter_instruments
from .manager import NSEUniverseManager
from .quotes import UpstoxQuoteClient
from .scanner import MarketScanner, MarketScannerConfig
from .sectors import SectorCoverage, SectorScanner
from .ranking import CandidateRanker, CandidateRankingConfig


@dataclass(frozen=True, slots=True)
class UniverseScanResult:
    universe: object
    tradable_count: int
    quotes: tuple
    candidates: tuple
    sector_coverage: SectorCoverage
    expected_symbols: tuple[str, ...] = ()
    subscribed_symbols: tuple[str, ...] = ()
    successful_updates: tuple[str, ...] = ()
    missing_symbols: tuple[str, ...] = ()
    scan_coverage: float = 0.0


class NSECandidatePipeline:
    def __init__(
        self,
        *,
        universe_manager=None,
        tradability_policy=None,
        scanner=None,
        sector_scanner=None,
        ranker=None,
        quote_client=None,
    ):
        self.universe_manager = universe_manager or NSEUniverseManager()
        self.policy = tradability_policy or TradabilityPolicy()
        self.scanner = scanner or MarketScanner(MarketScannerConfig())
        self.sector_scanner = sector_scanner or SectorScanner()
        self.ranker = ranker or CandidateRanker(CandidateRankingConfig())
        self.quote_client = quote_client or UpstoxQuoteClient()

    def run(self, *, refresh_universe=True, as_of=None):
        universe = self.universe_manager.refresh(refresh=refresh_universe)
        tradable = filter_instruments(universe.instruments, self.policy)
        quotes = self.quote_client.fetch(tradable)
        rows = self.scanner.scan(tradable, quotes)

        # Coverage telemetry across expected tradable universe
        expected_symbols = tuple(inst.symbol for inst in tradable)
        quoted_symbols = {q.symbol for q in quotes}
        subscribed_symbols = tuple(inst.symbol for inst in tradable)
        successful_updates = tuple(s for s in expected_symbols if s in quoted_symbols)
        missing_symbols = tuple(s for s in expected_symbols if s not in quoted_symbols)
        coverage_ratio = (
            len(successful_updates) / len(expected_symbols)
            if expected_symbols
            else 0.0
        )

        symbols = [row["instrument"].symbol for row in rows]
        decision_time = as_of or datetime.now(timezone.utc)
        if not isinstance(decision_time, datetime):
            decision_time = datetime.fromisoformat(str(decision_time))
        if decision_time.tzinfo is None:
            raise ValueError("as_of must be timezone-aware")
        membership_date = decision_time.astimezone(timezone.utc).date()
        membership = self.sector_scanner.membership(symbols, membership_date)
        sector_coverage = self.sector_scanner.coverage(symbols, membership_date)

        for row in rows:
            symbol = row["instrument"].symbol
            sector = membership.get(symbol)
            row["sector"] = sector
            row["sector_status"] = "AVAILABLE" if sector else "UNAVAILABLE"

        strengths = self.sector_scanner.strength(quotes, membership)
        candidates = self.ranker.rank(rows, strengths)

        return UniverseScanResult(
            universe=universe,
            tradable_count=len(tradable),
            quotes=quotes,
            candidates=candidates,
            sector_coverage=sector_coverage,
            expected_symbols=expected_symbols,
            subscribed_symbols=subscribed_symbols,
            successful_updates=successful_updates,
            missing_symbols=missing_symbols,
            scan_coverage=coverage_ratio,
        )

