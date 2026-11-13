"""Unit and integration tests for H01 — Unified Desktop Shell.

Verifies:
1. UnifiedDesktopApplication composition, navigation, and view ordering.
2. Live Market Review read model (live, stale, offline, missing, and malformed handling).
3. System Health read model (subsystem status, snapshot freshness, broker-lock invariant).
4. Task Center & Memory integration in unified snapshot.
5. Notifications read model with sink and audit-log fallback.
6. Desktop server HTTP endpoints (/api/snapshot, /api/live_review, /api/health, /api/notifications).
7. HTML template safety, escaping, and strict observation-only / broker-lock constraints.
8. Complete backward compatibility with legacy desktop read models.
"""

from __future__ import annotations

from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
import tempfile
from typing import Any
from urllib.request import Request, urlopen
import pytest

from desktop.application import (
    DesktopApplication,
    DesktopSnapshot,
    JarvisDesktopApplication,
    UnifiedDesktopApplication,
)
from desktop.read_models import (
    LiveReviewPanelState,
    SystemHealthState,
    NotificationsPanelState,
    build_live_review,
    build_system_health,
    build_notifications_panel,
)
from desktop.server import create_desktop_server
from jarvis.core.audit import AuditEventType, AuditLog
from jarvis.core.orchestrator import JarvisOrchestrator
from jarvis.core.permissions import AutonomyLevel, PermissionManager
from jarvis.core.tools import ToolRegistry
from jarvis.core.adapters import register_standard_tools
from jarvis.memory.models import MemoryCategory, MemoryRecord
from jarvis.memory.service import MemoryService
from jarvis.memory.store import MemoryStore
from jarvis.tasks.journal import TaskJournal
from jarvis.tasks.models import TaskType, TaskState
from jarvis.tasks.notifications import (
    MemoryNotificationSink,
    Notification,
    NotificationSeverity,
    NotificationType,
)
from jarvis.tasks.service import TaskService


@pytest.fixture
def sample_snapshot_dict() -> dict[str, Any]:
    now_iso = datetime.now(timezone.utc).isoformat()
    return {
        "timestamp": now_iso,
        "authority": "OBSERVATION_ONLY",
        "market": {
            "symbol": "RELIANCE",
            "price": 2845.50,
            "candle_time": now_iso,
            "candle_age_seconds": 15.0,
            "freshness_state": "LIVE",
            "freshness_reason": "Market data is live (age 15.0s <= threshold 300s).",
            "status": "LIVE_MARKET_OBSERVED",
            "decision_time": now_iso,
        },
        "v1_signal": {
            "signal": "WAIT",
            "symbol": "RELIANCE",
            "setup_status": "OBSERVING",
            "entry": 2850.0,
            "stop_loss": 2835.0,
            "target": 2880.0,
            "risk_reward": 2.0,
            "gates": {
                "approved": False,
                "failed": ["news_risk"],
                "states": {"tradable": True, "data_fresh": True, "news_risk": False},
            },
            "confirmed_setup": {
                "direction": "LONG",
                "entry_price": 2850.0,
                "stop_loss_price": 2835.0,
                "target_price": 2880.0,
                "risk_reward_ratio": 2.0,
                "status": "CONFIRMED",
            },
        },
    }


@pytest.fixture
def orchestrator_bundle():
    audit = AuditLog(":memory:")
    pm = PermissionManager(autonomy_level=AutonomyLevel.ASSISTED, audit_log=audit)
    registry = ToolRegistry(permission_manager=pm, audit_log=audit)
    register_standard_tools(registry)

    journal = TaskJournal(":memory:")
    task_svc = TaskService(journal)

    mem_store = MemoryStore(":memory:")
    mem_svc = MemoryService(mem_store, audit)

    orchestrator = JarvisOrchestrator(
        tool_registry=registry,
        permission_manager=pm,
        audit_log=audit,
        task_service=task_svc,
        memory_service=mem_svc,
    )
    return orchestrator, registry, pm, audit, task_svc, mem_svc


# ============================================================================
# 1. UnifiedDesktopApplication Composition & Navigation Tests
# ============================================================================


