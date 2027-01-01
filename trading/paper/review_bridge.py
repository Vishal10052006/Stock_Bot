"""Desktop Review-to-Paper Execution Bridge.

Connects human decision authority in the desktop review workflow (POST /api/review)
to the authoritative PaperExitEngine and persistent paper session storage.

Enforces:
1. Candidate eligibility, gate approvals, freshness, and geometric consistency before ACCEPT.
2. Idempotent acceptance: repeated ACCEPT on the same candidate does not create duplicates.
3. Creation of exactly one paper position and paper order on valid ACCEPT.
4. REJECT records human rejection without creating any paper position or order.
5. Continuous causal candle evaluation via PaperExitEngine (MAE/MFE, Target, Stop-Loss, Cutoff).
6. Conservative same-candle ambiguity fail-closed to STOP_LOSS.
7. End-of-day market session cutoff (15:15 IST).
8. Full persistence and restart rehydration across sessions.
9. Strict Live Broker Lock (STOCK_BOT_LIVE_BROKER_ENABLED=false, zero broker orders).
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
import json
import math
from pathlib import Path
import threading
from typing import Any, Mapping, Sequence
from uuid import uuid4

import pandas as pd

from journal.manual_review import (
    ManualOutcomeRecord,
    ManualOutcomeStatus,
    ManualReviewAction,
    ManualReviewJournal,
    ManualReviewRecord,
)
from analysis.error_analysis import TradeErrorAnalyzer
from analysis.outcome_diagnostics import (
    DiagnosticClassification,
    TradeDiagnosisResult,
    TradeLossDiagnoser,
)
from journal.attribution_adapter import OutcomeAttributionAdapter
from journal.models import TradeDecisionRecord, TradeJournalRecord
from journal.store import DuplicateJournalRecordError, TradeJournalStore
from learning.engine import LearningEngine
from learning.experience import audit_journal_linkage, build_trade_experience
from paper.runtime import PaperOrder, PaperOrderStatus
from trading.paper.exit_engine import ExitReason, PaperExitEngine, PaperPosition
from trading.paper.lifecycle import TradeLifecycleStatus, TradeOutcome
from trading.risk.kill_switch import AuthoritativeKillSwitch, KillSwitchStatus
from trading.strategy.models import StrategyDirection
from v1_signal.contracts import V1SignalContract


class PaperReviewBridge:
    """Bridges human review decisions to simulated paper execution and exit tracking."""

    def __init__(
        self,
        *,
        session_id: str = "LOCAL-REVIEW",
        base_dir: Path | str = ".stock_bot_runtime/sessions",
        fee_bps: float = 5.0,
        slippage_bps: float = 2.0,
        session_cutoff_time: str = "15:15",
        max_holding_bars: int = 75,
        exit_engine: PaperExitEngine | None = None,
    ) -> None:
        self.session_id = session_id.strip() or "LOCAL-REVIEW"
        self.session_dir = Path(base_dir) / self.session_id
        self.session_dir.mkdir(parents=True, exist_ok=True)

        self.orders_file = self.session_dir / "orders.json"
        self.positions_file = self.session_dir / "paper_positions.json"
        self.outcomes_file = self.session_dir / "paper_trade_outcomes.json"
        self.metadata_file = self.session_dir / "paper_bridge_metadata.json"
        self.journal_file = self.session_dir / "trade_journal.jsonl"
        self.diagnostics_file = self.session_dir / "outcome_diagnostics.jsonl"
        self.learning_experiences_file = self.session_dir / "learning_experiences.jsonl"
        self.journal_store = TradeJournalStore(self.journal_file)

        self._lock = threading.RLock()
        self.exit_engine = exit_engine or PaperExitEngine(
            fee_bps=fee_bps,
            slippage_bps=slippage_bps,
            max_holding_bars=max_holding_bars,
            session_cutoff_time=session_cutoff_time,
        )

        self._orders: list[dict[str, Any]] = []
        self._outcomes: list[dict[str, Any]] = []
        self._active_trade_meta: dict[str, dict[str, Any]] = {}
        self._attributed_trade_ids: set[str] = set()
        self._diagnostics: list[dict[str, Any]] = []
        self._learning_experiences: list[dict[str, Any]] = []

        with self._lock:
            self._rehydrate()

    def _atomic_write_json(self, path: Path, data: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = path.with_suffix(".tmp")
        tmp_path.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
        tmp_path.replace(path)

    def _rehydrate(self) -> None:
        """Rehydrate state from persistent runtime storage across restarts."""
        # 1. Orders
        if self.orders_file.exists():
            try:
                loaded_orders = json.loads(self.orders_file.read_text(encoding="utf-8"))
                if isinstance(loaded_orders, list):
                    self._orders = loaded_orders
            except Exception:
                self._orders = []

        # 2. Outcomes
        if self.outcomes_file.exists():
            try:
                loaded_outcomes = json.loads(self.outcomes_file.read_text(encoding="utf-8"))
                if isinstance(loaded_outcomes, list):
                    self._outcomes = loaded_outcomes
            except Exception:
                self._outcomes = []

        # 3. Active trade metadata
        if self.metadata_file.exists():
            try:
                loaded_meta = json.loads(self.metadata_file.read_text(encoding="utf-8"))
                if isinstance(loaded_meta, dict):
                    self._active_trade_meta = loaded_meta
            except Exception:
                self._active_trade_meta = {}

        # 4. Open positions
        if self.positions_file.exists():
            try:
                loaded_positions = json.loads(self.positions_file.read_text(encoding="utf-8"))
                if isinstance(loaded_positions, list):
                    for pos_dict in loaded_positions:
                        sym = str(pos_dict.get("symbol", "")).strip().upper()
                        if not sym or sym in self.exit_engine._open_positions:
                            continue
                        try:
                            dir_str = str(pos_dict.get("direction", "LONG")).upper()
                            direction = (
                                StrategyDirection.LONG
                                if ("LONG" in dir_str or "BUY" in dir_str)
                                else StrategyDirection.SHORT
                            )
                            entry_dt = pd.Timestamp(pos_dict.get("entry_time"))
                            if entry_dt.tzinfo is None:
                                entry_dt = entry_dt.tz_localize("UTC")

                            pos = PaperPosition(
                                trade_id=str(pos_dict.get("trade_id", f"PT-{sym}")),
                                symbol=sym,
                                direction=direction,
                                entry_time=entry_dt,
                                fill_price=float(pos_dict.get("fill_price", pos_dict.get("entry_price", 100.0))),
                                requested_price=float(pos_dict.get("requested_price", 100.0)),
                                quantity=float(pos_dict.get("quantity", 1.0)),
                                stop_price=float(pos_dict.get("stop_price", pos_dict.get("stop_loss", 90.0))),
                                target_price=float(pos_dict.get("target_price", pos_dict.get("target", 110.0))),
                                entry_fees=float(pos_dict.get("entry_fees", 0.0)),
                                entry_slippage_cost=float(pos_dict.get("entry_slippage_cost", 0.0)),
                                strategy_version=str(pos_dict.get("strategy_version", "STRAT-v1.0")),
                                mae=float(pos_dict.get("mae", 0.0)),
                                mfe=float(pos_dict.get("mfe", 0.0)),
                                bars_held=int(pos_dict.get("bars_held", 0)),
                            )
                            self.exit_engine._open_positions[sym] = pos
                        except Exception:
                            pass
            except Exception:
                pass

        # 5. Attributed trade IDs from journal store
        try:
            for outcome_record in self.journal_store.read_all():
                self._attributed_trade_ids.add(outcome_record.trade_id)
        except Exception:
            pass

        # 6. Diagnostics
        if self.diagnostics_file.exists():
            try:
                diag_lines = [
                    json.loads(line)
                    for line in self.diagnostics_file.read_text(encoding="utf-8").splitlines()
                    if line.strip()
                ]
                self._diagnostics = diag_lines
                for d in diag_lines:
                    tid = d.get("trade_id")
                    if tid:
                        self._attributed_trade_ids.add(tid)
            except Exception:
                self._diagnostics = []

        # 7. Learning experiences
        if self.learning_experiences_file.exists():
            try:
                self._learning_experiences = [
                    json.loads(line)
                    for line in self.learning_experiences_file.read_text(encoding="utf-8").splitlines()
                    if line.strip()
                ]
            except Exception:
                self._learning_experiences = []

    def _persist(self) -> None:
        """Persist current orders, positions, outcomes, and metadata atomically."""
        self._atomic_write_json(self.orders_file, self._orders)
        self._atomic_write_json(self.outcomes_file, self._outcomes)
        self._atomic_write_json(self.metadata_file, self._active_trade_meta)

        open_pos_list = []
        for pos in self.exit_engine.all_open_positions():
            meta = self._active_trade_meta.get(pos.symbol, {})
            open_pos_list.append({
                "trade_id": pos.trade_id,
                "symbol": pos.symbol,
                "direction": pos.direction.value,
                "entry_time": pos.entry_time.isoformat(),
                "fill_price": pos.fill_price,
                "requested_price": pos.requested_price,
                "quantity": pos.quantity,
                "stop_price": pos.stop_price,
                "stop_loss": pos.stop_price,
                "target_price": pos.target_price,
                "target": pos.target_price,
                "entry_fees": pos.entry_fees,
                "entry_slippage_cost": pos.entry_slippage_cost,
                "strategy_version": pos.strategy_version,
                "mae": pos.mae,
                "mfe": pos.mfe,
                "bars_held": pos.bars_held,
                "status": "OPEN",
                "review_id": meta.get("review_id"),
                "signal_id": meta.get("signal_id"),
            })
        self._atomic_write_json(self.positions_file, open_pos_list)

    @classmethod
    def _resolve_snapshot_dict(cls, snapshot: dict[str, Any] | Path | str) -> dict[str, Any]:
        if isinstance(snapshot, (str, Path)):
            p = Path(snapshot)
            if not p.exists():
                raise ValueError(f"Snapshot file not found: {p}")
            return json.loads(p.read_text(encoding="utf-8"))
        if isinstance(snapshot, dict):
            return snapshot
        raise ValueError("snapshot must be a dictionary or valid file path")

    @staticmethod
    def _final_selected_symbol(snapshot: dict[str, Any], requested_symbol: str | None = None) -> str | None:
        """Return the symbol authorized for V1 human review."""
        views = snapshot.get("views", {}) if isinstance(snapshot.get("views"), dict) else {}
        req = requested_symbol.strip().upper() if requested_symbol else None
        if req:
            v1_sigs = views.get("v1_signals", {})
            cand_sig = v1_sigs.get(req) if isinstance(v1_sigs, dict) else None
            if cand_sig and isinstance(cand_sig, dict):
                gates = cand_sig.get("gates", {})
                sig_val = cand_sig.get("signal")
                if (gates.get("approved") or cand_sig.get("setup_status") in ("VALID_SETUP", "CONFIRMED")) and sig_val in ("BUY", "SHORT", "SELL"):
                    return req
            selected_cands = views.get("final_candidate", {}).get("selected_candidates", [])
            if isinstance(selected_cands, list):
                for c in selected_cands:
                    if isinstance(c, dict) and c.get("symbol") == req:
                        if c.get("gates", {}).get("approved") or c.get("status") in ("CONFIRMED", "VALID_SETUP"):
                            return req

        setup = snapshot.get("final_trade_setup")
        if not isinstance(setup, dict):
            setup = views.get("final_trade_setup")
        if not isinstance(setup, dict):
            setup = views.get("final_candidate", {}).get("selected")
        if isinstance(setup, dict):
            status = setup.get("status")
            if status in ("VALID_SETUP", "CONFIRMED") or setup.get("gates", {}).get("approved"):
                sym = str(setup.get("symbol", "")).strip().upper()
                if sym:
                    return sym
        return None

    def handle_review(
        self,
        *,
        action: str | ManualReviewAction,
        snapshot: dict[str, Any] | Path | str,
        symbol: str | None = None,
        reviewed_at: datetime | None = None,
        review_note: str = "",
        journal: ManualReviewJournal | None = None,
        audit_log: Any = None,
    ) -> dict[str, Any]:
        """Validate candidate and execute human review decision with paper execution."""
        with self._lock:
            # 1. Action validation
            action_str = str(action.value if isinstance(action, Enum) else action).strip().upper()
            if action_str not in {item.value for item in ManualReviewAction}:
                raise ValueError("action must be ACCEPT or REJECT")

            snap_data = self._resolve_snapshot_dict(snapshot)
            views = snap_data.get("views", {}) if isinstance(snap_data.get("views"), dict) else {}
            market = snap_data.get("market") or views.get("market") or {}

            # 2. Candidate symbol resolution
            req_symbol = str(symbol or "").strip().upper() or None
            final_symbol = self._final_selected_symbol(snap_data, requested_symbol=req_symbol)
            if final_symbol is None:
                raise ValueError("review blocked: no VALID_SETUP final trade candidate is available")
            if req_symbol is not None and req_symbol != final_symbol:
                raise ValueError(
                    f"review blocked: {req_symbol} is not the final selected candidate; "
                    f"current final candidate is {final_symbol}"
                )

            target_symbol = req_symbol or final_symbol
            final_setup = snap_data.get("final_trade_setup") or views.get("final_trade_setup") or {}

            # 3. Extract V1 signal
            v1_payload = None
            signals = views.get("v1_signals", {})
            if isinstance(signals, dict) and target_symbol in signals:
                v1_payload = signals[target_symbol]
            if v1_payload is None:
                v1_payload = snap_data.get("v1_signal") or views.get("v1_signal")

            if not isinstance(v1_payload, dict):
                raise ValueError(f"no current V1 signal for symbol: {target_symbol}")

            signal = V1SignalContract.from_dict(v1_payload)
            if signal.symbol.strip().upper() != target_symbol:
                raise ValueError("review blocked: final candidate and V1 signal symbols do not match")

            # 4. Resolve reviewed_at timestamp
            if reviewed_at is None:
                reviewed_at = datetime.now(timezone.utc)
            elif reviewed_at.tzinfo is None:
                reviewed_at = reviewed_at.replace(tzinfo=timezone.utc)

            # 5. Candidate Setup & Pre-Trade Safety Gates Validation
            setup_status = str(
                final_setup.get("status")
                or v1_payload.get("setup_status")
                or "OBSERVING"
            ).upper()

            # Gates extraction
            gates_info = (
                final_setup.get("gates")
                or v1_payload.get("gates")
                or snap_data.get("safety", {}).get("gates")
                or views.get("risk", {}).get("gates")
                or {}
            )
            gates_failed = list(gates_info.get("failed", []))
            gates_approved = bool(gates_info.get("approved", True if not gates_failed else False))

            # Freshness extraction
            candle_age = market.get("candle_age_seconds")
            freshness_state = str(market.get("freshness_state") or "").upper().strip()

            # Geometry extraction
            entry_price = float(final_setup.get("entry") if final_setup.get("entry") is not None else signal.entry)
            stop_loss = float(final_setup.get("stop_loss") if final_setup.get("stop_loss") is not None else signal.stop_loss)
            target_price = float(final_setup.get("target") if final_setup.get("target") is not None else signal.target)
            risk_reward = float(final_setup.get("risk_reward") if final_setup.get("risk_reward") is not None else signal.risk_reward)
            direction_name = str(final_setup.get("direction") or signal.signal.name or "LONG").upper()
            direction = (
                StrategyDirection.LONG
                if ("LONG" in direction_name or "BUY" in direction_name)
                else StrategyDirection.SHORT
            )

            # Strict pre-trade validation only enforced for ACCEPT
            if action_str == ManualReviewAction.ACCEPT.value:
                if signal.is_expired:
                    raise ValueError("expired V1 signals cannot be accepted")

                if setup_status not in ("VALID_SETUP", "CONFIRMED"):
                    raise ValueError(
                        f"review blocked: candidate setup status is '{setup_status}', must be VALID_SETUP or CONFIRMED"
                    )

                if not gates_approved or gates_failed:
                    raise ValueError(f"review blocked: safety gates failed: {gates_failed}")

                if freshness_state in ("STALE", "UNAVAILABLE", "MARKET_CLOSED", "OFFLINE", "FEED_ERROR"):
                    raise ValueError(f"review blocked: market data state is {freshness_state}")

                if candle_age is not None and float(candle_age) > 300.0:
                    raise ValueError(f"review blocked: market data is stale (candle age {candle_age}s > 300s)")

                # Geometry checks
                if entry_price <= 0 or stop_loss <= 0 or target_price <= 0:
                    raise ValueError(
                        f"review blocked: non-positive price levels: entry={entry_price}, stop={stop_loss}, target={target_price}"
                    )

                if direction is StrategyDirection.LONG:
                    if not (stop_loss < entry_price < target_price):
                        raise ValueError(
                            f"review blocked: invalid LONG geometry: stop_loss ({stop_loss}) must be < entry ({entry_price}) < target ({target_price})"
                        )
                else:
                    if not (target_price < entry_price < stop_loss):
                        raise ValueError(
                            f"review blocked: invalid SHORT geometry: target ({target_price}) must be < entry ({entry_price}) < stop_loss ({stop_loss})"
                        )

                if risk_reward < 1.0:
                    raise ValueError(f"review blocked: risk_reward ({risk_reward:.2f}) must be >= 1.0")

                # Risk Engine consistency & fail-closed gate
                risk_panel = snap_data.get("risk") or views.get("risk")
                if risk_panel is not None and isinstance(risk_panel, dict):
                    risk_status = str(risk_panel.get("status") or "").upper()
                    if risk_status != "APPROVED":
                        raise ValueError(f"review blocked: risk gate status is {risk_status or 'UNKNOWN'}")

                    gross_exp = (
                        risk_panel.get("gross_exposure")
                        if risk_panel.get("gross_exposure") is not None
                        else risk_panel.get("exposure")
                    )
                    if gross_exp is None or (
                        isinstance(gross_exp, (int, float)) and not math.isfinite(float(gross_exp))
                    ):
                        raise ValueError("review blocked: gross exposure is unavailable or invalid")

                    daily_loss = risk_panel.get("daily_loss")
                    if daily_loss is None or (
                        isinstance(daily_loss, (int, float)) and not math.isfinite(float(daily_loss))
                    ):
                        raise ValueError("review blocked: daily loss tracking is unavailable or invalid")

                    ks_val = str(risk_panel.get("kill_switch") or "").upper()
                    if "UNKNOWN" in ks_val or "ACTIVE" in ks_val:
                        raise ValueError(f"review blocked: kill switch is {ks_val} (fail-closed)")

                if AuthoritativeKillSwitch.instance().status == KillSwitchStatus.ACTIVE:
                    raise ValueError("review blocked: authoritative kill switch is ACTIVE")

            # 6. Record review in Journal
            review_record: ManualReviewRecord | None = None
            if journal is not None:
                review_record = journal.record_review(
                    signal,
                    action=ManualReviewAction(action_str),
                    reviewed_at=reviewed_at,
                    review_note=review_note,
                )
                review_id = review_record.review_id
            else:
                review_id = f"REV-{target_symbol}-{int(reviewed_at.timestamp())}"

            # 7. Audit log recording
            if audit_log is not None and hasattr(audit_log, "record"):
                try:
                    from jarvis.core.audit import AuditEventType
                    ev_type = (
                        AuditEventType.APPROVAL_GRANTED
                        if action_str == ManualReviewAction.ACCEPT.value
                        else AuditEventType.APPROVAL_REJECTED
                    )
                    audit_log.record(
                        event_id=f"REV-{review_id}",
                        event_type=ev_type,
                        subject=f"v1_signal:{target_symbol}",
                        outcome="ACCEPTED" if action_str == ManualReviewAction.ACCEPT.value else "REJECTED",
                        details={
                            "review_id": review_id,
                            "signal_id": signal.signal_id,
                            "symbol": target_symbol,
                            "action": action_str,
                            "reviewed_at": reviewed_at.isoformat(),
                            "broker_order": False,
                            "live_broker_locked": True,
                        },
                    )
                except Exception:
                    pass

            # 8. Handle REJECT
            if action_str == ManualReviewAction.REJECT.value:
                return {
                    "review_id": review_id,
                    "signal_id": signal.signal_id,
                    "symbol": target_symbol,
                    "action": "REJECT",
                    "status": "REJECTED",
                    "reviewed_at": reviewed_at.isoformat(),
                    "review_note": review_note,
                    "paper_position": None,
                    "paper_order": None,
                    "live_broker_locked": True,
                    "broker_orders_count": 0,
                }

            # 9. Handle ACCEPT — Idempotency Check
            if self.exit_engine.has_open_position(target_symbol):
                existing_pos = self.exit_engine.get_open_position(target_symbol)
                existing_meta = self._active_trade_meta.get(target_symbol, {})
                existing_orders = [o for o in self._orders if o.get("trade_id") == existing_pos.trade_id]
                existing_order = existing_orders[0] if existing_orders else None
                return {
                    "review_id": review_id,
                    "signal_id": signal.signal_id,
                    "trade_id": existing_pos.trade_id,
                    "symbol": target_symbol,
                    "action": "ACCEPT",
                    "status": "ALREADY_OPEN",
                    "paper_position": {
                        "trade_id": existing_pos.trade_id,
                        "symbol": existing_pos.symbol,
                        "direction": existing_pos.direction.value,
                        "entry_time": existing_pos.entry_time.isoformat(),
                        "fill_price": existing_pos.fill_price,
                        "requested_price": existing_pos.requested_price,
                        "quantity": existing_pos.quantity,
                        "stop_loss": existing_pos.stop_price,
                        "target": existing_pos.target_price,
                        "mae": existing_pos.mae,
                        "mfe": existing_pos.mfe,
                        "bars_held": existing_pos.bars_held,
                        "status": "OPEN",
                    },
                    "paper_order": existing_order,
                    "live_broker_locked": True,
                    "broker_orders_count": 0,
                }

            # 10. Execute Simulated Paper Order Fill
            quantity = float(final_setup.get("quantity") or 1.0)
            adverse_slip = self.exit_engine.slippage_bps / 10_000.0
            fee_rate = self.exit_engine.fee_bps / 10_000.0

            if direction is StrategyDirection.LONG:
                fill_price = round(entry_price * (1.0 + adverse_slip), 2)
            else:
                fill_price = round(entry_price * (1.0 - adverse_slip), 2)

            slippage_cost = round(abs(fill_price - entry_price) * quantity, 2)
            fees = round(fill_price * quantity * fee_rate, 2)

            trade_id = f"PT-{target_symbol}-{reviewed_at.strftime('%Y%m%d%H%M%S')}-{uuid4().hex[:8]}"
            order_id = f"SIM-{target_symbol}-{int(reviewed_at.timestamp())}"

            entry_pd_ts = pd.Timestamp(reviewed_at)
            order = PaperOrder(
                timestamp=entry_pd_ts,
                symbol=target_symbol,
                direction=direction,
                requested_price=entry_price,
                fill_price=fill_price,
                quantity=quantity,
                status=PaperOrderStatus.FILLED,
                fees=fees,
                slippage_cost=slippage_cost,
                reason="OPERATOR_ACCEPTED",
            )

            # Register position in exit engine
            pos = self.exit_engine.open_position(
                order,
                stop_price=stop_loss,
                target_price=target_price,
                trade_id=trade_id,
                strategy_version=signal.provenance.get("strategy_version", "STRAT-v1.0") if signal.provenance else "STRAT-v1.0",
            )

            # Record order
            order_record = {
                "status": "FILLED",
                "order_id": order_id,
                "client_order_id": f"CL-{order_id}",
                "trade_id": trade_id,
                "review_id": review_id,
                "symbol": target_symbol,
                "side": "BUY" if direction is StrategyDirection.LONG else "SELL",
                "direction": direction.value,
                "quantity": quantity,
                "order_type": "MARKET",
                "requested_price": entry_price,
                "filled_price": fill_price,
                "fill_price": fill_price,
                "stop_loss": stop_loss,
                "target": target_price,
                "fee": fees,
                "fees": fees,
                "slippage": slippage_cost,
                "slippage_cost": slippage_cost,
                "mode": "SIMULATED",
                "executed_at": reviewed_at.isoformat(),
                "setup_id": signal.signal_id,
                "message": f"Paper order filled: {'BUY' if direction is StrategyDirection.LONG else 'SELL'} {quantity} {target_symbol} @ ₹{fill_price:.2f}",
            }
            self._orders.append(order_record)

            # Decision-time regime and provenance
            decision_regime = (
                market.get("regime")
                or snap_data.get("views", {}).get("market_regime")
                or (signal.provenance.get("market_regime") if signal.provenance else None)
            )
            model_ver = signal.provenance.get("model_version") if signal.provenance else None
            risk_ver = signal.provenance.get("risk_version") if signal.provenance else None
            strat_ver = signal.provenance.get("strategy_version", "STRAT-v1.0") if signal.provenance else "STRAT-v1.0"
            news_ev = (
                snap_data.get("views", {}).get("news_risk")
                or snap_data.get("news_risk")
                or (signal.provenance.get("news_evidence") if signal.provenance else None)
            )

            # Sanitize features for TradeDecisionRecord
            # Sanitize features for TradeDecisionRecord
            sanitized_features = {}
            raw_feats = dict(
                v1_payload.get("features", {})
                or (v1_payload.get("prediction_evidence", {}).get("features") if isinstance(v1_payload.get("prediction_evidence"), dict) else None)
                or (signal.prediction_evidence.get("features") if signal and signal.prediction_evidence else None)
                or getattr(signal, "technical_evidence", None)
                or getattr(signal, "indicators", None)
                or {}
            )
            for k, v in raw_feats.items():
                if isinstance(v, (int, float)) and math.isfinite(v):
                    sanitized_features[k] = float(v)
                elif isinstance(v, dict):
                    for sk, sv in v.items():
                        if isinstance(sv, (int, float)) and math.isfinite(sv):
                            sanitized_features[f"{k}_{sk}"] = float(sv)

            decision_record = TradeDecisionRecord(
                trade_id=trade_id,
                timestamp=reviewed_at,
                symbol=target_symbol,
                direction=direction.value,
                market_regime=decision_regime,
                features=sanitized_features,
                model_version=model_ver,
                probability=float(signal.confidence) if signal.confidence is not None else None,
                entry=entry_price,
                stop=stop_loss,
                target=target_price,
                position_size=quantity,
                failure_reason=None,
                strategy_version=strat_ver,
                risk_version=risk_ver,
                execution_version="SIMULATED-PAPER-v1.0",
                provenance={
                    "review_id": review_id,
                    "signal_id": signal.signal_id,
                    "review_note": review_note,
                    "acceptance_timestamp": reviewed_at.isoformat(),
                    "gates": gates_info,
                    "news_evidence": news_ev,
                },
            )
            try:
                self.journal_store.append(decision_record)
            except DuplicateJournalRecordError:
                pass

            self._active_trade_meta[target_symbol] = {
                "trade_id": trade_id,
                "review_id": review_id,
                "signal_id": signal.signal_id,
                "symbol": target_symbol,
                "direction": direction.value,
                "entry_price": entry_price,
                "stop_loss": stop_loss,
                "target": target_price,
                "quantity": quantity,
                "risk_reward": risk_reward,
                "market_regime": decision_regime,
                "probability": float(signal.confidence) if signal.confidence is not None else None,
                "strategy_version": strat_ver,
                "model_version": model_ver,
                "risk_version": risk_ver,
                "execution_version": "SIMULATED-PAPER-v1.0",
                "features": sanitized_features,
                "gates": gates_info,
                "news_evidence": news_ev,
                "created_at": reviewed_at.isoformat(),
                "order_id": order_id,
                "review_note": review_note,
                "reviewed_at": reviewed_at.isoformat(),
            }

            self._persist()

            return {
                "review_id": review_id,
                "signal_id": signal.signal_id,
                "trade_id": trade_id,
                "symbol": target_symbol,
                "action": "ACCEPT",
                "status": "OPEN",
                "reviewed_at": reviewed_at.isoformat(),
                "review_note": review_note,
                "paper_position": {
                    "trade_id": pos.trade_id,
                    "symbol": pos.symbol,
                    "direction": pos.direction.value,
                    "entry_time": pos.entry_time.isoformat(),
                    "fill_price": pos.fill_price,
                    "requested_price": pos.requested_price,
                    "quantity": pos.quantity,
                    "stop_loss": pos.stop_price,
                    "stop_price": pos.stop_price,
                    "target": pos.target_price,
                    "target_price": pos.target_price,
                    "entry_fees": pos.entry_fees,
                    "entry_slippage_cost": pos.entry_slippage_cost,
                    "mae": pos.mae,
                    "mfe": pos.mfe,
                    "bars_held": pos.bars_held,
                    "status": "OPEN",
                },
                "paper_order": order_record,
                "live_broker_locked": True,
                "broker_orders_count": 0,
            }

    def process_candle(
        self,
        candle: dict[str, Any] | Any,
        *,
        journal: ManualReviewJournal | None = None,
        force_session_close: bool = False,
    ) -> list[TradeOutcome]:
        """Feed a causal 5-minute candle to evaluate open positions and detect exits."""
        with self._lock:
            # 1. Extract symbol
            sym = str(getattr(candle, "symbol", None) or candle.get("symbol", "") if isinstance(candle, dict) else "").strip().upper()
            if not sym or not self.exit_engine.has_open_position(sym):
                return []

            # 2. Extract and validate prices
            try:
                open_p = float(getattr(candle, "open", None) if hasattr(candle, "open") else candle["open"])
                high_p = float(getattr(candle, "high", None) if hasattr(candle, "high") else candle["high"])
                low_p = float(getattr(candle, "low", None) if hasattr(candle, "low") else candle["low"])
                close_p = float(getattr(candle, "close", None) if hasattr(candle, "close") else candle["close"])
                raw_ts = getattr(candle, "timestamp", None) or candle["timestamp"]
                candle_ts = pd.Timestamp(raw_ts)
                if candle_ts.tzinfo is None:
                    candle_ts = candle_ts.tz_localize("UTC")
            except (KeyError, ValueError, TypeError):
                # Corrupt / missing data fails safe without crashing
                return []

            for p in (open_p, high_p, low_p, close_p):
                if not math.isfinite(p) or p <= 0:
                    return []

            # 3. Position entry time constraint
            pos = self.exit_engine.get_open_position(sym)
            if pos is not None and candle_ts < pos.entry_time:
                raise ValueError("candle timestamp cannot precede position entry time")

            meta = self._active_trade_meta.get(sym, {})
            pos_trade_id = pos.trade_id if pos else meta.get("trade_id")

            # 4. Delegate to exit engine
            outcomes = self.exit_engine.process_candle(
                candle,
                force_session_close=force_session_close,
            )

            if not outcomes:
                # Still open: update positions file with latest MAE / MFE / bars_held
                self._persist()
                return []

            # 5. Position Closed: Record exit lifecycle outcomes
            for outcome in outcomes:
                reason = self.exit_engine.exit_reasons.get(pos_trade_id, ExitReason.SESSION_CLOSE)
                outcome_dict = {
                    "trade_id": pos_trade_id,
                    "symbol": outcome.symbol,
                    "direction": outcome.direction.value,
                    "entry_time": outcome.entry_time.isoformat(),
                    "exit_time": outcome.exit_time.isoformat(),
                    "entry_price": outcome.entry_price,
                    "exit_price": outcome.exit_price,
                    "quantity": outcome.quantity,
                    "gross_pnl": outcome.gross_pnl,
                    "fees": outcome.fees,
                    "slippage_cost": outcome.slippage_cost,
                    "net_pnl": outcome.net_pnl,
                    "holding_minutes": outcome.holding_minutes,
                    "mae": outcome.mae,
                    "mfe": outcome.mfe,
                    "status": outcome.status.value,
                    "exit_reason": reason.value,
                    "review_id": meta.get("review_id"),
                    "signal_id": meta.get("signal_id"),
                }
                self._outcomes.append(outcome_dict)

                # Append SQUARED_OFF order
                squared_off_order = {
                    "status": "SQUARED_OFF",
                    "order_id": f"SIM-EXIT-{sym}-{int(outcome.exit_time.timestamp())}",
                    "client_order_id": f"CL-SIM-EXIT-{sym}-{int(outcome.exit_time.timestamp())}",
                    "trade_id": pos_trade_id,
                    "review_id": meta.get("review_id"),
                    "symbol": sym,
                    "side": "SELL" if outcome.direction is StrategyDirection.LONG else "BUY",
                    "direction": outcome.direction.value,
                    "quantity": outcome.quantity,
                    "entry_price": outcome.entry_price,
                    "exit_price": outcome.exit_price,
                    "gross_pnl": round(outcome.gross_pnl, 2),
                    "fee": round(outcome.fees, 2),
                    "fees": round(outcome.fees, 2),
                    "slippage": round(outcome.slippage_cost, 2),
                    "slippage_cost": round(outcome.slippage_cost, 2),
                    "net_pnl": round(outcome.net_pnl, 2),
                    "reason": reason.value,
                    "squared_off_at": outcome.exit_time.isoformat(),
                    "message": f"Position in {sym} squared off at ₹{outcome.exit_price:.2f}. PnL: ₹{outcome.net_pnl:+.2f} ({reason.value})",
                }
                self._orders.append(squared_off_order)

                # Record outcome to ManualReviewJournal if available
                if journal is not None and meta.get("review_id"):
                    try:
                        rev_id = meta["review_id"]
                        if journal.outcome_for_review(rev_id) is None:
                            res_class = (
                                "TARGET_HIT"
                                if reason is ExitReason.TARGET
                                else ("STOP_LOSS_HIT" if reason is ExitReason.STOP_LOSS else "SIDEWAYS")
                            )
                            journal_outcome = ManualOutcomeRecord(
                                outcome_id=f"OUT-{pos_trade_id[:20]}-{int(outcome.exit_time.timestamp())}",
                                review_id=rev_id,
                                signal_id=meta.get("signal_id", f"SIG-{sym}"),
                                observed_at=outcome.exit_time.to_pydatetime() if hasattr(outcome.exit_time, "to_pydatetime") else outcome.exit_time,
                                status=ManualOutcomeStatus.CLOSED,
                                execution_timestamp=outcome.entry_time.to_pydatetime() if hasattr(outcome.entry_time, "to_pydatetime") else outcome.entry_time,
                                entry_price=outcome.entry_price,
                                exit_timestamp=outcome.exit_time.to_pydatetime() if hasattr(outcome.exit_time, "to_pydatetime") else outcome.exit_time,
                                exit_price=outcome.exit_price,
                                quantity=outcome.quantity,
                                fees=outcome.fees,
                                slippage_cost=outcome.slippage_cost,
                                net_pnl=outcome.net_pnl,
                                note=f"Paper exit: {reason.value}",
                                result=res_class,
                            )
                            journal.record_outcome(journal_outcome)
                    except Exception as e:
                        import traceback
                        traceback.print_exc()

                # Outcome Attribution, Causal Audit, Loss Diagnosis, and Learning Loop
                if pos_trade_id and pos_trade_id not in self._attributed_trade_ids:
                    try:
                        review_rec = None
                        if journal and meta.get("review_id"):
                            try:
                                rev_id = meta["review_id"]
                                review_rec = next((r for r in journal.reviews() if r.review_id == rev_id), None)
                            except Exception:
                                review_rec = None

                        self._perform_closed_loop_attribution(
                            outcome=outcome,
                            trade_id=pos_trade_id,
                            meta=meta,
                            exit_reason=reason.value,
                            review_record=review_rec,
                        )
                    except Exception:
                        pass

                # Clean active trade metadata
                self._active_trade_meta.pop(sym, None)

            self._persist()
            return outcomes

    def process_snapshot(
        self,
        snapshot: dict[str, Any] | Path | str,
        *,
        journal: ManualReviewJournal | None = None,
    ) -> list[TradeOutcome]:
        """Inspect incoming snapshot for new candles and mark/exit active positions."""
        with self._lock:
            snap_data = self._resolve_snapshot_dict(snapshot)
            views = snap_data.get("views", {}) if isinstance(snap_data.get("views"), dict) else {}
            charts = views.get("charts", {}) if isinstance(views.get("charts"), dict) else {}

            all_outcomes: list[TradeOutcome] = []
            open_symbols = list(self.exit_engine._open_positions.keys())

            for sym in open_symbols:
                candles = charts.get(sym) or []
                if isinstance(candles, (list, tuple)) and candles:
                    latest_candle = dict(candles[-1])
                    latest_candle["symbol"] = sym
                    try:
                        outcomes = self.process_candle(latest_candle, journal=journal)
                        all_outcomes.extend(outcomes)
                    except Exception as e:
                        import traceback
                        traceback.print_exc()

            return all_outcomes

    def get_open_positions(self, prices: Mapping[str, float] | None = None) -> list[dict[str, Any]]:
        """Return list of active open positions with current unrealized PnL."""
        with self._lock:
            prices_dict = dict(prices or {})
            result = []
            for pos in self.exit_engine.all_open_positions():
                meta = self._active_trade_meta.get(pos.symbol, {})
                mark_price = prices_dict.get(pos.symbol.upper(), pos.fill_price)
                if pos.direction is StrategyDirection.LONG:
                    unrealized = (mark_price - pos.fill_price) * pos.quantity
                else:
                    unrealized = (pos.fill_price - mark_price) * pos.quantity

                result.append({
                    "trade_id": pos.trade_id,
                    "symbol": pos.symbol,
                    "direction": pos.direction.value,
                    "side": "BUY" if pos.direction is StrategyDirection.LONG else "SELL",
                    "entry_time": pos.entry_time.isoformat(),
                    "fill_price": pos.fill_price,
                    "average_price": pos.fill_price,
                    "requested_price": pos.requested_price,
                    "quantity": pos.quantity,
                    "mark_price": mark_price,
                    "current_price": mark_price,
                    "stop_price": pos.stop_price,
                    "stop_loss": pos.stop_price,
                    "target_price": pos.target_price,
                    "target": pos.target_price,
                    "unrealized_pnl": round(unrealized, 2),
                    "exposure": round(pos.quantity * mark_price, 2),
                    "entry_fees": pos.entry_fees,
                    "entry_slippage_cost": pos.entry_slippage_cost,
                    "mae": round(pos.mae, 2),
                    "mfe": round(pos.mfe, 2),
                    "bars_held": pos.bars_held,
                    "status": "OPEN",
                    "review_id": meta.get("review_id"),
                    "signal_id": meta.get("signal_id"),
                })
            return result

    def get_orders(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._orders)

    def get_outcomes(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._outcomes)

    def get_account_payload(
        self,
        prices: Mapping[str, float] | None = None,
        initial_equity: float = 100_000.0,
    ) -> dict[str, Any]:
        """Construct canonical account dictionary for desktop PaperAccountState."""
        with self._lock:
            positions = self.get_open_positions(prices=prices)
            orders = self.get_orders()

            closed_orders = [o for o in orders if str(o.get("status", "")).upper() == "SQUARED_OFF" or o.get("net_pnl") is not None]
            realized_pnl = sum(float(o.get("net_pnl", 0.0) or 0.0) for o in closed_orders)
            unrealized_pnl = sum(float(p.get("unrealized_pnl", 0.0) or 0.0) for p in positions)
            gross_exposure = sum(float(p.get("exposure", 0.0) or 0.0) for p in positions)
            cash = initial_equity + realized_pnl
            equity = cash + unrealized_pnl

            return {
                "orders": orders,
                "positions": positions,
                "initial_equity": initial_equity,
                "cash": round(cash, 2),
                "equity": round(equity, 2),
                "realized_pnl": round(realized_pnl, 2),
                "unrealized_pnl": round(unrealized_pnl, 2),
                "gross_exposure": round(gross_exposure, 2),
                "status": "ACTIVE" if (positions or orders) else "READY",
                "data_source": "PAPER_REVIEW_BRIDGE",
                "execution_state": "PAPER_ONLY",
                "reconciliation_state": "OBSERVED",
                "session_id": self.session_id,
                "authority": "OBSERVATION_ONLY",
                "live_broker_locked": True,
            }

    def _perform_closed_loop_attribution(
        self,
        *,
        outcome: TradeOutcome,
        trade_id: str,
        meta: Mapping[str, Any],
        exit_reason: str,
        review_record: Any | None = None,
    ) -> dict[str, Any] | None:
        """Execute closed-loop outcome attribution, causal audit, loss diagnosis, and learning integration."""
        if trade_id in self._attributed_trade_ids:
            return None

        decision_context = dict(meta)
        decision_context["exit_reason"] = exit_reason
        decision_context["mae"] = outcome.mae
        decision_context["mfe"] = outcome.mfe
        decision_context["gross_pnl"] = outcome.gross_pnl
        decision_context["net_pnl"] = outcome.net_pnl
        decision_context["fees"] = outcome.fees
        decision_context["slippage_cost"] = outcome.slippage_cost

        # 1. Deterministic mapping via OutcomeAttributionAdapter
        decision_record, journal_record = OutcomeAttributionAdapter.adapt(
            outcome,
            review=review_record,
            decision_context=decision_context,
            trade_id=trade_id,
        )

        # 2. Persist decision if not already in store
        try:
            self.journal_store.append(decision_record)
        except DuplicateJournalRecordError:
            pass

        # 3. Persist outcome
        try:
            self.journal_store.append(journal_record)
        except DuplicateJournalRecordError:
            pass

        # 4. Audit causal linkage
        audit = audit_journal_linkage((decision_record,), (journal_record,))

        # 5. Execute TradeErrorAnalyzer
        error_analyzer = TradeErrorAnalyzer()
        analysis_report = error_analyzer.analyze_linked((decision_record,), (journal_record,))

        # 6. Execute TradeLossDiagnoser
        diagnoser = TradeLossDiagnoser()
        diagnosis = diagnoser.diagnose(decision_record, journal_record, analysis_report)

        # Persist diagnosis
        diag_dict = diagnosis.to_dict()
        self._diagnostics.append(diag_dict)
        self.diagnostics_file.parent.mkdir(parents=True, exist_ok=True)
        with self.diagnostics_file.open("a", encoding="utf-8") as f:
            f.write(json.dumps(diag_dict, sort_keys=True) + "\n")

        # 7. Generate TradeOutcomeContext for learning architecture
        outcome_context = build_trade_experience(decision_record, journal_record)
        from dataclasses import asdict
        exp_dict = asdict(outcome_context)
        self._learning_experiences.append(exp_dict)
        self.learning_experiences_file.parent.mkdir(parents=True, exist_ok=True)
        with self.learning_experiences_file.open("a", encoding="utf-8") as f:
            f.write(json.dumps(exp_dict, sort_keys=True) + "\n")

        # 8. LearningEngine learn pass
        learning_engine = LearningEngine()
        learning_report = learning_engine.learn(
            (journal_record,),
            analysis_report,
            decisions=(decision_record,),
        )

        # 9. Mark attributed
        self._attributed_trade_ids.add(trade_id)

        return {
            "trade_id": trade_id,
            "decision": decision_record,
            "outcome": journal_record,
            "audit": audit,
            "analysis": analysis_report,
            "diagnosis": diagnosis,
            "experience": outcome_context,
            "learning_report": learning_report,
        }

    def get_diagnostics(self) -> list[dict[str, Any]]:
        """Return all persisted outcome diagnosis records."""
        with self._lock:
            return list(self._diagnostics)

    def get_learning_experiences(self) -> list[dict[str, Any]]:
        """Return all persisted learning experiences."""
        with self._lock:
            return list(self._learning_experiences)

    def get_journal_events(self) -> tuple[Any, ...]:
        """Return all trade decisions and journal records from the persistent journal store."""
        with self._lock:
            return self.journal_store.read_events()

    def get_diagnosis_for_trade(self, trade_id: str) -> dict[str, Any] | None:
        """Find diagnosis record for a specific trade ID."""
        with self._lock:
            for d in self._diagnostics:
                if d.get("trade_id") == trade_id:
                    return dict(d)
            return None


__all__ = [
    "PaperReviewBridge",
]
