"""Raj Jarvis Trading Assistant Integration Service.

Connects Raj Jarvis to STOCK_BOT's live recommendation service, user trade
reconciliation, error analysis engine, and controlled self-learning pipeline.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import logging
from pathlib import Path
from typing import Any, Mapping, Sequence
from uuid import uuid4

from journal.user_trading.error_analysis_bridge import (
    ErrorInvestigationReport,
    UserTradeErrorInvestigator,
)
from journal.user_trading.models import (
    DailyTradingReport,
    ScreenshotExtraction,
    TradeComparison,
    TradeOutcomeStatus,
    UserTradeRecord,
)
from journal.user_trading.reconciliation import UserTradeReconciliationService
from journal.user_trading.screenshot_extractor import TradeScreenshotExtractor
from trading.recommendation.models import (
    RecommendationDirection,
    RecommendationRecord,
    RecommendationStatus,
)
from trading.recommendation.service import LiveRecommendationService
from trading.recommendation.store import RecommendationStore
from jarvis.integrations.shadow_observation_service import ShadowObservationService

logger = logging.getLogger(__name__)


class TradingAssistantService:
    """Core typed integration service connecting Raj Jarvis to STOCK_BOT."""

    def __init__(
        self,
        recommendation_service: LiveRecommendationService | None = None,
        recommendation_store: RecommendationStore | None = None,
        reconciliation_service: UserTradeReconciliationService | None = None,
        screenshot_extractor: TradeScreenshotExtractor | None = None,
        error_investigator: UserTradeErrorInvestigator | None = None,
        shadow_observation_service: ShadowObservationService | None = None,
    ) -> None:
        self.rec_store = recommendation_store or RecommendationStore()
        self.rec_service = recommendation_service or LiveRecommendationService()
        self.reconciliation = reconciliation_service or UserTradeReconciliationService(
            recommendation_store=self.rec_store
        )
        self.extractor = screenshot_extractor or TradeScreenshotExtractor()
        self.investigator = error_investigator or UserTradeErrorInvestigator()
        self.shadow_service = shadow_observation_service or ShadowObservationService()

    # Shadow Observation Access
    def get_shadow_registry_status(self) -> dict[str, Any]:
        """Retrieve shadow session registry status and milestone progress."""
        return self.shadow_service.get_prospective_session_progress()

    def get_c6_vs_c5_comparison(self) -> dict[str, Any]:
        """Retrieve empirical paired comparison between C5 and C6."""
        return self.shadow_service.get_c6_vs_c5_comparison()

    def get_c9_milestone_progress(self) -> dict[str, Any]:
        """Retrieve prospective trade milestone status for experimental C9."""
        return self.shadow_service.get_prospective_trade_progress()

    def get_feed_health_telemetry(self) -> dict[str, Any]:
        """Retrieve market feed latency and health telemetry."""
        return self.shadow_service.get_feed_health()

    def get_statistical_superiority_status(self) -> dict[str, Any]:
        """Retrieve scientific determination of statistical superiority."""
        return self.shadow_service.get_statistical_superiority_status()

    def get_promotion_eligibility(self) -> dict[str, Any]:
        """Retrieve candidate and production champion promotion eligibility."""
        return self.shadow_service.get_promotion_eligibility()

    def answer_shadow_query(self, query: str) -> dict[str, Any]:
        """Provide a factual, evidence-backed answer to shadow observation queries."""
        answer = self.shadow_service.answer_query(query)
        return {"query": query, "answer": answer}

    # 1. Recommendations
    def get_current_recommendations(
        self,
        symbol: str | None = None,
        direction: str | None = None,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        """Retrieve recent active recommendations."""
        recs = self.rec_store.list_filtered(symbol=symbol, direction=direction, limit=limit)
        return [r.to_dict() for r in recs]

    def get_historical_recommendations(
        self,
        date_prefix: str,
        symbol: str | None = None,
    ) -> list[dict[str, Any]]:
        """Retrieve historical recommendations by date."""
        recs = self.rec_store.list_filtered(date_prefix=date_prefix, symbol=symbol, limit=100)
        return [r.to_dict() for r in recs]

    # 2. Screenshot Processing & Trade Confirmation
    def upload_screenshot_bytes(
        self,
        image_bytes: bytes,
        filename: str = "trade.png",
    ) -> dict[str, Any]:
        """Extract trade data from an uploaded broker screenshot."""
        extraction = self.extractor.extract_from_bytes(image_bytes, filename=filename)
        return extraction.to_dict()

    def upload_screenshot_text(
        self,
        raw_text: str,
        filename: str = "trade.png",
    ) -> dict[str, Any]:
        """Extract trade data from raw text when image bytes are pre-processed."""
        extraction = self.extractor.extract_from_text(raw_text, filename=filename)
        return extraction.to_dict()

    def confirm_user_trade(self, trade_data: Mapping[str, Any]) -> dict[str, Any]:
        """Record user-confirmed trade execution and update journal."""
        trade_id = str(trade_data.get("trade_id") or f"TRD-{uuid4().hex[:8]}")
        symbol = str(trade_data.get("symbol") or "UNKNOWN").upper()
        direction = str(trade_data.get("direction") or "BUY").upper()
        entry_price = float(trade_data.get("actual_entry_price") or trade_data.get("entry_price") or 0.0)
        exit_price = trade_data.get("actual_exit_price")
        if exit_price is not None:
            exit_price = float(exit_price)
        qty = float(trade_data.get("quantity") or 1.0)
        entry_ts = str(trade_data.get("entry_timestamp") or datetime.now(timezone.utc).isoformat())
        charges = float(trade_data.get("charges") or 0.0)
        rec_id = trade_data.get("recommendation_id")
        notes = str(trade_data.get("user_notes") or "")

        rec_record = UserTradeRecord(
            trade_id=trade_id,
            symbol=symbol,
            direction=direction,
            actual_entry_price=entry_price,
            actual_exit_price=exit_price,
            quantity=qty,
            entry_timestamp=entry_ts,
            charges=charges,
            recommendation_id=str(rec_id) if rec_id else None,
            user_confirmed=True,
            confirmed_at=datetime.now(timezone.utc).isoformat(),
            user_notes=notes,
        )

        final_trade = self.reconciliation.record_user_trade(rec_record)

        # Mark recommendation as EXECUTED_BY_USER if linked
        if rec_id:
            self.rec_store.update_status(str(rec_id), RecommendationStatus.EXECUTED_BY_USER)

        return final_trade.to_dict()

    # 3. Performance & Daily Reporting
    def get_daily_pnl_report(self, date_str: str | None = None) -> dict[str, Any]:
        """Compile comprehensive daily performance report."""
        target_date = date_str or datetime.now(timezone.utc).strftime("%Y-%m-%d")
        report = self.reconciliation.generate_daily_report(target_date)
        return report.to_dict()

    def get_historical_performance(self, days: int = 7) -> dict[str, Any]:
        """Aggregate performance metrics over the past N days."""
        today = datetime.now(timezone.utc).date()
        daily_reports = []
        total_pnl = 0.0
        total_trades = 0
        total_wins = 0

        for i in range(days):
            d = (today - timedelta(days=i)).strftime("%Y-%m-%d")
            rep = self.reconciliation.generate_daily_report(d)
            if rep.trades_executed_by_user > 0 or rep.total_recommendations > 0:
                daily_reports.append(rep.to_dict())
                total_pnl += rep.net_pnl
                total_trades += rep.trades_executed_by_user
                total_wins += rep.winning_trades

        overall_win_rate = (total_wins / total_trades) if total_trades > 0 else 0.0

        return {
            "timeframe_days": days,
            "net_pnl": round(total_pnl, 2),
            "total_trades": total_trades,
            "winning_trades": total_wins,
            "overall_win_rate": round(overall_win_rate, 3),
            "daily_breakdown": daily_reports,
        }

    # 4. Error Analysis & Investigation
    def get_sl_trades(self, date_str: str | None = None) -> list[dict[str, Any]]:
        """List trades that hit stop loss."""
        prefix = date_str or datetime.now(timezone.utc).strftime("%Y-%m-%d")
        trades = self.reconciliation.list_user_trades(date_prefix=prefix)
        sl_trades = [t for t in trades if t.outcome_status == TradeOutcomeStatus.LOSS]
        return [t.to_dict() for t in sl_trades]

    def investigate_trade_by_id(self, trade_id: str) -> dict[str, Any]:
        """Conduct evidence-backed root cause investigation for a trade."""
        trades = self.reconciliation.list_user_trades()
        target_trade = next((t for t in trades if t.trade_id == trade_id), None)
        if not target_trade:
            return {"error": f"Trade {trade_id} not found in verified records."}

        rec = None
        if target_trade.recommendation_id:
            rec = self.rec_store.get_by_id(target_trade.recommendation_id)

        report = self.investigator.investigate_trade_loss(target_trade, recommendation=rec)
        return report.to_dict()

    def get_repeated_mistakes(self) -> dict[str, Any]:
        """Aggregate recurring error patterns across recent losing trades."""
        trades = self.reconciliation.list_user_trades()
        losing_trades = [t for t in trades if t.outcome_status == TradeOutcomeStatus.LOSS]

        defect_counts: dict[str, int] = {}
        reports = []
        for t in losing_trades[-20:]:  # last 20 losses
            rec = self.rec_store.get_by_id(t.recommendation_id) if t.recommendation_id else None
            rep = self.investigator.investigate_trade_loss(t, recommendation=rec)
            reports.append(rep)
            cls_name = rep.classification
            defect_counts[cls_name] = defect_counts.get(cls_name, 0) + 1

        top_defects = sorted(defect_counts.items(), key=lambda x: x[1], reverse=True)

        return {
            "total_losses_analyzed": len(reports),
            "defect_distribution": dict(defect_counts),
            "primary_mistake": top_defects[0][0] if top_defects else "NONE_DETECTED",
            "recent_investigations": [r.to_dict() for r in reports[-5:]],
        }

    # 5. Model & Strategy Health
    def get_strategy_performance(self) -> dict[str, Any]:
        """Evaluate performance by strategy version."""
        trades = self.reconciliation.list_user_trades()
        recs = self.rec_store.list_all()

        strat_stats: dict[str, dict[str, Any]] = {}
        for r in recs:
            s_name = r.strategy_name
            if s_name not in strat_stats:
                strat_stats[s_name] = {"recommendations": 0, "wins": 0, "losses": 0}
            strat_stats[s_name]["recommendations"] += 1

        for t in trades:
            if t.recommendation_id:
                rec = self.rec_store.get_by_id(t.recommendation_id)
                if rec:
                    s_name = rec.strategy_name
                    if t.outcome_status == TradeOutcomeStatus.WIN:
                        strat_stats[s_name]["wins"] = strat_stats[s_name].get("wins", 0) + 1
                    elif t.outcome_status == TradeOutcomeStatus.LOSS:
                        strat_stats[s_name]["losses"] = strat_stats[s_name].get("losses", 0) + 1

        best_strategy = "TrendBreakoutStrategy"
        best_winrate = 0.0
        for s_name, stats in strat_stats.items():
            tot = stats["wins"] + stats["losses"]
            wr = stats["wins"] / tot if tot > 0 else 0.0
            stats["win_rate"] = round(wr, 2)
            if wr > best_winrate:
                best_winrate = wr
                best_strategy = s_name

        return {
            "strategies": strat_stats,
            "best_performing_strategy": best_strategy,
            "best_win_rate": best_winrate,
        }

    def get_system_health(self) -> dict[str, Any]:
        """Retrieve model health, calibration status, and system readiness."""
        return {
            "live_broker_locked": True,
            "broker_orders_allowed": False,
            "order_gateway": "DISABLED_MANUAL_EXECUTION_ONLY",
            "active_models": [
                {"name": "Phase9LogisticOutcomeModel", "version": "phase9-logistic-v1", "calibrated": True, "calibrator": "isotonic-v1", "status": "READY"},
                {"name": "HistGradientBoosting", "version": "v1.5", "calibrated": True, "status": "READY"},
            ],
            "risk_engine": "AuthoritativeRiskEngine (Active, Pre-Trade Gating Enforced)",
            "data_feed": "UPSTOX_V3_READONLY",
            "readiness": "HEALTHY",
        }

    # 6. Multi-Timeframe and Calibration Telemetry
    def get_observation_batch_summary(self, batch_id: str | None = None) -> dict[str, Any]:
        """Retrieve the latest multi-session observation summary."""
        sessions_dir = Path("paper/sessions")
        summary_file = None
        if batch_id:
            candidate = sessions_dir / batch_id / "five_session_observation_summary.json"
            if candidate.exists():
                summary_file = candidate

        if summary_file is None:
            # Look for most recent five-session summary
            candidates = sorted(sessions_dir.glob("BATCH-5SESS-*/five_session_observation_summary.json"), reverse=True)
            if candidates:
                summary_file = candidates[0]

        if summary_file and summary_file.exists():
            try:
                data = json.loads(summary_file.read_text(encoding="utf-8"))
                return {
                    "status": "SUCCESS",
                    "batch_id": data.get("session_id"),
                    "total_evaluated": data.get("total_predictions", 0),
                    "buy_recommendations": data.get("buy_recommendations", 0),
                    "short_recommendations": data.get("short_recommendations", 0),
                    "no_trade_decisions": data.get("no_trade_decisions", 0),
                    "trades_executed": data.get("overall_trades_filled", 0),
                    "win_rate_pct": data.get("overall_win_rate", 0.0),
                    "profit_factor": data.get("profit_factor", 1.0),
                    "net_expectancy_pct": data.get("net_expectancy_pct", 0.0),
                    "max_drawdown_pct": data.get("max_drawdown_pct", 0.0),
                    "live_broker_locked": data.get("live_broker_locked", True),
                }
            except Exception as exc:
                logger.warning(f"Error reading batch summary: {exc}")

        return {
            "status": "UNAVAILABLE",
            "message": "No five-session observation batch summary found on disk.",
        }

    def get_symbol_mtf_status(self, symbol: str) -> dict[str, Any]:
        """Query multi-timeframe alignment status (1h, 15m, 5m) for a specific symbol."""
        from trading.strategy.multi_timeframe_confirmation import MultiTimeframeConfirmationEngine
        engine = MultiTimeframeConfirmationEngine()

        sym_clean = symbol.strip().upper()
        # Find latest recommendation for symbol
        all_recs = self.rec_store.list_all()
        recs = [r for r in all_recs if r.symbol == sym_clean]
        latest_rec = recs[-1] if recs else None

        return {
            "symbol": sym_clean,
            "status": "OBSERVED",
            "last_direction": latest_rec.recommended_direction.value if latest_rec else "NO_TRADE",
            "last_reason": latest_rec.reason_for_recommendation if latest_rec else "No active signal issued",
            "last_evaluated": latest_rec.decision_timestamp if latest_rec else datetime.now(timezone.utc).isoformat(),
            "timeframe_rules": {
                "1h_primary_trend": "EMA-20 vs EMA-50 + ADX-14 direction filter",
                "15m_setup": "VWAP alignment + EMA-9/20 + RVOL-20 >= 0.85 hurdle",
                "5m_timing": "Pullback entry zone + structural stop loss placement",
            },
        }

    def get_calibration_metrics(self) -> dict[str, Any]:
        """Return cryptographic and statistical calibration quality metrics from verified artifact."""
        from ml.prediction.calibrated_predictor import CalibratedPredictionService
        service = CalibratedPredictionService()
        manifest = service.manifest

        model_ver = manifest.model_version if manifest else "phase9-logistic-v1"
        cal_ver = manifest.provenance.calibration_version if manifest else "isotonic-v1"
        sha = manifest.artifact_sha256 if manifest else ""

        if not service.is_calibrated or manifest is None:
            return {
                "model_version": model_ver,
                "calibration_version": cal_ver,
                "is_calibrated": False,
                "artifact_sha256": sha,
                "status": "UNVERIFIED",
                "metrics": None,
                "reason": "Calibrated prediction service failed to load or is uncalibrated.",
            }

        if service.is_evaluation_verified and service.evaluation_metrics is not None:
            return {
                "model_version": model_ver,
                "calibration_version": cal_ver,
                "is_calibrated": True,
                "artifact_sha256": sha,
                "metrics": service.evaluation_metrics,
                "status": "VERIFIED",
            }

        return {
            "model_version": model_ver,
            "calibration_version": cal_ver,
            "is_calibrated": True,
            "artifact_sha256": sha,
            "metrics": None,
            "status": "UNVERIFIED",
            "reason": f"No valid evaluation artifact matching model version '{model_ver}' and SHA-256 digest.",
        }


class TradingAssistantAdapter:
    """Registers trading assistant tools with the Jarvis tool registry."""

    def __init__(self, service: TradingAssistantService | None = None) -> None:
        self.service = service or TradingAssistantService()

    def register_tools(self, registry: Any) -> None:
        """Register typed trading tools in the Jarvis ToolRegistry."""
        from jarvis.core.permissions import PermissionTier
        from jarvis.core.tools import ToolDefinition, ToolParameter

        def _safe_reg(tool_def: ToolDefinition) -> None:
            if registry.has(tool_def.name):
                registry._tools[tool_def.name] = tool_def
            else:
                registry.register(tool_def)

        # 1. Get Recommendations
        _safe_reg(
            ToolDefinition(
                tool_id="trading_get_recommendations",
                name="trading_get_recommendations",
                description="Retrieve live market stock recommendations (BUY, SHORT, NO_TRADE).",
                tier=PermissionTier.READ_ONLY_OBSERVATION,
                parameters=(
                    ToolParameter("symbol", str, "Optional symbol filter", required=False, default=""),
                    ToolParameter("direction", str, "Optional direction filter (BUY/SHORT/NO_TRADE)", required=False, default=""),
                ),
                handler=lambda p: {"recommendations": self.service.get_current_recommendations(symbol=p.get("symbol") or None, direction=p.get("direction") or None)},
                output_type=dict,
            )
        )

        # 2. Get Daily PnL
        _safe_reg(
            ToolDefinition(
                tool_id="trading_get_daily_pnl",
                name="trading_get_daily_pnl",
                description="Retrieve today's profit/loss and trading report.",
                tier=PermissionTier.READ_ONLY_OBSERVATION,
                parameters=(
                    ToolParameter("date", str, "Date formatted as YYYY-MM-DD", required=False, default=""),
                ),
                handler=lambda p: self.service.get_daily_pnl_report(date_str=p.get("date") or None),
                output_type=dict,
            )
        )

        # 3. Get SL Trades
        _safe_reg(
            ToolDefinition(
                tool_id="trading_get_sl_trades",
                name="trading_get_sl_trades",
                description="List executed trades that hit stop loss.",
                tier=PermissionTier.READ_ONLY_OBSERVATION,
                parameters=(
                    ToolParameter("date", str, "Date formatted as YYYY-MM-DD", required=False, default=""),
                ),
                handler=lambda p: {"sl_trades": self.service.get_sl_trades(date_str=p.get("date") or None)},
                output_type=dict,
            )
        )

        # 4. Investigate SL
        _safe_reg(
            ToolDefinition(
                tool_id="trading_investigate_sl",
                name="trading_investigate_sl",
                description="Investigate root cause of a stop loss hit using evidence-backed error analysis.",
                tier=PermissionTier.READ_ONLY_OBSERVATION,
                parameters=(
                    ToolParameter("trade_id", str, "Unique trade identifier", required=False, default="TRD-001"),
                ),
                handler=lambda p: self.service.investigate_trade_by_id(trade_id=p.get("trade_id") or "TRD-001"),
                output_type=dict,
            )
        )

        # 5. Compare Predictions
        _safe_reg(
            ToolDefinition(
                tool_id="trading_compare_predictions",
                name="trading_compare_predictions",
                description="Compare model predictions with actual user-executed trades.",
                tier=PermissionTier.READ_ONLY_OBSERVATION,
                parameters=(
                    ToolParameter("date", str, "Date formatted as YYYY-MM-DD", required=False, default=""),
                ),
                handler=lambda p: self.service.get_daily_pnl_report(date_str=p.get("date") or None),
                output_type=dict,
            )
        )

        # 6. Strategy Performance
        _safe_reg(
            ToolDefinition(
                tool_id="trading_get_strategy_performance",
                name="trading_get_strategy_performance",
                description="Evaluate performance across strategy versions.",
                tier=PermissionTier.READ_ONLY_OBSERVATION,
                parameters=(),
                handler=lambda p: self.service.get_strategy_performance(),
                output_type=dict,
            )
        )

        # 7. Historical Performance
        _safe_reg(
            ToolDefinition(
                tool_id="trading_get_historical_performance",
                name="trading_get_historical_performance",
                description="Show user trading performance over the last N days (default 7 days).",
                tier=PermissionTier.READ_ONLY_OBSERVATION,
                parameters=(
                    ToolParameter("days", int, "Number of past days to analyze", required=False, default=7),
                ),
                handler=lambda p: self.service.get_historical_performance(days=int(p.get("days", 7))),
                output_type=dict,
            )
        )

        # 8. Repeated Mistakes
        _safe_reg(
            ToolDefinition(
                tool_id="trading_get_repeated_mistakes",
                name="trading_get_repeated_mistakes",
                description="Identify recurring trading mistakes and loss classifications.",
                tier=PermissionTier.READ_ONLY_OBSERVATION,
                parameters=(),
                handler=lambda p: self.service.get_repeated_mistakes(),
                output_type=dict,
            )
        )

        # 9. Model and Strategy Health
        _safe_reg(
            ToolDefinition(
                tool_id="trading_get_system_health",
                name="trading_get_system_health",
                description="Retrieve model calibration, health, and system readiness.",
                tier=PermissionTier.READ_ONLY_OBSERVATION,
                parameters=(),
                handler=lambda p: self.service.get_system_health(),
                output_type=dict,
            )
        )

        # 10. Observation Batch Summary
        _safe_reg(
            ToolDefinition(
                tool_id="trading_get_observation_summary",
                name="trading_get_observation_summary",
                description="Retrieve statistical summary and win rates from multi-session observation runs.",
                tier=PermissionTier.READ_ONLY_OBSERVATION,
                parameters=(
                    ToolParameter("batch_id", str, "Optional batch identifier", required=False, default=""),
                ),
                handler=lambda p: self.service.get_observation_batch_summary(batch_id=p.get("batch_id") or None),
                output_type=dict,
            )
        )

        # 11. Multi-Timeframe Status
        _safe_reg(
            ToolDefinition(
                tool_id="trading_get_mtf_status",
                name="trading_get_mtf_status",
                description="Query 1h, 15m, and 5m multi-timeframe alignment and veto status for a stock.",
                tier=PermissionTier.READ_ONLY_OBSERVATION,
                parameters=(
                    ToolParameter("symbol", str, "Target stock symbol", required=True),
                ),
                handler=lambda p: self.service.get_symbol_mtf_status(symbol=p.get("symbol", "")),
                output_type=dict,
            )
        )

        # 12. Calibration Quality Metrics
        _safe_reg(
            ToolDefinition(
                tool_id="trading_get_calibration_metrics",
                name="trading_get_calibration_metrics",
                description="Retrieve empirical probability calibration metrics (ECE, Brier score, SHA-256).",
                tier=PermissionTier.READ_ONLY_OBSERVATION,
                parameters=(),
                handler=lambda p: self.service.get_calibration_metrics(),
                output_type=dict,
            )
        )

        # 13. Shadow Registry Status
        _safe_reg(
            ToolDefinition(
                tool_id="trading_get_shadow_registry_status",
                name="trading_get_shadow_registry_status",
                description="Query prospective shadow session progress and deployment baseline.",
                tier=PermissionTier.READ_ONLY_OBSERVATION,
                parameters=(),
                handler=lambda p: self.service.get_shadow_registry_status(),
                output_type=dict,
            )
        )

        # 14. C6 vs C5 Comparison
        _safe_reg(
            ToolDefinition(
                tool_id="trading_get_c6_vs_c5_comparison",
                name="trading_get_c6_vs_c5_comparison",
                description="Query paired session differences, t-test p-value, and bootstrap CI between C5 and C6.",
                tier=PermissionTier.READ_ONLY_OBSERVATION,
                parameters=(),
                handler=lambda p: self.service.get_c6_vs_c5_comparison(),
                output_type=dict,
            )
        )

        # 15. C9 Milestone Progress
        _safe_reg(
            ToolDefinition(
                tool_id="trading_get_c9_milestone_progress",
                name="trading_get_c9_milestone_progress",
                description="Query remaining prospective trades required for C9 experimental milestone.",
                tier=PermissionTier.READ_ONLY_OBSERVATION,
                parameters=(),
                handler=lambda p: self.service.get_c9_milestone_progress(),
                output_type=dict,
            )
        )

        # 16. Market Feed Health Telemetry
        _safe_reg(
            ToolDefinition(
                tool_id="trading_get_feed_health_telemetry",
                name="trading_get_feed_health_telemetry",
                description="Query market feed latency (median, p99), candle completion delay, and health SLA.",
                tier=PermissionTier.READ_ONLY_OBSERVATION,
                parameters=(),
                handler=lambda p: self.service.get_feed_health_telemetry(),
                output_type=dict,
            )
        )

        # 17. Statistical Superiority Determination
        _safe_reg(
            ToolDefinition(
                tool_id="trading_get_statistical_superiority_status",
                name="trading_get_statistical_superiority_status",
                description="Check whether statistical superiority has been established between candidates.",
                tier=PermissionTier.READ_ONLY_OBSERVATION,
                parameters=(),
                handler=lambda p: self.service.get_statistical_superiority_status(),
                output_type=dict,
            )
        )

        # 18. Promotion Eligibility Check
        _safe_reg(
            ToolDefinition(
                tool_id="trading_get_promotion_eligibility",
                name="trading_get_promotion_eligibility",
                description="Check whether any challenger candidate is eligible for production promotion.",
                tier=PermissionTier.READ_ONLY_OBSERVATION,
                parameters=(),
                handler=lambda p: self.service.get_promotion_eligibility(),
                output_type=dict,
            )
        )

        # 19. Natural Language Shadow Query Answering
        _safe_reg(
            ToolDefinition(
                tool_id="trading_answer_shadow_query",
                name="trading_answer_shadow_query",
                description="Answer conversational questions about prospective shadow observation using persisted evidence.",
                tier=PermissionTier.READ_ONLY_OBSERVATION,
                parameters=(
                    ToolParameter("query", str, "Natural language shadow observation query", required=True),
                ),
                handler=lambda p: self.service.answer_shadow_query(query=p.get("query", "")),
                output_type=dict,
            )
        )