class TestUnifiedDesktopApplication:
    def test_unified_application_view_order_and_counts(self) -> None:
        app = UnifiedDesktopApplication()
        snapshot = app.snapshot()

        assert snapshot.authority == "OBSERVATION_ONLY"
        # Must include all unified views
        expected_views = (
            "live_review",
            "scanner",
            "market",
            "prediction",
            "explanation",
            "research",
            "screen",
            "timeline",
            "telemetry",
            "risk",
            "paper",
            "replay",
            "health",
            "tasks",
            "memory",
            "notifications",
        )
        for view_name in expected_views:
            assert view_name in snapshot.views, f"Missing view: {view_name}"

        # Chat view must be removed from unified views
        assert "chat" not in snapshot.views

        # First view should be live_review for immediate operator visibility
        assert tuple(snapshot.views)[0] == "live_review"

    def test_legacy_applications_preserve_exact_counts(self) -> None:
        # 1. Base DesktopApplication retains exactly 11 views
        base_app = DesktopApplication()
        assert len(base_app.snapshot().views) == 11
        assert "live_review" not in base_app.snapshot().views

        # 2. JarvisDesktopApplication retains exactly 13 views (tasks & memory)
        jarvis_app = JarvisDesktopApplication()
        assert len(jarvis_app.snapshot().views) == 13
        assert "tasks" in jarvis_app.snapshot().views
        assert "memory" in jarvis_app.snapshot().views
        assert "chat" not in jarvis_app.snapshot().views

        # 3. JarvisDesktopApplication with chat removed retains exactly 13 views
        jarvis_chat_app = JarvisDesktopApplication(include_chat=False)
        assert len(jarvis_chat_app.snapshot().views) == 13
        assert "chat" not in jarvis_chat_app.snapshot().views


# ============================================================================
# 2. Live Review Read Model Tests
# ============================================================================


class TestLiveReviewReadModel:
    def test_live_snapshot_parsing_success(self, sample_snapshot_dict) -> None:
        state = build_live_review(sample_snapshot_dict)

        assert state.status == "LIVE"
        assert state.symbol == "RELIANCE"
        assert state.last_price == 2845.50
        assert state.candle_age_seconds == 15.0
        assert state.freshness_state == "LIVE"
        assert state.signal == "WAIT"
        assert state.direction == "LONG"
        assert state.entry_price == 2850.0
        assert state.stop_loss_price == 2835.0
        assert state.target_price == 2880.0
        assert state.risk_reward == 2.0
        assert state.gates_summary["approved"] is False
        assert state.gates_summary["failed"] == ["news_risk"]
        assert state.authority == "OBSERVATION_ONLY"
        assert state.live_broker_locked is True

    def test_stale_snapshot_detection_via_age(self, sample_snapshot_dict) -> None:
        # Simulate candle age exceeding 300 seconds
        sample_snapshot_dict["market"]["candle_age_seconds"] = 350.0

        state = build_live_review(sample_snapshot_dict, max_freshness_seconds=300.0)

        assert state.status == "STALE"
        assert state.freshness_state == "STALE"
        assert "stale" in state.freshness_reason.lower()
        assert state.candle_age_seconds == 350.0

    def test_missing_or_offline_snapshot_handling(self) -> None:
        # None snapshot with missing path
        non_existent_path = Path("/tmp/non_existent_snapshot_12345.json")
        state = build_live_review(snapshot_path=non_existent_path)

        assert state.status == "OFFLINE"
        assert state.freshness_state == "OFFLINE"
        assert state.symbol is None
        assert state.last_price is None
        assert "does not exist" in state.freshness_reason

        # None snapshot with no arguments
        state_empty = build_live_review(None)
        assert state_empty.status == "UNAVAILABLE"
        assert state_empty.freshness_state == "UNAVAILABLE"

    def test_malformed_snapshot_json_handling(self) -> None:
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            f.write("{this is not valid json")
            bad_path = Path(f.name)

        try:
            state = build_live_review(snapshot_path=bad_path)
            assert state.status == "OFFLINE"
            assert state.freshness_state == "OFFLINE"
            assert "Failed to read" in state.freshness_reason
        finally:
            bad_path.unlink(missing_ok=True)

    def test_live_review_preserves_unavailable_freshness_state(self, sample_snapshot_dict) -> None:
        sample_snapshot_dict["market"]["freshness_state"] = "UNAVAILABLE"
        sample_snapshot_dict["market"]["freshness_reason"] = "Clock skew detected"
        sample_snapshot_dict["market"]["price"] = 250.0
        sample_snapshot_dict["market"]["symbol"] = "ITC"

        state = build_live_review(sample_snapshot_dict)
        assert state.status == "UNAVAILABLE"
        assert state.freshness_state == "UNAVAILABLE"
        assert state.freshness_reason == "Clock skew detected"

    def test_live_review_preserves_market_closed_state(self, sample_snapshot_dict) -> None:
        sample_snapshot_dict["market"]["freshness_state"] = "MARKET_CLOSED"
        sample_snapshot_dict["market"]["freshness_reason"] = "Weekend non-trading day"
        sample_snapshot_dict["market"]["price"] = 250.0

        state = build_live_review(sample_snapshot_dict)
        assert state.status == "MARKET_CLOSED"
        assert state.freshness_state == "MARKET_CLOSED"

    def test_live_review_preserves_delayed_state(self, sample_snapshot_dict) -> None:
        sample_snapshot_dict["market"]["freshness_state"] = "DELAYED"
        sample_snapshot_dict["market"]["freshness_reason"] = "Candle older than 5m"

        state = build_live_review(sample_snapshot_dict)
        assert state.status == "DELAYED"
        assert state.freshness_state == "DELAYED"


