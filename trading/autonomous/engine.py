"""Autonomous trading engine orchestrator.

Integrates Opportunity Detection, Autonomous Paper Trade Execution,
Independent Live Recommendation Generation, Continuous Post-Trade Intelligence,
and Durable Notification Dispatching under strict non-negotiable safety invariants.
"""

from __future__ import annotations

import json
import logging
import math
import os
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping
from uuid import uuid4

from jarvis.config import DEFAULT_NOTIFICATION_DB_PATH
from trading.autonomous.models import (
    AutonomousConfig,
    LiveTradeRecommendation,
    MonitoringStatus,
    OpportunitySetup,
    OpportunityStatus,
    PositionMonitoringAssessment,
    RecommendationAction,
)
from trading.autonomous.monitoring import AutonomousPositionMonitor
from trading.autonomous.notifications import AutonomousNotificationDispatcher
from trading.autonomous.recommendation import (
    StaleMarketDataError,
    build_live_recommendation,
)
from trading.paper.review_bridge import (
    AuthoritativeKillSwitch,
    ExitReason,
    KillSwitchStatus,
    PaperExitEngine,
    PaperPosition,
    PaperReviewBridge,
    StrategyDirection,
    TradeOutcome,
)
from trading.risk.engine import RiskConfig, calculate_position_size

logger = logging.getLogger(__name__)


