"""Local desktop HTTP server and conversation API handler for Module A02.

Serves the desktop operator interface (desktop/index.html), exposes desktop read-model
snapshots, and provides the text conversation endpoint connected to JarvisOrchestrator.

Security and boundary contracts:
- Local loopback interface only (fails closed on non-loopback binds).
- Observation-only desktop composition.
- Safe input bounding (max message length <= 2000 chars, max payload <= 64KB).
- Zero exposure of internal stack traces, credentials, or environment secrets.
- Fails closed on duplicate/concurrent turn submissions.
- Live broker execution strictly locked.
"""

from __future__ import annotations

from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import os
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

try:
    from core.environment import load_environment
    load_environment()
except ImportError:
    pass

from desktop.application import DesktopApplication, DesktopSnapshot, JarvisDesktopApplication
from desktop.read_models import build_conversation_panel
from desktop.snapshot_bridge import DEFAULT_SNAPSHOT_PATH

from dashboard.server import (
    DashboardConfigurationError,
    record_outcome,
    record_review,
    _final_selected_symbol,
)
from journal.manual_review import (
    ManualOutcomeRecord,
    ManualOutcomeStatus,
    ManualReviewAction,
    ManualReviewJournal,
    ManualReviewStore,
)

DEFAULT_JOURNAL_PATH = Path(".stock_bot_runtime/sessions/LOCAL-REVIEW/manual_review_journal.jsonl")
DEFAULT_CANDIDATE_STORE_PATH = Path(".stock_bot_runtime/candidate_store.jsonl")


class DesktopServerConfigurationError(RuntimeError):
    """Raised when desktop server configuration is invalid."""


def _validate_loopback_host(host: str) -> None:
    """Reject network-exposed binds; this surface is local-only."""
    if host.lower() == "localhost":
        return
    try:
        address = ipaddress.ip_address(host)
    except ValueError as exc:
        raise DesktopServerConfigurationError(
            "Desktop server host must be localhost or a loopback IP address"
        ) from exc
    if not address.is_loopback:
        raise DesktopServerConfigurationError(
            "Desktop server host must be localhost or a loopback IP address"
        )


def _json_bytes(payload: Any) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")


class ResilientThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    allow_reuse_port = True
    daemon_threads = True