# ============================================================================
# 3. System Health Read Model Tests
# ============================================================================


class TestSystemHealthReadModel:
    def test_system_health_all_subsystems_healthy(
        self, sample_snapshot_dict, orchestrator_bundle
    ) -> None:
        orchestrator, _, _, _, task_svc, mem_svc = orchestrator_bundle
        live_state = build_live_review(sample_snapshot_dict)

        health = build_system_health(
            live_review_state=live_state,
            orchestrator=orchestrator,
            task_service=task_svc,
            memory_service=mem_svc,
        )

        assert health.status == "HEALTHY"
        assert health.snapshot_freshness == "LIVE"
        assert health.snapshot_available is True
        assert health.live_broker_locked is True
        assert health.authority == "OBSERVATION_ONLY"

        # Check monitored services
        service_names = [s["name"] for s in health.services]
        assert "Live Broker Execution Lock" in service_names
        assert "Live Review Snapshot Publisher" in service_names
        assert "Jarvis Assistant Orchestrator" in service_names
        assert "Task Journal & Scheduler" in service_names
        assert "Persistent Memory Store" in service_names

        assert all(s["healthy"] for s in health.services)

    def test_system_health_degraded_when_snapshot_stale(
        self, sample_snapshot_dict, orchestrator_bundle
    ) -> None:
        orchestrator, _, _, _, task_svc, _ = orchestrator_bundle
        sample_snapshot_dict["market"]["candle_age_seconds"] = 400.0
        live_state = build_live_review(sample_snapshot_dict, max_freshness_seconds=300.0)

        health = build_system_health(
            live_review_state=live_state,
            orchestrator=orchestrator,
            task_service=task_svc,
        )

        assert health.status == "DEGRADED"
        assert health.snapshot_freshness == "STALE"

    def test_system_health_market_closed_standby(
        self, sample_snapshot_dict, orchestrator_bundle
    ) -> None:
        orchestrator, _, _, _, task_svc, mem_svc = orchestrator_bundle
        sample_snapshot_dict["market"]["freshness_state"] = "MARKET_CLOSED"
        sample_snapshot_dict["market"]["freshness_reason"] = "Market closed: Sunday weekend"
        live_state = build_live_review(sample_snapshot_dict)

        health = build_system_health(
            live_review_state=live_state,
            orchestrator=orchestrator,
            task_service=task_svc,
            memory_service=mem_svc,
        )

        assert health.status == "READY"
        assert health.snapshot_freshness == "MARKET_CLOSED"
        assert health.snapshot_available is True
        assert health.live_broker_locked is True

        publisher_service = next(
            s for s in health.services if s["name"] == "Live Review Snapshot Publisher"
        )
        assert publisher_service["status"] == "STANDBY"
        assert publisher_service["healthy"] is True
        assert "market_closed" in publisher_service["details"].lower()

    def test_system_health_broker_lock_violation_fails_closed(
        self, monkeypatch, orchestrator_bundle
    ) -> None:
        orchestrator, _, _, _, _, _ = orchestrator_bundle
        monkeypatch.setenv("STOCK_BOT_LIVE_BROKER_ENABLED", "true")

        health = build_system_health(orchestrator=orchestrator)

        assert health.status == "CRITICAL_VIOLATION"
        assert health.live_broker_locked is False


