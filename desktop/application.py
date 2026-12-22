"""Module 5 desktop composition for D01-D10.

This is a framework-neutral application contract. A future GUI adapter can bind
these views to Qt/Tk/web/native widgets without moving trading authority into
the desktop layer.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from .read_models import (
    build_conversation_panel,
    build_explanation,
    build_live_review,
    build_market_dashboard,
    build_memory_dashboard,
    build_model_telemetry,
    build_notifications_panel,
    build_paper_account,
    build_prediction_panel,
    build_research_panel,
    build_risk_panel,
    build_screen_panel,
    build_stock_scanner,
    build_system_health,
    build_task_dashboard,
    build_timeline,
    start_replay,
)
from .shell import DesktopShell, DesktopView


@dataclass(frozen=True, slots=True)
class DesktopSnapshot:
    navigation: Mapping[str, Any]
    views: Mapping[str, Any]
    authority: str = "OBSERVATION_ONLY"

    def as_dict(self) -> dict[str, Any]:
        return {
            "navigation": dict(self.navigation),
            "views": dict(self.views),
            "authority": self.authority,
        }


class DesktopApplication:
    """Read-only composition root for the D01-D10 desktop interface."""

    BASE_VIEW_ORDER = (
        ("scanner", "Stock Scanner"),
        ("market", "Market Dashboard"),
        ("prediction", "Prediction"),
        ("explanation", "Explanation"),
        ("research", "Research / News"),
        ("screen", "Screen Observer"),
        ("timeline", "Decision Timeline"),
        ("telemetry", "Model Telemetry"),
        ("risk", "Risk"),
        ("paper", "Paper Trading"),
        ("replay", "Session Replay"),
    )

    JARVIS_VIEW_ORDER = (
        ("tasks", "Tasks & Scheduler"),
        ("memory", "Memory & Context"),
    )

    CHAT_VIEW_ORDER = ()

    LIVE_REVIEW_VIEW_ORDER = (
        ("live_review", "Live Market Review"),
    )

    HEALTH_VIEW_ORDER = (
        ("health", "System Health"),
    )

    NOTIFICATIONS_VIEW_ORDER = (
        ("notifications", "Notification & News"),
    )

    VIEW_ORDER = BASE_VIEW_ORDER

    _cached_research_docs: tuple[dict[str, Any], ...] | None = None
    _cached_research_mtime: float = 0.0

    @classmethod
    def _load_runtime_research(
        cls,
        symbol: str | None = None,
        as_of: Any = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """Safely load cached research documents from runtime JSONL store."""
        import json
        from pathlib import Path

        research_paths = (
            Path(".stock_bot_runtime/research/research_documents.jsonl"),
            Path(".stock_bot_runtime/sessions/LOCAL-REVIEW/research_documents.jsonl"),
        )
        target_path = None
        for p in research_paths:
            if p.exists():
                target_path = p
                break

        if target_path is None:
            return []

        try:
            current_mtime = target_path.stat().st_mtime
            if cls._cached_research_docs is None or cls._cached_research_mtime != current_mtime:
                docs = []
                with target_path.open("r", encoding="utf-8") as f:
                    for line in f:
                        if not line.strip():
                            continue
                        try:
                            docs.append(json.loads(line))
                        except Exception:
                            continue
                cls._cached_research_docs = tuple(docs)
                cls._cached_research_mtime = current_mtime

            all_docs = cls._cached_research_docs or ()
            target_sym = symbol.strip().upper() if symbol else None

            matched = []
            for d in all_docs:
                if target_sym:
                    syms = d.get("symbols", ())
                    if syms and target_sym not in [str(s).upper() for s in syms]:
                        continue
                matched.append(d)

            matched.sort(key=lambda d: str(d.get("available_at", "")), reverse=True)
            return matched[:limit]
        except Exception:
            return []

    @classmethod
    def _load_runtime_paper(
        cls,
        session_id: str | None = None,
    ) -> dict[str, Any] | None:
        """Safely load authoritative paper account data from runtime session storage."""
        import json
        from pathlib import Path

        sid = session_id or "LOCAL-REVIEW"
        candidates = (
            Path(f".stock_bot_runtime/sessions/{sid}/orders.json"),
            Path(".stock_bot_runtime/sessions/LOCAL-REVIEW/orders.json"),
            Path("data/paper/orders.json"),
            Path("paper/sessions/H04_VALIDATION/paper_validation_summary.json"),
        )
        for p in candidates:
            if p.exists():
                try:
                    content = json.loads(p.read_text(encoding="utf-8"))
                    if isinstance(content, list):
                        return {
                            "orders": content,
                            "positions": [],
                            "initial_equity": 100_000.0,
                            "status": "ACTIVE" if content else "EMPTY",
                            "data_source": f"SESSION_{p.name.upper()}",
                            "session_id": sid,
                        }
                    elif isinstance(content, dict):
                        return content
                except Exception:
                    pass

        # Fallback: derive paper account state from TradeLifecycleService accepted_trades.jsonl
        try:
            from trading.lifecycle.service import TradeLifecycleService

            l_svc = TradeLifecycleService()
            act = l_svc.get_active_trades() or []
            cls_trades = l_svc.get_closed_trades() or []
            if act or cls_trades:
                real_pnl = sum(float(getattr(t, "net_pnl", 0.0) or 0.0) for t in cls_trades)
                un_pnl = sum(float(getattr(t, "unrealized_pnl", 0.0) or 0.0) for t in act)
                pos_list = [
                    {
                        "symbol": str(getattr(t, "symbol", "")),
                        "direction": str(getattr(t, "direction", "LONG")),
                        "quantity": float(getattr(t, "actual_quantity", 0.0) or 0.0),
                        "average_price": float(getattr(t, "actual_entry_price", 0.0) or 0.0),
                        "stop_loss": float(getattr(t, "stop_loss", 0.0) or 0.0),
                        "target": float(getattr(t, "target_1", 0.0) or 0.0),
                        "mark_price": float(getattr(t, "current_market_price", getattr(t, "actual_entry_price", 0.0)) or 0.0),
                        "unrealized_pnl": float(getattr(t, "unrealized_pnl", 0.0) or 0.0),
                    }
                    for t in act
                ]
                ord_list = [
                    {
                        "timestamp": str(getattr(t, "exit_timestamp", None) or getattr(t, "accepted_at", "")),
                        "symbol": str(getattr(t, "symbol", "")),
                        "side": "BUY" if str(getattr(t, "direction", "LONG")).upper() == "LONG" else "SELL",
                        "quantity": float(getattr(t, "actual_quantity", 0.0) or 0.0),
                        "status": "SQUARED_OFF" if str(getattr(t, "current_trade_status", "")).upper() == "CLOSED" else "FILLED",
                        "fill_price": float(getattr(t, "exit_price", None) or getattr(t, "actual_entry_price", 0.0) or 0.0),
                        "net_pnl": float(getattr(t, "net_pnl", 0.0) or 0.0),
                    }
                    for t in (list(cls_trades) + list(act))
                ]
                return {
                    "status": "ACTIVE",
                    "execution_state": "PAPER_ONLY",
                    "reconciliation_state": "OBSERVED",
                    "data_source": "ACCEPTED_TRADES_JOURNAL",
                    "initial_equity": 100_000.0,
                    "cash": 100_000.0 + real_pnl,
                    "equity": 100_000.0 + real_pnl + un_pnl,
                    "realized_pnl": real_pnl,
                    "unrealized_pnl": un_pnl,
                    "gross_exposure": sum(p["quantity"] * p["average_price"] for p in pos_list),
                    "positions": pos_list,
                    "orders": ord_list,
                    "session_id": sid,
                }
        except Exception:
            pass
        return None

    def __init__(
        self,
        *,
        include_jarvis: bool = False,
        include_chat: bool = False,
        include_live_review: bool = False,
        include_health: bool = False,
        include_notifications: bool = False,
        include_unified: bool = False,
        include_observation: bool = False,
        snapshot_bridge: Any | None = None,
        timeline_reader: Any | None = None,
        replay_controller: Any | None = None,
        notification_sink: Any | None = None,
        audit_log: Any | None = None,
        monitoring: Any | None = None,
    ) -> None:
        if include_unified:
            include_jarvis = True
            include_chat = True
            include_live_review = True
            include_health = True
            include_notifications = True
            include_observation = True

        self.include_jarvis = include_jarvis
        self.include_chat = include_chat
        self.include_live_review = include_live_review
        self.include_health = include_health
        self.include_notifications = include_notifications
        self.include_unified = include_unified
        self.include_observation = include_observation
        self.snapshot_bridge = snapshot_bridge
        self.timeline_reader = timeline_reader
        self.replay_controller = replay_controller
        self.notification_sink = notification_sink
        self.audit_log = audit_log
        self.monitoring = monitoring

        order = list(self.BASE_VIEW_ORDER)
        if include_live_review:
            order.insert(0, ("live_review", "Live Market Review"))
        if include_observation:
            order.append(("observation", "Controlled Observation"))
        if include_unified:
            order.append(("workflow", "3D Workflow Flow"))
        if include_health:
            order.append(("health", "System Health"))
        if include_jarvis:
            order.extend(self.JARVIS_VIEW_ORDER)
        if include_chat:
            order.extend(self.CHAT_VIEW_ORDER)
        if include_notifications:
            order.append(("notifications", "Notification & News"))

        self.active_view_order = tuple(order)
        self.shell = DesktopShell(
            DesktopView(view_id, title, order=index)
            for index, (view_id, title) in enumerate(self.active_view_order)
        )

    def snapshot(
        self,
        *,
        scanner: Any = None,
        market: Any = None,
        monitoring: Any = None,
        prediction: Any = None,
        decision_chain: Any = None,
        research: Any = (),
        screen_observation: Any = None,
        screen_reconciliation: Any = None,
        screen_validation: Any = None,
        timeline_events: Any = (),
        risk: Any = None,
        safety: Any = None,
        paper_runtime: Any = None,
        paper_prices: Mapping[str, float] | None = None,
        replay_session_id: str | None = None,
        replay_events: Any = (),
        symbol: str | None = None,
        timeframe: str | None = None,
        task_service: Any = None,
        task_journal: Any = None,
        scheduler_adapter: Any = None,
        memory_service: Any = None,
        orchestrator: Any = None,
        conversation_id: str | None = None,
        live_review_snapshot: Any = None,
        snapshot_path: Any = None,
        snapshot_bridge: Any = None,
        notification_sink: Any = None,
        audit_log: Any = None,
        telemetry_service: Any = None,
        timeline_reader: Any = None,
        replay_controller: Any = None,
        screen_service: Any = None,
        telemetry: Any = None,
        model_telemetry: Any = None,
        observation: Any = None,
    ) -> DesktopSnapshot:
        # 1. Resolve snapshot payload via bridge or explicit path
        resolved_snap = None
        bridge = snapshot_bridge or getattr(self, "snapshot_bridge", None)
        if bridge is None and snapshot_path is not None:
            from .snapshot_bridge import RuntimeSnapshotBridge
            bridge = RuntimeSnapshotBridge(snapshot_path)

        if bridge is not None and hasattr(bridge, "read_snapshot"):
            resolved_snap, _ = bridge.read_snapshot()
        elif isinstance(live_review_snapshot, Mapping):
            resolved_snap = dict(live_review_snapshot)

        # 2. Hydrate supported view payloads (preserving explicit arguments when provided)
        from .snapshot_bridge import RuntimeSnapshotBridge

        resolved_scanner = scanner if scanner is not None else RuntimeSnapshotBridge.extract_scanner_payload(resolved_snap)

        if market is not None:
            resolved_market = market
            resolved_observed_at = None
        else:
            resolved_market, resolved_observed_at = RuntimeSnapshotBridge.extract_market_payload(resolved_snap)

        resolved_prediction = prediction if prediction is not None else RuntimeSnapshotBridge.extract_prediction_payload(resolved_snap)
        resolved_decision_chain = decision_chain if decision_chain is not None else RuntimeSnapshotBridge.extract_explanation_payload(resolved_snap)

        if risk is not None:
            resolved_risk = risk
            resolved_safety = safety
        else:
            resolved_risk, snap_safety = RuntimeSnapshotBridge.extract_risk_payload(resolved_snap)
            resolved_safety = safety if safety is not None else snap_safety

        if screen_observation is not None:
            resolved_screen = screen_observation
            resolved_reconc = screen_reconciliation
            resolved_val = screen_validation
        else:
            snap_obs, snap_reconc, snap_val = RuntimeSnapshotBridge.extract_screen_payload(resolved_snap)
            if screen_service is not None and getattr(screen_service, "_latest_observation", None) is not None:
                resolved_screen = screen_service.get_panel_state()
                resolved_reconc = screen_reconciliation
                resolved_val = screen_validation
            elif snap_obs is not None:
                resolved_screen = snap_obs
                resolved_reconc = screen_reconciliation if screen_reconciliation is not None else snap_reconc
                resolved_val = screen_validation if screen_validation is not None else snap_val
            elif screen_service is not None and hasattr(screen_service, "get_panel_state"):
                resolved_screen = screen_service.get_panel_state()
                resolved_reconc = screen_reconciliation
                resolved_val = screen_validation
            else:
                resolved_screen = None
                resolved_reconc = screen_reconciliation if screen_reconciliation is not None else snap_reconc
                resolved_val = screen_validation if screen_validation is not None else snap_val

        eff_timeline_reader = timeline_reader or getattr(self, "timeline_reader", None)
        eff_replay_controller = replay_controller or getattr(self, "replay_controller", None)

        if timeline_events:
            timeline = build_timeline(timeline_events)
        elif eff_timeline_reader is not None and hasattr(eff_timeline_reader, "get_recent_events"):
            recent = eff_timeline_reader.get_recent_events(limit=100)
            total_count = None
            if hasattr(eff_timeline_reader, "get_session_summary"):
                try:
                    summary = eff_timeline_reader.get_session_summary()
                    total_count = summary.get("total_events")
                except Exception:
                    pass
            timeline = build_timeline(recent, total_events=total_count)
        else:
            timeline = build_timeline(())

        if replay_events:
            replay = start_replay(replay_session_id, replay_events)
        elif eff_replay_controller is not None and hasattr(eff_replay_controller, "get_state"):
            replay = eff_replay_controller.get_state()
        else:
            replay = start_replay(replay_session_id, ())
        resolved_target_symbol = symbol or (resolved_market.get("symbol") if isinstance(resolved_market, Mapping) else None)
        eff_decision_ts = None
        if isinstance(resolved_market, Mapping):
            eff_decision_ts = resolved_market.get("decision_time") or resolved_market.get("timestamp")
        if not eff_decision_ts and isinstance(resolved_snap, Mapping):
            eff_decision_ts = resolved_snap.get("timestamp") or (
                resolved_snap.get("market", {}).get("decision_time") if isinstance(resolved_snap.get("market"), dict) else None
            )
        if not eff_decision_ts and isinstance(resolved_decision_chain, Mapping):
            eff_decision_ts = resolved_decision_chain.get("timestamp")
        if not eff_decision_ts:
            eff_decision_ts = getattr(getattr(resolved_decision_chain, "analysis", None), "timestamp", None)

        resolved_research = research
        if not resolved_research:
            extracted_res = RuntimeSnapshotBridge.extract_research_payload(resolved_snap, symbol=resolved_target_symbol)
            if extracted_res:
                resolved_research = extracted_res
            else:
                resolved_research = self._load_runtime_research(
                    symbol=resolved_target_symbol,
                    as_of=eff_decision_ts,
                )

        resolved_telemetry = (
            model_telemetry
            if model_telemetry is not None
            else (
                telemetry
                if telemetry is not None
                else RuntimeSnapshotBridge.extract_telemetry_payload(resolved_snap)
            )
        )
        eff_monitoring = monitoring or getattr(self, "monitoring", None)

        resolved_paper = paper_runtime
        if resolved_paper is None:
            resolved_sid = (
                resolved_snap.get("session_id")
                if isinstance(resolved_snap, Mapping)
                else None
            )
            extracted_paper = RuntimeSnapshotBridge.extract_paper_payload(
                resolved_snap,
                session_id=resolved_sid,
            )
            if extracted_paper is not None:
                resolved_paper = extracted_paper
            else:
                resolved_paper = self._load_runtime_paper(session_id=resolved_sid)

        views: dict[str, Any] = {
            "scanner": build_stock_scanner(resolved_scanner).as_dict(),
            "market": build_market_dashboard(
                market=resolved_market,
                monitoring=eff_monitoring,
                symbol=symbol,
                timeframe=timeframe,
                observed_at=resolved_observed_at,
            ).as_dict(),
            "prediction": build_prediction_panel(resolved_prediction).as_dict(),
            "explanation": build_explanation(resolved_decision_chain).as_dict(),
            "research": build_research_panel(
                resolved_research,
                decision_timestamp=eff_decision_ts,
                selected_symbol=resolved_target_symbol,
            ).as_dict(),
            "screen": build_screen_panel(
                resolved_screen,
                reconciliation=resolved_reconc,
                validation=resolved_val,
                screen_service=screen_service,
                permission_granted=screen_service.is_permission_granted() if screen_service is not None and hasattr(screen_service, "is_permission_granted") else None,
            ).as_dict(),
            "timeline": timeline.as_dict(),
            "telemetry": build_model_telemetry(
                eff_monitoring,
                snapshot=resolved_snap,
                prediction=resolved_prediction,
                telemetry=resolved_telemetry,
            ).as_dict(),
            "risk": build_risk_panel(resolved_risk, safety=resolved_safety).as_dict(),
            "paper": build_paper_account(
                resolved_paper, prices=paper_prices, timestamp=eff_decision_ts
            ).as_dict(),
            "replay": replay.as_dict(),
        }
        if (
            self.include_jarvis
            or task_service is not None
            or task_journal is not None
            or scheduler_adapter is not None
        ):
            views["tasks"] = build_task_dashboard(
                task_service=task_service,
                task_journal=task_journal,
                scheduler_adapter=scheduler_adapter,
            ).as_dict()

        if self.include_jarvis or memory_service is not None:
            views["memory"] = build_memory_dashboard(
                memory_service=memory_service
            ).as_dict()

        if "chat" in dict(self.active_view_order):
            views["chat"] = build_conversation_panel(
                orchestrator=orchestrator,
                conversation_id=conversation_id,
            ).as_dict()

        eff_path = snapshot_path if snapshot_path is not None else (getattr(bridge, "path", None))
        if (
            self.include_live_review
            or live_review_snapshot is not None
            or snapshot_path is not None
            or resolved_snap is not None
            or eff_path is not None
        ):
            live_payload = live_review_snapshot if live_review_snapshot is not None else resolved_snap
            views["live_review"] = build_live_review(
                live_payload,
                snapshot_path=eff_path if live_payload is None else None,
                symbol=resolved_target_symbol,
            ).as_dict()

        if (
            self.include_health
            or (self.include_unified and (eff_path is not None or resolved_snap is not None or orchestrator is not None or task_service is not None or telemetry_service is not None))
        ):
            live_payload = live_review_snapshot if live_review_snapshot is not None else resolved_snap
            live_state = build_live_review(live_payload, snapshot_path=eff_path if live_payload is None else None) if (live_payload is not None or eff_path is not None) else None
            resolved_sid = RuntimeSnapshotBridge.extract_session_id(resolved_snap or live_payload, eff_path)
            views["health"] = build_system_health(
                snapshot_path=eff_path,
                live_review_state=live_state,
                orchestrator=orchestrator,
                task_service=task_service,
                memory_service=memory_service,
                telemetry_service=telemetry_service,
                session_id=resolved_sid,
            ).as_dict()

        active_sink = notification_sink if notification_sink is not None else getattr(self, "notification_sink", None)
        active_audit = audit_log if audit_log is not None else getattr(self, "audit_log", None)
        if (
            self.include_notifications
            or active_sink is not None
        ):
            views["notifications"] = build_notifications_panel(
                notification_sink=active_sink,
                audit_log=active_audit,
            ).as_dict()

        if (
            self.include_observation
            or self.include_unified
            or observation is not None
        ):
            if observation is not None:
                views["observation"] = observation if isinstance(observation, dict) else observation.as_dict()
            else:
                from desktop.read_models import build_controlled_observation_workspace
                views["observation"] = build_controlled_observation_workspace()

        if self.include_unified:
            from desktop.workflow_read_model import build_daily_workflow_state
            views["workflow"] = build_daily_workflow_state(snapshot_path=eff_path)

        # Preserve exact active view ordering for navigation and views consistency
        ordered_views = {
            view_id: views[view_id]
            for view_id, _ in self.active_view_order
            if view_id in views
        }

        return DesktopSnapshot(
            navigation=self.shell.snapshot(),
            views=ordered_views,
        )


class JarvisDesktopApplication(DesktopApplication):
    """Composition root for Jarvis desktop interface including Tasks, Memory, and Assistant Chat."""

    VIEW_ORDER = DesktopApplication.BASE_VIEW_ORDER + DesktopApplication.JARVIS_VIEW_ORDER

    def __init__(
        self,
        *,
        include_chat: bool = False,
        timeline_reader: Any | None = None,
        replay_controller: Any | None = None,
        monitoring: Any | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            include_jarvis=True,
            include_chat=include_chat,
            timeline_reader=timeline_reader,
            replay_controller=replay_controller,
            monitoring=monitoring,
            **kwargs,
        )


class UnifiedDesktopApplication(DesktopApplication):
    """Composition root for the unified single-pane Jarvis & STOCK_BOT desktop interface (H01).

    Integrates:
    - Base D01-D10 observation views
    - Jarvis Task Journal & Scheduler
    - Persistent Memory Subsystem
    - Conversational Assistant (Chat)
    - Live Market Review snapshot
    - System Health & Service Status
    - Notifications & Security Alerts
    - Historical Session Replay & Decision Timeline (Phase 05)
    """

    def __init__(
        self,
        *,
        snapshot_bridge: Any | None = None,
        timeline_reader: Any | None = None,
        replay_controller: Any | None = None,
        notification_sink: Any | None = None,
        audit_log: Any | None = None,
        monitoring: Any | None = None,
        include_observation: bool = True,
    ) -> None:
        super().__init__(
            include_unified=True,
            include_observation=include_observation,
            snapshot_bridge=snapshot_bridge,
            timeline_reader=timeline_reader,
            replay_controller=replay_controller,
            notification_sink=notification_sink,
            audit_log=audit_log,
            monitoring=monitoring,
        )
        if ("chat", "Maahi Assistant") not in self.active_view_order:
            self.active_view_order = self.active_view_order + (("chat", "Maahi Assistant"),)
            self.shell = DesktopShell(
                DesktopView(view_id, title, order=index)
                for index, (view_id, title) in enumerate(self.active_view_order)
            )


__all__ = [
    "DesktopApplication",
    "JarvisDesktopApplication",
    "UnifiedDesktopApplication",
    "DesktopSnapshot",
]