class DesktopHandler(BaseHTTPRequestHandler):
    """HTTP request handler for Desktop UI and Jarvis text conversation API."""

    desktop_app: DesktopApplication
    orchestrator: Any | None = None
    index_html_path: Path
    snapshot_path: Path | None = None
    snapshot_bridge: Any | None = None
    task_service: Any | None = None
    task_daemon: Any | None = None
    scheduler_adapter: Any | None = None
    memory_service: Any | None = None
    notification_sink: Any | None = None
    stt_service: Any | None = None
    tts_service: Any | None = None
    voice_session_manager: Any | None = None
    telemetry_service: Any | None = None
    monitoring_runtime: Any | None = None
    journal: ManualReviewJournal | None = None
    journal_path: Path | None = None
    timeline_reader: Any | None = None
    replay_controller: Any | None = None
    device_manager: Any | None = None
    capture_bridge: Any | None = None
    playback_bridge: Any | None = None
    candidate_store: Any | None = None
    candidate_store_path: Path | None = None
    champion_controller: Any | None = None
    screen_service: Any | None = None
    hypothesis_store: Any | None = None
    experiment_registry: Any | None = None

    def _get_screen_service(self) -> Any:
        svc = self.screen_service
        if svc is None:
            try:
                from screen_observer.service import ScreenObserverService
                svc = ScreenObserverService(default_permission=False)
                self.screen_service = svc
            except Exception:
                svc = None
        return svc

    def _get_champion_controller(self) -> Any:
        if self.champion_controller is not None:
            return self.champion_controller
        store = self.candidate_store
        if store is None:
            store_path = self.candidate_store_path or DEFAULT_CANDIDATE_STORE_PATH
            from candidate_improvement.store import CandidateImprovementStore
            store = CandidateImprovementStore(store_path)
            self.candidate_store = store
        from candidate_improvement.champion_controller import ChampionController
        controller = ChampionController(store=store)
        self.champion_controller = controller
        return controller

    def _get_scheduler_adapter(self) -> Any:
        adapter = getattr(self, "scheduler_adapter", None)
        if adapter is None:
            from jarvis.tasks.scheduler_adapter import SchedulerAdapter
            journal = getattr(self.task_service, "journal", None) if self.task_service else None
            adapter = SchedulerAdapter(
                orchestrator=self.orchestrator,
                notification_manager=getattr(self.task_service, "_notification_manager", None),
                journal=journal,
            )
            self.scheduler_adapter = adapter
        return adapter

    def _send_json(self, status: int, payload: Any) -> None:
        body = _json_bytes(payload)
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path) -> None:
        if not path.exists():
            self._send_json(404, {"error": "File not found"})
            return
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _request_json(self) -> dict[str, Any]:
        content_length_str = self.headers.get("Content-Length")
        if not content_length_str:
            raise ValueError("Content-Length header required")
        try:
            length = int(content_length_str)
        except ValueError as exc:
            raise ValueError("Invalid Content-Length header") from exc

        if length <= 0:
            raise ValueError("Request body cannot be empty")
        if length > 65536:
            raise ValueError("Request payload exceeds maximum allowed size of 64KB")

        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("Request body must be a valid JSON object") from exc

        if not isinstance(payload, dict):
            raise ValueError("Request body must be a JSON object")
        return payload

    def _safe_request_json(self) -> dict[str, Any]:
        content_length_str = self.headers.get("Content-Length")
        if not content_length_str:
            return {}
        try:
            length = int(content_length_str)
        except ValueError:
            return {}
        if length <= 0:
            return {}
        if length > 65536:
            raise ValueError("Request payload exceeds maximum allowed size of 64KB")
        raw = self.rfile.read(length)
        if not raw.strip():
            return {}
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("Request body must be a valid JSON object") from exc
        if not isinstance(payload, dict):
            raise ValueError("Request body must be a JSON object")
        return payload

    def _get_replay_controller(self) -> Any:
        ctrl = self.replay_controller
        if ctrl is None:
            reader = self.timeline_reader
            if reader is None:
                from desktop.timeline_replay import HistoricalTimelineReader
                reader = HistoricalTimelineReader()
                self.timeline_reader = reader
            from desktop.timeline_replay import SessionReplayController
            ctrl = SessionReplayController(timeline_reader=reader)
            self.replay_controller = ctrl
        return ctrl

    def _get_device_manager(self) -> Any:
        mgr = self.device_manager
        if mgr is None:
            from jarvis.voice.audio_device import AudioDeviceManager
            mgr = AudioDeviceManager()
            self.device_manager = mgr
        return mgr

    def _get_capture_bridge(self) -> Any:
        bridge = self.capture_bridge
        if bridge is None:
            from jarvis.voice.audio_device import HardwareAudioCaptureBridge
            bridge = HardwareAudioCaptureBridge(device_manager=self._get_device_manager())
            self.capture_bridge = bridge
        return bridge

    def _get_playback_bridge(self) -> Any:
        bridge = self.playback_bridge
        if bridge is None:
            from jarvis.voice.audio_device import HardwareAudioPlaybackBridge
            bridge = HardwareAudioPlaybackBridge(device_manager=self._get_device_manager())
            self.playback_bridge = bridge
        return bridge

    def do_OPTIONS(self) -> None:  # noqa: N802
        """Handle CORS preflight requests."""
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        parsed_url = urlparse(self.path)
        route = parsed_url.path
        try:
            if route == "/":
                self._send_file(self.index_html_path)
                return

            if route == "/api/snapshot":
                query_params = parse_qs(parsed_url.query)
                sym_param = query_params.get("symbol", [None])[0]
                snapshot = self.desktop_app.snapshot(
                    monitoring=self.monitoring_runtime or getattr(self.desktop_app, "monitoring", None),
                    orchestrator=self.orchestrator,
                    task_service=self.task_service,
                    memory_service=self.memory_service,
                    notification_sink=self.notification_sink,
                    snapshot_path=self.snapshot_path,
                    snapshot_bridge=self.snapshot_bridge,
                    telemetry_service=self.telemetry_service,
                    timeline_reader=self.timeline_reader,
                    replay_controller=self.replay_controller,
                    screen_service=self._get_screen_service(),
                    symbol=sym_param,
                )
                self._send_json(200, snapshot.as_dict())
                return

            if route == "/api/snapshot/status":
                if self.snapshot_bridge is not None and hasattr(self.snapshot_bridge, "read_snapshot"):
                    _, meta = self.snapshot_bridge.read_snapshot()
                    self._send_json(200, meta.as_dict())
                else:
                    self._send_json(200, {
                        "path": str(self.snapshot_path) if self.snapshot_path else None,
                        "status": "UNAVAILABLE",
                        "file_exists": False,
                        "cached": False,
                    })
                return

            if route == "/api/live_review":
                from desktop.read_models import build_live_review
                query_params = parse_qs(parsed_url.query)
                sym_filter = query_params.get("symbol", [None])[0]
                target_snap_path = self.snapshot_path or getattr(self.snapshot_bridge, "path", None)
                if self.snapshot_bridge is not None and hasattr(self.snapshot_bridge, "read_snapshot"):
                    snap_data, _ = self.snapshot_bridge.read_snapshot()
                    live = build_live_review(
                        snap_data,
                        snapshot_path=target_snap_path if snap_data is None else None,
                        symbol=sym_filter,
                    )
                else:
                    live = build_live_review(snapshot_path=target_snap_path, symbol=sym_filter)
                self._send_json(200, live.as_dict())
                return

            if route == "/api/health":
                from desktop.read_models import build_live_review, build_system_health
                target_snap_path = self.snapshot_path or getattr(self.snapshot_bridge, "path", None)
                if self.snapshot_bridge is not None and hasattr(self.snapshot_bridge, "read_snapshot"):
                    snap_data, _ = self.snapshot_bridge.read_snapshot()
                    live_state = build_live_review(snap_data, snapshot_path=target_snap_path if snap_data is None else None)
                    resolved_sid = getattr(self.snapshot_bridge, "extract_session_id", lambda d, p: "LOCAL-REVIEW")(snap_data, target_snap_path)
                    health = build_system_health(
                        snapshot_path=target_snap_path,
                        live_review_state=live_state,
                        orchestrator=self.orchestrator,
                        task_service=self.task_service,
                        memory_service=self.memory_service,
                        telemetry_service=self.telemetry_service,
                        session_id=resolved_sid,
                    )
                else:
                    health = build_system_health(
                        snapshot_path=target_snap_path,
                        orchestrator=self.orchestrator,
                        task_service=self.task_service,
                        memory_service=self.memory_service,
                        telemetry_service=self.telemetry_service,
                    )
                self._send_json(200, health.as_dict())
                return

            if route in ("/api/system/telemetry", "/api/telemetry"):
                if self.telemetry_service is not None and hasattr(self.telemetry_service, "get_snapshot"):
                    snap = self.telemetry_service.get_snapshot()
                    self._send_json(200, snap.as_dict() if hasattr(snap, "as_dict") else dict(snap))
                else:
                    from jarvis.system import TelemetryService
                    default_svc = TelemetryService()
                    snap = default_svc.get_snapshot()
                    self._send_json(200, snap.as_dict())
                return

            if route in ("/api/engine/telemetry", "/api/telemetry/engines"):
                from desktop.read_models import build_engine_telemetry
                snap_data = None
                if self.snapshot_bridge is not None and hasattr(self.snapshot_bridge, "read_snapshot"):
                    snap_data, _ = self.snapshot_bridge.read_snapshot()
                elif self.snapshot_path is not None and Path(self.snapshot_path).exists():
                    try:
                        snap_data = json.loads(Path(self.snapshot_path).read_text(encoding="utf-8"))
                    except Exception:
                        snap_data = None

                engine_telem = build_engine_telemetry(
                    snapshot=snap_data,
                    monitoring=self.monitoring_runtime or getattr(self.desktop_app, "monitoring", None),
                    candidate_store=self.candidate_store,
                    champion_controller=self._get_champion_controller(),
                    journal=self.journal,
                    timeline_reader=self.timeline_reader,
                    telemetry_service=self.telemetry_service,
                )
                self._send_json(200, engine_telem.as_dict())
                return

            if route in ("/api/model/telemetry", "/api/telemetry/model"):
                from desktop.read_models import build_model_telemetry
                snap_data = None
                if self.snapshot_bridge is not None and hasattr(self.snapshot_bridge, "read_snapshot"):
                    snap_data, _ = self.snapshot_bridge.read_snapshot()
                elif self.snapshot_path is not None and Path(self.snapshot_path).exists():
                    try:
                        snap_data = json.loads(Path(self.snapshot_path).read_text(encoding="utf-8"))
                    except Exception:
                        snap_data = None

                model_telem = build_model_telemetry(
                    self.monitoring_runtime or getattr(self.desktop_app, "monitoring", None),
                    snapshot=snap_data,
                )
                self._send_json(200, model_telem.as_dict())
                return

            if route in ("/api/model/telemetry/status", "/api/telemetry/model/status"):
                from desktop.read_models import build_model_telemetry
                snap_data = None
                if self.snapshot_bridge is not None and hasattr(self.snapshot_bridge, "read_snapshot"):
                    snap_data, _ = self.snapshot_bridge.read_snapshot()
                elif self.snapshot_path is not None and Path(self.snapshot_path).exists():
                    try:
                        snap_data = json.loads(Path(self.snapshot_path).read_text(encoding="utf-8"))
                    except Exception:
                        snap_data = None

                model_telem = build_model_telemetry(
                    self.monitoring_runtime or getattr(self.desktop_app, "monitoring", None),
                    snapshot=snap_data,
                )
                self._send_json(200, {
                    "status": model_telem.status,
                    "producer_status": model_telem.producer_status,
                    "model_version": model_telem.model_version,
                    "prediction_count": model_telem.prediction_count,
                    "is_stale": model_telem.is_stale,
                    "timestamp": model_telem.timestamp,
                    "authority": model_telem.authority,
                })
                return

            if route == "/api/notifications":
                from desktop.read_models import build_notifications_panel
                audit = getattr(self.orchestrator, "audit_log", None) if self.orchestrator else None
                query_params = parse_qs(parsed_url.query)
                limit_param = query_params.get("limit", [None])[0]
                unread_param = query_params.get("unread_only", ["false"])[0].lower() in ("true", "1")
                type_param = query_params.get("type", [None])[0]
                sev_param = query_params.get("severity", [None])[0]

                notifs = build_notifications_panel(
                    notification_sink=self.notification_sink,
                    audit_log=audit,
                )
                payload = notifs.as_dict()
                if type_param or sev_param or unread_param or limit_param:
                    filtered = list(payload.get("notifications", []))
                    if type_param:
                        filtered = [n for n in filtered if n.get("type") == type_param]
                    if sev_param:
                        filtered = [n for n in filtered if n.get("severity") == sev_param]
                    if unread_param:
                        filtered = [n for n in filtered if not n.get("is_read")]
                    if limit_param:
                        try:
                            filtered = filtered[:int(limit_param)]
                        except ValueError:
                            pass
                    payload["notifications"] = filtered
                self._send_json(200, payload)
                return

            if route == "/api/notifications/unread-count":
                count = 0
                if self.notification_sink and hasattr(self.notification_sink, "unread_count"):
                    count = self.notification_sink.unread_count()
                self._send_json(200, {"unread_count": count, "authority": "OBSERVATION_ONLY"})
                return

            if route == "/api/memory":
                from desktop.read_models import build_memory_dashboard
                mem_state = build_memory_dashboard(
                    memory_service=self.memory_service,
                )
                self._send_json(200, mem_state.as_dict())
                return

            if route == "/api/memory/records":
                query_params = parse_qs(parsed_url.query)
                cat_filter = query_params.get("category", [None])[0]
                limit_val = int(query_params.get("limit", [50])[0])
                limit_val = max(1, min(limit_val, 100))
                records: list[dict[str, Any]] = []
                if self.memory_service is not None and hasattr(self.memory_service, "list_records"):
                    for r in self.memory_service.list_records(category=cat_filter, limit=limit_val):
                        records.append(r.as_dict() if hasattr(r, "as_dict") else dict(r))
                elif self.memory_service is not None and hasattr(self.memory_service, "repository"):
                    for r in self.memory_service.repository.list_records(limit=limit_val):
                        records.append(r.as_dict() if hasattr(r, "as_dict") else dict(r))
                self._send_json(200, {
                    "status": "READY" if self.memory_service else "UNAVAILABLE",
                    "category": cat_filter,
                    "record_count": len(records),
                    "records": records,
                    "authority": "OBSERVATION_ONLY",
                })
                return

            if route == "/api/tasks/daemon/status":
                if self.task_daemon is not None and hasattr(self.task_daemon, "get_status"):
                    self._send_json(200, self.task_daemon.get_status())
                else:
                    self._send_json(200, {
                        "is_running": False,
                        "status": "STOPPED",
                        "active_tasks": 0,
                    })
                return

            if route == "/api/tasks/metrics":
                metrics = {}
                if self.task_service is not None and hasattr(self.task_service, "get_metrics"):
                    metrics = self.task_service.get_metrics()
                daemon_status = {}
                if self.task_daemon is not None and hasattr(self.task_daemon, "get_status"):
                    daemon_status = self.task_daemon.get_status()
                self._send_json(200, {
                    "metrics": metrics,
                    "daemon": daemon_status,
                    "authority": "OBSERVATION_ONLY",
                })
                return

            if route == "/api/tasks/schedules":
                adapter = self._get_scheduler_adapter()
                schedules = adapter.list_schedules()
                self._send_json(200, {
                    "schedules": [s.as_dict() for s in schedules],
                    "total": len(schedules),
                    "authority": "OBSERVATION_ONLY",
                })
                return

            if route.startswith("/api/tasks/schedules/"):
                sched_id = route[len("/api/tasks/schedules/"):].strip("/")
                adapter = self._get_scheduler_adapter()
                sched = adapter._journal.get_schedule(sched_id) if adapter._journal else None
                if sched is None:
                    self._send_json(404, {"error": f"Schedule '{sched_id}' not found"})
                else:
                    self._send_json(200, {"schedule": sched.as_dict(), "authority": "OBSERVATION_ONLY"})
                return

            if route == "/api/tasks":
                if self.task_service is None:
                    self._send_json(200, {"tasks": [], "total": 0, "limit": 50, "offset": 0, "authority": "OBSERVATION_ONLY"})
                    return
                qs = parse_qs(parsed_url.query)
                from jarvis.tasks.models import TaskPriority, TaskState, TaskType
                state_arg = qs.get("state", [None])[0]
                type_arg = qs.get("task_type", [None])[0]
                prio_arg = qs.get("priority", [None])[0]
                limit_arg = int(qs.get("limit", [50])[0])
                offset_arg = int(qs.get("offset", [0])[0])

                state_filter = TaskState(state_arg) if state_arg else None
                type_filter = TaskType(type_arg) if type_arg else None
                prio_filter = TaskPriority(int(prio_arg)) if prio_arg and prio_arg.isdigit() else None

                tasks = self.task_service.list_tasks(
                    state=state_filter,
                    task_type=type_filter,
                    priority=prio_filter,
                    limit=limit_arg,
                    offset=offset_arg,
                )
                total_cnt = self.task_service.journal.count(state_filter)
                self._send_json(200, {
                    "tasks": [t.as_dict() for t in tasks],
                    "total": total_cnt,
                    "limit": limit_arg,
                    "offset": offset_arg,
                    "authority": "OBSERVATION_ONLY",
                })
                return

            if route.startswith("/api/tasks/") and not route.startswith("/api/tasks/daemon") and not route.startswith("/api/tasks/schedules") and not route.startswith("/api/tasks/metrics"):
                sub_parts = route[len("/api/tasks/"):].strip("/").split("/")
                task_id = sub_parts[0]
                action = sub_parts[1] if len(sub_parts) > 1 else None

                if self.task_service is None:
                    self._send_json(404, {"error": "Task service not available"})
                    return

                if action == "runs":
                    runs = self.task_service.get_task_runs(task_id) if hasattr(self.task_service, "get_task_runs") else ()
                    self._send_json(200, {"task_id": task_id, "runs": [r.as_dict() for r in runs]})
                    return

                if action == "events":
                    events = self.task_service.get_task_events(task_id) if hasattr(self.task_service, "get_task_events") else ()
                    self._send_json(200, {"task_id": task_id, "events": [e.as_dict() for e in events]})
                    return

                task_obj = self.task_service.get_task(task_id)
                if task_obj is None:
                    self._send_json(404, {"error": f"Task '{task_id}' not found"})
                    return
                runs = self.task_service.get_task_runs(task_id) if hasattr(self.task_service, "get_task_runs") else ()
                events = self.task_service.get_task_events(task_id) if hasattr(self.task_service, "get_task_events") else ()
                self._send_json(200, {
                    "task": task_obj.as_dict(),
                    "runs": [r.as_dict() for r in runs],
                    "events": [e.as_dict() for e in events],
                    "authority": "OBSERVATION_ONLY",
                })
                return

            if route == "/api/voice/devices":
                mgr = self._get_device_manager()
                dev_status = mgr.get_device_status()
                dev_status["authority"] = "OBSERVATION_ONLY"
                dev_status["live_broker_locked"] = True
                self._send_json(200, dev_status)
                return

            if route == "/api/voice/status":
                mgr = self._get_device_manager()
                dev_status = mgr.get_device_status()
                base_status = {}
                if self.stt_service is not None and hasattr(self.stt_service, "get_status"):
                    base_status = self.stt_service.get_status()
                else:
                    base_status = {
                        "status": "UNAVAILABLE",
                        "mic_available": False,
                        "model_loaded": False,
                    }
                base_status["hardware"] = dev_status
                base_status["authority"] = "OBSERVATION_ONLY"
                self._send_json(200, base_status)
                return

            if route == "/api/voice/session/state":
                if self.voice_session_manager is not None and hasattr(self.voice_session_manager, "get_state"):
                    self._send_json(200, self.voice_session_manager.get_state())
                else:
                    self._send_json(200, {
                        "session_id": "none",
                        "state": "IDLE",
                        "transcript": None,
                        "assistant_response": None,
                        "turn_status": None,
                        "is_speaking": False,
                        "error": None,
                    })
                return

            if route == "/api/chat/history":
                query_params = parse_qs(parsed_url.query)
                conv_id = query_params.get("conversation_id", ["conv_default"])[0]
                if self.orchestrator is None or not hasattr(self.orchestrator, "get_conversation_history"):
                    self._send_json(200, {"conversation_id": conv_id, "messages": []})
                    return
                raw_history = self.orchestrator.get_conversation_history(conv_id)
                messages = [
                    turn.as_dict() if hasattr(turn, "as_dict") else dict(turn)
                    for turn in raw_history
                ]
                self._send_json(200, {"conversation_id": conv_id, "messages": messages})
                return

            if route == "/api/preferences":
                from jarvis.settings.preferences import PreferencesManager
                mgr = PreferencesManager()
                self._send_json(200, mgr.get_preferences().as_dict())
                return

            if route == "/api/strategy_lab":
                controller = self._get_champion_controller()
                active_policy = (
                    controller.get_active_policy()
                    if hasattr(controller, "get_active_policy")
                    else controller.policy
                )
                from dataclasses import asdict, is_dataclass
                policy_dict = (
                    active_policy.as_dict()
                    if hasattr(active_policy, "as_dict")
                    else (asdict(active_policy) if is_dataclass(active_policy) else dict(active_policy))
                )
                from research.hypothesis import HypothesisStore
                from experiments.registry import ExperimentRegistry
                store = getattr(self, "hypothesis_store", None) or HypothesisStore()
                registered = store.list_all()
                exp_reg = getattr(self, "experiment_registry", None) or ExperimentRegistry()

                self._send_json(200, {
                    "strategy_lab_status": "OPERATIONAL",
                    "authority": "OBSERVATION_ONLY",
                    "live_broker_locked": True,
                    "active_policy": policy_dict,
                    "active_baseline": "Frozen Momentum Baseline (allow_resize=False)",
                    "falsified_candidates_count": 5,
                    "registered_hypotheses_count": len(registered),
                    "registered_experiments_count": exp_reg.count(),
                    "hypotheses": [h.to_dict() for h in registered[:10]],
                })
                return

            if route == "/api/hypotheses":
                from research.hypothesis import HypothesisStore
                store = getattr(self, "hypothesis_store", None) or HypothesisStore()
                query_params = parse_qs(parsed_url.query)
                sym_filter = query_params.get("symbol", [None])[0]
                status_filter = query_params.get("status", [None])[0]
                try:
                    limit_val = int(query_params.get("limit", [50])[0])
                except (ValueError, TypeError):
                    limit_val = 50

                all_hypo = store.list_all(symbol=sym_filter, status=status_filter)
                self._send_json(200, {
                    "total": len(all_hypo),
                    "hypotheses": [h.to_dict() for h in all_hypo[:limit_val]],
                    "authority": "OBSERVATION_ONLY",
                    "live_broker_locked": True,
                })
                return

            if route.startswith("/api/hypotheses/"):
                hypo_id = route[len("/api/hypotheses/"):].strip("/")
                from research.hypothesis import HypothesisStore
                store = getattr(self, "hypothesis_store", None) or HypothesisStore()
                hypo = store.get(hypo_id)
                if hypo is None:
                    self._send_json(404, {"error": f"Hypothesis '{hypo_id}' not found"})
                else:
                    self._send_json(200, {
                        "hypothesis": hypo.to_dict(),
                        "authority": "OBSERVATION_ONLY",
                        "live_broker_locked": True,
                    })
                return

            if route == "/api/experiments":
                from experiments.registry import ExperimentRegistry
                reg = getattr(self, "experiment_registry", None) or ExperimentRegistry()
                query_params = parse_qs(parsed_url.query)
                sym_filter = query_params.get("symbol", [None])[0]
                hypo_filter = query_params.get("hypothesis_id", [None])[0]
                status_filter = query_params.get("status", [None])[0]
                dec_filter = query_params.get("decision", [None])[0]
                dset_filter = query_params.get("dataset_version", [None])[0]
                try:
                    limit_val = int(query_params.get("limit", [50])[0])
                except (ValueError, TypeError):
                    limit_val = 50

                results = reg.find(
                    symbol=sym_filter,
                    hypothesis_id=hypo_filter,
                    status=status_filter,
                    decision=dec_filter,
                    dataset_version=dset_filter,
                    limit=limit_val,
                )
                self._send_json(200, {
                    "total": len(results),
                    "experiments": [a.to_dict() for a in results],
                    "authority": "OBSERVATION_ONLY",
                    "live_broker_locked": True,
                })
                return

            if route.startswith("/api/experiments/by-hypothesis/"):
                hypo_id = route[len("/api/experiments/by-hypothesis/"):].strip("/")
                from experiments.registry import ExperimentRegistry
                from research.hypothesis import HypothesisStore
                reg = getattr(self, "experiment_registry", None) or ExperimentRegistry()
                hypo_store = getattr(self, "hypothesis_store", None) or HypothesisStore()
                trace_res = reg.trace_hypothesis_lineage(hypo_id, hypothesis_store=hypo_store)
                trace_res["authority"] = "OBSERVATION_ONLY"
                trace_res["live_broker_locked"] = True
                self._send_json(200, trace_res)
                return

            if route.startswith("/api/experiments/"):
                subpath = route[len("/api/experiments/"):].strip("/")
                from experiments.registry import ExperimentRegistry
                reg = getattr(self, "experiment_registry", None) or ExperimentRegistry()

                if subpath.endswith("/lineage"):
                    exp_id = subpath[:-len("/lineage")].strip("/")
                    artifact = reg.get(exp_id)
                    if artifact is None:
                        self._send_json(404, {"error": f"Experiment '{exp_id}' not found"})
                    else:
                        report = reg.verify_lineage(exp_id)
                        self._send_json(200, {
                            "experiment_id": exp_id,
                            "lineage": artifact.lineage.canonical_payload() if artifact.lineage else None,
                            "lineage_verification": report.to_dict(),
                            "authority": "OBSERVATION_ONLY",
                            "live_broker_locked": True,
                        })
                    return

                # Get single experiment
                exp_id = subpath
                artifact = reg.get(exp_id)
                if artifact is None:
                    self._send_json(404, {"error": f"Experiment '{exp_id}' not found"})
                else:
                    report = reg.verify_lineage(exp_id)
                    self._send_json(200, {
                        "experiment_id": exp_id,
                        "experiment": artifact.to_dict(),
                        "lineage_verification": report.to_dict(),
                        "authority": "OBSERVATION_ONLY",
                        "live_broker_locked": True,
                    })
                return

            if route == "/api/research":
                from desktop.read_models import build_research_panel
                from desktop.snapshot_bridge import RuntimeSnapshotBridge

                query_params = parse_qs(parsed_url.query)
                req_sym = query_params.get("symbol", [None])[0]
                req_source = query_params.get("source", [None])[0]
                req_claim = query_params.get("claim_type", [None])[0]
                try:
                    limit_val = int(query_params.get("limit", [50])[0])
                    limit_val = max(1, min(limit_val, 200))
                except (ValueError, TypeError):
                    limit_val = 50

                snap_data = None
                if self.snapshot_bridge is not None and hasattr(self.snapshot_bridge, "read_snapshot"):
                    snap_data, _ = self.snapshot_bridge.read_snapshot()
                elif self.snapshot_path is not None and Path(self.snapshot_path).exists():
                    try:
                        snap_data = json.loads(Path(self.snapshot_path).read_text(encoding="utf-8"))
                    except Exception:
                        snap_data = None

                active_sym = req_sym
                decision_ts = None
                if snap_data:
                    market_info = snap_data.get("market") if isinstance(snap_data.get("market"), dict) else {}
                    if not active_sym:
                        active_sym = market_info.get("symbol") or (
                            snap_data.get("session", {}).get("symbol") if isinstance(snap_data.get("session"), dict) else None
                        )
                    decision_ts = market_info.get("decision_time") or market_info.get("timestamp") or snap_data.get("timestamp")

                if not active_sym:
                    active_sym = "ITC"

                evidence_items = []
                if snap_data:
                    evidence_items = RuntimeSnapshotBridge.extract_research_payload(snap_data, symbol=active_sym)

                if not evidence_items:
                    evidence_items = self.desktop_app._load_runtime_research(
                        symbol=active_sym,
                        as_of=decision_ts,
                        limit=limit_val,
                    )

                panel_state = build_research_panel(
                    evidence_items,
                    decision_timestamp=decision_ts,
                    selected_symbol=active_sym,
                    source_filter=req_source,
                    claim_type_filter=req_claim,
                )
                self._send_json(200, panel_state.as_dict())
                return

            if route == "/api/reviews":
                j = self.journal
                if j is None:
                    target_j_path = self.journal_path or DEFAULT_JOURNAL_PATH
                    if target_j_path.exists():
                        try:
                            j = ManualReviewJournal(ManualReviewStore(target_j_path))
                            self.journal = j
                        except Exception:
                            j = None
                if j is not None:
                    reviews_data = [item.to_dict() for item in j.reviews()]
                    outcomes_data = [item.to_dict() for item in j.outcomes()]
                else:
                    reviews_data = []
                    outcomes_data = []
                self._send_json(200, {
                    "reviews": reviews_data,
                    "outcomes": outcomes_data,
                })
                return

            if route == "/api/audit_trail":
                from jarvis.security.audit_trail import StructuredAuditTrail
                trail = StructuredAuditTrail()
                is_valid, count = trail.verify_chain_integrity()
                self._send_json(200, {
                    "chain_integrity_valid": is_valid,
                    "verified_chain_length": count,
                    "entries": [e.as_dict() for e in trail.query(limit=20)],
                })
                return

            if route == "/api/timeline":
                query_params = parse_qs(parsed_url.query)
                session_id = query_params.get("session_id", [None])[0]
                offset_str = query_params.get("offset", ["0"])[0]
                limit_str = query_params.get("limit", ["100"])[0]
                symbol = query_params.get("symbol", [None])[0]
                event_type = query_params.get("event_type", [None])[0]
                source = query_params.get("source", [None])[0]
                severity = query_params.get("severity", [None])[0]
                from_time = query_params.get("from_time", [None])[0]
                to_time = query_params.get("to_time", [None])[0]
                query_val = query_params.get("query", [None])[0]
                order = query_params.get("order", ["desc"])[0]

                try:
                    offset = max(0, int(offset_str))
                    limit = max(1, min(1000, int(limit_str)))
                except (ValueError, TypeError):
                    self._send_json(400, {"error": "offset and limit must be valid integers"})
                    return

                reader = self.timeline_reader
                if reader is None:
                    from desktop.timeline_replay import HistoricalTimelineReader
                    reader = HistoricalTimelineReader()
                    self.timeline_reader = reader

                try:
                    events, total_count, _status = reader.get_events(
                        session_id=session_id,
                        offset=offset,
                        limit=limit,
                        symbol=symbol,
                        event_type=event_type,
                        source=source,
                        severity=severity,
                        from_time=from_time,
                        to_time=to_time,
                        query=query_val,
                        order=order,
                    )
                    eff_session = session_id or reader.default_session_id
                    summary = reader.get_session_summary(session_id)
                    self._send_json(200, {
                        "session_id": eff_session,
                        "total_count": total_count,
                        "total_session_events": summary.get("total_events", total_count),
                        "offset": offset,
                        "limit": limit,
                        "order": order,
                        "events": [e.as_dict() for e in events],
                        "available_symbols": summary.get("symbols", []),
                        "available_event_types": summary.get("event_types", []),
                        "available_sources": summary.get("sources", []),
                        "status": "READY" if total_count > 0 else "EMPTY",
                        "authority": "OBSERVATION_ONLY",
                    })
                except Exception as exc:
                    self._send_json(500, {"error": f"Failed reading historical timeline: {exc}"})
                return

            if route == "/api/replay/sessions":
                reader = self.timeline_reader
                if reader is None and self.replay_controller is not None:
                    reader = getattr(self.replay_controller, "reader", None)
                if reader is None:
                    from desktop.timeline_replay import HistoricalTimelineReader
                    reader = HistoricalTimelineReader()
                    self.timeline_reader = reader

                sessions = reader.list_available_sessions()
                self._send_json(200, {
                    "sessions": sessions,
                    "authority": "OBSERVATION_ONLY",
                })
                return

            if route == "/api/replay/state":
                ctrl = self._get_replay_controller()
                query_params = parse_qs(parsed_url.query)
                include_events = query_params.get("include_events", ["false"])[0].lower() in ("true", "1")
                self._send_json(200, ctrl.to_dict(include_events=include_events))
                return

            if route == "/api/replay/event":
                ctrl = self._get_replay_controller()
                query_params = parse_qs(parsed_url.query)
                cursor_param = query_params.get("cursor", [None])[0]
                event_id_param = query_params.get("event_id", [None])[0]
                if cursor_param is not None:
                    try:
                        c_idx = int(cursor_param)
                        if 1 <= c_idx <= len(ctrl._events):
                            ev = ctrl._events[c_idx - 1]
                            self._send_json(200, {"cursor": c_idx, "event": ev.as_dict()})
                            return
                        self._send_json(404, {"error": f"Cursor {c_idx} out of range (1..{len(ctrl._events)})"})
                        return
                    except (ValueError, TypeError):
                        self._send_json(400, {"error": "cursor must be an integer >= 1"})
                        return
                elif event_id_param:
                    target_id = event_id_param.strip()
                    for idx, ev in enumerate(ctrl._events):
                        if ev.event_id == target_id:
                            self._send_json(200, {"cursor": idx + 1, "event": ev.as_dict()})
                            return
                    self._send_json(404, {"error": f"Event ID {target_id} not found in current session"})
                    return
                else:
                    cur = ctrl.get_current_event()
                    self._send_json(200, {"cursor": ctrl.cursor, "event": cur.as_dict() if cur else None})
                    return

            if route == "/api/screen":
                svc = self._get_screen_service()
                if svc is not None:
                    self._send_json(200, svc.get_panel_state().as_dict())
                else:
                    from desktop.read_models import build_screen_panel
                    self._send_json(200, build_screen_panel().as_dict())
                return

            if route == "/api/paper":
                from desktop.read_models import build_paper_account
                from desktop.snapshot_bridge import RuntimeSnapshotBridge
                query_params = parse_qs(parsed_url.query)
                req_session = query_params.get("session_id", [None])[0]

                snap_data = None
                if self.snapshot_bridge is not None and hasattr(self.snapshot_bridge, "read_snapshot"):
                    snap_data, _ = self.snapshot_bridge.read_snapshot()
                elif self.snapshot_path is not None and Path(self.snapshot_path).exists():
                    try:
                        snap_data = json.loads(Path(self.snapshot_path).read_text(encoding="utf-8"))
                    except Exception:
                        snap_data = None

                eff_sid = req_session or (snap_data.get("session_id") if isinstance(snap_data, dict) else None) or "LOCAL-REVIEW"
                paper_payload = RuntimeSnapshotBridge.extract_paper_payload(snap_data, session_id=eff_sid)
                if paper_payload is None:
                    paper_payload = self.desktop_app._load_runtime_paper(session_id=eff_sid)

                paper_state = build_paper_account(paper_payload)
                self._send_json(200, paper_state.as_dict())
                return

            self._send_json(404, {"error": "Route not found"})
        except Exception as exc:
            import traceback
            traceback.print_exc()
            self._send_json(500, {"error": f"Internal server error: {exc}"})

    def do_POST(self) -> None:  # noqa: N802
        route = urlparse(self.path).path
        try:
            if route == "/api/hypotheses":
                payload = self._request_json()
                if not isinstance(payload, dict):
                    self._send_json(400, {"error": "Invalid JSON body for hypothesis creation"})
                    return

                from research.hypothesis import (
                    EvidenceReference,
                    FalsificationCriterion,
                    RuleCondition,
                    StrategyHypothesisBuilder,
                    HypothesisStore,
                )
                try:
                    ev_refs = [EvidenceReference.from_dict(d) for d in payload.get("evidence_references", ())]
                    entry_conds = [RuleCondition.from_dict(d) for d in payload.get("entry_conditions", ())]
                    exit_conds = [RuleCondition.from_dict(d) for d in payload.get("exit_conditions", ())]
                    inval_crit = (
                        [FalsificationCriterion.from_dict(d) for d in payload.get("invalidation_criteria", ())]
                        if payload.get("invalidation_criteria")
                        else None
                    )

                    hypo = StrategyHypothesisBuilder.create_hypothesis(
                        hypothesis_id=str(payload["hypothesis_id"]),
                        title=str(payload["title"]),
                        research_question=str(payload["research_question"]),
                        target_symbol=str(payload["target_symbol"]),
                        hypothesis_statement=str(payload["hypothesis_statement"]),
                        rationale=str(payload["rationale"]),
                        expected_edge=str(payload["expected_edge"]),
                        evidence_references=ev_refs,
                        entry_conditions=entry_conds,
                        exit_conditions=exit_conds,
                        invalidation_criteria=inval_crit,
                        market=str(payload.get("market", "NSE_CASH")),
                        timeframe=str(payload.get("timeframe", "5m")),
                        market_regime=str(payload.get("market_regime", "ANY")),
                        decision_timestamp=payload.get("decision_timestamp"),
                        author=str(payload.get("author", "OPERATOR")),
                    )
                    store = getattr(self, "hypothesis_store", None) or HypothesisStore()
                    store.save(hypo)
                    self._send_json(201, {
                        "hypothesis": hypo.to_dict(),
                        "is_valid": hypo.status.value == "VALIDATED",
                        "authority": "OBSERVATION_ONLY",
                        "live_broker_locked": True,
                    })
                except Exception as exc:
                    self._send_json(400, {"error": f"Failed creating hypothesis: {exc}"})
                return

            if route.startswith("/api/hypotheses/") and route.endswith("/backtest"):
                parts = route[len("/api/hypotheses/"):].strip("/").split("/")
                hypo_id = parts[0]
                from research.hypothesis import HypothesisBacktestBridge, HypothesisStore
                store = getattr(self, "hypothesis_store", None) or HypothesisStore()
                hypo = store.get(hypo_id)
                if hypo is None:
                    self._send_json(404, {"error": f"Hypothesis '{hypo_id}' not found"})
                    return

                bridge = HypothesisBacktestBridge()
                try:
                    updated_hypo, backtest_result, eval_result = bridge.run_backtest(hypo)
                    store.save(updated_hypo)
                    self._send_json(200, {
                        "hypothesis_id": hypo_id,
                        "status": updated_hypo.status.value,
                        "hypothesis": updated_hypo.to_dict(),
                        "evaluation": eval_result.to_dict(),
                        "evaluation_result": eval_result.to_dict(),
                        "metrics": {
                            "completed_trades": backtest_result.completed_trades,
                            "net_pnl": backtest_result.net_pnl,
                        },
                        "completed_trades": backtest_result.completed_trades,
                        "net_pnl": backtest_result.net_pnl,
                        "authority": "OBSERVATION_ONLY",
                        "live_broker_locked": True,
                    })
                except Exception as exc:
                    self._send_json(500, {"error": f"Controlled backtest failed: {exc}"})
                return

            if route.startswith("/api/experiments/") and route.endswith("/verify"):
                parts = route[len("/api/experiments/"):].strip("/").split("/")
                exp_id = parts[0]
                from experiments.registry import ExperimentRegistry
                reg = getattr(self, "experiment_registry", None) or ExperimentRegistry()
                artifact = reg.get(exp_id)
                if artifact is None:
                    self._send_json(404, {"error": f"Experiment '{exp_id}' not found"})
                    return
                report = reg.verify_lineage(exp_id)
                self._send_json(200, {
                    "experiment_id": exp_id,
                    "is_valid": report.is_valid,
                    "verification": report.to_dict(),
                    "authority": "OBSERVATION_ONLY",
                    "live_broker_locked": True,
                })
                return

            if route in ("/api/paper/refresh", "/api/paper"):
                from desktop.read_models import build_paper_account
                from desktop.snapshot_bridge import RuntimeSnapshotBridge
                snap_data = None
                if self.snapshot_bridge is not None and hasattr(self.snapshot_bridge, "read_snapshot"):
                    snap_data, _ = self.snapshot_bridge.read_snapshot()
                elif self.snapshot_path is not None and Path(self.snapshot_path).exists():
                    try:
                        snap_data = json.loads(Path(self.snapshot_path).read_text(encoding="utf-8"))
                    except Exception:
                        snap_data = None

                eff_sid = (snap_data.get("session_id") if isinstance(snap_data, dict) else None) or "LOCAL-REVIEW"
                paper_payload = RuntimeSnapshotBridge.extract_paper_payload(snap_data, session_id=eff_sid)
                if paper_payload is None:
                    paper_payload = self.desktop_app._load_runtime_paper(session_id=eff_sid)

                paper_state = build_paper_account(paper_payload)
                self._send_json(200, paper_state.as_dict())
                return

            if route == "/api/research/refresh":
                payload = self._request_json() if self.headers.get("Content-Length") else {}
                symbol = str(payload.get("symbol", "")).strip().upper() if isinstance(payload, dict) else ""
                if not symbol:
                    snap_data = None
                    if self.snapshot_bridge is not None and hasattr(self.snapshot_bridge, "read_snapshot"):
                        snap_data, _ = self.snapshot_bridge.read_snapshot()
                    if snap_data:
                        symbol = snap_data.get("market", {}).get("symbol") or (
                            snap_data.get("session", {}).get("symbol") if isinstance(snap_data.get("session"), dict) else None
                        ) or "ITC"
                    else:
                        symbol = "ITC"

                refreshed_count = 0
                error_msg = None
                try:
                    from jarvis.integrations.browser_adapter import BrowserResearchAdapter
                    adapter = BrowserResearchAdapter()
                    res = adapter.perform_research(topic=symbol, symbol=symbol, max_results=5)
                    refreshed_count = len(res.results)
                except Exception as exc:
                    error_msg = str(exc)

                from desktop.read_models import build_research_panel
                snap_data = None
                if self.snapshot_bridge is not None and hasattr(self.snapshot_bridge, "read_snapshot"):
                    snap_data, _ = self.snapshot_bridge.read_snapshot()

                decision_ts = snap_data.get("market", {}).get("decision_time") if snap_data else None
                evidence_items = self.desktop_app._load_runtime_research(
                    symbol=symbol,
                    as_of=decision_ts,
                )
                panel_state = build_research_panel(
                    evidence_items,
                    decision_timestamp=decision_ts,
                    selected_symbol=symbol,
                    empty_reason=f"Provider refresh completed (new items: {refreshed_count}). No further causal items for '{symbol}'." if not evidence_items else None,
                )
                res_dict = panel_state.as_dict()
                res_dict["refreshed_count"] = refreshed_count
                if error_msg:
                    res_dict["provider_warning"] = error_msg
                self._send_json(200, res_dict)
                return

            if route == "/api/screen/permission":
                payload = self._safe_request_json()
                granted = bool(payload.get("granted", False))
                reason = str(payload.get("reason", "Operator request via desktop shell"))
                svc = self._get_screen_service()
                if svc is not None:
                    if granted:
                        svc.grant_permission(reason=reason)
                    else:
                        svc.revoke_permission(reason=reason)
                    state = svc.get_panel_state()
                    self._send_json(200, {
                        "status": "SUCCESS",
                        "permission_granted": granted,
                        "screen": state.as_dict(),
                    })
                else:
                    self._send_json(200, {"status": "NO_SERVICE", "permission_granted": False})
                return

            if route == "/api/screen/control":
                payload = self._safe_request_json()
                action = str(payload.get("action", "")).lower().strip()
                svc = self._get_screen_service()
                if svc is None:
                    self._send_json(400, {"status": "ERROR", "error": "Screen service not available"})
                    return
                try:
                    if action == "start":
                        svc.start_continuous()
                    elif action == "stop":
                        svc.stop_continuous()
                    elif action == "pause":
                        svc.pause_continuous()
                    elif action == "resume":
                        svc.resume_continuous()
                    elif action in ("capture_now", "capture"):
                        m_sym = payload.get("market_symbol")
                        m_tf = payload.get("market_timeframe")
                        m_price = payload.get("market_price")
                        svc.capture_once(market_symbol=m_sym, market_timeframe=m_tf, market_price=m_price)
                    else:
                        self._send_json(400, {"status": "ERROR", "error": f"Unknown action: '{action}'"})
                        return
                    state = svc.get_panel_state()
                    self._send_json(200, {
                        "status": "SUCCESS",
                        "action": action,
                        "screen": state.as_dict(),
                    })
                except PermissionError as exc:
                    self._send_json(403, {
                        "status": "PERMISSION_DENIED",
                        "error": str(exc),
                        "screen": svc.get_panel_state().as_dict(),
                    })
                except Exception as exc:
                    self._send_json(500, {"status": "ERROR", "error": str(exc)})
                return

            if route == "/api/screen/reconcile":
                payload = self._safe_request_json()
                svc = self._get_screen_service()
                if svc is None:
                    self._send_json(400, {"status": "ERROR", "error": "Screen service not available"})
                    return
                m_sym = str(payload.get("market_symbol", "NIFTY 50"))
                m_tf = str(payload.get("market_timeframe", "5m"))
                m_price = payload.get("market_price")
                state = svc.reconcile(market_symbol=m_sym, market_timeframe=m_tf, market_price=m_price)
                self._send_json(200, {
                    "status": "SUCCESS",
                    "screen": state.as_dict(),
                })
                return

            if route == "/api/chat":
                payload = self._request_json()

                raw_msg = payload.get("message")
                if not isinstance(raw_msg, str) or not raw_msg.strip():
                    self._send_json(400, {"error": "Message is required and cannot be empty"})
                    return

                msg = raw_msg.strip()
                if len(msg) > 2000:
                    self._send_json(400, {"error": "Message length exceeds maximum allowed limit of 2000 characters"})
                    return

                if self.orchestrator is None or not hasattr(self.orchestrator, "handle_user_turn"):
                    self._send_json(503, {"error": "Jarvis orchestrator is unavailable"})
                    return

                conv_id = str(payload.get("conversation_id", "")).strip() or None
                approval_token = str(payload.get("approval_token", "")).strip() or None
                req_id = str(payload.get("request_id", "")).strip() or None
                corr_id = str(payload.get("correlation_id", "")).strip() or None

                turn_response = self.orchestrator.handle_user_turn(
                    msg,
                    conversation_id=conv_id,
                    request_id=req_id,
                    correlation_id=corr_id,
                    approval_token=approval_token,
                )
                self._send_json(200, turn_response.as_dict())
                return

            if route == "/api/chat/reset":
                payload = self._request_json() if self.headers.get("Content-Length") else {}
                conv_id = str(payload.get("conversation_id", "conv_default")).strip() or "conv_default"
                if self.orchestrator is not None and hasattr(self.orchestrator, "clear_conversation_history"):
                    self.orchestrator.clear_conversation_history(conv_id)
                if self.voice_session_manager is not None and hasattr(self.voice_session_manager, "cancel"):
                    self.voice_session_manager.cancel()
                self._send_json(200, {
                    "status": "SUCCESS",
                    "message": "Conversation context reset",
                    "conversation_id": conv_id,
                })
                return

            if route == "/api/voice/transcribe":
                if self.stt_service is None or not hasattr(self.stt_service, "transcribe_audio_bytes"):
                    self._send_json(503, {"error": "Voice STT service is unavailable"})
                    return

                content_type = self.headers.get("Content-Type", "")
                raw_audio = b""
                if "application/json" in content_type:
                    payload = self._request_json()
                    b64_audio = payload.get("audio_base64")
                    if b64_audio:
                        import base64
                        try:
                            raw_audio = base64.b64decode(b64_audio)
                        except Exception as exc:
                            self._send_json(400, {"error": f"Invalid base64 audio payload: {exc}"})
                            return
                    else:
                        self._send_json(400, {"error": "audio_base64 is required in JSON payload"})
                        return
                else:
                    content_length_str = self.headers.get("Content-Length")
                    if not content_length_str:
                        self._send_json(400, {"error": "Content-Length header required"})
                        return
                    length = int(content_length_str)
                    if length <= 0 or length > 10 * 1024 * 1024:
                        self._send_json(400, {"error": "Invalid audio payload length"})
                        return
                    raw_audio = self.rfile.read(length)

                res = self.stt_service.transcribe_audio_bytes(raw_audio)
                self._send_json(200, res.as_dict())
                return

            if route == "/api/voice/record/start":
                bridge = self._get_capture_bridge()
                payload = self._safe_request_json()
                dev_id = payload.get("device_id")
                try:
                    active_dev = bridge.start_recording(device_id=dev_id)
                    self._send_json(200, {
                        "status": "RECORDING",
                        "device": active_dev.as_dict(),
                        "max_duration_seconds": bridge.max_duration_seconds,
                    })
                except Exception as exc:
                    self._send_json(400, {"error": str(exc)})
                return

            if route == "/api/voice/record/stop":
                bridge = self._get_capture_bridge()
                payload = self._safe_request_json()
                auto_transcribe = bool(payload.get("auto_transcribe", True))
                try:
                    audio_bytes = bridge.stop_recording()
                except Exception as exc:
                    self._send_json(400, {"error": str(exc)})
                    return

                if not audio_bytes:
                    self._send_json(200, {
                        "status": "EMPTY_AUDIO",
                        "text": "",
                        "error": "No speech detected or empty recording.",
                    })
                    return

                res_dict: dict[str, Any] = {"status": "STOPPED", "audio_size_bytes": len(audio_bytes)}
                if auto_transcribe and self.stt_service is not None and hasattr(self.stt_service, "transcribe_audio_bytes"):
                    transcription = self.stt_service.transcribe_audio_bytes(audio_bytes)
                    res_dict["transcription"] = transcription.as_dict()
                    res_dict["text"] = transcription.text
                self._send_json(200, res_dict)
                return

            if route == "/api/voice/record/cancel":
                bridge = self._get_capture_bridge()
                bridge.cancel_recording()
                self._send_json(200, {"status": "CANCELLED"})
                return

            if route == "/api/voice/play":
                p_bridge = self._get_playback_bridge()
                content_type = self.headers.get("Content-Type", "")
                raw_audio = b""
                if "application/json" in content_type:
                    payload = self._safe_request_json()
                    b64_audio = payload.get("audio_base64")
                    if b64_audio:
                        import base64
                        try:
                            raw_audio = base64.b64decode(b64_audio)
                        except Exception as exc:
                            self._send_json(400, {"error": f"Invalid base64 audio payload: {exc}"})
                            return
                else:
                    length = int(self.headers.get("Content-Length", 0))
                    if length > 0:
                        raw_audio = self.rfile.read(length)

                if not raw_audio:
                    self._send_json(400, {"error": "audio payload is required"})
                    return

                success = p_bridge.play(raw_audio)
                self._send_json(200, {"status": "PLAYING" if success else "PLAYBACK_FAILED"})
                return

            if route == "/api/voice/session/start":
                if self.voice_session_manager is None:
                    self._send_json(503, {"error": "Voice session manager is unavailable"})
                    return
                content_length = int(self.headers.get("Content-Length", "0"))
                payload = self._request_json() if content_length > 0 else {}
                sess_id = payload.get("session_id")
                try:
                    self.voice_session_manager.start_session(sess_id)
                    self._send_json(200, self.voice_session_manager.get_state())
                except RuntimeError as exc:
                    self._send_json(409, {"error": str(exc)})
                return

            if route == "/api/voice/session/confirm":
                if self.voice_session_manager is None:
                    self._send_json(503, {"error": "Voice session manager is unavailable"})
                    return
                payload = self._request_json()
                text = payload.get("text")
                token = payload.get("approval_token")
                try:
                    res = self.voice_session_manager.confirm_and_execute_turn(text, approval_token=token)
                    self._send_json(200, res)
                except ValueError as exc:
                    self._send_json(400, {"error": str(exc)})
                except RuntimeError as exc:
                    self._send_json(409, {"error": str(exc)})
                return

            if route == "/api/voice/session/interrupt":
                if self.voice_session_manager is not None:
                    self.voice_session_manager.interrupt()
                elif self.tts_service is not None:
                    self.tts_service.stop()
                self._send_json(200, {"status": "INTERRUPTED"})
                return

            if route == "/api/voice/session/cancel":
                if self.voice_session_manager is not None:
                    self.voice_session_manager.cancel()
                self._send_json(200, {"status": "CANCELLED"})
                return

            if route == "/api/voice/tts/speak":
                if self.tts_service is None or not hasattr(self.tts_service, "synthesize"):
                    self._send_json(503, {"error": "TTS service is unavailable"})
                    return
                payload = self._request_json()
                raw_text = str(payload.get("text", "")).strip()
                from jarvis.voice.audio_device import scrub_secrets_from_speech
                clean_text = scrub_secrets_from_speech(raw_text)
                res = self.tts_service.synthesize(clean_text)
                if res.status == "SUCCESS" and res.audio_bytes:
                    p_bridge = self._get_playback_bridge()
                    p_bridge.play(res.audio_bytes)
                self._send_json(200, res.as_dict())
                return

            if route == "/api/preferences":
                payload = self._request_json()
                from jarvis.settings.preferences import PreferencesManager
                mgr = PreferencesManager()
                lang = payload.get("language")
                if lang:
                    mgr.update_voice(language=str(lang))
                level = payload.get("autonomy_level")
                if level:
                    from jarvis.core.permissions import AutonomyLevel
                    try:
                        mgr.update_autonomy(default_level=AutonomyLevel(str(level).upper()))
                    except ValueError:
                        pass
                self._send_json(200, mgr.get_preferences().as_dict())
                return

            if route == "/api/auth/session":
                payload = self._request_json()
                from jarvis.security.access_control import LocalAccessControl, UserRole
                auth = LocalAccessControl()
                user_id = str(payload.get("user_id", "operator"))
                role_str = str(payload.get("role", "VIEWER")).upper()
                try:
                    role = UserRole(role_str)
                except ValueError:
                    role = UserRole.VIEWER
                session = auth.create_session(user_id=user_id, role=role)
                self._send_json(200, session.as_dict())
                return

            if route == "/api/memory":
                payload = self._request_json()
                if not isinstance(payload, dict):
                    self._send_json(400, {"error": "JSON payload required"})
                    return
                if self.memory_service is None or not hasattr(self.memory_service, "store"):
                    self._send_json(503, {"error": "Memory service unavailable"})
                    return
                summary = str(payload.get("summary") or "").strip()
                cat_str = str(payload.get("category") or "USER_PREFERENCE").strip().upper()
                if not summary:
                    self._send_json(400, {"error": "summary is required"})
                    return
                from jarvis.memory.models import MemoryCategory, MemoryRecord
                try:
                    cat_enum = MemoryCategory(cat_str)
                except ValueError:
                    self._send_json(400, {"error": f"Invalid category. Must be one of {[c.value for c in MemoryCategory]}"})
                    return
                now = datetime.now(timezone.utc)
                mem_id = f"mem_{int(now.timestamp() * 1000)}"
                content = payload.get("content") or {}
                if not isinstance(content, dict):
                    content = {"text": str(content)}
                tags = tuple(str(t) for t in payload.get("tags") or ())
                rec = MemoryRecord(
                    memory_id=mem_id,
                    category=cat_enum,
                    summary=summary,
                    content=content,
                    created_at=now,
                    updated_at=now,
                    source=str(payload.get("source") or "operator_desktop"),
                    tags=tags,
                    user_approved=True,
                )
                try:
                    stored = self.memory_service.store(rec)
                    self._send_json(200, {
                        "status": "PERSISTED",
                        "memory": stored.as_dict(),
                        "authority": "OBSERVATION_ONLY",
                    })
                except Exception as exc:
                    self._send_json(400, {"error": str(exc)})
                return

            if route == "/api/notifications/acknowledge":
                payload = self._request_json()
                nid = str(payload.get("notification_id", "")).strip()
                ack_by = str(payload.get("acknowledged_by", "OPERATOR")).strip()
                if not nid:
                    self._send_json(400, {"error": "notification_id is required"})
                    return
                if self.notification_sink is None or not hasattr(self.notification_sink, "acknowledge"):
                    self._send_json(503, {"error": "Notification sink unavailable"})
                    return
                success = self.notification_sink.acknowledge(nid, acknowledged_by=ack_by)
                if success:
                    self._send_json(200, {
                        "status": "ACKNOWLEDGED",
                        "notification_id": nid,
                        "acknowledged_by": ack_by,
                        "success": True,
                    })
                else:
                    self._send_json(404, {"error": f"Notification '{nid}' not found or could not be acknowledged"})
                return

            if route == "/api/notifications/read":
                payload = self._request_json()
                nid = str(payload.get("notification_id", "")).strip()
                if not nid:
                    self._send_json(400, {"error": "notification_id is required"})
                    return
                if self.notification_sink is None or not hasattr(self.notification_sink, "mark_read"):
                    self._send_json(503, {"error": "Notification sink unavailable"})
                    return
                success = self.notification_sink.mark_read(nid)
                if success:
                    self._send_json(200, {
                        "status": "READ",
                        "notification_id": nid,
                        "success": True,
                    })
                else:
                    self._send_json(404, {"error": f"Notification '{nid}' not found"})
                return

            if route == "/api/notifications/read-all":
                if self.notification_sink is None or not hasattr(self.notification_sink, "mark_all_read"):
                    self._send_json(503, {"error": "Notification sink unavailable"})
                    return
                count = self.notification_sink.mark_all_read()
                self._send_json(200, {
                    "status": "ALL_READ",
                    "count": count,
                    "success": True,
                })
                return

            if route == "/api/notifications/create":
                payload = self._request_json()
                title = str(payload.get("title", "")).strip()
                msg = str(payload.get("message", "")).strip()
                ntype_str = str(payload.get("type", "SYSTEM_ALERT")).strip().upper()
                sev_str = str(payload.get("severity", "INFO")).strip().upper()
                if not title:
                    self._send_json(400, {"error": "title is required"})
                    return
                import uuid
                from jarvis.tasks.notifications import Notification, NotificationSeverity, NotificationType
                try:
                    ntype = NotificationType(ntype_str)
                except ValueError:
                    ntype = NotificationType.GENERAL
                try:
                    nsev = NotificationSeverity(sev_str)
                except ValueError:
                    nsev = NotificationSeverity.INFO

                notif_id = f"notif_{uuid.uuid4().hex[:12]}"
                notif = Notification(
                    notification_id=notif_id,
                    notification_type=ntype,
                    severity=nsev,
                    title=title,
                    message=msg,
                    timestamp=datetime.now(timezone.utc),
                    correlation_id=payload.get("correlation_id"),
                    metadata=payload.get("metadata", {}),
                )
                if self.notification_sink is not None and hasattr(self.notification_sink, "deliver"):
                    self.notification_sink.deliver(notif)
                    self._send_json(200, {
                        "status": "CREATED",
                        "notification": notif.as_dict(),
                        "success": True,
                    })
                else:
                    self._send_json(503, {"error": "Notification sink unavailable"})
                return

            if route == "/api/review":
                payload = self._request_json()
                action = str(payload.get("action", "")).strip().upper()
                if action not in {item.value for item in ManualReviewAction}:
                    self._send_json(400, {"error": "action must be ACCEPT or REJECT"})
                    return

                snap_path = self.snapshot_path
                if snap_path is None and self.snapshot_bridge is not None:
                    snap_path = getattr(self.snapshot_bridge, "snapshot_path", None)
                if snap_path is None:
                    snap_path = DEFAULT_SNAPSHOT_PATH
                snap_path = Path(snap_path)
                if not snap_path.exists():
                    self._send_json(400, {"error": f"Snapshot file not found: {snap_path}"})
                    return

                j = self.journal
                if j is None:
                    j_path = self.journal_path or DEFAULT_JOURNAL_PATH
                    j = ManualReviewJournal(ManualReviewStore(j_path))
                    self.journal = j

                raw_reviewed_at = payload.get("reviewed_at")
                if raw_reviewed_at:
                    try:
                        reviewed_at = datetime.fromisoformat(str(raw_reviewed_at))
                        if reviewed_at.tzinfo is None:
                            reviewed_at = reviewed_at.replace(tzinfo=timezone.utc)
                    except Exception as exc:
                        self._send_json(400, {"error": f"Invalid reviewed_at timestamp: {exc}"})
                        return
                else:
                    reviewed_at = datetime.now(timezone.utc)

                review_note = str(payload.get("review_note", "")).strip()
                symbol = str(payload.get("symbol", "")).strip().upper() or None

                try:
                    record = record_review(
                        snapshot_path=snap_path,
                        journal=j,
                        action=action,
                        reviewed_at=reviewed_at,
                        review_note=review_note,
                        symbol=symbol,
                    )
                except (ValueError, DashboardConfigurationError) as exc:
                    self._send_json(400, {"error": str(exc)})
                    return

                audit_log = getattr(self.orchestrator, "audit_log", None) or getattr(self.orchestrator, "_audit_log", None)
                if audit_log is not None and hasattr(audit_log, "record"):
                    try:
                        from jarvis.core.audit import AuditEventType
                        ev_type = (
                            AuditEventType.APPROVAL_GRANTED
                            if action == ManualReviewAction.ACCEPT.value
                            else AuditEventType.APPROVAL_REJECTED
                        )
                        audit_log.record(
                            event_id=f"REV-{record.review_id}",
                            event_type=ev_type,
                            subject=f"v1_signal:{record.symbol}",
                            outcome="ACCEPTED" if action == ManualReviewAction.ACCEPT.value else "REJECTED",
                            details={
                                "review_id": record.review_id,
                                "signal_id": record.signal_id,
                                "symbol": record.symbol,
                                "action": record.action.value,
                                "decision": action,
                                "reviewed_at": record.reviewed_at.isoformat(),
                                "broker_order": False,
                                "live_broker_locked": True,
                            },
                        )
                    except Exception:
                        pass

                self._send_json(201, record.to_dict())
                return

            if route == "/api/outcome":
                payload = self._request_json()
                review_id = str(payload.get("review_id", "")).strip()
                if not review_id:
                    self._send_json(400, {"error": "review_id is required"})
                    return

                j = self.journal
                if j is None:
                    j_path = self.journal_path or DEFAULT_JOURNAL_PATH
                    j = ManualReviewJournal(ManualReviewStore(j_path))
                    self.journal = j

                try:
                    outcome = record_outcome(journal=j, payload=payload)
                except (ValueError, KeyError, DashboardConfigurationError) as exc:
                    self._send_json(400, {"error": str(exc)})
                    return

                self._send_json(201, outcome.to_dict())
                return

            if route == "/api/replay/step":
                ctrl = self._get_replay_controller()
                count = 1
                payload = self._safe_request_json()
                if "count" in payload:
                    try:
                        count = int(payload["count"])
                    except (ValueError, TypeError):
                        self._send_json(400, {"error": "count must be an integer >= 1"})
                        return
                if count < 1:
                    self._send_json(400, {"error": "count must be positive integer >= 1"})
                    return
                state = ctrl.step(count=count)
                self._send_json(200, ctrl.to_dict())
                return

            if route == "/api/replay/step_back":
                ctrl = self._get_replay_controller()
                count = 1
                payload = self._safe_request_json()
                if "count" in payload:
                    try:
                        count = int(payload["count"])
                    except (ValueError, TypeError):
                        self._send_json(400, {"error": "count must be an integer >= 1"})
                        return
                if count < 1:
                    self._send_json(400, {"error": "count must be positive integer >= 1"})
                    return
                state = ctrl.step_back(count=count)
                self._send_json(200, ctrl.to_dict())
                return

            if route == "/api/replay/pause":
                ctrl = self._get_replay_controller()
                state = ctrl.pause()
                self._send_json(200, ctrl.to_dict())
                return

            if route == "/api/replay/resume":
                ctrl = self._get_replay_controller()
                state = ctrl.resume()
                self._send_json(200, ctrl.to_dict())
                return

            if route == "/api/replay/seek":
                ctrl = self._get_replay_controller()
                payload = self._safe_request_json()
                if "cursor" not in payload:
                    self._send_json(400, {"error": "cursor is required"})
                    return
                try:
                    target_cursor = int(payload["cursor"])
                except (ValueError, TypeError):
                    self._send_json(400, {"error": "cursor must be an integer"})
                    return
                state = ctrl.seek(target_cursor)
                self._send_json(200, ctrl.to_dict())
                return

            if route == "/api/replay/select_session":
                ctrl = self._get_replay_controller()
                payload = self._safe_request_json()
                session_id = payload.get("session_id")
                if not isinstance(session_id, str) or not session_id.strip():
                    self._send_json(400, {"error": "session_id is required and must be a non-empty string"})
                    return
                state = ctrl.select_session(session_id.strip())
                self._send_json(200, ctrl.to_dict(include_events=True))
                return

            # -----------------------------------------------------------------
            # Tasks & Scheduler Management Endpoints
            # -----------------------------------------------------------------
            if route == "/api/tasks":
                if self.task_service is None:
                    self._send_json(503, {"error": "Task service is unavailable"})
                    return
                payload = self._request_json()
                raw_type = str(payload.get("task_type", "")).strip()
                from jarvis.tasks.models import TaskPriority, TaskType
                try:
                    task_type = TaskType(raw_type)
                except ValueError:
                    self._send_json(400, {"error": f"Invalid task_type '{raw_type}'. Allowed: {[t.value for t in TaskType]}"})
                    return
                description = str(payload.get("description", "")).strip()
                if not description:
                    self._send_json(400, {"error": "description must not be empty"})
                    return

                instruction = str(payload.get("instruction") or payload.get("command") or "").strip()
                if "live" in instruction.lower() and ("order" in instruction.lower() or "broker" in instruction.lower()):
                    self._send_json(403, {"error": "Live broker operations are strictly locked and prohibited in background tasks."})
                    return

                raw_priority = payload.get("priority", 20)
                try:
                    if isinstance(raw_priority, str) and raw_priority.upper() in TaskPriority.__members__:
                        priority = TaskPriority[raw_priority.upper()]
                    else:
                        priority = TaskPriority(int(raw_priority))
                except (ValueError, TypeError):
                    priority = TaskPriority.NORMAL

                timeout_sec = float(payload.get("timeout_seconds", 60.0))
                max_retries = int(payload.get("max_retries", 0))
                idempotency_key = payload.get("idempotency_key")
                due_at_str = payload.get("due_at")
                due_at = datetime.fromisoformat(due_at_str) if due_at_str else None

                try:
                    task_rec = self.task_service.create_task(
                        task_type=task_type,
                        description=description,
                        instruction=instruction if instruction else None,
                        priority=priority,
                        timeout_seconds=timeout_sec,
                        max_retries=max_retries,
                        idempotency_key=idempotency_key,
                        due_at=due_at,
                        metadata=payload.get("metadata", {}),
                    )
                    self._send_json(201, {"task": task_rec.as_dict()})
                except Exception as e:
                    self._send_json(409 if "already active" in str(e).lower() else 400, {"error": str(e)})
                return

            if route.startswith("/api/tasks/") and not route.startswith("/api/tasks/schedules"):
                sub_parts = route[len("/api/tasks/"):].strip("/").split("/")
                task_id = sub_parts[0]
                action = sub_parts[1] if len(sub_parts) > 1 else None

                if self.task_service is None:
                    self._send_json(503, {"error": "Task service is unavailable"})
                    return

                if action == "cancel":
                    payload = self._safe_request_json()
                    reason = str(payload.get("reason", "Cancelled by user via API"))
                    try:
                        cancelled = self.task_service.cancel_task(task_id, reason=reason)
                        self._send_json(200, {"task": cancelled.as_dict()})
                    except Exception as e:
                        self._send_json(404 if "not found" in str(e).lower() else 400, {"error": str(e)})
                    return

                if action == "retry":
                    try:
                        retried = self.task_service.retry_task(task_id)
                        self._send_json(200, {"task": retried.as_dict()})
                    except Exception as e:
                        self._send_json(404 if "not found" in str(e).lower() else 400, {"error": str(e)})
                    return

                if action == "execute":
                    payload = self._safe_request_json()
                    instruction = str(payload.get("instruction", "")).strip()
                    try:
                        executed = self.task_service.execute_task(task_id, instruction_text=instruction)
                        self._send_json(200, {"task": executed.as_dict()})
                    except Exception as e:
                        self._send_json(404 if "not found" in str(e).lower() else 400, {"error": str(e)})
                    return

            if route == "/api/tasks/schedules":
                adapter = self._get_scheduler_adapter()
                payload = self._request_json()
                from jarvis.tasks.models import ScheduleType, TaskType
                name = str(payload.get("name", "")).strip()
                if not name:
                    self._send_json(400, {"error": "name must not be empty"})
                    return
                raw_type = str(payload.get("task_type", "")).strip()
                try:
                    task_type = TaskType(raw_type)
                except ValueError:
                    self._send_json(400, {"error": f"Invalid task_type '{raw_type}'"})
                    return
                expression = str(payload.get("expression", "")).strip()
                if not expression:
                    self._send_json(400, {"error": "expression must not be empty"})
                    return
                stype_str = str(payload.get("schedule_type", "INTERVAL")).upper()
                try:
                    schedule_type = ScheduleType(stype_str)
                except ValueError:
                    schedule_type = ScheduleType.INTERVAL

                tz_str = str(payload.get("timezone_str", "UTC")).strip()
                instruction = payload.get("instruction")
                try:
                    sched = adapter.create_schedule(
                        name=name,
                        task_type=task_type,
                        expression=expression,
                        schedule_type=schedule_type,
                        timezone_str=tz_str,
                        instruction=instruction,
                        metadata=payload.get("metadata", {}),
                    )
                    self._send_json(201, {"schedule": sched.as_dict()})
                except Exception as e:
                    self._send_json(400, {"error": str(e)})
                return

            if route.startswith("/api/tasks/schedules/"):
                sub_parts = route[len("/api/tasks/schedules/"):].strip("/").split("/")
                schedule_id = sub_parts[0]
                action = sub_parts[1] if len(sub_parts) > 1 else None
                adapter = self._get_scheduler_adapter()

                if action == "pause":
                    try:
                        s = adapter.pause_schedule(schedule_id)
                        self._send_json(200, {"schedule": s.as_dict()})
                    except Exception as e:
                        self._send_json(404 if "not found" in str(e).lower() else 400, {"error": str(e)})
                    return

                if action == "resume":
                    try:
                        s = adapter.resume_schedule(schedule_id)
                        self._send_json(200, {"schedule": s.as_dict()})
                    except Exception as e:
                        self._send_json(404 if "not found" in str(e).lower() else 400, {"error": str(e)})
                    return

                if action == "edit":
                    payload = self._request_json()
                    from jarvis.tasks.models import ScheduleType
                    stype = ScheduleType(payload["schedule_type"]) if "schedule_type" in payload else None
                    try:
                        s = adapter.edit_schedule(
                            schedule_id=schedule_id,
                            name=payload.get("name"),
                            expression=payload.get("expression"),
                            schedule_type=stype,
                            timezone_str=payload.get("timezone_str"),
                            instruction=payload.get("instruction"),
                        )
                        self._send_json(200, {"schedule": s.as_dict()})
                    except Exception as e:
                        self._send_json(404 if "not found" in str(e).lower() else 400, {"error": str(e)})
                    return

                if action == "delete":
                    deleted = adapter.delete_schedule(schedule_id)
                    self._send_json(200, {"deleted": deleted})
                    return

                if action == "trigger":
                    sched = adapter._journal.get_schedule(schedule_id) if adapter._journal else None
                    if not sched:
                        self._send_json(404, {"error": f"Schedule '{schedule_id}' not found"})
                        return
                    from jarvis.tasks.models import TaskPriority
                    task_rec = self.task_service.create_task(
                        task_type=sched.task_type,
                        description=f"Manual trigger of schedule '{sched.name}'",
                        instruction=sched.instruction,
                        priority=TaskPriority.HIGH,
                        metadata={"schedule_id": sched.schedule_id, "triggered_manually": True},
                    )
                    self._send_json(201, {"task": task_rec.as_dict()})
                    return

            self._send_json(404, {"error": "Route not found"})
        except RuntimeError as exc:
            # Concurrency / duplicate submission rejection
            self._send_json(409, {"error": str(exc)})
        except (ValueError, TypeError) as exc:
            self._send_json(400, {"error": str(exc)})
        except Exception:
            self._send_json(500, {"error": "Internal server error occurred during turn processing"})

    def log_message(self, fmt: str, *args: Any) -> None:
        """Override to avoid cluttering test outputs."""