# ============================================================================
# 4. Notifications Read Model Tests
# ============================================================================


class TestNotificationsPanelReadModel:
    def test_notifications_from_sink(self) -> None:
        sink = MemoryNotificationSink()
        now = datetime.now(timezone.utc)
        notif = Notification(
            notification_id="notif_1",
            notification_type=NotificationType.TASK_COMPLETED,
            severity=NotificationSeverity.INFO,
            title="Task Success",
            message="Model evaluation completed.",
            timestamp=now,
        )
        sink.deliver(notif)

        panel = build_notifications_panel(sink)

        assert panel.status == "READY"
        assert panel.total_count == 1
        assert len(panel.notifications) == 1
        assert panel.notifications[0]["title"] == "Task Success"
        assert panel.notifications[0]["severity"] == "INFO"

    def test_notifications_audit_log_fallback(self) -> None:
        audit = AuditLog(":memory:")
        audit.record(
            event_id="sec_1",
            event_type=AuditEventType.SECURITY_VIOLATION,
            subject="broker_order_attempt",
            outcome="PERMISSION_DENIED",
            details={"reason": "Live broker is locked"},
        )

        panel = build_notifications_panel(audit_log=audit)

        assert panel.status == "READY"
        assert panel.total_count == 1
        assert "PERMISSION_DENIED" in panel.notifications[0]["title"]
        assert panel.notifications[0]["severity"] == "WARNING"

    def test_empty_notifications_panel(self) -> None:
        sink = MemoryNotificationSink()
        panel = build_notifications_panel(sink)

        assert panel.status == "EMPTY"
        assert panel.total_count == 0
        assert panel.notifications == ()


# ============================================================================
# 5. Desktop Server HTTP Endpoints Tests
# ============================================================================


class TestDesktopServerUnifiedEndpoints:
    @pytest.fixture
    def live_snapshot_file(self, sample_snapshot_dict) -> Path:
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump(sample_snapshot_dict, f)
            path = Path(f.name)
        yield path
        path.unlink(missing_ok=True)

    @pytest.fixture
    def desktop_server_port(self) -> int:
        return 0

    @pytest.fixture
    def running_server(
        self, orchestrator_bundle, live_snapshot_file, desktop_server_port
    ):
        import threading

        orchestrator, _, _, audit, task_svc, mem_svc = orchestrator_bundle
        sink = MemoryNotificationSink()
        sink.deliver(
            Notification(
                notification_id="n_init",
                notification_type=NotificationType.TASK_COMPLETED,
                severity=NotificationSeverity.INFO,
                title="System Initialized",
                message="Unified desktop ready.",
                timestamp=datetime.now(timezone.utc),
            )
        )

        app = UnifiedDesktopApplication()
        server = create_desktop_server(
            host="127.0.0.1",
            port=desktop_server_port,
            orchestrator=orchestrator,
            desktop_app=app,
            snapshot_path=live_snapshot_file,
            task_service=task_svc,
            memory_service=mem_svc,
            notification_sink=sink,
        )
        actual_port = server.server_address[1]

        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        yield f"http://127.0.0.1:{actual_port}"
        server.shutdown()
        server.server_close()

    def test_get_root_serves_html_with_unified_shell(self, running_server: str) -> None:
        with urlopen(f"{running_server}/") as resp:
            assert resp.status == 200
            assert "text/html" in resp.headers.get("Content-Type", "")
            body = resp.read().decode("utf-8")
            assert "STOCK_BOT Desktop" in body
            assert "LIVE BROKER: LOCKED" in body
            assert "Controlled Observation" in body
            assert "System Health" in body

    def test_get_snapshot_includes_unified_views(self, running_server: str) -> None:
        with urlopen(f"{running_server}/api/snapshot") as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            views = data.get("views", {})

            assert "live_review" in views
            assert views["live_review"]["symbol"] == "RELIANCE"
            assert views["live_review"]["last_price"] == 2845.50

            assert "health" in views
            assert views["health"]["status"] in ("HEALTHY", "DEGRADED")

            assert "notifications" in views
            assert views["notifications"]["total_count"] >= 1

    def test_get_live_review_endpoint(self, running_server: str) -> None:
        with urlopen(f"{running_server}/api/live_review") as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["symbol"] == "RELIANCE"
            assert data["status"] == "LIVE"
            assert data["authority"] == "OBSERVATION_ONLY"

    def test_get_health_endpoint(self, running_server: str) -> None:
        with urlopen(f"{running_server}/api/health") as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["status"] in ("HEALTHY", "DEGRADED")
            assert data["live_broker_locked"] is True

    def test_get_notifications_endpoint(self, running_server: str) -> None:
        with urlopen(f"{running_server}/api/notifications") as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["status"] == "READY"
            assert len(data["notifications"]) >= 1


