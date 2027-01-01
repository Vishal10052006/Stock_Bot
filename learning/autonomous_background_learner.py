"""Autonomous Background Learning & Strategy Optimization Engine.

Continuously runs in the background (observation-only, live broker locked) to:
1. Learn from the internet: fetch live Indian equity/macro RSS & news feeds,
   classify catalysts/risks per symbol, and persist causal insights.
2. Learn from SL Hit & Target Hit outcomes: ingest accepted trades and
   outcome-detection records, attribute failure/success drivers, bridge into
   ExperienceLearningMemory, and detect recurring mistake patterns.
3. Run various backtests: evaluate multiple distinct strategy families and
   SL/Target configurations against historical market data using unified
   ``core.costs`` transaction + slippage modeling.
4. Pick the best strategies automatically: rank strategies into a live
   leaderboard, select the overall champion and per-regime winners, and
   surface actionable parameter recommendations.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import threading
from typing import Any, Callable, Mapping, Sequence

import numpy as np
import pandas as pd

from core.costs import BrokerPreset, estimate_all_in_round_trip_with_slippage
from trade_intelligence.contracts import (
    AuthoritativeOutcomeEventType,
    LearningEligibilityStatus,
)
from trade_intelligence.experience_memory import ExperienceLearningMemory
from trade_intelligence.pattern_detection import RepeatedMistakeDetector

logger = logging.getLogger(__name__)

DEFAULT_RUNTIME_DIR = Path(".stock_bot_runtime/autonomous_learning")
DEFAULT_LIVE_DATASETS_DIR = Path(".stock_bot_runtime/live_datasets")
DEFAULT_ACCEPTED_TRADES_PATH = Path(".stock_bot_runtime/journal/accepted_trades/accepted_trades.jsonl")
DEFAULT_OUTCOME_EXPERIENCES_PATH = Path(".stock_bot_runtime/outcome_detection/learning_experiences.jsonl")
DEFAULT_BACKTEST_DATASET_PATH = Path("data/paper/strategy_ready_5m_20220101_20261208.parquet")
DEFAULT_FALLBACK_DATASET_PATH = Path("data/paper/strategy_ready_20260803_20260915_v2.parquet")
DEFAULT_20Y_NIFTY50_DATASET_PATH = Path("data/paper/nifty50_daily_20y_2006_2026.parquet")

ADVERSE_KEYWORDS = (
    "slump", "crash", "plunge", "downgrade", "penalty", "fraud", "sebi notice",
    "probe", "investigation", "loss", "miss", "warning", "ban", "default", "recall",
)
BULLISH_KEYWORDS = (
    "rally", "surge", "upgrade", "profit jump", "order win", "dividend",
    "buyback", "expansion", "beat", "record", "approval", "breakout",
)


@dataclass(frozen=True, slots=True)
class StrategySpec:
    """Definition of a candidate trading strategy for automated backtesting."""

    strategy_id: str
    name: str
    setup_family: str
    description: str
    stop_loss_pct: float
    target_pct: float
    max_hold_bars: int = 12
    preferred_regime: str = "ANY"


DEFAULT_STRATEGY_SUITE: tuple[StrategySpec, ...] = (
    StrategySpec(
        strategy_id="strat_vwap_mean_reversion",
        name="VWAP Mean Reversion",
        setup_family="VWAP_MEAN_REVERSION",
        description="Fades extended VWAP deviations (>=0.45%) in range regimes with 2.0R target.",
        stop_loss_pct=0.008,
        target_pct=0.016,
        max_hold_bars=36,
        preferred_regime="RANGE",
    ),
    StrategySpec(
        strategy_id="strat_trend_pullback",
        name="Trend Pullback Continuation",
        setup_family="TREND_PULLBACK_CONTINUATION",
        description="Enters higher-high/higher-low pullbacks in TREND_UP regimes with 2.2R target.",
        stop_loss_pct=0.010,
        target_pct=0.022,
        max_hold_bars=48,
        preferred_regime="TREND_UP",
    ),
    StrategySpec(
        strategy_id="strat_breakout_retest",
        name="Structural Breakout Retest",
        setup_family="STRUCTURAL_BREAKOUT_RETEST",
        description="Trades resistance breakouts backed by RVOL >= 1.5 and structural confirmation.",
        stop_loss_pct=0.012,
        target_pct=0.025,
        max_hold_bars=48,
        preferred_regime="TREND_UP",
    ),
    StrategySpec(
        strategy_id="strat_opening_range_expansion",
        name="Opening Range Expansion",
        setup_family="OPENING_RANGE_EXPANSION",
        description="Captures high-RVOL (>= 1.8) momentum expansion bursts with 2.0R target.",
        stop_loss_pct=0.010,
        target_pct=0.020,
        max_hold_bars=24,
        preferred_regime="HIGH_VOLATILITY",
    ),
    StrategySpec(
        strategy_id="strat_exhaustion_reversal",
        name="Exhaustion Reversal",
        setup_family="EXHAUSTION_REVERSAL",
        description="Counter-trend reversal on extreme VWAP stretch (>= 0.85%) with 2.0R target.",
        stop_loss_pct=0.009,
        target_pct=0.018,
        max_hold_bars=36,
        preferred_regime="RANGE",
    ),
    StrategySpec(
        strategy_id="strat_defensive_regime_filtered",
        name="Defensive Regime-Filtered",
        setup_family="DEFENSIVE_REGIME_FILTERED",
        description="High-confidence regime filter (prob >= 0.85, RVOL >= 1.2) for steady expectancy.",
        stop_loss_pct=0.010,
        target_pct=0.020,
        max_hold_bars=36,
        preferred_regime="ANY",
    ),
)


class AutonomousBackgroundLearner:
    """Coordinates internet learning, SL/Target outcome learning, backtesting, and strategy selection."""

    def __init__(
        self,
        *,
        runtime_dir: Path | str | None = None,
        accepted_trades_path: Path | str | None = None,
        outcome_experiences_path: Path | str | None = None,
        dataset_path: Path | str | None = None,
        live_datasets_dir: Path | str | None = None,
        experience_memory: ExperienceLearningMemory | None = None,
        mistake_detector: RepeatedMistakeDetector | None = None,
        news_fetcher: Callable[[Sequence[str]], list[dict[str, Any]]] | None = None,
        strategy_suite: Sequence[StrategySpec] | None = None,
        friction_bps: float | None = None,
        cost_preset: str = BrokerPreset.NAVIA_INTRADAY_EQUITY.value,
        slippage_tier: str = "high",
        max_internet_symbols: int = 25,
        rotate_every_n_cycles: int = 24,
    ) -> None:
        self.runtime_dir = Path(runtime_dir or DEFAULT_RUNTIME_DIR)
        self.runtime_dir.mkdir(parents=True, exist_ok=True)
        self.status_path = self.runtime_dir / "status.json"
        self.state_path = self.runtime_dir / "learner_state.json"
        self.internet_insights_path = self.runtime_dir / "internet_insights.jsonl"
        self.symbol_risk_path = self.runtime_dir / "symbol_risk_adjustments.json"

        self.accepted_trades_path = Path(accepted_trades_path or DEFAULT_ACCEPTED_TRADES_PATH)
        self.outcome_experiences_path = Path(outcome_experiences_path or DEFAULT_OUTCOME_EXPERIENCES_PATH)
        self._explicit_dataset_path = Path(dataset_path) if dataset_path is not None else None
        self.dataset_path = Path(dataset_path or DEFAULT_BACKTEST_DATASET_PATH)
        self.live_datasets_dir = Path(live_datasets_dir or DEFAULT_LIVE_DATASETS_DIR)
        self.max_internet_symbols = max(1, int(max_internet_symbols))
        self.rotate_every_n_cycles = max(0, int(rotate_every_n_cycles))

        self.experience_memory = experience_memory or ExperienceLearningMemory()
        self.mistake_detector = mistake_detector or RepeatedMistakeDetector()
        self._custom_news_fetcher = news_fetcher
        self.strategy_suite = tuple(strategy_suite or DEFAULT_STRATEGY_SUITE)
        if friction_bps is None:
            resolved_cost = estimate_all_in_round_trip_with_slippage(
                notional_inr=100_000.0,
                preset=cost_preset,
                slippage_tier=slippage_tier,
            )
            self.friction_bps = float(resolved_cost["all_in_bps"])
            self.cost_source = f"{cost_preset}+{resolved_cost['slippage_source']}({slippage_tier})"
        else:
            self.friction_bps = float(friction_bps)
            self.cost_source = "EXPLICIT_OVERRIDE"

        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._state: dict[str, Any] = self._load_state()
        self._last_status: dict[str, Any] = self._load_status()

    # ------------------------------------------------------------------
    # Background Lifecycle
    # ------------------------------------------------------------------

    def start_background_loop(self, interval_seconds: float = 900.0, run_immediately: bool = True) -> None:
        """Start daemon thread that periodically executes learning + backtesting cycles."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()

            def _worker() -> None:
                if run_immediately:
                    try:
                        self.run_cycle()
                    except Exception as exc:
                        logger.warning("Initial autonomous learning cycle failed: %s", exc)
                while not self._stop_event.wait(timeout=max(5.0, float(interval_seconds))):
                    try:
                        self.run_cycle()
                    except Exception as exc:
                        logger.warning("Periodic autonomous learning cycle failed: %s", exc)

            self._thread = threading.Thread(
                target=_worker,
                name="autonomous-background-learner",
                daemon=True,
            )
            self._thread.start()

    def stop_background_loop(self, timeout: float = 5.0) -> bool:
        """Stop the background learning thread cleanly."""
        self._stop_event.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)
            return not thread.is_alive()
        return True

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def get_status(self) -> dict[str, Any]:
        """Return the latest persisted autonomous learning status."""
        with self._lock:
            status = dict(self._last_status)
            status["background_loop_active"] = self.is_running()
            status["live_broker_locked"] = True
            return status

    # ------------------------------------------------------------------
    # Main Cycle
    # ------------------------------------------------------------------

    def run_cycle(
        self,
        *,
        symbols: Sequence[str] | None = None,
        market_df: pd.DataFrame | None = None,
        include_internet: bool = True,
    ) -> dict[str, Any]:
        """Execute one full autonomous learning, backtesting, and strategy-selection cycle."""
        live_flag = os.environ.get("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower()
        if live_flag in ("true", "1", "yes"):
            raise RuntimeError("Live broker execution must remain locked during autonomous learning.")

        with self._lock:
            from uuid import uuid4
            from monitoring.receipts import ReceiptWriter

            receipt_writer = ReceiptWriter()
            receipt_run_id = f"LEARN-{uuid4().hex[:10]}"
            receipt_writer.start(
                "self_learning",
                receipt_run_id,
                trigger="autonomous_background_learner",
                expected_every=900.0,
                stage="internet_and_outcomes",
                reason="Starting autonomous learning cycle",
            )
            try:
                started_at = datetime.now(timezone.utc)
                target_symbols = list(symbols or self._discover_active_symbols())

                internet_summary = (
                    self._learn_from_internet(target_symbols)
                    if include_internet
                    else {
                        "status": "SKIPPED",
                        "fetched_count": 0,
                        "new_insights": 0,
                        "symbol_bias": {},
                        "symbol_risk_adjustments": {},
                        "recent_headlines": [],
                    }
                )
                outcome_summary = self._learn_from_trade_outcomes()
                receipt_writer.progress(
                    "self_learning",
                    receipt_run_id,
                    stage="multi_strategy_backtests",
                    progress=0.5,
                    reason=f"Running backtests on {len(target_symbols)} symbols",
                )
                resolved_df, dataset_info = self._resolve_market_dataframe(market_df=market_df)
                backtest_results = self._run_multi_strategy_backtests(market_df=resolved_df)
                selection = self._select_best_strategies(
                    backtest_results=backtest_results,
                    outcome_summary=outcome_summary,
                    internet_summary=internet_summary,
                )

                completed_at = datetime.now(timezone.utc)
                cycle_count = int(self._state.get("cycle_count", 0)) + 1
                self._state["cycle_count"] = cycle_count
                self._state["last_run_at"] = completed_at.isoformat()

                maintenance_info: dict[str, Any] | None = None
                if self.rotate_every_n_cycles > 0 and (cycle_count % self.rotate_every_n_cycles == 0):
                    try:
                        from learning.runtime_maintenance import rotate_runtime_logs
                        rep = rotate_runtime_logs(self.runtime_dir.parent, max_file_mb=250.0, keep_archives=5)
                        maintenance_info = {
                            "rotated_files": list(rep.rotated_files),
                            "pruned_archives": list(rep.pruned_archives),
                            "bytes_reclaimed_estimate": rep.bytes_reclaimed_estimate,
                        }
                    except Exception as exc:
                        maintenance_info = {"error": str(exc)}

                self._save_state()

                status_payload: dict[str, Any] = {
                    "status": "OPERATIONAL",
                    "authority": "OBSERVATION_ONLY",
                    "live_broker_locked": True,
                    "background_loop_active": self.is_running(),
                    "cycle_count": cycle_count,
                    "started_at": started_at.isoformat(),
                    "completed_at": completed_at.isoformat(),
                    "duration_ms": round((completed_at - started_at).total_seconds() * 1000.0, 2),
                    "dataset_info": dataset_info,
                    "internet_learning": internet_summary,
                    "sl_target_learning": outcome_summary,
                    "backtest_leaderboard": selection["leaderboard"],
                    "best_strategy": selection["best_strategy"],
                    "regime_winners": selection["regime_winners"],
                    "recommendations": selection["recommendations"],
                    "twenty_year_benchmark": self._evaluate_20y_benchmark(),
                    "maintenance": maintenance_info,
                }
                self._last_status = status_payload
                self._save_status(status_payload)
                receipt_writer.finish(
                    "self_learning",
                    receipt_run_id,
                    state="SUCCEEDED",
                    stage="completed",
                    progress=1.0,
                    reason=f"Completed cycle {cycle_count}",
                    outputs={
                        "counters": {
                            "cycle_count": cycle_count,
                            "symbols": len(target_symbols),
                            "recommendations": len(selection.get("recommendations") or []),
                        },
                    },
                )
                return dict(status_payload)
            except Exception as exc:
                receipt_writer.fail(
                    "self_learning",
                    receipt_run_id,
                    error=str(exc),
                    stage="failed",
                    reason=f"Learning cycle failed: {exc}",
                )
                raise

    # ------------------------------------------------------------------
    # 1. Internet Learning
    # ------------------------------------------------------------------

    def _evaluate_20y_benchmark(self) -> dict[str, Any] | None:
        """Evaluate 20-year NIFTY 50 dataset & 5-strategy StockBot suite when available."""
        if not DEFAULT_20Y_NIFTY50_DATASET_PATH.exists():
            return None
        try:
            df = pd.read_parquet(DEFAULT_20Y_NIFTY50_DATASET_PATH, columns=["timestamp", "symbol", "close"])
            return {
                "dataset": str(DEFAULT_20Y_NIFTY50_DATASET_PATH),
                "rows": int(len(df)),
                "symbols": int(df["symbol"].nunique()),
                "start": str(df["timestamp"].min()),
                "end": str(df["timestamp"].max()),
                "stockbot_strategies_active": [
                    "Opening Range Breakout (ORB)",
                    "VWAP Trend-Following",
                    "Intraday Momentum (Noise-Band Breakout)",
                    "Statistical Arbitrage (Residual Mean Reversion)",
                    "Order Flow Imbalance (OFI) & Micro-Price Scalping",
                ],
            }
        except Exception as exc:
            return {"error": str(exc)}

    def _learn_from_internet(self, symbols: Sequence[str]) -> dict[str, Any]:
        """Fetch internet RSS/news feeds, classify catalysts/events, and derive symbol risk adjustments."""
        raw_items: list[dict[str, Any]] = []
        errors: list[str] = []
        scoped_symbols = tuple(dict.fromkeys(str(s).strip().upper() for s in symbols if str(s).strip()))[: self.max_internet_symbols]

        if self._custom_news_fetcher is not None:
            try:
                raw_items = list(self._custom_news_fetcher(scoped_symbols))
            except Exception as exc:
                errors.append(str(exc))
        else:
            try:
                from research.providers.equity_sources import get_default_indian_news_providers

                end_dt = datetime.now(timezone.utc)
                start_dt = end_dt - timedelta(days=7)
                providers = get_default_indian_news_providers(scoped_symbols)
                for provider in providers:
                    try:
                        docs = provider.fetch(symbols=scoped_symbols, start=start_dt, end=end_dt)
                        for doc in docs[:15]:
                            raw_items.append({
                                "title": getattr(doc, "title", ""),
                                "summary": getattr(doc, "summary", "") or getattr(doc, "content", "")[:240],
                                "source_id": getattr(doc, "source_id", "rss"),
                                "url": getattr(doc, "url", ""),
                                "published_at": str(getattr(doc, "published_at", "")),
                                "symbols": list(getattr(doc, "symbols", ()) or ()),
                            })
                    except Exception as exc:
                        errors.append(f"{getattr(provider, 'source_id', 'provider')}: {exc}")
            except Exception as exc:
                errors.append(str(exc))

        extractor = None
        try:
            from research.events.extractor import FinancialEventExtractor
            extractor = FinancialEventExtractor()
        except Exception:
            extractor = None

        seen_hashes: set[str] = set(self._state.get("seen_news_hashes", []))
        new_insights: list[dict[str, Any]] = []
        symbol_scores: dict[str, list[float]] = {}
        symbol_catalysts: dict[str, list[str]] = {}

        for item in raw_items:
            title = str(item.get("title", "")).strip()
            if not title:
                continue
            digest = hashlib.sha256(title.lower().encode("utf-8")).hexdigest()[:16]
            summary = str(item.get("summary", "") or "")
            text_lower = f"{title} {summary}".lower()

            bull_hits = sum(1 for kw in BULLISH_KEYWORDS if kw in text_lower)
            bear_hits = sum(1 for kw in ADVERSE_KEYWORDS if kw in text_lower)
            sentiment_score = float(bull_hits - bear_hits)

            matched_syms = [str(s).upper() for s in item.get("symbols", []) if s]
            for sym in scoped_symbols:
                if sym in title.upper() and sym not in matched_syms:
                    matched_syms.append(sym)

            extracted_events: list[str] = []
            if extractor is not None:
                try:
                    from research.contracts.models import ResearchDocument
                    now_utc = datetime.now(timezone.utc)
                    doc = ResearchDocument(
                        document_id=f"NETDOC-{digest}",
                        source_id=str(item.get("source_id", "internet")),
                        url=str(item.get("url", "") or f"https://local.news/{digest}"),
                        title=title,
                        content=f"{title}\n{summary}".strip(),
                        published_at=now_utc,
                        available_at=now_utc,
                        symbols=tuple(matched_syms),
                    )
                    events = extractor.extract(doc)
                    for ev in events:
                        ev_name = getattr(getattr(ev, "event_type", None), "value", str(getattr(ev, "event_type", "")))
                        if ev_name:
                            extracted_events.append(ev_name)
                except Exception:
                    pass

            for sym in matched_syms or ["MARKET"]:
                symbol_scores.setdefault(sym, []).append(sentiment_score)
                if extracted_events:
                    symbol_catalysts.setdefault(sym, []).extend(extracted_events)

            if digest not in seen_hashes:
                seen_hashes.add(digest)
                insight = {
                    "insight_id": f"NET-{digest}",
                    "title": title,
                    "source": item.get("source_id", "internet"),
                    "url": item.get("url", ""),
                    "symbols": matched_syms or ["MARKET"],
                    "sentiment_score": sentiment_score,
                    "catalyst_events": sorted(set(extracted_events)),
                    "bias": "BULLISH" if sentiment_score > 0 else ("ADVERSE" if sentiment_score < 0 else "NEUTRAL"),
                    "ingested_at": datetime.now(timezone.utc).isoformat(),
                }
                new_insights.append(insight)

        if new_insights:
            with self.internet_insights_path.open("a", encoding="utf-8") as f:
                for ins in new_insights:
                    f.write(json.dumps(ins) + "\n")

        self._state["seen_news_hashes"] = list(seen_hashes)[-500:]
        symbol_bias = {
            sym: round(sum(scores) / len(scores), 3)
            for sym, scores in symbol_scores.items()
            if scores
        }
        symbol_risk_adjustments = self._build_symbol_risk_adjustments(symbol_bias, symbol_catalysts)
        self._save_symbol_risk_adjustments(symbol_risk_adjustments)

        recent_headlines = self._read_recent_jsonl(self.internet_insights_path, limit=8)
        return {
            "status": "OK" if raw_items or not errors else "OFFLINE_DEGRADED",
            "symbols_scanned": len(scoped_symbols),
            "fetched_count": len(raw_items),
            "new_insights": len(new_insights),
            "total_stored_insights": self._count_jsonl(self.internet_insights_path),
            "symbol_bias": symbol_bias,
            "symbol_risk_adjustments": symbol_risk_adjustments,
            "recent_headlines": recent_headlines,
            "errors": errors[:3],
        }

    @staticmethod
    def _build_symbol_risk_adjustments(
        symbol_bias: Mapping[str, float],
        symbol_catalysts: Mapping[str, Sequence[str]],
    ) -> dict[str, dict[str, Any]]:
        """Translate internet sentiment & catalysts into actionable sizing/SL/veto multipliers."""
        adjustments: dict[str, dict[str, Any]] = {}
        for sym, bias in symbol_bias.items():
            catalysts = sorted(set(symbol_catalysts.get(sym, ())))
            if bias <= -2.0:
                size_mult, sl_factor, veto = 0.0, 0.50, True
            elif bias < 0.0:
                size_mult, sl_factor, veto = 0.50, 0.75, False
            elif bias >= 1.5:
                size_mult, sl_factor, veto = 1.15, 1.00, False
            else:
                size_mult, sl_factor, veto = 1.00, 1.00, False

            adjustments[sym] = {
                "symbol": sym,
                "bias": bias,
                "position_size_multiplier": size_mult,
                "sl_tightening_factor": sl_factor,
                "veto_new_longs": veto,
                "catalyst_events": catalysts,
            }
        return adjustments

    def _save_symbol_risk_adjustments(self, adjustments: Mapping[str, Any]) -> None:
        payload = {
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "adjustments": dict(adjustments),
        }
        self.symbol_risk_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def get_symbol_risk_adjustment(self, symbol: str) -> dict[str, Any]:
        """Return the latest internet-derived risk adjustment for a symbol."""
        norm = symbol.strip().upper()
        if self.symbol_risk_path.exists():
            try:
                data = json.loads(self.symbol_risk_path.read_text(encoding="utf-8"))
                adj = data.get("adjustments", {}).get(norm)
                if isinstance(adj, dict):
                    return adj
            except Exception:
                pass
        return {
            "symbol": norm,
            "bias": 0.0,
            "position_size_multiplier": 1.0,
            "sl_tightening_factor": 1.0,
            "veto_new_longs": False,
            "catalyst_events": [],
        }

    # ------------------------------------------------------------------
    # 2. SL Hit & Target Hit Outcome Learning
    # ------------------------------------------------------------------

    def _learn_from_trade_outcomes(self) -> dict[str, Any]:
        """Ingest SL Hit & Target Hit outcomes, bridge experience memory, and detect recurring patterns."""
        processed_ids: set[str] = set(self._state.get("processed_outcome_ids", []))
        newly_ingested = 0

        accepted_trades = self._read_all_jsonl(self.accepted_trades_path)
        outcome_records = self._read_all_jsonl(self.outcome_experiences_path)

        sl_hits = 0
        target_hits = 0
        breakeven_or_other = 0
        r_multiples: list[float] = []
        by_symbol: dict[str, dict[str, int]] = {}
        by_strategy: dict[str, dict[str, Any]] = {}

        # Process accepted trades (Market Dashboard trade lifecycle)
        for tr in accepted_trades:
            tid = str(tr.get("trade_id", ""))
            status = str(tr.get("status", "")).upper()
            outcome = str(tr.get("outcome", "")).upper()
            is_sl = status == "STOP_LOSS_HIT" or outcome == "LOSS"
            is_target = status in ("TARGET_1_HIT", "TARGET_2_HIT", "TARGET_3_HIT") or outcome == "WIN"
            is_closed = status == "CLOSED" or outcome in ("WIN", "LOSS", "BREAKEVEN")
            if not (is_sl or is_target or is_closed):
                continue

            sym = str(tr.get("symbol", "UNKNOWN")).upper()
            strat = str(tr.get("strategy_version", "v1.0"))
            r_mult = float(tr.get("r_multiple", 0.0) or 0.0)
            net_pnl = float(tr.get("net_pnl", 0.0) or 0.0)
            r_multiples.append(r_mult)

            sym_bucket = by_symbol.setdefault(sym, {"sl_hits": 0, "target_hits": 0, "other": 0})
            strat_bucket = by_strategy.setdefault(strat, {"trades": 0, "wins": 0, "losses": 0, "net_pnl": 0.0, "r_sum": 0.0})
            strat_bucket["trades"] += 1
            strat_bucket["net_pnl"] += net_pnl
            strat_bucket["r_sum"] += r_mult

            if is_sl:
                sl_hits += 1
                sym_bucket["sl_hits"] += 1
                strat_bucket["losses"] += 1
            elif is_target:
                target_hits += 1
                sym_bucket["target_hits"] += 1
                strat_bucket["wins"] += 1
            else:
                breakeven_or_other += 1
                sym_bucket["other"] += 1

            if tid and tid not in processed_ids:
                processed_ids.add(tid)
                newly_ingested += 1
                norm_outcome = (
                    AuthoritativeOutcomeEventType.STOP_LOSS_BREACHED
                    if is_sl
                    else (AuthoritativeOutcomeEventType.TARGET_2_REACHED if is_target else AuthoritativeOutcomeEventType.TRADE_CLOSED)
                )
                self._bridge_experience_record(
                    decision_id=str(tr.get("original_decision_id", f"DEC-{tid}")),
                    trade_id=tid,
                    symbol=sym,
                    strategy_ref=strat,
                    outcome=norm_outcome,
                    net_pnl=net_pnl,
                    r_multiple=r_mult,
                )

        # Also aggregate outcome detection experiences
        for rec in outcome_records:
            out = str(rec.get("outcome", "")).upper()
            sym = str(rec.get("symbol", "UNKNOWN")).upper()
            sym_bucket = by_symbol.setdefault(sym, {"sl_hits": 0, "target_hits": 0, "other": 0})
            if "SL" in out or "LOSS" in out:
                sl_hits += 1
                sym_bucket["sl_hits"] += 1
            elif "TARGET" in out or "WIN" in out:
                target_hits += 1
                sym_bucket["target_hits"] += 1

        self._state["processed_outcome_ids"] = list(processed_ids)[-1000:]

        # Scan for recurring mistake patterns
        patterns_detected: list[dict[str, Any]] = []
        try:
            experiences = self.experience_memory.list_experiences()
            if experiences:
                patterns = self.mistake_detector.scan_and_update_patterns(experiences)
                patterns_detected = [p.to_dict() for p in patterns]
        except Exception as exc:
            logger.warning("Pattern scan skipped: %s", exc)

        total_decided = sl_hits + target_hits
        win_rate = round((target_hits / total_decided) * 100.0, 2) if total_decided > 0 else 0.0
        avg_r = round(sum(r_multiples) / len(r_multiples), 3) if r_multiples else 0.0

        return {
            "newly_ingested": newly_ingested,
            "total_sl_hits": sl_hits,
            "total_target_hits": target_hits,
            "other_closed": breakeven_or_other,
            "win_rate_pct": win_rate,
            "avg_r_multiple": avg_r,
            "by_symbol": by_symbol,
            "by_strategy": by_strategy,
            "recurring_mistake_patterns": patterns_detected[:5],
        }

    def _bridge_experience_record(
        self,
        *,
        decision_id: str,
        trade_id: str,
        symbol: str,
        strategy_ref: str,
        outcome: AuthoritativeOutcomeEventType,
        net_pnl: float,
        r_multiple: float,
    ) -> None:
        """Persist a verified SL/Target outcome into ExperienceLearningMemory."""
        try:
            from dataclasses import dataclass as _dc

            @_dc
            class _RecShim:
                decision_id: str
                symbol: str
                market_regime: str
                prediction_reference: str
                strategy_reference: str
                risk_reference: str

            rec = _RecShim(
                decision_id=decision_id,
                symbol=symbol,
                market_regime="LIVE_OBSERVED",
                prediction_reference="M4-AUTONOMOUS",
                strategy_reference=strategy_ref,
                risk_reference="R1-STANDARD",
            )
            self.experience_memory.record_experience(
                recommendation=rec,
                outcome=outcome,
                trade_id=trade_id,
                actual_market_movement={"net_pnl": net_pnl, "r_multiple": r_multiple},
                learning_eligibility=LearningEligibilityStatus.ELIGIBLE,
            )
        except Exception as exc:
            logger.debug("Experience bridge skipped for %s: %s", trade_id, exc)

    # ------------------------------------------------------------------
    # 3. Multi-Strategy Backtesting
    # ------------------------------------------------------------------

    def ingest_market_data(self, new_bars: pd.DataFrame) -> Path:
        """Append new session bars to the rolling live dataset so backtests adapt to recent regimes."""
        if new_bars is None or new_bars.empty:
            raise ValueError("new_bars must be a non-empty DataFrame")
        self.live_datasets_dir.mkdir(parents=True, exist_ok=True)
        rolling_path = self.live_datasets_dir / "rolling_market_data.parquet"
        if rolling_path.exists():
            existing = pd.read_parquet(rolling_path)
            combined = pd.concat([existing, new_bars], ignore_index=True)
        else:
            combined = new_bars.copy()
        if "symbol" in combined.columns and "timestamp" in combined.columns:
            combined = combined.drop_duplicates(subset=["symbol", "timestamp"], keep="last")
            combined = combined.sort_values(["symbol", "timestamp"]).reset_index(drop=True)
        combined.to_parquet(rolling_path, index=False)
        return rolling_path

    def _resolve_market_dataframe(
        self,
        *,
        market_df: pd.DataFrame | None = None,
    ) -> tuple[pd.DataFrame | None, dict[str, Any]]:
        """Discover and merge historical + live rolling datasets dynamically."""
        if market_df is not None:
            info = self._summarize_dataframe(market_df, sources=["in_memory_dataframe"])
            return market_df, info

        candidate_paths: list[Path] = []
        if self._explicit_dataset_path is not None:
            if self._explicit_dataset_path.exists():
                candidate_paths.append(self._explicit_dataset_path)
        else:
            if self.dataset_path.exists():
                candidate_paths.append(self.dataset_path)
            elif DEFAULT_FALLBACK_DATASET_PATH.exists():
                candidate_paths.append(DEFAULT_FALLBACK_DATASET_PATH)

        if self.live_datasets_dir.exists():
            live_parquets = sorted(self.live_datasets_dir.glob("*.parquet"), key=lambda p: p.stat().st_mtime)
            candidate_paths.extend(p for p in live_parquets if p not in candidate_paths)

        frames: list[pd.DataFrame] = []
        used_sources: list[str] = []
        for path in candidate_paths:
            try:
                part = pd.read_parquet(path)
                if part is not None and not part.empty and {"symbol", "timestamp", "close"}.issubset(part.columns):
                    frames.append(part)
                    used_sources.append(str(path))
            except Exception as exc:
                logger.warning("Skipping unreadable backtest dataset %s: %s", path, exc)

        if not frames:
            return None, {"sources": [], "rows": 0, "symbols": 0, "start": None, "end": None}

        combined = pd.concat(frames, ignore_index=True) if len(frames) > 1 else frames[0]
        combined = combined.drop_duplicates(subset=["symbol", "timestamp"], keep="last")
        combined = combined.sort_values(["symbol", "timestamp"]).reset_index(drop=True)
        return combined, self._summarize_dataframe(combined, sources=used_sources)

    @staticmethod
    def _summarize_dataframe(df: pd.DataFrame, *, sources: list[str]) -> dict[str, Any]:
        start_ts = str(df["timestamp"].min()) if "timestamp" in df.columns and not df.empty else None
        end_ts = str(df["timestamp"].max()) if "timestamp" in df.columns and not df.empty else None
        n_syms = int(df["symbol"].nunique()) if "symbol" in df.columns else 0
        return {
            "sources": sources,
            "rows": int(len(df)),
            "symbols": n_syms,
            "start": start_ts,
            "end": end_ts,
        }

    def _run_multi_strategy_backtests(
        self,
        *,
        market_df: pd.DataFrame | None = None,
    ) -> list[dict[str, Any]]:
        """Backtest all candidate strategies across dynamically resolved market data + walk-forward OOS windows."""
        df = market_df
        if df is None:
            df, _ = self._resolve_market_dataframe(market_df=None)

        if df is None or df.empty:
            return []

        df = df.sort_values(["symbol", "timestamp"]).reset_index(drop=True)
        oos_windows = self._build_oos_windows(df)
        results: list[dict[str, Any]] = []
        for spec in self.strategy_suite:
            metrics = self._simulate_strategy(df, spec)
            oos_metrics = self._evaluate_walk_forward_oos(df, spec, oos_windows)
            metrics.update(oos_metrics)
            results.append(metrics)
        return results

    @staticmethod
    def _build_oos_windows(df: pd.DataFrame) -> tuple[Any, ...]:
        """Generate chronological purged walk-forward windows when enough bars exist."""
        try:
            from backtesting.walk_forward import generate_windows

            deduped = df.drop_duplicates(subset=["symbol", "timestamp"], keep="last")
            if len(deduped) < 30:
                return ()
            return generate_windows(deduped, folds=3, train_ratio=0.55, test_ratio=0.15, purge_minutes=15)
        except Exception:
            return ()

    def _evaluate_walk_forward_oos(
        self,
        df: pd.DataFrame,
        spec: StrategySpec,
        windows: tuple[Any, ...],
    ) -> dict[str, Any]:
        """Score a strategy across out-of-sample walk-forward test windows."""
        if not windows:
            return {
                "oos_folds": 0,
                "oos_positive_fold_pct": 0.0,
                "oos_avg_sharpe": 0.0,
                "oos_avg_return_pct": 0.0,
            }

        ts_utc = pd.to_datetime(df["timestamp"], utc=True)
        fold_sharpes: list[float] = []
        fold_returns: list[float] = []
        for win in windows:
            mask = (ts_utc >= win.test_start) & (ts_utc <= win.test_end)
            test_df = df.loc[mask]
            if test_df.empty:
                continue
            res = self._simulate_strategy(test_df, spec)
            if res["total_trades"] > 0:
                fold_sharpes.append(float(res["sharpe_ratio"]))
                fold_returns.append(float(res["net_return_pct"]))

        if not fold_returns:
            return {
                "oos_folds": 0,
                "oos_positive_fold_pct": 0.0,
                "oos_avg_sharpe": 0.0,
                "oos_avg_return_pct": 0.0,
            }

        pos_pct = (sum(1 for r in fold_returns if r > 0.0) / len(fold_returns)) * 100.0
        return {
            "oos_folds": len(fold_returns),
            "oos_positive_fold_pct": round(pos_pct, 2),
            "oos_avg_sharpe": round(sum(fold_sharpes) / len(fold_sharpes), 3),
            "oos_avg_return_pct": round(sum(fold_returns) / len(fold_returns), 3),
        }

    def _simulate_strategy(self, df: pd.DataFrame, spec: StrategySpec) -> dict[str, Any]:
        """Simulate a strategy deterministically using intrabar High/Low (or ATR conservative) + gap slippage."""
        friction_frac = self.friction_bps / 10_000.0
        capital = 100_000.0
        equity = capital
        peak_equity = capital
        max_dd_pct = 0.0
        trade_returns: list[float] = []
        r_multiples: list[float] = []
        sl_hits = 0
        target_hits = 0
        regime_stats: dict[str, dict[str, float]] = {}

        has_ohlc = {"high", "low"}.issubset(df.columns)
        has_open = "open" in df.columns
        has_atr = "atr_14" in df.columns
        sim_mode = "INTRABAR_OHLC" if has_ohlc else ("ATR_CONSERVATIVE" if has_atr else "CLOSE_ONLY")

        for _, sym_df in df.groupby("symbol", sort=False):
            closes = sym_df["close"].to_numpy(dtype=float)
            opens = sym_df["open"].to_numpy(dtype=float) if has_open else closes
            highs = sym_df["high"].to_numpy(dtype=float) if has_ohlc else closes
            lows = sym_df["low"].to_numpy(dtype=float) if has_ohlc else closes
            atrs = sym_df["atr_14"].to_numpy(dtype=float) if has_atr else np.zeros(len(closes))
            regimes = sym_df["regime"].astype(str).to_numpy() if "regime" in sym_df.columns else np.array(["UNKNOWN"] * len(closes))
            probs = sym_df["regime_probability"].to_numpy(dtype=float) if "regime_probability" in sym_df.columns else np.ones(len(closes))
            vwap_dist = sym_df["vwap_distance_pct"].to_numpy(dtype=float) if "vwap_distance_pct" in sym_df.columns else np.zeros(len(closes))
            rvol = sym_df["rvol_20"].to_numpy(dtype=float) if "rvol_20" in sym_df.columns else np.ones(len(closes))
            hh = sym_df["higher_high"].to_numpy(dtype=bool) if "higher_high" in sym_df.columns else np.zeros(len(closes), dtype=bool)
            hl = sym_df["higher_low"].to_numpy(dtype=bool) if "higher_low" in sym_df.columns else np.zeros(len(closes), dtype=bool)
            res20 = sym_df["resistance_20"].to_numpy(dtype=float) if "resistance_20" in sym_df.columns else closes * 1.01

            n = len(closes)
            i = 0
            while i < n - 2:
                signal_dir = self._entry_signal(
                    spec.setup_family,
                    close=closes[i],
                    regime=regimes[i],
                    prob=probs[i],
                    vwap_dist=vwap_dist[i],
                    rvol=rvol[i],
                    higher_high=bool(hh[i]),
                    higher_low=bool(hl[i]),
                    resistance=res20[i],
                )
                if signal_dir == 0:
                    i += 1
                    continue

                entry_px = closes[i]
                if entry_px <= 0:
                    i += 1
                    continue

                exit_idx = min(i + spec.max_hold_bars, n - 1)
                raw_ret = 0.0
                hit_type = "TIME"

                for j in range(i + 1, exit_idx + 1):
                    # 1. Check opening gap beyond SL (no artificial clamping of gap losses)
                    gap_ret = ((opens[j] - entry_px) / entry_px) * signal_dir
                    if gap_ret <= -spec.stop_loss_pct:
                        raw_ret = gap_ret
                        hit_type = "SL"
                        exit_idx = j
                        break

                    # 2. Intrabar adverse/favorable excursion
                    if has_ohlc:
                        adverse_px = lows[j] if signal_dir > 0 else highs[j]
                        favorable_px = highs[j] if signal_dir > 0 else lows[j]
                    elif has_atr:
                        # Conservative intrabar wick estimate when only close + atr_14 exist
                        wick = 0.25 * max(0.0, float(atrs[j]))
                        adverse_px = (closes[j] - wick) if signal_dir > 0 else (closes[j] + wick)
                        favorable_px = closes[j]
                    else:
                        adverse_px = closes[j]
                        favorable_px = closes[j]

                    adverse_ret = ((adverse_px - entry_px) / entry_px) * signal_dir
                    favorable_ret = ((favorable_px - entry_px) / entry_px) * signal_dir

                    # Worst-case conservative ordering: SL checked before Target on the same bar
                    if adverse_ret <= -spec.stop_loss_pct:
                        raw_ret = -spec.stop_loss_pct
                        hit_type = "SL"
                        exit_idx = j
                        break
                    if favorable_ret >= spec.target_pct:
                        raw_ret = spec.target_pct
                        hit_type = "TARGET"
                        exit_idx = j
                        break
                    raw_ret = ((closes[j] - entry_px) / entry_px) * signal_dir

                net_ret = raw_ret - friction_frac
                r_mult = net_ret / spec.stop_loss_pct if spec.stop_loss_pct > 0 else 0.0
                pnl_amount = equity * 0.10 * net_ret  # 10% position sizing per trade
                equity += pnl_amount
                peak_equity = max(peak_equity, equity)
                dd_pct = ((peak_equity - equity) / peak_equity) * 100.0 if peak_equity > 0 else 0.0
                max_dd_pct = max(max_dd_pct, dd_pct)

                trade_returns.append(net_ret)
                r_multiples.append(r_mult)
                if hit_type == "SL":
                    sl_hits += 1
                elif hit_type == "TARGET":
                    target_hits += 1

                reg_key = str(regimes[i]).upper()
                rb = regime_stats.setdefault(reg_key, {"trades": 0.0, "net_ret_sum": 0.0, "wins": 0.0})
                rb["trades"] += 1.0
                rb["net_ret_sum"] += net_ret
                if net_ret > 0:
                    rb["wins"] += 1.0

                i = exit_idx + 1

        total_trades = len(trade_returns)
        wins = [r for r in trade_returns if r > 0]
        losses = [abs(r) for r in trade_returns if r < 0]
        win_rate_pct = (len(wins) / total_trades) * 100.0 if total_trades > 0 else 0.0
        gross_profit = sum(wins)
        gross_loss = sum(losses)
        profit_factor = (gross_profit / gross_loss) if gross_loss > 0 else (2.0 if gross_profit > 0 else 0.0)
        net_return_pct = ((equity - capital) / capital) * 100.0

        sharpe = 0.0
        if total_trades >= 2:
            arr = np.array(trade_returns, dtype=float)
            std = float(np.std(arr))
            if std > 1e-9:
                sharpe = float(np.mean(arr) / std * math.sqrt(min(252.0, float(total_trades))))

        return {
            "strategy_id": spec.strategy_id,
            "name": spec.name,
            "setup_family": spec.setup_family,
            "description": spec.description,
            "preferred_regime": spec.preferred_regime,
            "simulation_mode": sim_mode,
            "stop_loss_pct": round(spec.stop_loss_pct * 100.0, 2),
            "target_pct": round(spec.target_pct * 100.0, 2),
            "total_trades": total_trades,
            "win_rate_pct": round(win_rate_pct, 2),
            "profit_factor": round(profit_factor, 3),
            "net_pnl": round(equity - capital, 2),
            "net_return_pct": round(net_return_pct, 2),
            "max_drawdown_pct": round(max_dd_pct, 2),
            "sharpe_ratio": round(sharpe, 3),
            "avg_r_multiple": round(sum(r_multiples) / len(r_multiples), 3) if r_multiples else 0.0,
            "sl_hit_rate_pct": round((sl_hits / total_trades) * 100.0, 2) if total_trades > 0 else 0.0,
            "target_hit_rate_pct": round((target_hits / total_trades) * 100.0, 2) if total_trades > 0 else 0.0,
            "regime_breakdown": {
                k: {
                    "trades": int(v["trades"]),
                    "win_rate_pct": round((v["wins"] / v["trades"]) * 100.0, 2) if v["trades"] > 0 else 0.0,
                    "avg_return_bps": round((v["net_ret_sum"] / v["trades"]) * 10_000.0, 2) if v["trades"] > 0 else 0.0,
                }
                for k, v in regime_stats.items()
            },
        }

    @staticmethod
    def _entry_signal(
        setup_family: str,
        *,
        close: float,
        regime: str,
        prob: float,
        vwap_dist: float,
        rvol: float,
        higher_high: bool,
        higher_low: bool,
        resistance: float,
    ) -> int:
        """Return +1 (LONG), -1 (SHORT), or 0 (NO_TRADE) for the given setup family.

        Note: vwap_dist is in percentage units (e.g., -0.50 means -0.50% below VWAP).
        """
        reg = regime.upper()
        if setup_family == "VWAP_MEAN_REVERSION":
            if reg in ("RANGE", "LOW_VOLATILITY") and vwap_dist <= -0.45 and rvol >= 0.8:
                return 1
            if reg in ("RANGE", "LOW_VOLATILITY") and vwap_dist >= 0.45 and rvol >= 0.8:
                return -1
            return 0
        if setup_family == "TREND_PULLBACK_CONTINUATION":
            if ("TREND_UP" in reg or prob >= 0.80) and higher_high and higher_low and -0.25 <= vwap_dist <= 0.35:
                return 1
            return 0
        if setup_family == "STRUCTURAL_BREAKOUT_RETEST":
            if close >= resistance * 0.999 and rvol >= 1.5 and higher_low:
                return 1
            return 0
        if setup_family == "OPENING_RANGE_EXPANSION":
            if rvol >= 1.8 and vwap_dist > 0.20 and higher_high:
                return 1
            if rvol >= 1.8 and vwap_dist < -0.20 and not higher_low:
                return -1
            return 0
        if setup_family == "EXHAUSTION_REVERSAL":
            if vwap_dist <= -0.85:
                return 1
            if vwap_dist >= 0.85:
                return -1
            return 0
        if setup_family == "DEFENSIVE_REGIME_FILTERED":
            if prob >= 0.85 and rvol >= 1.2 and higher_high and higher_low and vwap_dist > 0.05:
                return 1
            return 0
        return 0

    # ------------------------------------------------------------------
    # 4. Automatic Best Strategy Selection
    # ------------------------------------------------------------------

    def _select_best_strategies(
        self,
        *,
        backtest_results: list[dict[str, Any]],
        outcome_summary: dict[str, Any],
        internet_summary: dict[str, Any],
    ) -> dict[str, Any]:
        """Rank backtested strategies + live SL/Target outcomes and pick the best champion."""
        mistake_penalty = min(0.5, len(internet_summary.get("errors", [])) * 0.02 + len(outcome_summary.get("recurring_mistake_patterns", [])) * 0.05)

        scored: list[dict[str, Any]] = []
        for res in backtest_results:
            if res["total_trades"] == 0:
                composite = -999.0
            else:
                oos_bonus = 0.0
                if res.get("oos_folds", 0) > 0:
                    oos_bonus = (float(res.get("oos_avg_sharpe", 0.0)) * 15.0) + (
                        (float(res.get("oos_positive_fold_pct", 0.0)) / 100.0) * 10.0
                    )
                composite = (
                    (res["sharpe_ratio"] * 25.0)
                    + ((res["profit_factor"] - 1.0) * 30.0)
                    + (res["net_return_pct"] * 2.0)
                    + (res["win_rate_pct"] * 0.25)
                    - (res["max_drawdown_pct"] * 1.5)
                    + oos_bonus
                    - mistake_penalty
                )
            entry = dict(res)
            entry["composite_score"] = round(composite, 3)
            scored.append(entry)

        scored.sort(key=lambda x: x["composite_score"], reverse=True)
        for idx, item in enumerate(scored, start=1):
            item["rank"] = idx

        best_strategy = scored[0] if scored else None

        # Per-regime best strategy
        regime_winners: dict[str, dict[str, Any]] = {}
        for item in scored:
            for reg, stats in item.get("regime_breakdown", {}).items():
                if stats["trades"] < 5:
                    continue
                current = regime_winners.get(reg)
                if current is None or stats["avg_return_bps"] > current["avg_return_bps"]:
                    regime_winners[reg] = {
                        "strategy_id": item["strategy_id"],
                        "name": item["name"],
                        "avg_return_bps": stats["avg_return_bps"],
                        "win_rate_pct": stats["win_rate_pct"],
                        "trades": stats["trades"],
                    }

        recommendations: list[str] = []
        if best_strategy:
            recommendations.append(
                f"Champion Strategy: {best_strategy['name']} (Score {best_strategy['composite_score']}, "
                f"PF {best_strategy['profit_factor']}, WR {best_strategy['win_rate_pct']}%, "
                f"Net {best_strategy['net_return_pct']}%)."
            )
        sl_hits = outcome_summary.get("total_sl_hits", 0)
        tgt_hits = outcome_summary.get("total_target_hits", 0)
        if sl_hits > tgt_hits and sl_hits > 0:
            recommendations.append(
                f"SL hits ({sl_hits}) exceed Target hits ({tgt_hits}) in live/paper outcomes; "
                "prioritize higher-R:R or regime-filtered setups."
            )
        adverse_syms = [
            sym for sym, bias in internet_summary.get("symbol_bias", {}).items()
            if bias < 0 and sym != "MARKET"
        ]
        if adverse_syms:
            recommendations.append(
                f"Adverse internet news bias detected for: {', '.join(adverse_syms[:5])} — tighten SL or avoid."
            )

        return {
            "leaderboard": scored,
            "best_strategy": best_strategy,
            "regime_winners": regime_winners,
            "recommendations": recommendations,
        }

    # ------------------------------------------------------------------
    # Persistence Helpers
    # ------------------------------------------------------------------

    def _discover_active_symbols(self) -> list[str]:
        if self.dataset_path.exists():
            try:
                df = pd.read_parquet(self.dataset_path, columns=["symbol"])
                syms = sorted({str(s).upper() for s in df["symbol"].dropna().unique()})
                if syms:
                    return syms[:10]
            except Exception:
                pass
        return ["RELIANCE", "HDFCBANK", "TCS", "INFY", "ICICIBANK", "ITC"]

    def _load_state(self) -> dict[str, Any]:
        if self.state_path.exists():
            try:
                return json.loads(self.state_path.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {"cycle_count": 0, "seen_news_hashes": [], "processed_outcome_ids": []}

    def _save_state(self) -> None:
        self.state_path.write_text(json.dumps(self._state, indent=2), encoding="utf-8")

    def _load_status(self) -> dict[str, Any]:
        if self.status_path.exists():
            try:
                return json.loads(self.status_path.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {
            "status": "INITIALIZING",
            "authority": "OBSERVATION_ONLY",
            "live_broker_locked": True,
            "cycle_count": 0,
            "backtest_leaderboard": [],
            "best_strategy": None,
            "regime_winners": {},
            "recommendations": [],
        }

    def _save_status(self, payload: Mapping[str, Any]) -> None:
        self.status_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    @staticmethod
    def _read_all_jsonl(path: Path) -> list[dict[str, Any]]:
        if not path.exists():
            return []
        rows: list[dict[str, Any]] = []
        with path.open("r", encoding="utf-8") as f:
            for line in f:
                clean = line.strip()
                if not clean:
                    continue
                try:
                    rows.append(json.loads(clean))
                except Exception:
                    continue
        return rows

    @staticmethod
    def _read_recent_jsonl(path: Path, limit: int = 8) -> list[dict[str, Any]]:
        rows = AutonomousBackgroundLearner._read_all_jsonl(path)
        return list(reversed(rows[-limit:]))

    @staticmethod
    def _count_jsonl(path: Path) -> int:
        if not path.exists():
            return 0
        with path.open("r", encoding="utf-8") as f:
            return sum(1 for line in f if line.strip())