def create_desktop_server(
    host: str = "127.0.0.1",
    port: int = 8766,
    *,
    orchestrator: Any | None = None,
    desktop_app: DesktopApplication | None = None,
    index_html_path: Path | None = None,
    snapshot_path: Path | None = None,
    snapshot_bridge: Any | None = None,
    task_service: Any | None = None,
    task_daemon: Any | None = None,
    scheduler_adapter: Any | None = None,
    memory_service: Any | None = None,
    notification_sink: Any | None = None,
    stt_service: Any | None = None,
    tts_service: Any | None = None,
    voice_session_manager: Any | None = None,
    telemetry_service: Any | None = None,
    journal: ManualReviewJournal | None = None,
    journal_path: Path | None = None,
    timeline_reader: Any | None = None,
    replay_controller: Any | None = None,
    device_manager: Any | None = None,
    capture_bridge: Any | None = None,
    playback_bridge: Any | None = None,
    candidate_store: Any | None = None,
    candidate_store_path: Path | None = None,
    champion_controller: Any | None = None,
    screen_service: Any | None = None,
    monitoring_runtime: Any | None = None,
    monitoring: Any | None = None,
    hypothesis_store: Any | None = None,
    experiment_registry: Any | None = None,
) -> ThreadingHTTPServer:
    """Create a configured ThreadingHTTPServer for the Desktop UI and chat endpoint."""
    _validate_loopback_host(host)

    active_monitoring = monitoring or monitoring_runtime
    if active_monitoring is None and desktop_app is not None:
        active_monitoring = getattr(desktop_app, "monitoring", None)
    if active_monitoring is None:
        try:
            from monitoring.runtime import MonitoringRuntime
            active_monitoring = MonitoringRuntime()
        except Exception:
            active_monitoring = None

    app = desktop_app or JarvisDesktopApplication(include_chat=True, monitoring=active_monitoring)
    if getattr(app, "monitoring", None) is None and active_monitoring is not None:
        try:
            app.monitoring = active_monitoring
        except Exception:
            pass
    html_path = index_html_path or (Path(__file__).resolve().parent / "index.html")
    if not html_path.exists():
        raise DesktopServerConfigurationError(f"desktop index.html not found: {html_path}")

    bridge = snapshot_bridge
    if bridge is None and snapshot_path is not None:
        from desktop.snapshot_bridge import RuntimeSnapshotBridge
        bridge = RuntimeSnapshotBridge(snapshot_path)

    active_journal = journal
    target_journal_path = journal_path
    if active_journal is None and (target_journal_path or DEFAULT_JOURNAL_PATH).exists():
        target_journal_path = target_journal_path or DEFAULT_JOURNAL_PATH
        active_journal = ManualReviewJournal(ManualReviewStore(target_journal_path))
    elif active_journal is None and target_journal_path is not None:
        active_journal = ManualReviewJournal(ManualReviewStore(target_journal_path))

    active_reader = timeline_reader
    active_replay = replay_controller
    if active_reader is None:
        try:
            from desktop.timeline_replay import HistoricalTimelineReader
            active_reader = HistoricalTimelineReader()
        except Exception:
            active_reader = None

    if active_replay is None and active_reader is not None:
        try:
            from desktop.timeline_replay import SessionReplayController
            active_replay = SessionReplayController(timeline_reader=active_reader)
        except Exception:
            active_replay = None

    active_device_mgr = device_manager
    if active_device_mgr is None:
        try:
            from jarvis.voice.audio_device import AudioDeviceManager
            active_device_mgr = AudioDeviceManager()
        except Exception:
            active_device_mgr = None

    active_capture = capture_bridge
    if active_capture is None and active_device_mgr is not None:
        try:
            from jarvis.voice.audio_device import HardwareAudioCaptureBridge
            active_capture = HardwareAudioCaptureBridge(device_manager=active_device_mgr)
        except Exception:
            active_capture = None

    active_playback = playback_bridge
    if active_playback is None and active_device_mgr is not None:
        try:
            from jarvis.voice.audio_device import HardwareAudioPlaybackBridge
            active_playback = HardwareAudioPlaybackBridge(device_manager=active_device_mgr)
        except Exception:
            active_playback = None

    if getattr(app, "timeline_reader", None) is None:
        app.timeline_reader = active_reader
    if getattr(app, "replay_controller", None) is None:
        app.replay_controller = active_replay

    active_cand_store = candidate_store
    target_cand_store_path = candidate_store_path
    if active_cand_store is None and (target_cand_store_path or DEFAULT_CANDIDATE_STORE_PATH).exists():
        target_cand_store_path = target_cand_store_path or DEFAULT_CANDIDATE_STORE_PATH
        try:
            from candidate_improvement.store import CandidateImprovementStore
            active_cand_store = CandidateImprovementStore(target_cand_store_path)
        except Exception:
            active_cand_store = None
    elif active_cand_store is None and target_cand_store_path is not None:
        try:
            from candidate_improvement.store import CandidateImprovementStore
            active_cand_store = CandidateImprovementStore(target_cand_store_path)
        except Exception:
            active_cand_store = None

    active_controller = champion_controller
    if active_controller is None and active_cand_store is not None:
        try:
            from candidate_improvement.champion_controller import ChampionController
            active_controller = ChampionController(store=active_cand_store)
        except Exception:
            active_controller = None

    active_mem_svc = memory_service
    if active_mem_svc is None:
        try:
            from jarvis.config import DEFAULT_AUDIT_LOG_PATH, DEFAULT_MEMORY_DB_PATH
            from jarvis.core.audit import AuditLog
            from jarvis.memory.service import MemoryService
            from jarvis.memory.store import MemoryStore
            if DEFAULT_MEMORY_DB_PATH.exists() or Path(".stock_bot_runtime").exists():
                mem_store = MemoryStore(DEFAULT_MEMORY_DB_PATH)
                active_mem_svc = MemoryService(store=mem_store, audit_log=AuditLog(DEFAULT_AUDIT_LOG_PATH))
        except Exception:
            active_mem_svc = None

    active_task_svc = task_service
    if active_task_svc is None:
        try:
            from jarvis.config import DEFAULT_AUDIT_LOG_PATH, DEFAULT_TASK_DB_PATH
            from jarvis.core.audit import AuditLog
            from jarvis.tasks.journal import TaskJournal
            from jarvis.tasks.service import TaskService
            if DEFAULT_TASK_DB_PATH.exists() or Path(".stock_bot_runtime").exists():
                journal_store = TaskJournal(DEFAULT_TASK_DB_PATH)
                active_task_svc = TaskService(journal=journal_store, audit_log=AuditLog(DEFAULT_AUDIT_LOG_PATH))
        except Exception:
            active_task_svc = None

    active_notif_sink = notification_sink
    if active_notif_sink is None:
        try:
            from jarvis.config import DEFAULT_NOTIFICATION_DB_PATH
            from jarvis.tasks.notifications import PersistentNotificationStore
            active_notif_sink = PersistentNotificationStore(DEFAULT_NOTIFICATION_DB_PATH)
        except Exception:
            active_notif_sink = None

    if getattr(app, "notification_sink", None) is None:
        app.notification_sink = active_notif_sink

    active_orch = orchestrator
    if active_orch is None:
        try:
            from jarvis.core.adapters import register_all_roadmap_tools
            from jarvis.core.audit import AuditLog
            from jarvis.core.orchestrator import JarvisOrchestrator
            from jarvis.core.permissions import AutonomyLevel, PermissionManager
            from jarvis.core.tools import ToolRegistry

            tools = ToolRegistry()
            register_all_roadmap_tools(tools)
            pm = PermissionManager(autonomy_level=AutonomyLevel.ASSISTED)
            active_orch = JarvisOrchestrator(
                tool_registry=tools,
                permission_manager=pm,
                audit_log=AuditLog(),
                task_service=active_task_svc,
                memory_service=active_mem_svc,
            )
        except Exception:
            active_orch = None

    handler_class = type(
        "ConfiguredDesktopHandler",
        (DesktopHandler,),
        {
            "desktop_app": app,
            "orchestrator": active_orch,
            "index_html_path": html_path,
            "snapshot_path": snapshot_path,
            "snapshot_bridge": bridge,
            "task_service": active_task_svc,
            "task_daemon": task_daemon,
            "scheduler_adapter": scheduler_adapter,
            "memory_service": active_mem_svc,
            "notification_sink": active_notif_sink,
            "stt_service": stt_service,
            "tts_service": tts_service,
            "voice_session_manager": voice_session_manager,
            "telemetry_service": telemetry_service,
            "journal": active_journal,
            "journal_path": target_journal_path,
            "timeline_reader": active_reader,
            "replay_controller": active_replay,
            "device_manager": active_device_mgr,
            "capture_bridge": active_capture,
            "playback_bridge": active_playback,
            "candidate_store": active_cand_store,
            "candidate_store_path": target_cand_store_path,
            "champion_controller": active_controller,
            "screen_service": screen_service,
            "monitoring_runtime": active_monitoring,
            "hypothesis_store": hypothesis_store,
            "experiment_registry": experiment_registry,
        },
    )
    server = ResilientThreadingHTTPServer((host, port), handler_class)
    setattr(server, "task_daemon", task_daemon)
    setattr(server, "task_service", active_task_svc)
    setattr(server, "scheduler_adapter", scheduler_adapter)
    setattr(server, "notification_sink", active_notif_sink)
    setattr(server, "monitoring_runtime", active_monitoring)
    return server