class AutonomousTradingEngine:
    """End-to-end Autonomous Paper Trading and Live Recommendation Engine."""

    def __init__(
        self,
        *,
        config: AutonomousConfig | None = None,
        paper_bridge: PaperReviewBridge | None = None,
        notification_dispatcher: AutonomousNotificationDispatcher | None = None,
        monitor: AutonomousPositionMonitor | None = None,
        state_dir: Path | str = ".stock_bot_runtime/autonomous",
        session_id: str = "AUTONOMOUS-TRADING",
    ) -> None:
        # Non-negotiable safety invariant verification
        if os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower() == "true":
            raise RuntimeError("CRITICAL SAFETY VIOLATION: Live broker execution must never be enabled")

        self.authority: str = "OBSERVATION_ONLY"
        self.live_broker_locked: bool = True
        self.broker_orders_dispatched: int = 0
        self.p4_holdout_status: str = "SEALED_PRISTINE"

        self.config = config or AutonomousConfig()
        self.state_dir = Path(state_dir)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.state_file = self.state_dir / "autonomous_state.json"

        self._lock = threading.RLock()
        self.session_id = session_id
        self.bridge = paper_bridge or PaperReviewBridge(
            session_id=self.session_id,
            fee_bps=self.config.fee_bps,
            slippage_bps=self.config.slippage_bps,
            session_cutoff_time=self.config.session_cutoff_time,
        )
        self.notifications = notification_dispatcher or AutonomousNotificationDispatcher()
        self.monitor = monitor or AutonomousPositionMonitor()

        # In-memory stores
        self._opportunities: dict[str, OpportunitySetup] = {}
        self._recommendations: dict[str, LiveTradeRecommendation] = {}
        self._execution_history: list[dict[str, Any]] = []
        self._rejected_setups: list[dict[str, Any]] = []
        self._post_trade_assessments: dict[str, PositionMonitoringAssessment] = {}

        with self._lock:
            self._rehydrate()

    def _persist(self) -> None:
        """Persist current state atomically."""
        data = {
            "authority": self.authority,
            "live_broker_locked": self.live_broker_locked,
            "broker_orders_dispatched": self.broker_orders_dispatched,
            "p4_holdout_status": self.p4_holdout_status,
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "opportunities": [opp.as_dict() for opp in self._opportunities.values()],
            "recommendations": [rec.as_dict() for rec in self._recommendations.values()],
            "execution_history": self._execution_history,
            "rejected_setups": self._rejected_setups,
            "post_trade_assessments": {
                k: v.as_dict() for k, v in self._post_trade_assessments.items()
            },
        }
        tmp_file = self.state_file.with_suffix(".tmp")
        with open(tmp_file, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        tmp_file.replace(self.state_file)

    def _rehydrate(self) -> None:
        """Rehydrate state from persistent store on startup."""
        if not self.state_file.exists():
            return
        try:
            with open(self.state_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            for opp_data in data.get("opportunities", []):
                opp = OpportunitySetup.from_dict(opp_data)
                self._opportunities[opp.opportunity_id] = opp
            for rec_data in data.get("recommendations", []):
                rec = LiveTradeRecommendation.from_dict(rec_data)
                self._recommendations[rec.recommendation_id] = rec
            self._execution_history = list(data.get("execution_history", []))
            self._rejected_setups = list(data.get("rejected_setups", []))
        except Exception as e:
            logger.warning("Failed to rehydrate autonomous state: %s", e)

    def evaluate_candidate(
        self,
        symbol: str,
        snapshot: Mapping[str, Any],
        *,
        now: datetime | None = None,
    ) -> tuple[OpportunitySetup | None, LiveTradeRecommendation | None, str | None]:
        """Evaluate a symbol snapshot and autonomously execute paper trade if eligible.

        Returns (OpportunitySetup, LiveTradeRecommendation, rejection_reason)
        """
        ts = now or datetime.now(timezone.utc)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)

        target_sym = symbol.strip().upper()
        views = snapshot.get("views", {}) if isinstance(snapshot.get("views"), dict) else {}
        market = snapshot.get("market") or views.get("market") or {}

        # 1. Kill Switch verification (fail-closed)
        if AuthoritativeKillSwitch.instance().status == KillSwitchStatus.ACTIVE:
            reason = "Authoritative kill switch is ACTIVE"
            self._record_rejection(target_sym, reason, ts)
            return None, None, reason

        # 2. Market Session Check (must be active session)
        session_info = snapshot.get("session") or market.get("session") or {}
        session_state = str(session_info.get("status") or market.get("market_session") or "").upper()
        if "CLOSED" in session_state or "POST" in session_state:
            reason = f"Market session is closed ({session_state})"
            self._record_rejection(target_sym, reason, ts)
            return None, None, reason

        # 3. Data Freshness Verification
        freshness = str(market.get("freshness_state") or market.get("data_freshness") or "").upper().strip()
        if freshness in ("UNAVAILABLE", "STALE", "DELAYED", "DISCONNECTED", "UNKNOWN"):
            reason = f"Market data freshness is unverified ({freshness or 'UNKNOWN'})"
            self._record_rejection(target_sym, reason, ts)
            return None, None, reason

        # 4. M3 News Risk Gate Check
        news_panel = views.get("news") or snapshot.get("news") or {}
        news_status = str(news_panel.get("gate_status") or market.get("news_status") or "CLEAR").upper()
        if "BLOCK" in news_status:
            reason = f"M3 News Risk Gate is BLOCKED ({news_status})"
            self._record_rejection(target_sym, reason, ts)
            return None, None, reason

        # 5. Extract Final Setup and V1 Signal
        final_setup = snapshot.get("final_trade_setup") or views.get("final_trade_setup") or {}
        signals = views.get("v1_signals", {})
        v1_payload = signals.get(target_sym) if isinstance(signals, dict) else None
        if v1_payload is None:
            v1_payload = snapshot.get("v1_signal") or views.get("v1_signal")

        if not isinstance(v1_payload, dict):
            reason = f"No current V1 strategy signal available for {target_sym}"
            self._record_rejection(target_sym, reason, ts)
            return None, None, reason

        # Setup status validation (must be VALID_SETUP or CONFIRMED)
        setup_status = str(
            final_setup.get("status")
            or v1_payload.get("setup_status")
            or ""
        ).upper()
        if setup_status not in ("VALID_SETUP", "CONFIRMED", "CONFIRMED SETUP"):
            reason = f"Setup status is not confirmed ({setup_status or 'UNCONFIRMED'})"
            self._record_rejection(target_sym, reason, ts)
            return None, None, reason

        # 6. Safety Gates Check
        gates_info = (
            final_setup.get("gates")
            or v1_payload.get("gates")
            or snapshot.get("safety", {}).get("gates")
            or views.get("risk", {}).get("gates")
            or {}
        )
        gates_failed = list(gates_info.get("failed", []))
        if gates_failed:
            reason = f"Safety gates failed: {', '.join(gates_failed)}"
            self._record_rejection(target_sym, reason, ts)
            return None, None, reason

        # 7. Direction and Geometry Validation
        direction_str = str(final_setup.get("direction") or v1_payload.get("signal") or "LONG").upper()
        is_long = "LONG" in direction_str or "BUY" in direction_str
        direction = "LONG" if is_long else "SHORT"

        try:
            entry_p = float(final_setup.get("entry") if final_setup.get("entry") is not None else v1_payload["entry"])
            stop_p = float(final_setup.get("stop_loss") if final_setup.get("stop_loss") is not None else v1_payload["stop_loss"])
            target_1 = float(final_setup.get("target") if final_setup.get("target") is not None else v1_payload["target"])
            target_2 = float(final_setup.get("target_2") or (target_1 * (1.01 if is_long else 0.99)))
            rr = float(final_setup.get("risk_reward") if final_setup.get("risk_reward") is not None else v1_payload.get("risk_reward", 1.0))
        except (KeyError, TypeError, ValueError) as e:
            reason = f"Invalid setup geometry or missing numeric levels: {e}"
            self._record_rejection(target_sym, reason, ts)
            return None, None, reason

        if is_long:
            if not (stop_p < entry_p < target_1):
                reason = f"Invalid LONG geometry: stop ({stop_p}) must be < entry ({entry_p}) < target ({target_1})"
                self._record_rejection(target_sym, reason, ts)
                return None, None, reason
        else:
            if not (target_1 < entry_p < stop_p):
                reason = f"Invalid SHORT geometry: target ({target_1}) must be < entry ({entry_p}) < stop ({stop_p})"
                self._record_rejection(target_sym, reason, ts)
                return None, None, reason

        if rr < 1.0:
            reason = f"Risk/reward ratio ({rr:.2f}) is below minimum threshold (1.0)"
            self._record_rejection(target_sym, reason, ts)
            return None, None, reason

        # 8. Duplicate Trade Protection
        if self.bridge.exit_engine.has_open_position(target_sym):
            reason = f"Duplicate protection: Position already open for {target_sym}"
            return None, None, reason

        # Check existing active opportunity
        for opp in self._opportunities.values():
            if opp.symbol == target_sym and opp.status in (OpportunityStatus.ELIGIBLE, OpportunityStatus.EXECUTED):
                if self.bridge.exit_engine.has_open_position(target_sym):
                    reason = f"Duplicate protection: Active opportunity already exists for {target_sym}"
                    return None, None, reason

        # 9. Portfolio Risk Limits Enforcement
        open_positions = self.bridge.get_open_positions()
        if len(open_positions) >= self.config.max_open_positions:
            reason = f"Maximum open positions limit reached ({len(open_positions)}/{self.config.max_open_positions})"
            self._record_rejection(target_sym, reason, ts)
            return None, None, reason

        account_payload = self.bridge.get_account_payload()
        gross_exp = float(account_payload.get("gross_exposure", 0.0))
        realized_pnl = float(account_payload.get("realized_pnl", 0.0))
        unrealized_pnl = float(account_payload.get("unrealized_pnl", 0.0))
        current_daily_pnl = realized_pnl + unrealized_pnl

        if current_daily_pnl <= -self.config.max_daily_loss:
            reason = f"Daily loss limit breached (Current: ₹{current_daily_pnl:.2f}, Limit: -₹{self.config.max_daily_loss:.2f})"
            self._record_rejection(target_sym, reason, ts)
            return None, None, reason

        # Sizing calculation
        stop_dist = abs(entry_p - stop_p)
        equity = float(account_payload.get("total_equity", self.config.reference_capital))
        sizing_res = calculate_position_size(
            available_equity=equity,
            risk_per_trade=self.config.risk_per_trade,
            stop_distance=stop_dist,
        )
        calculated_qty = max(1.0, sizing_res.quantity)

        # Cap by available gross exposure limit
        available_gross = max(0.0, self.config.max_gross_exposure - gross_exp)
        if entry_p > 0 and (calculated_qty * entry_p) > available_gross:
            calculated_qty = float(math.floor(available_gross / entry_p))

        if calculated_qty < 1.0:
            reason = (
                f"Gross exposure limit exceeded: remaining capacity ₹{available_gross:.2f} "
                f"insufficient for 1 share of {target_sym} at ₹{entry_p:.2f}"
            )
            self._record_rejection(target_sym, reason, ts)
            return None, None, reason

        trade_cap_exposure = calculated_qty * entry_p

        # 10. Construct Fully Validated Opportunity Setup
        opp_id = f"OPP-{target_sym}-{ts.strftime('%Y%m%d%H%M%S')}-{uuid4().hex[:6]}"
        confidence = float(v1_payload.get("confidence") or 0.75)
        model_ver = str(v1_payload.get("model_version") or "M1-BASELINE")
        strat_ver = str(v1_payload.get("strategy_version") or "STRAT-V1.0")

        setup = OpportunitySetup(
            opportunity_id=opp_id,
            symbol=target_sym,
            exchange="NSE",
            direction=direction,
            entry_price=entry_p,
            stop_loss=stop_p,
            target_1=target_1,
            target_2=target_2,
            risk_reward=rr,
            quantity=calculated_qty,
            max_capital_exposure=trade_cap_exposure,
            max_permissible_loss=calculated_qty * stop_dist,
            model_version=model_ver,
            strategy_version=strat_ver,
            signal_confidence=confidence,
            supporting_evidence={
                "features": v1_payload.get("features", {}),
                "regime": market.get("market_regime", "TRENDING"),
                "news_status": news_status,
            },
            expiration_time=f"{ts.strftime('%Y-%m-%d')}T15:15:00+05:30",
            invalidation_conditions=(
                f"Price violates stop level {stop_p:.2f} prior to fill",
                "M3 news risk gate escalates to BLOCKED",
                "Market session close cutoff reached",
            ),
            status=OpportunityStatus.ELIGIBLE,
            created_at=ts.isoformat(),
        )

        with self._lock:
            # 11. AUTONOMOUS PAPER TRADE EXECUTION
            # Inject validated setup into snapshot for bridge execution
            mutable_snap = dict(snapshot)
            mutable_snap["final_trade_setup"] = {
                "symbol": target_sym,
                "direction": direction,
                "status": "VALID_SETUP",
                "entry": entry_p,
                "stop_loss": stop_p,
                "target": target_1,
                "target_2": target_2,
                "quantity": calculated_qty,
                "risk_reward": rr,
                "gates": gates_info,
            }
            # Ensure canonical V1 signal structure for bridge validation
            canonical_v1 = dict(v1_payload)
            if not canonical_v1.get("signal_id"):
                canonical_v1["signal_id"] = f"SIG-{target_sym}-{int(ts.timestamp())}"
            if not canonical_v1.get("timestamp"):
                canonical_v1["timestamp"] = ts.isoformat()
            if not canonical_v1.get("valid_until"):
                canonical_v1["valid_until"] = (ts + timedelta(hours=2)).isoformat()
            if not canonical_v1.get("symbol"):
                canonical_v1["symbol"] = target_sym
            raw_sig = str(canonical_v1.get("signal") or direction).upper()
            canonical_v1["signal"] = "BUY" if ("LONG" in raw_sig or "BUY" in raw_sig) else "SHORT"
            if "setup_status" not in canonical_v1:
                canonical_v1["setup_status"] = "VALID_SETUP"

            mutable_snap["v1_signal"] = canonical_v1
            if "views" in mutable_snap and isinstance(mutable_snap["views"], dict):
                mutable_views = dict(mutable_snap["views"])
                mutable_views["final_trade_setup"] = mutable_snap["final_trade_setup"]
                mutable_views["v1_signal"] = canonical_v1
                if "v1_signals" in mutable_views and isinstance(mutable_views["v1_signals"], dict):
                    mut_sigs = dict(mutable_views["v1_signals"])
                    mut_sigs[target_sym] = canonical_v1
                    mutable_views["v1_signals"] = mut_sigs
                mutable_snap["views"] = mutable_views

            # Execute paper trade through PaperReviewBridge
            review_res = self.bridge.handle_review(
                action="ACCEPT",
                snapshot=mutable_snap,
                symbol=target_sym,
                reviewed_at=ts,
                review_note=f"AUTONOMOUS_EXECUTION: Opportunity {opp_id} validated",
            )

            # Mark setup executed
            executed_setup = OpportunitySetup(
                opportunity_id=setup.opportunity_id,
                symbol=setup.symbol,
                exchange=setup.exchange,
                direction=setup.direction,
                entry_price=setup.entry_price,
                stop_loss=setup.stop_loss,
                target_1=setup.target_1,
                target_2=setup.target_2,
                risk_reward=setup.risk_reward,
                quantity=setup.quantity,
                max_capital_exposure=setup.max_capital_exposure,
                max_permissible_loss=setup.max_permissible_loss,
                model_version=setup.model_version,
                strategy_version=setup.strategy_version,
                signal_confidence=setup.signal_confidence,
                supporting_evidence=setup.supporting_evidence,
                expiration_time=setup.expiration_time,
                invalidation_conditions=setup.invalidation_conditions,
                status=OpportunityStatus.EXECUTED,
                created_at=setup.created_at,
            )
            self._opportunities[opp_id] = executed_setup

            # 12. SIMULTANEOUS LIVE RECOMMENDATION GENERATION
            try:
                live_rec = build_live_recommendation(
                    setup=executed_setup,
                    live_market_data=market,
                    config=self.config,
                    now=ts,
                )
                self._recommendations[live_rec.recommendation_id] = live_rec
            except StaleMarketDataError as e:
                logger.warning("Live recommendation skipped due to stale market data: %s", e)
                live_rec = None

            # 13. NOTIFICATION DISPATCHING
            pos_info = review_res.get("paper_position", {})
            self.notifications.notify_paper_trade_initiated(
                setup=executed_setup,
                position_data=pos_info,
                now=ts,
            )
            fill_p = float(pos_info.get("fill_price") or entry_p)
            fee_val = float(pos_info.get("entry_fees") or 0.0)
            slip_val = float(pos_info.get("entry_slippage_cost") or 0.0)
            self.notifications.notify_paper_trade_filled(
                trade_id=str(pos_info.get("trade_id") or opp_id),
                symbol=target_sym,
                fill_price=fill_p,
                quantity=calculated_qty,
                slippage_cost=slip_val,
                fees=fee_val,
                now=ts,
            )

            if live_rec is not None:
                self.notifications.notify_live_recommendation(
                    recommendation=live_rec,
                    now=ts,
                )

            self._execution_history.append({
                "timestamp": ts.isoformat(),
                "opportunity_id": opp_id,
                "symbol": target_sym,
                "action": "AUTONOMOUS_PAPER_FILL",
                "trade_id": pos_info.get("trade_id"),
                "recommendation_id": live_rec.recommendation_id if live_rec else None,
                "fill_price": fill_p,
                "quantity": calculated_qty,
            })

            self._persist()
            return executed_setup, live_rec, None

    def _record_rejection(self, symbol: str, reason: str, ts: datetime) -> None:
        """Record and audit setup rejection fail-closed."""
        record = {
            "timestamp": ts.isoformat(),
            "symbol": symbol,
            "reason": reason,
            "status": "REJECTED",
        }
        self._rejected_setups.append(record)
        # Notify rejection if it was a near-candidate with active gating failure
        if "Gates" in reason or "Loss limit" in reason or "Gross exposure" in reason:
            try:
                self.notifications.notify_paper_trade_rejected(symbol=symbol, reason=reason, now=ts)
            except Exception:
                pass
        self._persist()

    def process_market_tick(
        self,
        symbol: str,
        current_price: float,
        *,
        market_regime: str = "TRENDING",
        news_status: str = "CLEAR",
        market_session: str = "OPEN",
        candle: Mapping[str, Any] | None = None,
        now: datetime | None = None,
    ) -> list[TradeOutcome]:
        """Continuous Post-Trade Intelligence and automated simulated exit processing."""
        ts = now or datetime.now(timezone.utc)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)

        target_sym = symbol.strip().upper()
        with self._lock:
            # 1. Run monitoring assessment if position open
            pos = self.bridge.exit_engine.get_open_position(target_sym)
            if pos is not None:
                assessment = self.monitor.evaluate_position(
                    position=pos,
                    current_price=current_price,
                    market_regime=market_regime,
                    news_status=news_status,
                    market_session=market_session,
                    candle=candle,
                    now=ts,
                )
                self._post_trade_assessments[target_sym] = assessment

                # Notify on risk warnings
                if assessment.status in (MonitoringStatus.RISK_WARNING, MonitoringStatus.THESIS_INVALIDATED):
                    self.notifications.notify_risk_warning(
                        trade_id=pos.trade_id,
                        symbol=target_sym,
                        assessment=assessment,
                        now=ts,
                    )

            # 2. Feed candle to bridge for simulated exit execution
            closed_outcomes: list[TradeOutcome] = []
            if candle is not None and self.bridge.exit_engine.has_open_position(target_sym):
                closed_outcomes = self.bridge.process_candle(candle)
                for outcome in closed_outcomes:
                    reason = self.bridge.exit_engine.exit_reasons.get(outcome.symbol, ExitReason.SESSION_CLOSE)
                    self.notifications.notify_stop_or_target_reached(
                        trade_id=str(outcome.symbol),
                        symbol=target_sym,
                        level_hit=reason.value,
                        price=outcome.exit_price,
                        now=ts,
                    )
                    self.notifications.notify_paper_trade_closed(
                        trade_id=str(outcome.symbol),
                        symbol=target_sym,
                        exit_price=outcome.exit_price,
                        net_pnl=outcome.net_pnl,
                        fees=outcome.fees,
                        holding_minutes=outcome.holding_minutes,
                        reason=reason.value,
                        now=ts,
                    )

            if closed_outcomes:
                self._persist()
            return closed_outcomes

    def acknowledge_recommendation(
        self,
        recommendation_id: str,
        *,
        acknowledged_by: str = "human_operator",
        now: datetime | None = None,
    ) -> bool:
        """Mark a live trade recommendation as acknowledged by the operator."""
        ts = now or datetime.now(timezone.utc)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)

        with self._lock:
            rec = self._recommendations.get(recommendation_id)
            if rec is None:
                return False

            updated = LiveTradeRecommendation(
                recommendation_id=rec.recommendation_id,
                opportunity_id=rec.opportunity_id,
                symbol=rec.symbol,
                exchange=rec.exchange,
                direction=rec.direction,
                suggested_entry=rec.suggested_entry,
                entry_range_low=rec.entry_range_low,
                entry_range_high=rec.entry_range_high,
                stop_loss=rec.stop_loss,
                target_1=rec.target_1,
                target_2=rec.target_2,
                risk_reward=rec.risk_reward,
                suggested_quantity=rec.suggested_quantity,
                reference_capital=rec.reference_capital,
                estimated_capital_required=rec.estimated_capital_required,
                estimated_max_loss=rec.estimated_max_loss,
                estimated_charges=rec.estimated_charges,
                estimated_slippage_bps=rec.estimated_slippage_bps,
                signal_confidence=rec.signal_confidence,
                news_risk_status=rec.news_risk_status,
                market_regime=rec.market_regime,
                data_freshness=rec.data_freshness,
                feed_provenance=rec.feed_provenance,
                created_at=rec.created_at,
                valid_until=rec.valid_until,
                invalidation_conditions=rec.invalidation_conditions,
                label=rec.label,
                human_action=RecommendationAction.ACKNOWLEDGED,
                acknowledged_at=ts.isoformat(),
                acknowledged_by=acknowledged_by,
                live_broker_locked=True,
                broker_orders_dispatched=0,
            )
            self._recommendations[recommendation_id] = updated
            self._persist()
            return True

    def scan_universe(
        self,
        snapshots: Mapping[str, Mapping[str, Any]],
        *,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Iterate all supported symbols and autonomously execute eligible setups."""
        ts = now or datetime.now(timezone.utc)
        results: dict[str, Any] = {
            "scanned_count": 0,
            "executed": [],
            "rejected": [],
            "timestamp": ts.isoformat(),
        }

        for sym in self.config.supported_symbols:
            snap = snapshots.get(sym)
            if not snap:
                continue
            results["scanned_count"] += 1
            opp, rec, rej = self.evaluate_candidate(sym, snap, now=ts)
            if opp and opp.status == OpportunityStatus.EXECUTED:
                results["executed"].append({
                    "symbol": sym,
                    "opportunity_id": opp.opportunity_id,
                    "recommendation_id": rec.recommendation_id if rec else None,
                })
            else:
                results["rejected"].append({
                    "symbol": sym,
                    "reason": rej,
                })

        return results

    def get_workspace_state(self) -> dict[str, Any]:
        """Assemble full autonomous trading workspace state."""
        with self._lock:
            open_positions = self.bridge.get_open_positions()
            account = self.bridge.get_account_payload()
            orders = self.bridge.get_orders()
            outcomes = self.bridge.get_outcomes()

            active_opps = [o.as_dict() for o in self._opportunities.values()]
            recs = [r.as_dict() for r in self._recommendations.values()]
            pending_recs = [r for r in recs if r.get("human_action") == "PENDING_REVIEW"]

            assessments = {
                k: v.as_dict() for k, v in self._post_trade_assessments.items()
            }

            return {
                "authority": self.authority,
                "live_broker_locked": self.live_broker_locked,
                "broker_orders_dispatched": self.broker_orders_dispatched,
                "p4_holdout_status": self.p4_holdout_status,
                "active_opportunities": active_opps,
                "active_paper_positions": open_positions,
                "live_trade_recommendations": recs,
                "pending_human_decisions": pending_recs,
                "paper_account": account,
                "paper_orders": orders,
                "paper_outcomes": outcomes,
                "post_trade_assessments": assessments,
                "execution_history": self._execution_history,
                "rejected_setups": self._rejected_setups[-50:],
                "config": {
                    "max_open_positions": self.config.max_open_positions,
                    "max_daily_loss": self.config.max_daily_loss,
                    "max_gross_exposure": self.config.max_gross_exposure,
                    "reference_capital": self.config.reference_capital,
                    "supported_symbols": list(self.config.supported_symbols),
                },
            }