# ============================================================================
# 6. HTML Safety & Rendering Tests
# ============================================================================


class TestHtmlTemplateSafetyAndEscaping:
    def test_html_contains_unified_components_and_escaping(self) -> None:
        html_path = Path(__file__).resolve().parents[2] / "desktop" / "index.html"
        assert html_path.exists()
        content = html_path.read_text(encoding="utf-8")

        # Escaping utility
        assert "function esc(v)" in content

        # Unified view entries in allNames and DEFAULT
        assert '["live_review","Live Market Review"]' not in content
        assert '["health","System Health"]' in content
        assert '["notifications","Notification & News"]' in content

        # Render functions
        assert "function renderLiveReview(v)" in content
        assert "function renderSystemHealth(v)" in content
        assert "function renderNotifications(v)" in content

        # Safety & status indicators
        assert "LIVE BROKER: LOCKED" in content
        assert "refreshSnapshot()" in content
        assert "setInterval(refreshSnapshot,5000)" in content


class TestConfigurationModuleRemoval:
    """Verifies complete removal of Configuration module from Desktop and safe redirection."""

    def test_configuration_module_removed_from_ui(self):
        index_path = Path(__file__).parent.parent.parent / "desktop" / "index.html"
        content = index_path.read_text(encoding="utf-8")

        # Configuration must not be in sidebar navigation names
        assert '["config"' not in content
        assert "⚙️ Configuration" not in content

        # Configuration cards and renderers must be completely removed
        assert "renderConfig" not in content
        assert "saveWorkstationConfig" not in content
        assert "resetWorkstationConfig" not in content
        assert "exportWorkstationConfig" not in content
        assert "stock_bot_operator_config" not in content

        # Direct navigation / bookmark redirection: #config redirects safely to scanner
        assert 'rawHash === "config"' in content
        assert 'history.replaceState(null, "", "#scanner")' in content

        # Safety indicators remain intact
        assert "LIVE BROKER: LOCKED" in content


class TestExplanationModuleRemoval:
    """Verifies complete removal of Explanation module from Desktop UI and safe redirection."""

    def test_explanation_module_removed_from_ui(self):
        index_path = Path(__file__).parent.parent.parent / "desktop" / "index.html"
        content = index_path.read_text(encoding="utf-8")

        # Explanation must not be in sidebar navigation names
        assert '["explanation","Explanation"]' not in content

        # Explanation renderer must be removed
        assert 'if(id==="explanation")' not in content

        # Direct navigation / bookmark redirection: #explanation redirects safely to scanner
        assert 'rawHash === "explanation"' in content
        assert 'history.replaceState(null, "", "#scanner")' in content


class TestPaperTradingUIRemoval:
    """Verifies complete removal of Paper Trading navigation tab and view from Desktop UI with safe redirection."""

    def test_paper_trading_removed_from_sidebar_and_redirects(self):
        index_path = Path(__file__).parent.parent.parent / "desktop" / "index.html"
        content = index_path.read_text(encoding="utf-8")

        # Paper Trading must not be in sidebar navigation names
        assert '["paper","Paper Trading"]' not in content
        assert '["paper","Paper Account"]' not in content

        # Direct navigation / bookmark redirection: #paper redirects safely to scanner
        assert 'rawHash === "paper"' in content
        assert 'history.replaceState(null, "", "#scanner")' in content

        # Safety indicators remain intact
        assert "LIVE BROKER: LOCKED" in content