__all__ = [
    "DesktopHandler",
    "DesktopServerConfigurationError",
    "create_desktop_server",
]


if __name__ == "__main__":
    import argparse
    from jarvis.config import (
        DEFAULT_AUDIT_LOG_PATH,
        DEFAULT_MEMORY_DB_PATH,
        DEFAULT_NOTIFICATION_DB_PATH,
        DEFAULT_TASK_DB_PATH,
    )
    from jarvis.core.adapters import register_all_roadmap_tools
    from jarvis.core.audit import AuditLog
    from jarvis.core.orchestrator import JarvisOrchestrator
    from jarvis.core.permissions import AutonomyLevel, PermissionManager
    from jarvis.core.tools import ToolRegistry
    from jarvis.memory.policy import MemoryPolicy
    from jarvis.memory.service import MemoryService
    from jarvis.memory.store import MemoryStore
    from jarvis.system import TelemetryConfig, TelemetryService
    from jarvis.tasks.daemon import BackgroundTaskDaemon, TaskDaemonConfig
    from jarvis.tasks.journal import TaskJournal
    from jarvis.tasks.notifications import NotificationManager, PersistentNotificationStore
    from jarvis.tasks.service import TaskService
    from jarvis.voice.session_manager import VoiceSessionConfig, VoiceSessionManager
    from jarvis.voice.stt import MockSTTEngine, STTService
    from jarvis.voice.tts import MockTTSEngine, TTSService

    parser = argparse.ArgumentParser(description="Run Jarvis Desktop Server")
    parser.add_argument("--host", default="127.0.0.1", help="Loopback host")
    parser.add_argument("--port", type=int, default=8766, help="Port (default: 8766)")
    parser.add_argument("--snapshot", type=Path, default=DEFAULT_SNAPSHOT_PATH, help="Path to operator_snapshot.json")
    parser.add_argument("--session", default=None, help="Explicit session ID")
    args = parser.parse_args()

    target_snapshot_path = Path(args.snapshot)
    if args.session:
        import os
        os.environ["STOCK_BOT_SESSION_ID"] = args.session

    audit = AuditLog(persistence_path=DEFAULT_AUDIT_LOG_PATH)
    pm = PermissionManager(autonomy_level=AutonomyLevel.ASSISTED, audit_log=audit)
    tools = ToolRegistry(permission_manager=pm, audit_log=audit)
    register_all_roadmap_tools(tools)
    mem_store = MemoryStore(DEFAULT_MEMORY_DB_PATH)
    mem_svc = MemoryService(store=mem_store, audit_log=audit)
    journal = TaskJournal(DEFAULT_TASK_DB_PATH)
    notif_store = PersistentNotificationStore(DEFAULT_NOTIFICATION_DB_PATH)
    notif_mgr = NotificationManager(sinks=[notif_store])
    task_svc = TaskService(journal=journal, audit_log=audit, notification_manager=notif_mgr)
    orch = JarvisOrchestrator(
        tool_registry=tools,
        permission_manager=pm,
        audit_log=audit,
        memory_service=mem_svc,
        task_service=task_svc,
    )
    task_svc.set_orchestrator(orch)
    daemon_cfg = TaskDaemonConfig(poll_interval_seconds=1.0)
    daemon = BackgroundTaskDaemon(
        task_service=task_svc,
        orchestrator=orch,
        audit_log=audit,
        config=daemon_cfg,
    )
    daemon.start()

    from jarvis.voice.audio_device import AudioDeviceManager, HardwareAudioCaptureBridge, HardwareAudioPlaybackBridge
    device_mgr = AudioDeviceManager()
    cap_bridge = HardwareAudioCaptureBridge(device_manager=device_mgr)
    play_bridge = HardwareAudioPlaybackBridge(device_manager=device_mgr)

    stt = STTService(engine=MockSTTEngine())
    tts = TTSService(engine=MockTTSEngine(), playback_bridge=play_bridge)
    voice_mgr = VoiceSessionManager(stt_service=stt, tts_service=tts, orchestrator=orch)
    telem_cfg = TelemetryConfig(sample_interval_sec=1.0, enable_gpu=True)
    telem_svc = TelemetryService(config=telem_cfg, autostart=True)

    from desktop.application import UnifiedDesktopApplication
    from desktop.snapshot_bridge import DEFAULT_SNAPSHOT_PATH, RuntimeSnapshotBridge
    from desktop.timeline_replay import HistoricalTimelineReader, SessionReplayController
    from monitoring.runtime import MonitoringRuntime

    timeline_reader = HistoricalTimelineReader()
    replay_controller = SessionReplayController(timeline_reader=timeline_reader)
    monitoring_rt = MonitoringRuntime()

    bridge = RuntimeSnapshotBridge(target_snapshot_path)
    app = UnifiedDesktopApplication(
        snapshot_bridge=bridge,
        timeline_reader=timeline_reader,
        replay_controller=replay_controller,
        notification_sink=notif_store,
        audit_log=audit,
        monitoring=monitoring_rt,
    )
    server = create_desktop_server(
        host=args.host,
        port=args.port,
        orchestrator=orch,
        desktop_app=app,
        snapshot_path=target_snapshot_path,
        snapshot_bridge=bridge,
        task_service=task_svc,
        task_daemon=daemon,
        memory_service=mem_svc,
        notification_sink=notif_store,
        stt_service=stt,
        tts_service=tts,
        voice_session_manager=voice_mgr,
        telemetry_service=telem_svc,
        journal_path=DEFAULT_JOURNAL_PATH if DEFAULT_JOURNAL_PATH.exists() else None,
        timeline_reader=timeline_reader,
        replay_controller=replay_controller,
        device_manager=device_mgr,
        capture_bridge=cap_bridge,
        playback_bridge=play_bridge,
        monitoring_runtime=monitoring_rt,
    )
    print(f"Jarvis Desktop Server running at http://{args.host}:{args.port}/")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down server...")
    finally:
        daemon.stop(timeout=5.0)
        server.server_close()