class TestSessionReplayRemoval:
    """Verifies complete removal of Session Replay navigation tab from Desktop UI with safe redirection."""

    def test_session_replay_removed_from_sidebar_and_redirects(self):
        index_path = Path(__file__).parent.parent.parent / "desktop" / "index.html"
        content = index_path.read_text(encoding="utf-8")

        # Session Replay must not be in sidebar navigation names
        assert '["replay","Session Replay"]' not in content

        # Direct navigation / bookmark redirection: #replay redirects safely to scanner
        assert 'rawHash === "replay"' in content or 'hash === "replay"' in content
        assert 'history.replaceState(null, "", "#scanner")' in content

        # Safety indicators remain intact
        assert "LIVE BROKER: LOCKED" in content


class TestTasksSchedulerRemoval:
    """Verifies complete removal of Tasks & Scheduler navigation tab and view from Desktop UI with safe redirection."""

    def test_tasks_scheduler_removed_from_sidebar_and_redirects(self):
        index_path = Path(__file__).parent.parent.parent / "desktop" / "index.html"
        content = index_path.read_text(encoding="utf-8")

        # Tasks & Scheduler must not be in sidebar navigation names
        assert '["tasks","Tasks & Scheduler"]' not in content

        # Renderer must be removed
        assert 'if(id==="tasks")' not in content
        assert "renderTasks" not in content

        # Direct navigation / bookmark redirection: #tasks redirects safely to scanner
        assert 'rawHash === "tasks"' in content or 'hash === "tasks"' in content
        assert 'history.replaceState(null, "", "#scanner")' in content

        # Safety indicators remain intact
        assert "LIVE BROKER: LOCKED" in content


class TestAuditSafetyGateControlledObservationRelocation:
    """Verifies relocation of Audit & Safety Gate Verification to Controlled Observation with monitored systems."""

    def test_audit_safety_gates_moved_to_controlled_observation(self):
        index_path = Path(__file__).parent.parent.parent / "desktop" / "index.html"
        content = index_path.read_text(encoding="utf-8")

        # Must NOT render gatesCard in renderLiveReview
        assert "renderLiveReview(v)" in content
        # renderLiveReview return statement must not contain gatesCard
        assert "geometryCard+gatesCard+reviewCard" not in content
        assert "geometryCard+reviewCard" in content

        # Controlled Observation must render Audit & Safety Gate Verification and Monitored Systems
        assert "renderObservation(v)" in content
        assert "auditGatesCard" in content
        assert "Audit &amp; Safety Gate Verification</h2>" in content or "Audit & Safety Gate Verification</h2>" in content
        assert "Subsystem Requiring Monitoring" in content
        assert "Operational Monitoring Requirement" in content
        assert "Verification Status" in content

        # Monitored systems must be present
        assert "Market Data Feed & Ingestion Subsystem" in content
        assert "Pre-Trade Risk Governor & Safety Gate" in content
        assert "Portfolio Allocation & Exposure Engine" in content
        assert "Trading Rule & Setup Synthesis Engine" in content
        assert "NSE Cash Equity Universe & Registry" in content
        assert "Causal Execution & Monotonic Time Pipeline" in content
        assert "ML Prediction Reliability & Calibration" in content
        assert "Live Broker Execution Safety Controller" in content

        # Backend read model exposes gates_summary and systems_requiring_monitoring in observation workspace
        from desktop.read_models import build_controlled_observation_workspace
        obs = build_controlled_observation_workspace()
        assert "gates_summary" in obs
        assert "systems_requiring_monitoring" in obs
        assert len(obs["systems_requiring_monitoring"]) >= 10


class TestLiveReviewPageRemoval:
    """Verifies complete removal of Live Market Review navigation tab and view from Desktop UI with safe redirection."""

    def test_live_review_page_removed_from_sidebar_and_redirects(self):
        index_path = Path(__file__).parent.parent.parent / "desktop" / "index.html"
        content = index_path.read_text(encoding="utf-8")

        # Live Market Review must not be in sidebar navigation names
        assert '["live_review","Live Market Review"]' not in content

        # Live review renderer must not be hooked into render dispatcher
        assert 'if(id==="live_review") return renderLiveReview(v);' not in content

        # Direct navigation / bookmark redirection: #live_review redirects safely to scanner
        assert 'rawHash === "live_review"' in content or 'hash === "live_review"' in content
        assert 'history.replaceState(null, "", "#scanner")' in content

        # Safety indicators remain intact
        assert "LIVE BROKER: LOCKED" in content







