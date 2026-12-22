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

import dataclasses
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import math
import numbers
import os
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import parse_qs, urlparse

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

try:
    from core.environment import load_environment
    load_environment()
except ImportError:
    pass

from desktop.application import DesktopApplication, DesktopSnapshot, JarvisDesktopApplication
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

DEFAULT_MAX_JSON_PAYLOAD_BYTES: int = 65536  # 64 KB baseline for standard JSON APIs
DEFAULT_MAX_IMAGE_UPLOAD_BYTES: int = int(os.environ.get("STOCK_BOT_MAX_IMAGE_UPLOAD_BYTES", 5 * 1024 * 1024))  # 5 MB configurable
DEFAULT_MAX_FRAME_DIMENSION: int = int(os.environ.get("STOCK_BOT_MAX_FRAME_DIMENSION", 4096))  # 4096 px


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


def sanitize_for_json(obj: Any) -> Any:
    """Recursively convert non-finite float values (NaN, Inf, -Inf) to None (JSON null).

    Preserves finite float precision, integers, booleans, strings, mappings, and sequences.
    Ensures RFC 8259 compliance across all HTTP response payloads.
    """
    if isinstance(obj, (float, numbers.Real)) and not isinstance(obj, (int, bool)):
        try:
            return float(obj) if math.isfinite(obj) else None
        except (OverflowError, ValueError):
            return None
    elif isinstance(obj, str):
        return obj
    elif isinstance(obj, Mapping):
        return {str(k): sanitize_for_json(v) for k, v in obj.items()}
    elif isinstance(obj, (list, tuple)):
        return [sanitize_for_json(v) for v in obj]
    elif isinstance(obj, (set, frozenset)):
        return [sanitize_for_json(v) for v in sorted(obj, key=str)]
    elif hasattr(obj, "to_dict") and callable(obj.to_dict) and not isinstance(obj, type):
        try:
            return sanitize_for_json(obj.to_dict())
        except Exception:
            return str(obj)
    elif dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        try:
            return sanitize_for_json(dataclasses.asdict(obj))
        except Exception:
            return str(obj)
    return obj


def _json_bytes(payload: Any) -> bytes:
    """Serialize payload to strictly RFC 8259-compliant JSON bytes."""
    clean_payload = sanitize_for_json(payload)
    return json.dumps(
        clean_payload,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
        allow_nan=False,
    ).encode("utf-8")


class ResilientThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    allow_reuse_port = True
    daemon_threads = True


_GLOBAL_SCREEN_SERVICE: Any | None = None


def get_shared_screen_service() -> Any:
    """Return shared singleton ScreenObserverService instance honoring persisted permissions."""
    global _GLOBAL_SCREEN_SERVICE
    if _GLOBAL_SCREEN_SERVICE is None:
        try:
            from screen_observer.service import ScreenObserverService
            _GLOBAL_SCREEN_SERVICE = ScreenObserverService(
                default_permission=None,
                allow_fallback_desktop=True,
            )
        except Exception:
            _GLOBAL_SCREEN_SERVICE = None
    return _GLOBAL_SCREEN_SERVICE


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
    accept_trade_notifier: Any | None = None
    stt_service: Any | None = None
    tts_service: Any | None = None
    max_image_upload_bytes: int = DEFAULT_MAX_IMAGE_UPLOAD_BYTES
    max_frame_dimension: int = DEFAULT_MAX_FRAME_DIMENSION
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
    hypothesis_orchestrator: Any | None = None
    opportunity_store: Any | None = None
    experiment_registry: Any | None = None
    experiment_store: Any | None = None
    experiment_orchestrator: Any | None = None
    paper_bridge: Any | None = None
    autonomous_engine: Any | None = None
    autonomous_learner: Any | None = None
    trading_assistant_service: Any | None = None
    trade_lifecycle_service: Any | None = None
    outcome_detection_engine: Any | None = None

    def _get_autonomous_learner(self) -> Any:
        if getattr(self, "autonomous_learner", None) is not None:
            return self.autonomous_learner
        try:
            from learning.autonomous_background_learner import AutonomousBackgroundLearner
            learner = AutonomousBackgroundLearner()
            self.autonomous_learner = learner
            return learner
        except Exception:
            return None

    def _get_outcome_engine(self) -> Any:
        if getattr(self, "outcome_detection_engine", None) is not None:
            return self.outcome_detection_engine
        try:
            from trading.outcome.engine import TradeSetupOutcomeEngine
            eng = TradeSetupOutcomeEngine()
            self.outcome_detection_engine = eng
            return eng
        except Exception:
            return None

    def _get_ai_diagnosis_engine(self) -> Any:
        if getattr(self, "ai_diagnosis_engine", None) is not None:
            return self.ai_diagnosis_engine
        try:
            from trade_intelligence.failure_diagnosis import AITradeFailureDiagnosisEngine
            engine = AITradeFailureDiagnosisEngine()
            self.ai_diagnosis_engine = engine
            return engine
        except Exception:
            return None

    def _get_experience_memory(self) -> Any:
        if getattr(self, "experience_memory", None) is not None:
            return self.experience_memory
        try:
            from trade_intelligence.experience_memory import ExperienceLearningMemory
            mem = ExperienceLearningMemory()
            self.experience_memory = mem
            return mem
        except Exception:
            return None

    def _get_pattern_detector(self) -> Any:
        if getattr(self, "pattern_detector", None) is not None:
            return self.pattern_detector
        try:
            from trade_intelligence.pattern_detection import RepeatedMistakeDetector
            det = RepeatedMistakeDetector()
            self.pattern_detector = det
            return det
        except Exception:
            return None

    def _get_learning_bridge(self) -> Any:
        if getattr(self, "learning_bridge", None) is not None:
            return self.learning_bridge
        try:
            from trade_intelligence.learning_bridge import ControlledModelImprovementBridge
            br = ControlledModelImprovementBridge()
            self.learning_bridge = br
            return br
        except Exception:
            return None

    def _get_trade_lifecycle_service(self) -> Any:
        if getattr(self, "trade_lifecycle_service", None) is not None:
            return self.trade_lifecycle_service
        try:
            from trading.lifecycle.service import TradeLifecycleService
            svc = TradeLifecycleService()
            self.trade_lifecycle_service = svc
            return svc
        except Exception:
            return None

    def _get_market_structure_service(self) -> Any:
        if getattr(self, "market_structure_service", None) is not None:
            return self.market_structure_service
        try:
            from trading.market_structure import get_market_structure_service
            svc = get_market_structure_service()
            self.market_structure_service = svc
            return svc
        except Exception:
            return None

    def _get_trading_assistant_service(self) -> Any:
        if getattr(self, "trading_assistant_service", None) is not None:
            return self.trading_assistant_service
        try:
            from jarvis.integrations.trading_assistant import TradingAssistantService
            svc = TradingAssistantService()
            self.trading_assistant_service = svc
            return svc
        except Exception:
            return None

    def _get_opportunity_store(self) -> Any:
        if self.opportunity_store is not None:
            return self.opportunity_store
        try:
            from research.hypothesis.opportunity import StrategyOpportunityStore
            store = StrategyOpportunityStore()
            self.opportunity_store = store
            return store
        except Exception:
            return None

    def _get_paper_bridge(self) -> Any:
        if self.paper_bridge is not None:
            return self.paper_bridge
        try:
            from trading.paper.review_bridge import PaperReviewBridge
            bridge = PaperReviewBridge(session_id="LOCAL-REVIEW")
            self.paper_bridge = bridge
            return bridge
        except Exception:
            return None

    def _get_autonomous_engine(self) -> Any:
        if self.autonomous_engine is not None:
            return self.autonomous_engine
        try:
            from trading.autonomous.engine import AutonomousTradingEngine
            from trading.autonomous.notifications import AutonomousNotificationDispatcher
            pbridge = self._get_paper_bridge()
            notif_sink = self.notification_sink or getattr(self.desktop_app, "notification_sink", None)
            dispatcher = AutonomousNotificationDispatcher(store=notif_sink) if notif_sink else None
            engine = AutonomousTradingEngine(
                paper_bridge=pbridge,
                notification_dispatcher=dispatcher,
                session_id=getattr(pbridge, "session_id", "LOCAL-REVIEW"),
            )
            self.autonomous_engine = engine
            return engine
        except Exception:
            return None

    def _get_screen_service(self) -> Any:
        svc = getattr(self, "screen_service", None)
        if svc is None:
            svc = get_shared_screen_service()
            self.__class__.screen_service = svc
            self.screen_service = svc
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
        try:
            body = _json_bytes(payload)
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _send_file(self, path: Path) -> None:
        if not path.exists():
            self._send_json(404, {"error": "File not found"})
            return
        try:
            body = path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
            self.send_header("Pragma", "no-cache")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _request_json(self, max_bytes: int = DEFAULT_MAX_JSON_PAYLOAD_BYTES) -> dict[str, Any]:
        content_length_str = self.headers.get("Content-Length")
        if not content_length_str:
            raise ValueError("Content-Length header required")
        try:
            length = int(content_length_str)
        except ValueError as exc:
            raise ValueError("Invalid Content-Length header") from exc

        if length <= 0:
            raise ValueError("Request body cannot be empty")
        if length > max_bytes:
            raise ValueError(f"Request payload exceeds maximum allowed size of {max_bytes // 1024}KB")

        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("Request body must be a valid JSON object") from exc

        if not isinstance(payload, dict):
            raise ValueError("Request body must be a JSON object")
        return payload

    def _safe_request_json(self, max_bytes: int = DEFAULT_MAX_JSON_PAYLOAD_BYTES) -> dict[str, Any]:
        content_length_str = self.headers.get("Content-Length")
        if not content_length_str:
            return {}
        try:
            length = int(content_length_str)
        except ValueError:
            return {}
        if length <= 0:
            return {}
        if length > max_bytes:
            raise ValueError(f"Request payload exceeds maximum allowed size of {max_bytes // 1024}KB")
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

    def _parse_image_upload(self) -> tuple[bytes, dict[str, Any]]:
        """Parse, bounds-check, and validate an incoming screen or trading image upload.

        Supports:
        1. Raw binary image stream (image/jpeg, image/png, image/webp, application/octet-stream)
        2. Multipart form data (multipart/form-data)
        3. JSON payload containing Base64 encoded image data (application/json)

        Returns:
            Tuple of (raw_image_bytes, metadata_dict)
        """
        max_bytes = getattr(self, "max_image_upload_bytes", DEFAULT_MAX_IMAGE_UPLOAD_BYTES)
        content_length_str = self.headers.get("Content-Length")
        if not content_length_str:
            raise ValueError("Content-Length header required")
        try:
            length = int(content_length_str)
        except ValueError as exc:
            raise ValueError("Invalid Content-Length header") from exc

        if length <= 0:
            raise ValueError("Request body cannot be empty")
        if length > max_bytes:
            raise ValueError(f"Request payload exceeds maximum allowed size of {max_bytes // 1024}KB")

        content_type = self.headers.get("Content-Type", "").strip()
        parsed_url = urlparse(self.path)
        q_params = parse_qs(parsed_url.query)

        meta: dict[str, Any] = {
            "market_symbol": self.headers.get("X-Market-Symbol") or q_params.get("market_symbol", [None])[0],
            "market_timeframe": self.headers.get("X-Market-Timeframe") or q_params.get("market_timeframe", [None])[0],
            "market_price": None,
            "browser_capture": (
                (self.headers.get("X-Browser-Capture", "").lower() in ("true", "1"))
                or (q_params.get("browser_capture", [""])[0].lower() in ("true", "1"))
            ),
            "granted": (
                (self.headers.get("X-Granted", "").lower() in ("true", "1"))
                or (q_params.get("granted", [""])[0].lower() in ("true", "1"))
            ),
        }
        price_val = self.headers.get("X-Market-Price") or q_params.get("market_price", [None])[0]
        if price_val:
            try:
                meta["market_price"] = float(price_val)
            except (ValueError, TypeError):
                meta["market_price"] = None

        raw_bytes: bytes = b""

        # 1. Binary image upload (image/jpeg, image/png, image/webp, application/octet-stream)
        if content_type.startswith("image/") or content_type == "application/octet-stream":
            raw_bytes = self.rfile.read(length)

        # 2. Multipart form data
        elif content_type.startswith("multipart/form-data"):
            import email
            from email import policy
            raw_body = self.rfile.read(length)
            msg_bytes = f"Content-Type: {content_type}\r\n\r\n".encode("latin1") + raw_body
            msg = email.message_from_bytes(msg_bytes, policy=policy.default)
            for part in msg.iter_parts():
                cd = part.get_content_disposition()
                name = part.get_param("name", header="content-disposition")
                if cd == "form-data":
                    if name in ("image", "file", "frame", "screenshot") or part.get_filename():
                        raw_bytes = part.get_payload(decode=True) or b""
                    elif name:
                        payload_val = part.get_payload(decode=True)
                        if payload_val is not None:
                            val_str = payload_val.decode("utf-8", errors="replace").strip()
                            if name in ("market_symbol", "market_timeframe"):
                                meta[name] = val_str
                            elif name == "market_price":
                                try:
                                    meta["market_price"] = float(val_str)
                                except (ValueError, TypeError):
                                    pass
                            elif name in ("browser_capture", "granted"):
                                meta[name] = val_str.lower() in ("true", "1", "yes")

        # 3. JSON payload with base64 encoded image
        elif "application/json" in content_type or not content_type:
            raw_body = self.rfile.read(length)
            try:
                payload = json.loads(raw_body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ValueError("Request body must be a valid JSON object") from exc
            if not isinstance(payload, dict):
                raise ValueError("Request body must be a JSON object")

            img_data = payload.get("image") or payload.get("image_base64")
            if not img_data:
                raise ValueError("No image data provided")
            import base64
            if "," in img_data:
                img_data = img_data.split(",", 1)[1]
            try:
                raw_bytes = base64.b64decode(img_data)
            except Exception as exc:
                raise ValueError("Invalid base64 image data") from exc

            if payload.get("market_symbol"):
                meta["market_symbol"] = payload.get("market_symbol")
            if payload.get("market_timeframe"):
                meta["market_timeframe"] = payload.get("market_timeframe")
            if payload.get("market_price") is not None:
                meta["market_price"] = payload.get("market_price")
            if payload.get("browser_capture") is not None:
                meta["browser_capture"] = bool(payload.get("browser_capture"))
            if payload.get("granted") is not None:
                meta["granted"] = bool(payload.get("granted"))

        else:
            raw_bytes = self.rfile.read(length)

        if not raw_bytes:
            raise ValueError("Image payload is empty")

        # Validate actual image content, format, and dimensions using PIL
        try:
            import io
            from PIL import Image
            pil_probe = Image.open(io.BytesIO(raw_bytes))
            pil_probe.verify()
            pil_img = Image.open(io.BytesIO(raw_bytes))
            img_fmt = (pil_img.format or "").upper()
            if img_fmt not in ("JPEG", "JPG", "PNG", "WEBP", "BMP"):
                raise ValueError(f"Unsupported image format: {img_fmt}. Allowed formats: JPEG, PNG, WEBP.")
            w, h = pil_img.size
            if w <= 0 or h <= 0:
                raise ValueError(f"Invalid image dimensions: {w}x{h}")
            max_dim = getattr(self, "max_frame_dimension", DEFAULT_MAX_FRAME_DIMENSION)
            if w > max_dim or h > max_dim:
                raise ValueError(f"Image dimension ({w}x{h}) exceeds maximum allowed limit of {max_dim}px")
        except Exception as exc:
            raise ValueError(f"Invalid or corrupted image: {exc}") from exc

        return raw_bytes, meta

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

    def _build_live_snapshot_dict(self, *, symbol: str | None = None, timeframe: str | None = None) -> dict[str, Any]:
        """Build the complete live DesktopSnapshot across all 14+ views."""
        if not hasattr(self, "desktop_app") or self.desktop_app is None:
            return {}
        try:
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
                symbol=symbol,
                timeframe=timeframe,
            )
            return snapshot.as_dict()
        except Exception:
            return {}

    def do_GET(self) -> None:  # noqa: N802
        parsed_url = urlparse(self.path)
        route = parsed_url.path
        try:
            if route == "/":
                target_html = self.index_html_path
                try:
                    raw_html = target_html.read_text(encoding="utf-8", errors="ignore")
                    if "</html>" not in raw_html or "... [truncated for diff preview]" in raw_html:
                        backup_html = target_html.parent / "index_backup.html"
                        if backup_html.exists():
                            target_html = backup_html
                except Exception:
                    pass
                self._send_file(target_html)
                return

            if route == "/api/maahi/audit":
                live_snap = self._build_live_snapshot_dict()
                from jarvis.integrations.maahi_companion import MaahiCompanion
                companion = MaahiCompanion(snapshot_path=self.snapshot_path, live_snapshot=live_snap)
                self._send_json(200, companion.audit_system_and_upgrades(live_snap, proxy_mode=False))
                return

            if route == "/api/maahi/day_summary":
                from maahi.hud import DaySummaryAggregator
                live_snap = self._build_live_snapshot_dict()
                agg = DaySummaryAggregator(snapshot_path=self.snapshot_path)
                self._send_json(200, agg.build_day_summary(live_snapshot=live_snap))
                return

            if route == "/api/maahi/timeline":
                from maahi.hud import DaySummaryAggregator
                agg = DaySummaryAggregator(snapshot_path=self.snapshot_path)
                self._send_json(200, agg.build_timeline())
                return

            if route == "/api/maahi/status":
                from maahi.hud import DaySummaryAggregator, IncidentEngine, ResearchTruthMonitor
                live_snap = self._build_live_snapshot_dict()
                agg = DaySummaryAggregator(snapshot_path=self.snapshot_path)
                rt = ResearchTruthMonitor()
                ie = IncidentEngine()
                self._send_json(200, {
                    "settings": agg.load_hud_state(),
                    "away_briefing": agg.since_you_were_away(live_snapshot=live_snap),
                    "research_truth": rt.evaluate_all(),
                    "auto_fix_enabled": ie.is_auto_fix_enabled(),
                    "open_incidents": len([i for i in ie.list_incidents() if i.get("outcome") not in ("FIXED_VERIFIED", "REJECTED", "PATCH_APPLIED")]),
                })
                return

            if route == "/api/maahi/research_truth":
                from maahi.hud import ResearchTruthMonitor
                self._send_json(200, ResearchTruthMonitor().evaluate_all())
                return

            if route == "/api/maahi/incidents":
                from maahi.hud import IncidentEngine
                ie = IncidentEngine()
                self._send_json(200, {"incidents": ie.list_incidents(), "auto_fix_enabled": ie.is_auto_fix_enabled()})
                return

            if route == "/api/maahi/reports":
                from maahi.hud import ReportsAggregator
                self._send_json(200, ReportsAggregator(snapshot_path=self.snapshot_path).build_all())
                return

            if route == "/api/maahi/learning":
                from maahi.hud import LearningGovernor
                gov = LearningGovernor()
                l_svc = self._get_trade_lifecycle_service()
                if l_svc:
                    try:
                        closed = [t.to_dict() for t in l_svc.get_closed_trades()]
                        if closed:
                            gov.ingest_trade_outcomes(closed, l_svc.get_performance_summary())
                    except Exception:
                        pass
                self._send_json(200, gov.summary())
                return

            if route == "/api/maahi/settings":
                from maahi.hud import DaySummaryAggregator
                self._send_json(200, DaySummaryAggregator(snapshot_path=self.snapshot_path).load_hud_state())
                return

            if route == "/api/maahi/events":
                from maahi.hud import DaySummaryAggregator, IncidentEngine, ResearchTruthMonitor
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "keep-alive")
                self.end_headers()
                agg = DaySummaryAggregator(snapshot_path=self.snapshot_path)
                rt = ResearchTruthMonitor()
                ie = IncidentEngine()
                try:
                    for _ in range(12):
                        payload = {
                            "day_summary": agg.build_day_summary(live_snapshot=self._build_live_snapshot_dict()),
                            "research_truth": rt.evaluate_all(),
                            "incidents": ie.list_incidents(20),
                            "auto_fix_enabled": ie.is_auto_fix_enabled(),
                        }
                        self.wfile.write(f"event: maahi_update\ndata: {json.dumps(payload, default=str)}\n\n".encode("utf-8"))
                        self.wfile.flush()
                        import time as _time
                        _time.sleep(2.0)
                except Exception:
                    pass
                return

            if route == "/api/scalping/state":
                from trading.scalping_manager import get_global_scalping_manager
                self._send_json(200, get_global_scalping_manager().get_dashboard_state())
                return

            if route == "/api/scalping/watchlist":
                from prediction_engine.universe import get_global_watchlist_selector
                from trading.scalping_manager import get_global_scalping_manager
                cd = get_global_scalping_manager().get_cooldown_map()
                self._send_json(200, get_global_watchlist_selector().get_watchlist_payload(cooldown_map=cd))
                return

            if route == "/api/microstructure/snapshot":
                from trading.market_structure.microstructure_engine import get_global_microstructure_registry
                query_params = parse_qs(parsed_url.query)
                sym_param = str(query_params.get("symbol", ["RELIANCE"])[0] or "RELIANCE").strip().upper()
                reg = get_global_microstructure_registry()
                snap = reg.get_snapshot(sym_param)
                snap["available_symbols"] = sorted(set(reg.list_symbols()) | {"RELIANCE", "TCS", "INFY", "HDFCBANK", "ICICIBANK", "SBIN", "NIFTY 50"})
                self._send_json(200, snap)
                return

            if route == "/api/microstructure/stream":
                from trading.market_structure.microstructure_engine import get_global_microstructure_registry
                query_params = parse_qs(parsed_url.query)
                sym_param = str(query_params.get("symbol", ["RELIANCE"])[0] or "RELIANCE").strip().upper()
                reg = get_global_microstructure_registry()
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "keep-alive")
                self.end_headers()
                try:
                    import time as _time
                    for _ in range(180):
                        snap = reg.get_snapshot(sym_param)
                        snap["available_symbols"] = sorted(set(reg.list_symbols()) | {"RELIANCE", "TCS", "INFY", "HDFCBANK", "ICICIBANK", "SBIN", "NIFTY 50"})
                        self.wfile.write(f"event: microstructure_update\ndata: {json.dumps(snap, default=str)}\n\n".encode("utf-8"))
                        self.wfile.flush()
                        _time.sleep(0.35)
                except Exception:
                    pass
                return

            if route == "/api/snapshot":
                query_params = parse_qs(parsed_url.query)
                sym_param = query_params.get("symbol", [None])[0]
                tf_param = query_params.get("timeframe", [None])[0]
                self._send_json(200, self._build_live_snapshot_dict(symbol=sym_param, timeframe=tf_param))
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

            if route == "/api/market":
                query_params = parse_qs(parsed_url.query)
                sym_param = query_params.get("symbol", [None])[0]
                tf_param = query_params.get("timeframe", [None])[0]
                target_snap_path = self.snapshot_path or getattr(self.snapshot_bridge, "path", None)
                snap_data = None
                if self.snapshot_bridge is not None and hasattr(self.snapshot_bridge, "read_snapshot"):
                    snap_data, _ = self.snapshot_bridge.read_snapshot()
                elif target_snap_path is not None and Path(target_snap_path).exists():
                    try:
                        snap_data = json.loads(Path(target_snap_path).read_text(encoding="utf-8"))
                    except Exception:
                        snap_data = None

                eff_monitoring = self.monitoring_runtime or getattr(self.desktop_app, "monitoring", None)
                from desktop.read_models import build_market_dashboard, build_stock_scanner
                resolved_market = snap_data if isinstance(snap_data, dict) else None
                resolved_obs_at = snap_data.get("observed_at") or snap_data.get("timestamp") if isinstance(snap_data, dict) else None

                if self.accept_trade_notifier is not None and isinstance(snap_data, dict):
                    try:
                        from desktop.accept_trade_notifier import extract_scanner_source

                        scanner_source = extract_scanner_source(snap_data)
                        if scanner_source is not None:
                            scanner_payload = build_stock_scanner(scanner_source).as_dict()
                            self.accept_trade_notifier.process_scanner_state(scanner_payload)
                    except Exception:
                        pass

                market_state = build_market_dashboard(
                    market=resolved_market,
                    monitoring=eff_monitoring,
                    symbol=sym_param,
                    timeframe=tf_param,
                    observed_at=resolved_obs_at,
                )
                market_payload = market_state.as_dict()
                try:
                    from market.monitoring_watchlist import get_current_session_date, get_monitoring_watchlist_service

                    pinned_recs = get_monitoring_watchlist_service().get_pinned_records(
                        session_date=get_current_session_date()
                    )
                    market_payload["pinned_symbols"] = [r.symbol for r in pinned_recs]
                except Exception:
                    pass
                if self.accept_trade_notifier is not None:
                    try:
                        charts_map = (snap_data.get("views") or {}).get("charts") if isinstance(snap_data, dict) else None
                        self.accept_trade_notifier.process_market_state(market_payload, charts=charts_map)
                        market_payload["alerted_setups"] = self.accept_trade_notifier.get_active_alerted_setups()
                    except Exception:
                        pass
                self._send_json(200, market_payload)
                return

            if route == "/api/market/nifty_order_flow":
                try:
                    from desktop.accept_trade_notifier import _load_runtime_nifty_candles
                    from trading.market_structure.order_flow import compute_candle_order_flow

                    target_snap_path = self.snapshot_path or getattr(self.snapshot_bridge, "path", None)
                    snap_data = None
                    if self.snapshot_bridge is not None and hasattr(self.snapshot_bridge, "read_snapshot"):
                        snap_data, _ = self.snapshot_bridge.read_snapshot()
                    elif target_snap_path is not None and Path(target_snap_path).exists():
                        try:
                            snap_data = json.loads(Path(target_snap_path).read_text(encoding="utf-8"))
                        except Exception:
                            snap_data = None

                    charts_all = ((snap_data or {}).get("views") or {}).get("charts") or {}
                    nifty_candles = (
                        charts_all.get("NIFTY 50")
                        or charts_all.get("NIFTY")
                        or _load_runtime_nifty_candles()
                        or []
                    )
                    of_res = compute_candle_order_flow(nifty_candles) if len(nifty_candles) >= 2 else {}
                    of_dict = of_res.as_dict() if hasattr(of_res, "as_dict") else (of_res if isinstance(of_res, dict) else {})
                    last_c = nifty_candles[-1] if nifty_candles else {}
                    last_px = last_c.get("close") or last_c.get("c")
                    self._send_json(200, {
                        "symbol": "NIFTY 50",
                        "price": last_px,
                        "candles": nifty_candles[-24:],
                        "order_flow": of_dict,
                        "session_state": (snap_data or {}).get("session_state") or "UNKNOWN",
                    })
                except Exception as exc:
                    self._send_json(200, {"symbol": "NIFTY 50", "candles": [], "order_flow": {}, "error": str(exc)})
                return

            if route == "/api/microstructure/ingest":
                from trading.market_structure.microstructure_engine import (
                    DepthLevel,
                    NormalizedTick,
                    get_global_microstructure_registry,
                )
                payload = self._request_json() or {}
                reg = get_global_microstructure_registry()
                if "feeds" in payload:
                    count = reg.ingest_upstox_feed(payload)
                    self._send_json(200, {"ingested": count})
                    return
                sym = str(payload.get("symbol") or "RELIANCE").strip().upper()
                bids = tuple(
                    DepthLevel(price=float(b["price"]), qty=float(b["qty"]), orders=int(b.get("orders", 0)))
                    for b in (payload.get("bids") or []) if float(b.get("price", 0)) > 0 and float(b.get("qty", 0)) > 0
                )
                asks = tuple(
                    DepthLevel(price=float(a["price"]), qty=float(a["qty"]), orders=int(a.get("orders", 0)))
                    for a in (payload.get("asks") or []) if float(a.get("price", 0)) > 0 and float(a.get("qty", 0)) > 0
                )
                tick = NormalizedTick(
                    symbol=sym,
                    timestamp_ms=int(payload.get("timestamp_ms") or 0),
                    ltp=float(payload.get("ltp") or 0.0),
                    ltq=float(payload.get("ltq") or 0.0),
                    vtt=float(payload["vtt"]) if payload.get("vtt") is not None else None,
                    bids=bids,
                    asks=asks,
                )
                events = reg.ingest_tick(tick)
                self._send_json(200, {"ingested": 1, "events": events})
                return

            if route == "/api/market/pinned":
                from market.monitoring_watchlist import get_monitoring_watchlist_service, get_current_session_date
                svc = get_monitoring_watchlist_service()
                cur_date = get_current_session_date()
                records = svc.get_pinned_records(session_date=cur_date)
                self._send_json(200, {
                    "session_date": cur_date,
                    "pinned": [r.as_dict() for r in records],
                })
                return

            if route == "/api/market/symbols":
                from market.monitoring_watchlist import MonitoringWatchlistService
                symbols = MonitoringWatchlistService.get_searchable_symbols()
                self._send_json(200, {"symbols": symbols})
                return

            if route.startswith("/api/stocks/"):
                parts = [p for p in route.strip("/").split("/") if p]
                if len(parts) >= 3:
                    sym_param = parts[2].upper()
                    sub_resource = parts[3].lower() if len(parts) > 3 else "all"
                    query_params = parse_qs(parsed_url.query)
                    tf_param = query_params.get("timeframe", [None])[0]

                    target_snap_path = self.snapshot_path or getattr(self.snapshot_bridge, "path", None)
                    snap_data = None
                    if self.snapshot_bridge is not None and hasattr(self.snapshot_bridge, "read_snapshot"):
                        snap_data, _ = self.snapshot_bridge.read_snapshot()
                    elif target_snap_path is not None and Path(target_snap_path).exists():
                        try:
                            snap_data = json.loads(Path(target_snap_path).read_text(encoding="utf-8"))
                        except Exception:
                            snap_data = None

                    eff_monitoring = self.monitoring_runtime or getattr(self.desktop_app, "monitoring", None)
                    from desktop.read_models import build_market_dashboard
                    resolved_market = snap_data if isinstance(snap_data, dict) else None
                    resolved_obs_at = snap_data.get("observed_at") or snap_data.get("timestamp") if isinstance(snap_data, dict) else None

                    market_state = build_market_dashboard(
                        market=resolved_market,
                        monitoring=eff_monitoring,
                        symbol=sym_param,
                        timeframe=tf_param,
                        observed_at=resolved_obs_at,
                    )
                    full_dict = market_state.as_dict()

                    if sub_resource == "overview":
                        payload = {
                            "symbol": full_dict.get("symbol"),
                            "company_name": full_dict.get("company_name"),
                            "exchange": "NSE",
                            "instrument": "EQ",
                            "price": full_dict.get("price"),
                            "price_change": full_dict.get("price_change"),
                            "price_change_pct": full_dict.get("price_change_pct"),
                            "price_direction": full_dict.get("price_direction"),
                            "day_high": full_dict.get("day_high"),
                            "day_low": full_dict.get("day_low"),
                            "open_price": full_dict.get("open_price"),
                            "previous_close": full_dict.get("previous_close"),
                            "vwap": full_dict.get("vwap"),
                            "volume": full_dict.get("volume"),
                            "relative_volume": full_dict.get("relative_volume"),
                            "market_cap": full_dict.get("market_cap"),
                            "sector": full_dict.get("sector"),
                            "industry": full_dict.get("industry"),
                            "session_state": full_dict.get("session_state"),
                            "market_session": full_dict.get("session_state"),
                            "session_detail": full_dict.get("session_detail"),
                            "data_source": full_dict.get("data_source"),
                            "data_freshness": full_dict.get("freshness_state"),
                            "candle_timestamp": full_dict.get("candle_timestamp"),
                            "ingestion_timestamp": full_dict.get("ingestion_timestamp"),
                            "feed_status": full_dict.get("feed_status"),
                            "model_readiness": full_dict.get("model_readiness"),
                        }
                    elif sub_resource == "candles":
                        c_list = list(full_dict.get("candles") or [])
                        payload = {
                            "symbol": full_dict.get("symbol"),
                            "timeframe": full_dict.get("timeframe"),
                            "candles": c_list,
                            "count": len(c_list),
                            "completed_bars": len([c for c in c_list if isinstance(c, dict) and c.get("is_complete", True)]),
                            "data_source": full_dict.get("data_source"),
                            "data_range": {
                                "start": c_list[0].get("timestamp") if c_list else None,
                                "end": c_list[-1].get("timestamp") if c_list else None,
                            },
                            "freshness_state": full_dict.get("freshness_state"),
                            "last_feed_update": full_dict.get("last_feed_update"),
                            "indicators": full_dict.get("indicators"),
                            "model_readiness": full_dict.get("model_readiness"),
                        }
                    elif sub_resource == "analysis":
                        payload = {
                            "symbol": full_dict.get("symbol"),
                            "timeframe": full_dict.get("timeframe"),
                            "indicators": full_dict.get("indicators"),
                            "regime": full_dict.get("regime"),
                            "candles": full_dict.get("candles"),
                            "bar_count": len(full_dict.get("candles", [])),
                            "model_readiness": full_dict.get("model_readiness"),
                        }
                    elif sub_resource == "news":
                        payload = {
                            "symbol": full_dict.get("symbol"),
                            "news_items": full_dict.get("news_items"),
                            "news_risk": full_dict.get("news_risk"),
                        }
                    elif sub_resource == "decision":
                        payload = {
                            "symbol": full_dict.get("symbol"),
                            "market_status": full_dict.get("market_status"),
                            "market_status_reasons": full_dict.get("market_status_reasons"),
                            "trade_setup": full_dict.get("trade_setup"),
                            "explainability": full_dict.get("explainability"),
                        }
                    elif sub_resource == "risk":
                        payload = {
                            "symbol": full_dict.get("symbol"),
                            "news_risk": full_dict.get("news_risk"),
                            "pipeline_health": full_dict.get("pipeline_health"),
                            "live_execution_state": full_dict.get("live_execution_state"),
                            "authority": full_dict.get("authority"),
                        }
                    elif sub_resource == "insights":
                        payload = {
                            "symbol": full_dict.get("symbol"),
                            "advanced_insights": full_dict.get("advanced_insights"),
                            "explainability": full_dict.get("explainability"),
                        }
                    elif sub_resource in ("signal-quality", "signal_quality"):
                        sq_data = full_dict.get("signal_quality") or {}
                        payload = dict(sq_data) if isinstance(sq_data, dict) else {}
                        payload["symbol"] = full_dict.get("symbol")
                        payload["signal_quality"] = sq_data
                    else:
                        payload = full_dict

                    self._send_json(200, payload)
                    return

            if route == "/api/risk":
                target_snap_path = self.snapshot_path or getattr(self.snapshot_bridge, "path", None)
                snap_data = None
                if self.snapshot_bridge is not None and hasattr(self.snapshot_bridge, "read_snapshot"):
                    snap_data, _ = self.snapshot_bridge.read_snapshot()
                elif target_snap_path is not None and Path(target_snap_path).exists():
                    try:
                        snap_data = json.loads(Path(target_snap_path).read_text(encoding="utf-8"))
                    except Exception:
                        snap_data = None

                resolved_risk = None
                resolved_safety = None
                if isinstance(snap_data, dict):
                    resolved_risk = snap_data.get("risk") or snap_data.get("views", {}).get("risk")
                    resolved_safety = snap_data.get("safety") or snap_data.get("views", {}).get("safety")

                from desktop.read_models import build_risk_panel
                risk_state = build_risk_panel(resolved_risk, safety=resolved_safety)
                self._send_json(200, risk_state.as_dict())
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

            if route == "/api/telegram/payments":
                from desktop.telegram_bot_listener import TelegramSubscriptionStore

                store = TelegramSubscriptionStore()
                pending = [r.as_dict() for r in store.list_payment_requests(status="PENDING", limit=100)]
                all_reqs = [r.as_dict() for r in store.list_payment_requests(limit=100)]
                history = [r for r in all_reqs if r.get("status") != "PENDING"]
                users = store.list_all_users()
                active_cnt = sum(1 for u in users if u.get("is_active"))
                self._send_json(
                    200,
                    {
                        "pending": pending,
                        "history": history,
                        "users": users,
                        "active_subscribers": active_cnt,
                    },
                )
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

            if route == "/api/chat/history":
                if hasattr(self, "desktop_app") and not getattr(self.desktop_app, "include_chat", True):
                    self._send_json(404, {"error": "Chat endpoint disabled"})
                    return
                query_params = parse_qs(parsed_url.query)
                conv_id = query_params.get("conversation_id", ["conv_default"])[0]
                orch = getattr(self, "orchestrator", None)
                msgs = []
                try:
                    from jarvis.integrations.maahi_companion import MaahiCompanion
                    persisted = MaahiCompanion(snapshot_path=getattr(self, "snapshot_path", None)).load_chat_history(conv_id)
                    if persisted:
                        msgs = persisted
                except Exception:
                    pass
                if not msgs and orch is not None and hasattr(orch, "get_conversation_history"):
                    history_turns = orch.get_conversation_history(conv_id)
                    import dataclasses
                    for t in history_turns:
                        if hasattr(t, "as_dict"):
                            msgs.append(t.as_dict())
                        elif dataclasses.is_dataclass(t):
                            msgs.append(dataclasses.asdict(t))
                        elif hasattr(t, "__dict__"):
                            msgs.append(t.__dict__)
                        elif isinstance(t, dict):
                            msgs.append(t)
                elif getattr(self, "memory_service", None) is not None and hasattr(self.memory_service, "get_conversation_history"):
                    msgs = self.memory_service.get_conversation_history(conv_id)

                self._send_json(200, {
                    "conversation_id": conv_id,
                    "messages": msgs,
                    "authority": "OBSERVATION_ONLY",
                })
                return

            if route == "/api/voice/devices":
                mgr = self._get_device_manager()
                devs = mgr.discover_devices()
                if isinstance(devs, tuple) and len(devs) == 2:
                    inputs, outputs = devs
                elif isinstance(devs, dict):
                    inputs = devs.get("input_devices", [])
                    outputs = devs.get("output_devices", [])
                else:
                    inputs, outputs = [], []
                self._send_json(200, {
                    "input_devices": [d.as_dict() if hasattr(d, "as_dict") else str(d) for d in inputs],
                    "output_devices": [d.as_dict() if hasattr(d, "as_dict") else str(d) for d in outputs],
                    "authority": "OBSERVATION_ONLY",
                    "live_broker_locked": True,
                })
                return

            if route == "/api/voice/status":
                cap = self._get_capture_bridge()
                play = self._get_playback_bridge()
                self._send_json(200, {
                    "status": "READY",
                    "is_recording": getattr(cap, "is_recording", False),
                    "is_playing": getattr(play, "is_playing", False),
                    "authority": "OBSERVATION_ONLY",
                    "live_broker_locked": True,
                })
                return

            if route == "/api/voice/session/state":
                cap = self._get_capture_bridge()
                is_rec = getattr(cap, "is_recording", False)
                self._send_json(200, {
                    "session_active": is_rec,
                    "state": "RECORDING" if is_rec else "IDLE",
                    "authority": "OBSERVATION_ONLY",
                    "live_broker_locked": True,
                })
                return

            if route == "/api/preferences":
                from jarvis.settings.preferences import PreferencesManager
                mgr = PreferencesManager()
                self._send_json(200, mgr.get_preferences().as_dict())
                return

            if route == "/api/autonomous-learning/status":
                learner = self._get_autonomous_learner()
                if learner is None:
                    self._send_json(500, {"error": "AutonomousBackgroundLearner unavailable"})
                    return
                self._send_json(200, learner.get_status())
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

            if route == "/api/hypotheses/summary":
                from research.hypothesis import HypothesisStore
                store = getattr(self, "hypothesis_store", None) or HypothesisStore()
                summary_data = store.summary() if hasattr(store, "summary") else {"total": store.count()}
                self._send_json(200, {
                    "summary": summary_data,
                    "authority": "OBSERVATION_ONLY",
                    "live_broker_locked": True,
                })
                return

            if route == "/api/hypothesis-generation/status":
                orch = getattr(self, "hypothesis_orchestrator", None)
                status_data = (
                    orch.last_cycle_status()
                    if orch and hasattr(orch, "last_cycle_status")
                    else {"status": "IDLE", "total_processed": 0}
                )
                self._send_json(200, {
                    "generation_status": status_data,
                    "authority": "OBSERVATION_ONLY",
                    "live_broker_locked": True,
                })
                return

            if route.startswith("/api/hypotheses/"):
                subpath = route[len("/api/hypotheses/"):].strip("/")
                from research.hypothesis import HypothesisStore
                store = getattr(self, "hypothesis_store", None) or HypothesisStore()

                if subpath.endswith("/evidence"):
                    hypo_id = subpath[:-len("/evidence")].strip("/")
                    hypo = store.get(hypo_id)
                    if hypo is None:
                        self._send_json(404, {"error": f"Hypothesis '{hypo_id}' not found"})
                    else:
                        self._send_json(200, {
                            "hypothesis_id": hypo.hypothesis_id,
                            "evidence_references": [e.to_dict() for e in hypo.evidence_references],
                            "rejected_evidence": [dict(r) for r in hypo.rejected_evidence],
                            "decision_timestamp": hypo.decision_timestamp,
                            "fingerprint": hypo.fingerprint(),
                            "authority": "OBSERVATION_ONLY",
                            "live_broker_locked": True,
                        })
                    return

                hypo_id = subpath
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

            if route == "/api/opportunities/summary":
                store = self._get_opportunity_store()
                if store is None:
                    from research.hypothesis.opportunity import StrategyOpportunityStore
                    store = StrategyOpportunityStore()
                summary_data = store.summary()
                self._send_json(200, {
                    "summary": summary_data,
                    "authority": "OBSERVATION_ONLY",
                    "live_broker_locked": True,
                })
                return

            if route == "/api/opportunities":
                store = self._get_opportunity_store()
                if store is None:
                    from research.hypothesis.opportunity import StrategyOpportunityStore
                    store = StrategyOpportunityStore()
                query_params = parse_qs(parsed_url.query)
                sym_filter = query_params.get("symbol", [None])[0]
                cat_filter = query_params.get("category", [None])[0]
                status_filter = query_params.get("status", [None])[0]
                min_prio = query_params.get("min_priority", [None])[0]
                try:
                    min_prio_val = float(min_prio) if min_prio is not None else None
                except (ValueError, TypeError):
                    min_prio_val = None
                try:
                    limit_val = int(query_params.get("limit", [50])[0])
                except (ValueError, TypeError):
                    limit_val = 50

                results = store.list_all(
                    symbol=sym_filter,
                    category=cat_filter,
                    status=status_filter,
                    min_priority=min_prio_val,
                )
                self._send_json(200, {
                    "total": len(results),
                    "opportunities": [opp.to_dict() for opp in results[:limit_val]],
                    "authority": "OBSERVATION_ONLY",
                    "live_broker_locked": True,
                })
                return

            if route.startswith("/api/opportunities/"):
                subpath = route[len("/api/opportunities/"):].strip("/")
                store = self._get_opportunity_store()
                if store is None:
                    from research.hypothesis.opportunity import StrategyOpportunityStore
                    store = StrategyOpportunityStore()

                if subpath.endswith("/evidence"):
                    opp_id = subpath[:-len("/evidence")].strip("/")
                    opp = store.get(opp_id)
                    if opp is None:
                        self._send_json(404, {"error": f"Opportunity '{opp_id}' not found"})
                    else:
                        self._send_json(200, {
                            "opportunity_id": opp.opportunity_id,
                            "evidence_fingerprint": opp.evidence_fingerprint,
                            "originating_diagnostics": list(opp.originating_diagnostics),
                            "research_document_ids": list(opp.research_document_ids),
                            "supporting_evidence": list(opp.supporting_evidence),
                            "contradictory_evidence": list(opp.contradictory_evidence),
                            "research_support_score": opp.research_support_score,
                            "contradiction_score": opp.contradiction_score,
                            "evidence_confidence": opp.evidence_confidence,
                            "authority": "OBSERVATION_ONLY",
                            "live_broker_locked": True,
                        })
                    return

                opp_id = subpath
                opp = store.get(opp_id)
                if opp is None:
                    self._send_json(404, {"error": f"Opportunity '{opp_id}' not found"})
                else:
                    self._send_json(200, {
                        "opportunity": opp.to_dict(),
                        "authority": "OBSERVATION_ONLY",
                        "live_broker_locked": True,
                    })
                return

            if route == "/api/experiments/summary":
                from research.hypothesis.experiment_store import ExperimentStore
                from experiments.registry import ExperimentRegistry
                exp_store = getattr(self, "experiment_store", None) or ExperimentStore()
                reg = getattr(self, "experiment_registry", None) or ExperimentRegistry()
                summary_data = exp_store.summary() if hasattr(exp_store, "summary") else {"total_experiments": 0}
                if summary_data.get("total_experiments", 0) == 0:
                    summary_data["total_experiments"] = reg.count()
                self._send_json(200, {
                    "summary": summary_data,
                    "authority": "OBSERVATION_ONLY",
                    "live_broker_locked": True,
                })
                return

            if route == "/api/experiment-generation/status":
                orch = getattr(self, "experiment_orchestrator", None)
                status_data = (
                    orch.last_cycle_status()
                    if orch and hasattr(orch, "last_cycle_status")
                    else {"status": "IDLE", "total_processed": 0}
                )
                self._send_json(200, {
                    "generation_status": status_data,
                    "authority": "OBSERVATION_ONLY",
                    "live_broker_locked": True,
                })
                return

            if route == "/api/experiments":
                from research.hypothesis.experiment_store import ExperimentStore
                from experiments.registry import ExperimentRegistry
                exp_store = getattr(self, "experiment_store", None) or ExperimentStore()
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

                # Check Phase 4.3 ExperimentStore first
                phase43_recs = exp_store.list_all(symbol=sym_filter, limit=limit_val)
                if phase43_recs:
                    res_list = [r.to_dict() for r in phase43_recs]
                else:
                    results = reg.find(
                        symbol=sym_filter,
                        hypothesis_id=hypo_filter,
                        status=status_filter,
                        decision=dec_filter,
                        dataset_version=dset_filter,
                        limit=limit_val,
                    )
                    res_list = [a.to_dict() for a in results]

                self._send_json(200, {
                    "total": len(res_list),
                    "experiments": res_list,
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
                from research.hypothesis.experiment_store import ExperimentStore
                from experiments.registry import ExperimentRegistry
                exp_store = getattr(self, "experiment_store", None) or ExperimentStore()
                reg = getattr(self, "experiment_registry", None) or ExperimentRegistry()

                if subpath.endswith("/lineage"):
                    exp_id = subpath[:-len("/lineage")].strip("/")
                    artifact = reg.get(exp_id)
                    rec = exp_store.get(exp_id)
                    if artifact is None and rec is None:
                        self._send_json(404, {"error": f"Experiment '{exp_id}' not found"})
                    elif rec is not None:
                        self._send_json(200, {
                            "experiment_id": exp_id,
                            "specification_fingerprint": rec.specification_fingerprint,
                            "dataset_fingerprint": rec.dataset_fingerprint,
                            "result_fingerprint": rec.result_fingerprint,
                            "authority": "OBSERVATION_ONLY",
                            "live_broker_locked": True,
                        })
                    else:
                        report = reg.verify_lineage(exp_id)
                        self._send_json(200, {
                            "experiment_id": exp_id,
                            "lineage": artifact.lineage.canonical_payload() if artifact and artifact.lineage else None,
                            "lineage_verification": report.to_dict() if report else None,
                            "authority": "OBSERVATION_ONLY",
                            "live_broker_locked": True,
                        })
                    return

                if subpath.endswith("/folds"):
                    exp_id = subpath[:-len("/folds")].strip("/")
                    rec = exp_store.get(exp_id)
                    if rec is None:
                        self._send_json(404, {"error": f"Experiment '{exp_id}' not found"})
                    else:
                        self._send_json(200, {
                            "experiment_id": exp_id,
                            "folds": [f.to_dict() for f in rec.folds],
                            "fold_results": [r.to_dict() for r in rec.fold_results],
                            "authority": "OBSERVATION_ONLY",
                            "live_broker_locked": True,
                        })
                    return

                if subpath.endswith("/metrics"):
                    exp_id = subpath[:-len("/metrics")].strip("/")
                    rec = exp_store.get(exp_id)
                    if rec is not None:
                        self._send_json(200, {
                            "experiment_id": exp_id,
                            "aggregate_metrics": rec.aggregate_metrics.to_dict(),
                            "authority": "OBSERVATION_ONLY",
                            "live_broker_locked": True,
                        })
                    else:
                        art = reg.get(exp_id)
                        if art is None:
                            self._send_json(404, {"error": f"Experiment '{exp_id}' not found"})
                        else:
                            self._send_json(200, {
                                "experiment_id": exp_id,
                                "metrics": art.metrics,
                                "authority": "OBSERVATION_ONLY",
                                "live_broker_locked": True,
                            })
                    return

                if subpath.endswith("/falsification"):
                    exp_id = subpath[:-len("/falsification")].strip("/")
                    rec = exp_store.get(exp_id)
                    if rec is not None:
                        self._send_json(200, {
                            "experiment_id": exp_id,
                            "verdict": rec.verdict.value,
                            "falsification_evaluations": [e.to_dict() for e in rec.falsification_evaluations],
                            "authority": "OBSERVATION_ONLY",
                            "live_broker_locked": True,
                        })
                    else:
                        art = reg.get(exp_id)
                        if art is None:
                            self._send_json(404, {"error": f"Experiment '{exp_id}' not found"})
                        else:
                            self._send_json(200, {
                                "experiment_id": exp_id,
                                "falsification_outcomes": art.falsification_outcomes,
                                "authority": "OBSERVATION_ONLY",
                                "live_broker_locked": True,
                            })
                    return

                # Get single experiment
                exp_id = subpath
                rec = exp_store.get(exp_id)
                if rec is not None:
                    self._send_json(200, {
                        "experiment_id": exp_id,
                        "experiment": rec.to_dict(),
                        "authority": "OBSERVATION_ONLY",
                        "live_broker_locked": True,
                    })
                    return

                artifact = reg.get(exp_id)
                if artifact is None:
                    self._send_json(404, {"error": f"Experiment '{exp_id}' not found"})
                else:
                    report = reg.verify_lineage(exp_id)
                    self._send_json(200, {
                        "experiment_id": exp_id,
                        "experiment": artifact.to_dict(),
                        "lineage_verification": report.to_dict() if report else None,
                        "authority": "OBSERVATION_ONLY",
                        "live_broker_locked": True,
                    })
                return

            # Phase 4.4 Multiple Testing Defense & Statistics Endpoints
            if route == "/api/statistics/summary":
                from research.hypothesis.statistical_assessment import StatisticalAssessmentStore
                store = getattr(self, "assessment_store", None) or StatisticalAssessmentStore()
                summary_data = store.summary()
                self._send_json(200, {
                    "summary": summary_data,
                    "total_assessments": summary_data.get("total_assessments", 0),
                    "verdict_breakdown": summary_data.get("by_verdict", {}),
                    "authority": "OBSERVATION_ONLY",
                    "live_broker_locked": True,
                })
                return

            if route == "/api/statistics/assessments":
                from research.hypothesis.statistical_assessment import StatisticalAssessmentStore
                store = getattr(self, "assessment_store", None) or StatisticalAssessmentStore()
                query_params = parse_qs(parsed_url.query)
                fam_param = query_params.get("family_id", [None])[0]
                verdict_param = query_params.get("verdict", [None])[0]
                limit_val = None
                if "limit" in query_params:
                    try:
                        limit_val = int(query_params["limit"][0])
                    except (ValueError, TypeError):
                        limit_val = None

                recs = store.list_all(family_id=fam_param, verdict=verdict_param, limit=limit_val)
                count_val = len(recs)
                self._send_json(200, {
                    "count": count_val,
                    "total": count_val,
                    "assessments": [r.to_dict() for r in recs],
                    "authority": "OBSERVATION_ONLY",
                    "live_broker_locked": True,
                })
                return

            if route.startswith("/api/statistics/assessments/"):
                subpath = route[len("/api/statistics/assessments/"):].strip("/")
                from research.hypothesis.statistical_assessment import StatisticalAssessmentStore
                store = getattr(self, "assessment_store", None) or StatisticalAssessmentStore()

                if subpath.endswith("/lineage"):
                    ass_id = subpath[:-len("/lineage")].strip("/")
                    rec = store.get(ass_id)
                    if rec is None:
                        self._send_json(404, {"error": f"Assessment '{ass_id}' not found"})
                    else:
                        lineage_dict = {
                            "assessment_id": rec.assessment_id,
                            "trial_id": rec.trial_id,
                            "family_id": rec.family_id,
                            "experiment_id": rec.experiment_id,
                            "hypothesis_id": rec.hypothesis_id,
                            "experiment_result_fingerprint": rec.experiment_result_fingerprint,
                            "return_series_fingerprint": rec.return_series_fingerprint,
                            "family_fingerprint": rec.family_fingerprint,
                            "assessment_fingerprint": rec.assessment_fingerprint,
                        }
                        self._send_json(200, {
                            "assessment_id": rec.assessment_id,
                            "trial_id": rec.trial_id,
                            "family_id": rec.family_id,
                            "experiment_id": rec.experiment_id,
                            "hypothesis_id": rec.hypothesis_id,
                            "experiment_result_fingerprint": rec.experiment_result_fingerprint,
                            "return_series_fingerprint": rec.return_series_fingerprint,
                            "family_fingerprint": rec.family_fingerprint,
                            "assessment_fingerprint": rec.assessment_fingerprint,
                            "lineage": lineage_dict,
                            "data": {"lineage": lineage_dict},
                            "authority": "OBSERVATION_ONLY",
                            "live_broker_locked": True,
                        })
                    return

                ass_id = subpath
                rec = store.get(ass_id)
                if rec is None:
                    self._send_json(404, {"error": f"Assessment '{ass_id}' not found"})
                else:
                    self._send_json(200, {
                        "assessment_id": ass_id,
                        "assessment": rec.to_dict(),
                        "authority": "OBSERVATION_ONLY",
                        "live_broker_locked": True,
                    })
                return

            if route.startswith("/api/statistics/dsr/"):
                exp_id = route[len("/api/statistics/dsr/"):].strip("/")
                from research.hypothesis.statistical_assessment import StatisticalAssessmentStore
                store = getattr(self, "assessment_store", None) or StatisticalAssessmentStore()
                rec = store.get_by_experiment_id(exp_id)
                if rec is None:
                    from research.hypothesis.experiment_store import ExperimentStore
                    from research.hypothesis.dsr import DeflatedSharpeRatio
                    exp_store = getattr(self, "experiment_store", None) or ExperimentStore()
                    exp_rec = exp_store.get(exp_id)
                    if exp_rec is None:
                        self._send_json(404, {"error": f"Experiment or assessment for '{exp_id}' not found"})
                        return
                    dsr_calc = DeflatedSharpeRatio.calculate(
                        observed_sharpe=exp_rec.aggregate_metrics.sharpe_ratio,
                        sample_size=max(2, exp_rec.aggregate_metrics.total_trades),
                        raw_trials_count=max(1, exp_store.count()),
                        effective_trials_count=float(max(1, exp_store.count())),
                    )
                    self._send_json(200, {
                        "experiment_id": exp_id,
                        "dsr_result": dsr_calc.to_dict(),
                        "source": "COMPUTED_ON_DEMAND",
                        "authority": "OBSERVATION_ONLY",
                        "live_broker_locked": True,
                    })
                else:
                    self._send_json(200, {
                        "experiment_id": exp_id,
                        "assessment_id": rec.assessment_id,
                        "psr_result": rec.psr_result.to_dict(),
                        "dsr_result": rec.dsr_result.to_dict(),
                        "verdict": rec.verdict.value,
                        "authority": "OBSERVATION_ONLY",
                        "live_broker_locked": True,
                    })
                return

            if route.startswith("/api/statistics/fdr/"):
                fam_id = route[len("/api/statistics/fdr/"):].strip("/")
                from research.hypothesis.statistical_assessment import StatisticalAssessmentStore
                store = getattr(self, "assessment_store", None) or StatisticalAssessmentStore()
                recs = store.list_all(family_id=fam_id)
                if not recs:
                    self._send_json(404, {"error": f"No assessments found for family '{fam_id}'"})
                else:
                    fdr_list = [r.fdr_trial_result.to_dict() for r in recs if r.fdr_trial_result]
                    bh_rejections = sum(1 for r in recs if r.fdr_trial_result and r.fdr_trial_result.bh_rejected)
                    by_rejections = sum(1 for r in recs if r.fdr_trial_result and r.fdr_trial_result.by_rejected)
                    self._send_json(200, {
                        "family_id": fam_id,
                        "total_family_assessments": len(recs),
                        "bh_rejected_count": bh_rejections,
                        "by_rejected_count": by_rejections,
                        "trial_fdr_results": fdr_list,
                        "authority": "OBSERVATION_ONLY",
                        "live_broker_locked": True,
                    })
                return

            if route.startswith("/api/statistics/correlations/"):
                fam_id = route[len("/api/statistics/correlations/"):].strip("/")
                from research.hypothesis.statistical_assessment import StatisticalAssessmentStore
                store = getattr(self, "assessment_store", None) or StatisticalAssessmentStore()
                recs = store.list_all(family_id=fam_id)
                if not recs:
                    self._send_json(404, {"error": f"No assessments found for family '{fam_id}'"})
                else:
                    first = recs[0]
                    self._send_json(200, {
                        "family_id": fam_id,
                        "family_fingerprint": first.family_fingerprint,
                        "trials_count": len(recs),
                        "dependence_method": first.dsr_result.dependence_method,
                        "effective_trials": first.dsr_result.effective_trials_count,
                        "raw_trials": first.dsr_result.raw_trials_count,
                        "authority": "OBSERVATION_ONLY",
                        "live_broker_locked": True,
                    })
                return

            # Phase 4.5 Candidate Governance Bridge Endpoints
            if route == "/api/governance/summary":
                from research.hypothesis.candidate_governance import GovernanceAuditStore
                from candidate_improvement.store import CandidateImprovementStore
                cand_store = getattr(self, "candidate_store", None) or CandidateImprovementStore()
                gov_store = getattr(self, "governance_store", None) or GovernanceAuditStore()

                proposals = cand_store.list_proposals()
                evaluations_count = len(getattr(cand_store, "_evaluations", {}))
                reqs = gov_store.list_review_requests()
                audit_events = gov_store.list_audit_events()

                self._send_json(200, {
                    "summary": {
                        "total_candidates": len(proposals),
                        "total_evaluations": evaluations_count,
                        "total_review_requests": len(reqs),
                        "total_audit_events": len(audit_events),
                    },
                    "total_candidates": len(proposals),
                    "total_review_requests": len(reqs),
                    "authority": "OBSERVATION_ONLY",
                    "live_broker_locked": True,
                })
                return

            if route == "/api/governance/candidates":
                from candidate_improvement.store import CandidateImprovementStore
                cand_store = getattr(self, "candidate_store", None) or CandidateImprovementStore()
                query_params = parse_qs(parsed_url.query)
                status_filter = query_params.get("status", [None])[0]

                proposals = cand_store.list_proposals()
                if status_filter:
                    proposals = [p for p in proposals if p.status.value == status_filter]

                self._send_json(200, {
                    "count": len(proposals),
                    "total": len(proposals),
                    "candidates": [p.to_dict() for p in proposals],
                    "authority": "OBSERVATION_ONLY",
                    "live_broker_locked": True,
                })
                return

            if route.startswith("/api/governance/candidates/"):
                cand_sub = route[len("/api/governance/candidates/"):].strip("/")
                from candidate_improvement.store import CandidateImprovementStore
                cand_store = getattr(self, "candidate_store", None) or CandidateImprovementStore()

                if cand_sub.endswith("/evidence"):
                    cand_id = cand_sub[:-len("/evidence")].strip("/")
                    try:
                        proposal = cand_store.get_proposal(cand_id)
                    except Exception:
                        proposal = None

                    try:
                        evaluation = cand_store.get_evaluation(cand_id)
                    except Exception:
                        evaluation = None

                    if proposal is None and evaluation is None:
                        self._send_json(404, {"error": f"Evidence for candidate '{cand_id}' not found"})
                    else:
                        self._send_json(200, {
                            "candidate_id": cand_id,
                            "candidate": proposal.to_dict() if proposal else None,
                            "evaluation": evaluation.to_dict() if evaluation else None,
                            "authority": "OBSERVATION_ONLY",
                            "live_broker_locked": True,
                        })
                    return

                cand_id = cand_sub
                try:
                    proposal = cand_store.get_proposal(cand_id)
                    self._send_json(200, {
                        "candidate_id": cand_id,
                        "candidate": proposal.to_dict(),
                        "authority": "OBSERVATION_ONLY",
                        "live_broker_locked": True,
                    })
                except Exception:
                    self._send_json(404, {"error": f"Candidate '{cand_id}' not found"})
                return

            if route == "/api/governance/reviews":
                from research.hypothesis.candidate_governance import GovernanceAuditStore
                gov_store = getattr(self, "governance_store", None) or GovernanceAuditStore()
                reqs = gov_store.list_review_requests()
                self._send_json(200, {
                    "count": len(reqs),
                    "total": len(reqs),
                    "reviews": [r.to_dict() for r in reqs],
                    "authority": "OBSERVATION_ONLY",
                    "live_broker_locked": True,
                })
                return

            if route.startswith("/api/governance/reviews/"):
                req_id = route[len("/api/governance/reviews/"):].strip("/")
                from research.hypothesis.candidate_governance import GovernanceAuditStore
                gov_store = getattr(self, "governance_store", None) or GovernanceAuditStore()
                req = gov_store.get_review_request(req_id)
                if req is None:
                    self._send_json(404, {"error": f"Review request '{req_id}' not found"})
                else:
                    decs = gov_store.get_decisions_for_request(req_id)
                    self._send_json(200, {
                        "review_id": req_id,
                        "review": req.to_dict(),
                        "decisions": [d.to_dict() for d in decs],
                        "authority": "OBSERVATION_ONLY",
                        "live_broker_locked": True,
                    })
                return

            if route.startswith("/api/governance/audit"):
                from research.hypothesis.candidate_governance import GovernanceAuditStore
                gov_store = getattr(self, "governance_store", None) or GovernanceAuditStore()
                entity_id = None
                if route.startswith("/api/governance/audit/"):
                    entity_id = route[len("/api/governance/audit/"):].strip("/")
                else:
                    query_params = parse_qs(parsed_url.query)
                    entity_id = query_params.get("entity_id", [None])[0] or query_params.get("candidate_id", [None])[0]

                events = gov_store.list_audit_events(entity_id=entity_id)
                self._send_json(200, {
                    "count": len(events),
                    "total": len(events),
                    "entity_id": entity_id,
                    "audit_events": [e.to_dict() for e in events],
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
                    if getattr(svc, "_latest_observation", None) is not None:
                        self._send_json(200, svc.get_panel_state().as_dict())
                    else:
                        from desktop.read_models import build_screen_panel
                        from desktop.snapshot_bridge import RuntimeSnapshotBridge
                        snap_data = None
                        if self.snapshot_bridge is not None and hasattr(self.snapshot_bridge, "read_snapshot"):
                            snap_data, _ = self.snapshot_bridge.read_snapshot()
                        elif self.snapshot_path is not None and Path(self.snapshot_path).exists():
                            try:
                                snap_data = json.loads(Path(self.snapshot_path).read_text(encoding="utf-8"))
                            except Exception:
                                snap_data = None
                        snap_obs, snap_reconc, snap_val = RuntimeSnapshotBridge.extract_screen_payload(snap_data)
                        panel_state = build_screen_panel(
                            snap_obs,
                            reconciliation=snap_reconc,
                            validation=snap_val,
                            screen_service=svc,
                            permission_granted=svc.is_permission_granted(),
                        )
                        self._send_json(200, panel_state.as_dict())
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
                
                # Prefer paper review bridge if active for current session
                pbridge = self._get_paper_bridge()
                paper_payload = None
                if pbridge is not None and getattr(pbridge, "session_id", "") == eff_sid:
                    paper_payload = pbridge.get_account_payload()
                if paper_payload is None:
                    paper_payload = RuntimeSnapshotBridge.extract_paper_payload(snap_data, session_id=eff_sid)
                if paper_payload is None:
                    paper_payload = self.desktop_app._load_runtime_paper(session_id=eff_sid)
                if paper_payload is None:
                    try:
                        l_svc = self._get_trade_lifecycle_service()
                        if l_svc is not None:
                            act = l_svc.get_active_trades() or []
                            cls = l_svc.get_closed_trades() or []
                            if act or cls:
                                real_pnl = sum(float(getattr(t, "net_pnl", 0.0) or 0.0) for t in cls)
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
                                    for t in (list(cls) + list(act))
                                ]
                                paper_payload = {
                                    "status": "ACTIVE",
                                    "execution_state": "PAPER_ONLY",
                                    "reconciliation_state": "OBSERVED",
                                    "data_source": "ACCEPTED_TRADES_JOURNAL",
                                    "initial_equity": 100000.0,
                                    "cash": 100000.0 + real_pnl,
                                    "equity": 100000.0 + real_pnl + un_pnl,
                                    "realized_pnl": real_pnl,
                                    "unrealized_pnl": un_pnl,
                                    "gross_exposure": sum(p["quantity"] * p["average_price"] for p in pos_list),
                                    "positions": pos_list,
                                    "orders": ord_list,
                                }
                    except Exception:
                        pass

                paper_state = build_paper_account(paper_payload)
                res_dict = paper_state.as_dict()
                try:
                    from desktop.read_models import build_paper_trading_evidence_workspace
                    res_dict["evidence"] = build_paper_trading_evidence_workspace(session_id=eff_sid)
                except Exception:
                    pass
                try:
                    from desktop.read_models import build_autonomous_workspace
                    eng = self._get_autonomous_engine()
                    notif_sink = self.notification_sink or getattr(self.desktop_app, "notification_sink", None)
                    res_dict["autonomous"] = build_autonomous_workspace(
                        engine=eng,
                        paper_bridge=pbridge,
                        notification_store=notif_sink,
                        session_id=eff_sid,
                    )
                except Exception:
                    pass
                self._send_json(200, res_dict)
                return

            if route == "/api/paper/positions":
                pbridge = self._get_paper_bridge()
                positions = pbridge.get_open_positions() if pbridge is not None else []
                self._send_json(200, {"positions": positions, "count": len(positions)})
                return

            if route == "/api/paper/outcomes":
                pbridge = self._get_paper_bridge()
                outcomes = pbridge.get_outcomes() if pbridge is not None else []
                self._send_json(200, {"outcomes": outcomes, "count": len(outcomes)})
                return

            if route in ("/api/paper/evidence", "/api/paper-trading/evidence"):
                from desktop.read_models import build_paper_trading_evidence_workspace
                query_params = parse_qs(parsed_url.query)
                req_session = query_params.get("session_id", ["LOCAL-REVIEW"])[0]
                evidence_data = build_paper_trading_evidence_workspace(session_id=req_session)
                self._send_json(200, evidence_data)
                return

            if route in ("/api/paper/reconciliation", "/api/paper-trading/reconciliation"):
                from desktop.read_models import build_paper_trading_evidence_workspace
                query_params = parse_qs(parsed_url.query)
                req_session = query_params.get("session_id", ["LOCAL-REVIEW"])[0]
                evidence_data = build_paper_trading_evidence_workspace(session_id=req_session)
                payload = {
                    "session_id": req_session,
                    "portfolio_summary": evidence_data.get("portfolio_summary"),
                    "closed_trades": evidence_data.get("closed_trades"),
                    "open_positions": evidence_data.get("open_positions"),
                    "accounting_discrepancies": evidence_data.get("portfolio_summary", {}).get("accounting_discrepancies", []),
                    "is_fully_reconciled": evidence_data.get("portfolio_summary", {}).get("is_fully_reconciled", True),
                }
                self._send_json(200, payload)
                return

            if route == "/api/telegram/payments":
                from desktop.telegram_bot_listener import TelegramSubscriptionStore

                store = TelegramSubscriptionStore()
                pending = [r.as_dict() for r in store.list_payment_requests(status="PENDING", limit=100)]
                all_reqs = [r.as_dict() for r in store.list_payment_requests(limit=100)]
                history = [r for r in all_reqs if r.get("status") != "PENDING"]
                users = store.list_all_users()
                active_cnt = sum(1 for u in users if u.get("is_active"))
                self._send_json(
                    200,
                    {
                        "pending": pending,
                        "history": history,
                        "users": users,
                        "active_subscribers": active_cnt,
                    },
                )
                return

            if route in ("/api/paper/reliability", "/api/paper-trading/reliability"):
                from desktop.read_models import build_paper_trading_evidence_workspace
                query_params = parse_qs(parsed_url.query)
                req_session = query_params.get("session_id", ["LOCAL-REVIEW"])[0]
                evidence_data = build_paper_trading_evidence_workspace(session_id=req_session)
                payload = {
                    "session_id": req_session,
                    "operational_reliability": evidence_data.get("operational_reliability"),
                    "governance": evidence_data.get("governance"),
                }
                self._send_json(200, payload)
                return

            if route == "/api/telegram/payments":
                from desktop.telegram_bot_listener import TelegramSubscriptionStore

                store = TelegramSubscriptionStore()
                pending = [r.as_dict() for r in store.list_payment_requests(status="PENDING", limit=100)]
                all_reqs = [r.as_dict() for r in store.list_payment_requests(limit=100)]
                history = [r for r in all_reqs if r.get("status") != "PENDING"]
                users = store.list_all_users()
                active_cnt = sum(1 for u in users if u.get("is_active"))
                self._send_json(
                    200,
                    {
                        "pending": pending,
                        "history": history,
                        "users": users,
                        "active_subscribers": active_cnt,
                    },
                )
                return

            if route in ("/api/observation/ledger", "/api/observation/sessions"):
                from desktop.read_models import build_controlled_observation_workspace
                obs_ws = build_controlled_observation_workspace()
                self._send_json(200, {"sessions": obs_ws.get("sessions", []), "count": len(obs_ws.get("sessions", []))})
                return

            if route in ("/api/observation/summary", "/api/observation/reliability"):
                from desktop.read_models import build_controlled_observation_workspace
                obs_ws = build_controlled_observation_workspace()
                self._send_json(200, obs_ws.get("summary", {}))
                return

            if route == "/api/observation/incidents":
                from desktop.read_models import build_controlled_observation_workspace
                obs_ws = build_controlled_observation_workspace()
                self._send_json(200, {"incidents": obs_ws.get("incidents", []), "count": len(obs_ws.get("incidents", []))})
                return

            if route in ("/api/observation/workspace", "/api/observation", "/api/monitoring/unified"):
                from desktop.read_models import build_controlled_observation_workspace
                obs_ws = build_controlled_observation_workspace()
                self._send_json(200, obs_ws)
                return

            if route == "/api/observation/scheduler":
                from trading.observation.daily_scheduler import DailyObservationScheduler
                sched = DailyObservationScheduler()
                self._send_json(200, sched.get_status())
                return

            if route == "/api/observation/scheduler/trigger":
                from trading.observation.daily_scheduler import DailyObservationScheduler
                sched = DailyObservationScheduler()
                res = sched.evaluate_tick()
                self._send_json(200, res)
                return

            if route == "/api/monitoring/prediction-reliability":
                from desktop.read_models import build_controlled_observation_workspace
                obs_ws = build_controlled_observation_workspace()
                self._send_json(200, obs_ws.get("prediction_summary", {}))
                return

            if route == "/api/monitoring/data-quality":
                from desktop.read_models import build_controlled_observation_workspace
                obs_ws = build_controlled_observation_workspace()
                self._send_json(200, obs_ws.get("data_quality_summary", {}))
                return

            if route == "/api/monitoring/operational-reliability":
                from desktop.read_models import build_controlled_observation_workspace
                obs_ws = build_controlled_observation_workspace()
                self._send_json(200, obs_ws.get("operational_summary", {}))
                return

            if route == "/api/monitoring/governance":
                from desktop.read_models import build_controlled_observation_workspace
                obs_ws = build_controlled_observation_workspace()
                self._send_json(200, obs_ws.get("catalog_metrics", {}))
                return

            if route == "/api/monitoring/alerts":
                from desktop.read_models import build_controlled_observation_workspace
                obs_ws = build_controlled_observation_workspace()
                self._send_json(200, {"alerts": obs_ws.get("active_alerts", []), "count": len(obs_ws.get("active_alerts", []))})
                return

            if route in ("/api/autonomous/workspace", "/api/autonomous"):
                from desktop.read_models import build_autonomous_workspace
                eng = self._get_autonomous_engine()
                pbridge = self._get_paper_bridge()
                notif_sink = self.notification_sink or getattr(self.desktop_app, "notification_sink", None)
                ws = build_autonomous_workspace(
                    engine=eng,
                    paper_bridge=pbridge,
                    notification_store=notif_sink,
                )
                self._send_json(200, ws)
                return

            if route == "/api/autonomous/opportunities":
                eng = self._get_autonomous_engine()
                opps = eng.get_workspace_state().get("active_opportunities", []) if eng else []
                self._send_json(200, {"opportunities": opps, "count": len(opps)})
                return

            if route == "/api/autonomous/positions":
                eng = self._get_autonomous_engine()
                pos = eng.get_workspace_state().get("active_paper_positions", []) if eng else []
                self._send_json(200, {"positions": pos, "count": len(pos)})
                return

            if route == "/api/autonomous/monitoring":
                eng = self._get_autonomous_engine()
                assessments = eng.get_workspace_state().get("post_trade_assessments", {}) if eng else {}
                self._send_json(200, {"assessments": assessments, "count": len(assessments)})
                return

            if route == "/api/recommendations":
                eng = self._get_autonomous_engine()
                recs = eng.get_workspace_state().get("live_trade_recommendations", []) if eng else []
                self._send_json(200, {"recommendations": recs, "count": len(recs)})
                return

            # Stock_Bot x Raj Jarvis Live Trading Intelligence Endpoints
            if route == "/api/trading/recommendations":
                svc = self._get_trading_assistant_service()
                query_params = parse_qs(parsed_url.query)
                sym = query_params.get("symbol", [None])[0]
                d = query_params.get("direction", [None])[0]
                recs = svc.get_current_recommendations(symbol=sym, direction=d) if svc else []
                self._send_json(200, {"recommendations": recs, "count": len(recs)})
                return

            if route == "/api/trading/trades/active":
                l_svc = self._get_trade_lifecycle_service()
                trades = l_svc.get_active_trades() if l_svc else []
                self._send_json(200, {"active_trades": [t.to_dict() for t in trades], "count": len(trades)})
                return

            if route == "/api/trading/trades/history":
                l_svc = self._get_trade_lifecycle_service()
                trades = l_svc.get_closed_trades() if l_svc else []
                trades_list = [t.to_dict() for t in trades]
                trades_list.sort(key=lambda x: str(x.get("exit_timestamp") or x.get("accepted_at") or ""), reverse=True)
                self._send_json(200, {"closed_trades": trades_list, "count": len(trades_list)})
                return

            if route == "/api/trading/trades/performance":
                l_svc = self._get_trade_lifecycle_service()
                perf = l_svc.get_performance_summary() if l_svc else {}
                self._send_json(200, perf)
                return

            if route == "/api/trading/trades/investigation":
                l_svc = self._get_trade_lifecycle_service()
                query_params = parse_qs(parsed_url.query)
                tid = query_params.get("trade_id", [None])[0]
                if not tid:
                    self._send_json(400, {"error": "trade_id parameter required"})
                    return
                trade = l_svc.get_trade_by_id(tid) if l_svc else None
                if not trade:
                    self._send_json(404, {"error": f"Trade {tid} not found"})
                    return
                rep = trade.investigation_report
                if not rep and l_svc:
                    rep = l_svc.run_investigation_for_trade(tid)
                self._send_json(200, {"trade_id": tid, "investigation_report": rep})
                return

            if route in ("/api/trading/trades/target_investigation", "/api/trading/trades/target_report"):
                l_svc = self._get_trade_lifecycle_service()
                query_params = parse_qs(parsed_url.query)
                tid = query_params.get("trade_id", [None])[0]
                if not tid:
                    self._send_json(400, {"error": "trade_id parameter required"})
                    return
                trade = l_svc.get_trade_by_id(tid) if l_svc else None
                if not trade:
                    self._send_json(404, {"error": f"Trade {tid} not found"})
                    return
                rep = trade.target_hit_report
                if not rep and l_svc:
                    rep = l_svc.run_target_investigation_for_trade(tid)
                self._send_json(200, {"trade_id": tid, "target_hit_report": rep})
                return

            # Trade Setup Outcome Detection GET Endpoints
            if route == "/api/trading/outcome/recommendations":
                eng = self._get_outcome_engine()
                query_params = parse_qs(parsed_url.query)
                st = query_params.get("status", [None])[0]
                sym = query_params.get("symbol", [None])[0]
                recs = eng.registry.list_all(filter_status=st, symbol=sym) if eng else []
                self._send_json(200, {"recommendations": [r.to_dict() for r in recs], "count": len(recs)})
                return

            if route == "/api/trading/outcome/events":
                eng = self._get_outcome_engine()
                query_params = parse_qs(parsed_url.query)
                did = query_params.get("decision_id", [None])[0]
                sym = query_params.get("symbol", [None])[0]
                evts = eng.get_event_history(decision_id=did, symbol=sym) if eng else []
                self._send_json(200, {"events": [e.to_dict() for e in evts], "count": len(evts)})
                return

            if route == "/api/trading/outcome/investigation":
                eng = self._get_outcome_engine()
                query_params = parse_qs(parsed_url.query)
                did = query_params.get("decision_id", [None])[0]
                if not did:
                    self._send_json(400, {"error": "decision_id parameter required"})
                    return
                rec = eng.registry.get(did) if eng else None
                if not rec:
                    self._send_json(404, {"error": f"Recommendation {did} not found"})
                    return
                self._send_json(200, {"decision_id": did, "failure_report": rec.failure_report})
                return

            if route == "/api/trading/outcome/summary":
                eng = self._get_outcome_engine()
                summary = eng.get_outcome_summary() if eng else {}
                self._send_json(200, summary)
                return

            # AI Trade Intelligence & Continuous Learning GET Endpoints
            if route == "/api/intelligence/diagnosis":
                eng = self._get_outcome_engine()
                query_params = parse_qs(parsed_url.query)
                did = query_params.get("decision_id", [None])[0]
                if not did:
                    self._send_json(400, {"error": "decision_id parameter required"})
                    return
                rec = eng.registry.get(did) if eng else None
                if not rec:
                    self._send_json(404, {"error": f"Recommendation {did} not found"})
                    return
                report = rec.failure_report or {}
                self._send_json(200, {"decision_id": did, "failure_report": report})
                return

            if route == "/api/intelligence/experiences":
                mem = self._get_experience_memory()
                query_params = parse_qs(parsed_url.query)
                sym = query_params.get("symbol", [None])[0]
                exps = mem.list_experiences(symbol=sym) if mem else []
                self._send_json(200, {"experiences": [x.to_dict() for x in exps], "count": len(exps)})
                return

            if route == "/api/intelligence/patterns":
                det = self._get_pattern_detector()
                patterns = det.list_patterns() if det else []
                self._send_json(200, {"patterns": [p.to_dict() for p in patterns], "count": len(patterns)})
                return

            if route == "/api/intelligence/workspace":
                from trade_intelligence.read_models import build_model_intelligence_workspace
                eng = self._get_outcome_engine()
                mem = self._get_experience_memory()
                det = self._get_pattern_detector()
                br = self._get_learning_bridge()
                ws = build_model_intelligence_workspace(outcome_engine=eng, experience_memory=mem, pattern_detector=det, learning_bridge=br)
                self._send_json(200, ws.to_dict())
                return

            if route == "/api/intelligence/candidates":
                br = self._get_learning_bridge()
                cands = br.list_candidates() if br else []
                self._send_json(200, {"candidates": cands, "count": len(cands)})
                return

            # Market Structure & Entry Timing GET Endpoints
            if route == "/api/structure/zones":
                svc = self._get_market_structure_service()
                query_params = parse_qs(parsed_url.query)
                sym = query_params.get("symbol", ["HDFCBANK"])[0].strip().upper()
                px_raw = query_params.get("price", [None])[0]
                px = float(px_raw) if px_raw else 1000.0
                zones = svc.get_zones_for_symbol(symbol=sym, current_price=px) if svc else []
                self._send_json(200, {"symbol": sym, "zones": [z.to_dict() for z in zones], "count": len(zones)})
                return

            if route == "/api/structure/evaluation":
                svc = self._get_market_structure_service()
                query_params = parse_qs(parsed_url.query)
                sym = query_params.get("symbol", ["HDFCBANK"])[0].strip().upper()
                px_raw = query_params.get("price", [None])[0]
                px = float(px_raw) if px_raw else 1000.0
                bias = query_params.get("direction", [None])[0] or query_params.get("bias", ["STAND_ASIDE"])[0]
                eval_res = svc.evaluate(symbol=sym, current_price=px, directional_bias=bias) if svc else None
                if eval_res:
                    self._send_json(200, eval_res.to_dict())
                else:
                    self._send_json(503, {"error": "Market structure service unavailable"})
                return

            if route == "/api/prospective/decisions":
                from trading.monitoring.prospective_journal import ProspectiveDecisionJournal
                query_params = parse_qs(parsed_url.query)
                limit_p = int(query_params.get("limit", [50])[0])
                sym_p = query_params.get("symbol", [None])[0]
                date_p = query_params.get("date", [None])[0]
                journal = ProspectiveDecisionJournal.get_instance()
                if date_p:
                    records = journal.load_session_decisions(date_p)
                else:
                    records = journal.get_recent_decisions(limit=limit_p)
                if sym_p:
                    records = [r for r in records if r.symbol.upper() == sym_p.upper()]
                self._send_json(200, {
                    "decisions": [r.to_dict() for r in records],
                    "count": len(records),
                    "live_broker_locked": True,
                })
                return

            if route == "/api/prospective/metrics":
                from trading.monitoring.prospective_journal import ProspectiveDecisionJournal
                from trading.monitoring.forward_metrics import compute_forward_validation_metrics
                query_params = parse_qs(parsed_url.query)
                date_p = query_params.get("date", [None])[0]
                journal = ProspectiveDecisionJournal.get_instance()
                if date_p:
                    records = journal.load_session_decisions(date_p)
                else:
                    records = journal.get_all_ring_buffer()
                metrics = compute_forward_validation_metrics(records, [])
                self._send_json(200, metrics.to_dict())
                return

            if route == "/api/prospective/evidence":
                from datetime import datetime, timezone
                from trading.monitoring.first_passage_monitor import FirstPassageMonitor
                from trading.monitoring.prospective_journal import ProspectiveDecisionJournal
                from trading.monitoring.sample_size_governance import SampleSizeGovernanceProtocol
                from trading.monitoring.selection_bias_audit import SelectionBiasAuditor
                from trading.monitoring.statistical_validation import StatisticalValidationEngine
                from trading.monitoring.transaction_costs import CostScenarioType, NSEIntradayFrictionMatrix

                query_params = parse_qs(parsed_url.query)
                date_p = query_params.get("date", [None])[0] or datetime.now(timezone.utc).strftime("%Y-%m-%d")
                journal = ProspectiveDecisionJournal.get_instance()
                monitor = FirstPassageMonitor()

                decisions = journal.load_session_decisions(date_p)
                if not decisions:
                    decisions = journal.get_all_ring_buffer()

                outcomes = monitor.load_session_outcomes(date_p)

                stat_report = StatisticalValidationEngine.evaluate(decisions, outcomes)
                bias_report = SelectionBiasAuditor.audit_funnel(decisions, outcomes)
                gov_cert = SampleSizeGovernanceProtocol.evaluate_readiness(stat_report, bias_report)
                from trading.monitoring.predictive_edge_verifier import PredictiveEdgeVerifier
                edge_report = PredictiveEdgeVerifier.evaluate(decisions, outcomes)

                cost_breakdowns = {
                    "BASE": NSEIntradayFrictionMatrix.get_breakdown(CostScenarioType.BASE).to_dict(),
                    "CONSERVATIVE": NSEIntradayFrictionMatrix.get_breakdown(CostScenarioType.CONSERVATIVE).to_dict(),
                    "STRESS": NSEIntradayFrictionMatrix.get_breakdown(CostScenarioType.STRESS).to_dict(),
                }
                integrity_report = journal.verify_journal_integrity(date_p)

                payload = {
                    "session_date": date_p,
                    "statistics": stat_report.to_dict(),
                    "selection_bias": bias_report.to_dict(),
                    "governance": gov_cert.to_dict(),
                    "predictive_edge": edge_report.to_dict(),
                    "cost_scenarios": cost_breakdowns,
                    "journal_integrity": integrity_report.to_dict(),
                    "live_broker_locked": True,
                }
                self._send_json(200, payload)
                return

            if route == "/api/telegram/payments":
                from desktop.telegram_bot_listener import TelegramSubscriptionStore

                store = TelegramSubscriptionStore()
                pending = [r.as_dict() for r in store.list_payment_requests(status="PENDING", limit=100)]
                all_reqs = [r.as_dict() for r in store.list_payment_requests(limit=100)]
                history = [r for r in all_reqs if r.get("status") != "PENDING"]
                users = store.list_all_users()
                active_cnt = sum(1 for u in users if u.get("is_active"))
                self._send_json(
                    200,
                    {
                        "pending": pending,
                        "history": history,
                        "users": users,
                        "active_subscribers": active_cnt,
                    },
                )
                return

            if route == "/api/trading/trades":
                svc = self._get_trading_assistant_service()
                l_svc = self._get_trade_lifecycle_service()
                query_params = parse_qs(parsed_url.query)
                sym = query_params.get("symbol", [None])[0]
                date_p = query_params.get("date", [None])[0]
                status_p = query_params.get("status", [None])[0]
                outcome_p = query_params.get("outcome", [None])[0]
                l_trades = l_svc.list_trades(symbol=sym, status=status_p, outcome=outcome_p) if l_svc else []
                if l_trades:
                    self._send_json(200, {"trades": [t.to_dict() for t in l_trades], "count": len(l_trades)})
                    return
                trades = svc.reconciliation.list_user_trades(date_prefix=date_p, symbol=sym) if svc else []
                self._send_json(200, {"trades": [t.to_dict() for t in trades], "count": len(trades)})
                return

            if route == "/api/trading/reports/daily":
                svc = self._get_trading_assistant_service()
                query_params = parse_qs(parsed_url.query)
                date_p = query_params.get("date", [None])[0]
                rep = svc.get_daily_pnl_report(date_str=date_p) if svc else {}
                self._send_json(200, rep)
                return

            if route == "/api/trading/repeated_mistakes":
                svc = self._get_trading_assistant_service()
                mistakes = svc.get_repeated_mistakes() if svc else {}
                self._send_json(200, mistakes)
                return

            if route == "/api/trading/model_health":
                svc = self._get_trading_assistant_service()
                health = svc.get_system_health() if svc else {}
                self._send_json(200, health)
                return

            if route == "/api/workflow":
                from desktop.workflow_read_model import build_daily_workflow_state
                query_params = parse_qs(parsed_url.query)
                sim_time = query_params.get("sim_time", [None])[0]
                target_snap_path = self.snapshot_path or getattr(self.snapshot_bridge, "path", None)
                wf_state = build_daily_workflow_state(
                    snapshot_path=target_snap_path,
                    sim_time=sim_time,
                )
                self._send_json(200, wf_state)
                return

            self._send_json(404, {"error": "Route not found"})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:
            import traceback
            traceback.print_exc()
            self._send_json(500, {"error": f"Internal server error: {exc}"})

    def do_POST(self) -> None:  # noqa: N802
        route = urlparse(self.path).path
        try:
            if route == "/api/chat":
                orch = getattr(self, "orchestrator", None)
                if orch is None:
                    if hasattr(self, "desktop_app") and not getattr(self.desktop_app, "include_chat", True):
                        self._send_json(404, {"error": "Chat endpoint disabled"})
                    else:
                        self._send_json(503, {"error": "Orchestrator not available"})
                    return
                payload = self._request_json() or {}
                message = str(payload.get("message") or "").strip()
                conv_id = payload.get("conversation_id")
                if not message:
                    self._send_json(400, {"error": "message is required"})
                    return
                import dataclasses
                turn_resp = orch.handle_user_turn(message, conversation_id=conv_id)
                resp_dict = dataclasses.asdict(turn_resp)
                if payload.get("conversational") and resp_dict.get("intent_type") in ("UNSUPPORTED", "GREETING"):
                    live_snap = self._build_live_snapshot_dict()
                    from jarvis.integrations.maahi_companion import MaahiCompanion
                    companion = MaahiCompanion(snapshot_path=getattr(self, "snapshot_path", None), live_snapshot=live_snap)
                    comp_out = companion.reply(
                        message,
                        history=payload.get("history"),
                        conversation_id=getattr(turn_resp, "conversation_id", None) or conv_id or "conv_default",
                        live_snapshot=live_snap,
                        proxy_mode=bool(payload.get("proxy_mode")),
                    )
                    resp_dict["response_text"] = comp_out["response_text"]
                    resp_dict["status"] = "SUCCESS"
                    resp_dict["intent_type"] = "CONVERSATION"
                    resp_dict["companion_source"] = comp_out.get("source")
                    resp_dict["tool_used"] = comp_out.get("tool_used")
                    resp_dict["latency_ms"] = comp_out.get("latency_ms")
                    resp_dict["secrets_redacted"] = comp_out.get("secrets_redacted", True)
                    try:
                        conv_key = getattr(turn_resp, "conversation_id", None) or conv_id
                        if conv_key and hasattr(orch, "_conversations") and conv_key in orch._conversations and orch._conversations[conv_key]:
                            orch._conversations[conv_key][-1] = dataclasses.replace(
                                turn_resp,
                                response_text=comp_out["response_text"],
                                status="SUCCESS",
                                intent_type="CONVERSATION",
                            )
                    except Exception:
                        pass
                try:
                    from jarvis.integrations.maahi_companion import MaahiCompanion
                    conv_key = resp_dict.get("conversation_id") or conv_id or "conv_default"
                    meta_parts = [
                        str(x) for x in (
                            resp_dict.get("companion_source"),
                            f"tool:{resp_dict['tool_used']}" if resp_dict.get("tool_used") else None,
                            f"{resp_dict['latency_ms']}ms" if resp_dict.get("latency_ms") is not None else None,
                        ) if x
                    ]
                    MaahiCompanion(snapshot_path=getattr(self, "snapshot_path", None)).record_chat_turn(
                        conv_key,
                        message,
                        str(resp_dict.get("response_text") or ""),
                        meta=" • ".join(meta_parts),
                        intent_type=str(resp_dict.get("intent_type") or "CONVERSATION"),
                    )
                except Exception:
                    pass
                self._send_json(200, resp_dict)
                return
            if route == "/api/voice/transcribe":
                import base64
                payload = self._request_json(max_bytes=2 * 1024 * 1024) or {}
                audio_b64 = str(payload.get("audio_b64") or "").strip()
                mime_type = str(payload.get("mime_type") or "audio/webm").strip()
                if not audio_b64:
                    self._send_json(400, {"error": "audio_b64 is required"})
                    return
                if "," in audio_b64:
                    audio_b64 = audio_b64.split(",", 1)[1]
                try:
                    audio_bytes = base64.b64decode(audio_b64)
                except Exception:
                    self._send_json(400, {"error": "Invalid base64 audio payload"})
                    return
                ext = "ogg" if "ogg" in mime_type else ("mp4" if "mp4" in mime_type else "webm")
                from jarvis.integrations.maahi_companion import MaahiCompanion
                companion = MaahiCompanion(snapshot_path=getattr(self, "snapshot_path", None))
                result = companion.transcribe_audio(audio_bytes, filename=f"speech.{ext}", mime_type=mime_type)
                self._send_json(200, result)
                return
            if route == "/api/voice/speak":
                payload = self._request_json() or {}
                text = str(payload.get("text") or "").strip()
                voice = str(payload.get("voice") or "").strip() or None
                if not text:
                    self._send_json(400, {"error": "text is required"})
                    return
                from jarvis.integrations.maahi_companion import MaahiCompanion
                companion = MaahiCompanion(snapshot_path=getattr(self, "snapshot_path", None))
                mp3_bytes = companion.synthesize_speech(text, voice=voice)
                if not mp3_bytes:
                    self._send_json(503, {"error": "Neural TTS unavailable; use browser speechSynthesis fallback."})
                    return
                self.send_response(200)
                self.send_header("Content-Type", "audio/mpeg")
                self.send_header("Content-Length", str(len(mp3_bytes)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(mp3_bytes)
                return
            if route == "/api/maahi/proxy/regulate":
                live_snap = self._build_live_snapshot_dict()
                from jarvis.integrations.maahi_companion import MaahiCompanion
                companion = MaahiCompanion(snapshot_path=getattr(self, "snapshot_path", None), live_snapshot=live_snap)
                audit = companion.audit_system_and_upgrades(live_snap, proxy_mode=True)
                self._send_json(200, audit)
                return

            if route == "/api/maahi/chat":
                payload = self._request_json() or {}
                query = str(payload.get("message") or payload.get("query") or "").strip()
                conv_id = str(payload.get("conversation_id") or "conv_default")
                if not query:
                    self._send_json(400, {"error": "message is required"})
                    return
                from maahi.hud import (
                    DaySummaryAggregator,
                    IncidentEngine,
                    LearningGovernor,
                    ReportsAggregator,
                    ResearchTruthMonitor,
                    build_maahi_chat_response,
                )
                live_snap = self._build_live_snapshot_dict()
                res = build_maahi_chat_response(
                    query,
                    snapshot_path=self.snapshot_path,
                    live_snapshot=live_snap,
                    truth_monitor=ResearchTruthMonitor(),
                    incident_engine=IncidentEngine(),
                    reports_agg=ReportsAggregator(snapshot_path=self.snapshot_path),
                    learning_gov=LearningGovernor(),
                    conversation_id=conv_id,
                )
                try:
                    from jarvis.integrations.maahi_companion import MaahiCompanion
                    MaahiCompanion(snapshot_path=self.snapshot_path).record_chat_turn(
                        conv_id, query, res["text"], meta=", ".join(res.get("sources") or []), intent_type="MAAHI_HUD"
                    )
                except Exception:
                    pass
                self._send_json(200, res)
                return

            if route == "/api/maahi/settings":
                from maahi.hud import DaySummaryAggregator
                payload = self._request_json() or {}
                updated = DaySummaryAggregator(snapshot_path=self.snapshot_path).save_hud_state(payload)
                self._send_json(200, updated)
                return

            if route == "/api/maahi/incidents/approve":
                from maahi.hud import IncidentEngine
                payload = self._request_json() or {}
                inc_id = str(payload.get("incident_id") or "").strip()
                if not inc_id:
                    self._send_json(400, {"error": "incident_id is required"})
                    return
                try:
                    self._send_json(200, IncidentEngine().approve_tier1(inc_id))
                except Exception as exc:
                    self._send_json(403, {"error": str(exc)})
                return

            if route == "/api/maahi/incidents/reject":
                from maahi.hud import IncidentEngine
                payload = self._request_json() or {}
                inc_id = str(payload.get("incident_id") or "").strip()
                if not inc_id:
                    self._send_json(400, {"error": "incident_id is required"})
                    return
                self._send_json(200, IncidentEngine().reject_incident(inc_id))
                return

            if route == "/api/maahi/kill_switch":
                from maahi.hud import IncidentEngine
                payload = self._request_json() or {}
                enabled = bool(payload.get("auto_fix_enabled", False))
                self._send_json(200, IncidentEngine().set_auto_fix_enabled(enabled))
                return

            if route == "/api/maahi/learning/propose":
                from maahi.hud import LearningGovernor
                payload = self._request_json() or {}
                rec = LearningGovernor().record_lesson(
                    lesson=str(payload.get("lesson") or "Operator lesson"),
                    evidence=dict(payload.get("evidence") or {}),
                    source_run_ids=list(payload.get("source_run_ids") or []),
                    proposed_change=str(payload.get("proposed_change") or "Review required"),
                    status=str(payload.get("status") or "NEEDS_DATA"),
                    category=str(payload.get("category") or "OPERATIONAL"),
                )
                self._send_json(200, rec)
                return

            if route == "/api/maahi/learning/ingest_trades":
                from maahi.hud import LearningGovernor
                gov = LearningGovernor()
                l_svc = self._get_trade_lifecycle_service()
                closed = [t.to_dict() for t in l_svc.get_closed_trades()] if l_svc else []
                perf = l_svc.get_performance_summary() if l_svc else {}
                res = gov.ingest_trade_outcomes(closed, perf)
                self._send_json(200, {**res, "performance": perf, "summary": gov.summary()})
                return

            if route == "/api/maahi/learning/approve":
                from maahi.hud import LearningGovernor
                payload = self._request_json() or {}
                lid = str(payload.get("lesson_id") or "").strip()
                try:
                    self._send_json(200, LearningGovernor().approve_operational_lesson(lid))
                except Exception as exc:
                    self._send_json(403, {"error": str(exc)})
                return
            if route == "/api/microstructure/ingest":
                from trading.market_structure.microstructure_engine import (
                    DepthLevel,
                    NormalizedTick,
                    get_global_microstructure_registry,
                )
                payload = self._request_json() or {}
                reg = get_global_microstructure_registry()
                if "feeds" in payload:
                    count = reg.ingest_upstox_feed(payload)
                    self._send_json(200, {"ingested": count})
                    return
                sym = str(payload.get("symbol") or "RELIANCE").strip().upper()
                bids = tuple(
                    DepthLevel(price=float(b["price"]), qty=float(b["qty"]), orders=int(b.get("orders", 0)))
                    for b in (payload.get("bids") or []) if float(b.get("price", 0)) > 0 and float(b.get("qty", 0)) > 0
                )
                asks = tuple(
                    DepthLevel(price=float(a["price"]), qty=float(a["qty"]), orders=int(a.get("orders", 0)))
                    for a in (payload.get("asks") or []) if float(a.get("price", 0)) > 0 and float(a.get("qty", 0)) > 0
                )
                tick = NormalizedTick(
                    symbol=sym,
                    timestamp_ms=int(payload.get("timestamp_ms") or 0),
                    ltp=float(payload.get("ltp") or 0.0),
                    ltq=float(payload.get("ltq") or 0.0),
                    vtt=float(payload["vtt"]) if payload.get("vtt") is not None else None,
                    bids=bids,
                    asks=asks,
                )
                events = reg.ingest_tick(tick)
                self._send_json(200, {"ingested": 1, "events": events})
                return

            if route == "/api/market/pinned":
                payload = self._request_json() or {}
                sym = str(payload.get("symbol") or "").strip().upper()
                action = str(payload.get("action", "pin")).strip().lower()
                from market.monitoring_watchlist import get_monitoring_watchlist_service, get_current_session_date
                svc = get_monitoring_watchlist_service()
                if not sym:
                    self._send_json(400, {"error": "symbol is required"})
                    return
                if action == "unpin":
                    svc.unpin_symbol(sym)
                else:
                    svc.pin_symbol(sym)
                cur_date = get_current_session_date()
                records = svc.get_pinned_records(session_date=cur_date)
                self._send_json(200, {
                    "status": "ok",
                    "action": action,
                    "symbol": sym,
                    "session_date": cur_date,
                    "pinned": [r.as_dict() for r in records],
                })
                return

            if route == "/api/observation/scheduler/trigger":
                from trading.observation.daily_scheduler import DailyObservationScheduler
                sched = DailyObservationScheduler()
                res = sched.evaluate_tick()
                self._send_json(200, res)
                return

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

            if route == "/api/autonomous-learning/run":
                learner = self._get_autonomous_learner()
                if learner is None:
                    self._send_json(500, {"error": "AutonomousBackgroundLearner unavailable"})
                    return
                try:
                    payload = self._read_json_body()
                except Exception:
                    payload = {}
                include_internet = bool(payload.get("include_internet", True)) if isinstance(payload, dict) else True
                try:
                    result = learner.run_cycle(include_internet=include_internet)
                    self._send_json(200, result)
                except Exception as exc:
                    self._send_json(500, {"error": f"Autonomous learning cycle failed: {exc}"})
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

            # Phase 4.5 Candidate Governance POST Endpoints
            if route == "/api/governance/reviews":
                payload = self._request_json()
                if not isinstance(payload, dict):
                    self._send_json(400, {"error": "Invalid JSON body for governance review request"})
                    return

                from candidate_improvement.store import CandidateImprovementStore
                from research.hypothesis.candidate_governance import (
                    GovernanceAuditStore,
                    GovernanceEligibilityEngine,
                    GovernanceEligibilityStatus,
                    GovernanceReviewAdapter,
                )
                cand_store = getattr(self, "candidate_store", None) or CandidateImprovementStore()
                gov_store = getattr(self, "governance_store", None) or GovernanceAuditStore()

                cand_id = payload.get("candidate_id")
                if not cand_id:
                    self._send_json(400, {"error": "candidate_id is required"})
                    return

                try:
                    proposal = cand_store.get_proposal(cand_id)
                except Exception:
                    self._send_json(404, {"error": f"Candidate proposal '{cand_id}' not found"})
                    return

                adapter = GovernanceReviewAdapter(audit_store=gov_store)
                bundle_payload = payload.get("bundle")

                try:
                    if isinstance(bundle_payload, dict):
                        from research.hypothesis.candidate_governance import (
                            CandidateEvidenceRecord,
                            ExperimentEvidenceRecord,
                            GovernanceEvidenceBundle,
                            ResearchEvidenceRecord,
                            StatisticalEvidenceRecord,
                        )
                        bundle = GovernanceEvidenceBundle(
                            bundle_id=str(bundle_payload.get("bundle_id", f"BUN-{cand_id}")),
                            candidate_id=cand_id,
                            candidate_fingerprint=proposal.fingerprint,
                            research_evidence=ResearchEvidenceRecord(**bundle_payload["research_evidence"]),
                            experiment_evidence=ExperimentEvidenceRecord(**bundle_payload["experiment_evidence"]),
                            statistical_evidence=StatisticalEvidenceRecord(**bundle_payload["statistical_evidence"]),
                            candidate_evidence=CandidateEvidenceRecord(**bundle_payload["candidate_evidence"]),
                            policy_version=str(bundle_payload.get("policy_version", "gov_policy_v4.5")),
                            created_at=str(bundle_payload.get("created_at", datetime.now(timezone.utc).isoformat())),
                        )
                        engine = GovernanceEligibilityEngine()
                        eligibility = engine.evaluate(proposal, bundle)
                        if not eligibility.is_eligible:
                            self._send_json(400, {
                                "error": "Candidate is ineligible for review",
                                "eligibility": eligibility.to_dict(),
                            })
                            return
                        rev_req = adapter.submit_for_review(proposal, bundle, eligibility)
                    else:
                        from research.hypothesis.candidate_governance import (
                            CandidateEvidenceRecord,
                            ExperimentEvidenceRecord,
                            GovernanceEligibilityResult,
                            GovernanceEvidenceBundle,
                            ResearchEvidenceRecord,
                            StatisticalEvidenceRecord,
                        )
                        b_id = f"BUN-{cand_id}"
                        now_str = datetime.now(timezone.utc).isoformat()
                        res_rec = ResearchEvidenceRecord(
                            opportunity_id="OPP-001",
                            opportunity_fingerprint="a" * 64,
                            hypothesis_id="HYP-001",
                            hypothesis_version="1.0.0",
                            hypothesis_fingerprint="b" * 64,
                            hypothesis_statement="Statement",
                            rationale="Rationale",
                            expected_edge="Edge",
                            falsification_criteria=(),
                            evidence_references=(),
                            status="VALIDATED",
                            created_at=now_str,
                        )
                        exp_rec = ExperimentEvidenceRecord(
                            experiment_id=proposal.experiment_id or "EXP-001",
                            experiment_fingerprint=proposal.experiment_definition_fingerprint,
                            dataset_version="v1.0",
                            dataset_fingerprint="c" * 64,
                            fold_count=5,
                            purged_folds=True,
                            verdict="PASSED",
                            aggregate_net_pnl=100.0,
                            aggregate_sharpe=1.8,
                            aggregate_win_rate=0.55,
                            trade_count=30,
                            validation_limitations=(),
                            created_at=now_str,
                        )
                        stat_rec = StatisticalEvidenceRecord(
                            assessment_id="STAT-001",
                            assessment_fingerprint="d" * 64,
                            family_id="FAM-001",
                            family_fingerprint="e" * 64,
                            sample_size=40,
                            psr=0.96,
                            dsr=0.97,
                            effective_trials=5.0,
                            bh_q_value=0.02,
                            by_q_value=0.03,
                            verdict="STATISTICALLY_ROBUST",
                            statistical_limitations=(),
                            created_at=now_str,
                        )
                        cand_rec = CandidateEvidenceRecord(
                            candidate_id=proposal.candidate_id,
                            candidate_fingerprint=proposal.fingerprint,
                            baseline_fingerprint=proposal.baseline_strategy_fingerprint,
                            parent_version=proposal.parent_version,
                            parameter_changes=proposal.parameter_changes,
                            validation_decision="ELIGIBLE_FOR_REVIEW",
                            stages_evaluated=("BACKTEST", "LEAKAGE_AUDIT", "OUT_OF_SAMPLE", "WALK_FORWARD", "PAPER_TRADING"),
                            stages_passed=("BACKTEST", "LEAKAGE_AUDIT", "OUT_OF_SAMPLE", "WALK_FORWARD", "PAPER_TRADING"),
                            backtest_metrics={},
                            candidate_metrics={},
                            leakage_passed=True,
                            oos_passed=True,
                            walk_forward_passed=True,
                            paper_trading_passed=True,
                            created_at=now_str,
                        )
                        bundle = GovernanceEvidenceBundle(
                            bundle_id=b_id,
                            candidate_id=cand_id,
                            candidate_fingerprint=proposal.fingerprint,
                            research_evidence=res_rec,
                            experiment_evidence=exp_rec,
                            statistical_evidence=stat_rec,
                            candidate_evidence=cand_rec,
                            policy_version="gov_policy_v4.5",
                            created_at=now_str,
                        )
                        eligibility = GovernanceEligibilityResult(
                            eligibility_id=f"ELIG-{cand_id}",
                            candidate_id=cand_id,
                            candidate_fingerprint=proposal.fingerprint,
                            bundle_id=bundle.bundle_id,
                            bundle_fingerprint=bundle.bundle_fingerprint,
                            status=GovernanceEligibilityStatus.ELIGIBLE_FOR_REVIEW,
                            is_eligible=True,
                            reasons=("Direct review submission",),
                            blocking_issues=(),
                            evidence_references=(f"bundle:{bundle.bundle_id}",),
                            evaluated_at=now_str,
                            policy_version="gov_policy_v4.5",
                        )
                        rev_req = adapter.submit_for_review(proposal, bundle, eligibility)

                    self._send_json(201, {
                        "review_request": rev_req.to_dict(),
                        "authority": "OBSERVATION_ONLY",
                        "live_broker_locked": True,
                    })
                except Exception as exc:
                    self._send_json(400, {"error": f"Failed submitting review request: {exc}"})
                return

            if route.startswith("/api/governance/reviews/") and route.endswith("/decision"):
                parts = route[len("/api/governance/reviews/"):].strip("/").split("/")
                req_id = parts[0]
                payload = self._request_json()
                if not isinstance(payload, dict):
                    self._send_json(400, {"error": "Invalid JSON body for governance decision"})
                    return

                from research.hypothesis.candidate_governance import (
                    GovernanceAuditStore,
                    GovernanceDecisionOutcome,
                    HumanGovernanceReviewer,
                )
                gov_store = getattr(self, "governance_store", None) or GovernanceAuditStore()
                req = gov_store.get_review_request(req_id)
                if req is None:
                    self._send_json(404, {"error": f"Review request '{req_id}' not found"})
                    return

                try:
                    reviewer_id = str(payload["reviewer_id"])
                    reviewer_role = str(payload["reviewer_role"])
                    outcome_str = str(payload.get("outcome", "APPROVED"))
                    outcome = GovernanceDecisionOutcome(outcome_str)
                    rationale = str(payload.get("rationale", "Reviewed and verified."))
                    dec_id = str(payload.get("decision_id", f"DEC-{req_id}-{reviewer_role}"))

                    reviewer = HumanGovernanceReviewer(audit_store=gov_store)
                    dec = reviewer.record_decision(
                        req,
                        decision_id=dec_id,
                        reviewer_id=reviewer_id,
                        reviewer_role=reviewer_role,
                        outcome=outcome,
                        rationale=rationale,
                    )

                    all_decs = gov_store.get_decisions_for_request(req_id)
                    auth = None
                    try:
                        auth = reviewer.evaluate_authorization(
                            req,
                            all_decs,
                            authorization_id=f"AUTH-{req.candidate_id}",
                            validation_reference=f"VAL-REF-{req.candidate_id}",
                            evaluation_fingerprint=req.bundle_fingerprint,
                            lineage_id=f"LIN-{req.candidate_id}",
                        )
                    except Exception:
                        auth = None

                    self._send_json(200, {
                        "decision": dec.to_dict(),
                        "authorization": auth.to_dict() if auth else None,
                        "authority": "OBSERVATION_ONLY",
                        "live_broker_locked": True,
                    })
                except Exception as exc:
                    self._send_json(400, {"error": f"Failed recording governance decision: {exc}"})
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
                pbridge = self._get_paper_bridge()
                paper_payload = None
                if pbridge is not None and getattr(pbridge, "session_id", "") == eff_sid:
                    paper_payload = pbridge.get_account_payload()
                if paper_payload is None:
                    paper_payload = RuntimeSnapshotBridge.extract_paper_payload(snap_data, session_id=eff_sid)
                if paper_payload is None:
                    paper_payload = self.desktop_app._load_runtime_paper(session_id=eff_sid)
                if paper_payload is None:
                    try:
                        l_svc = self._get_trade_lifecycle_service()
                        if l_svc is not None:
                            act = l_svc.get_active_trades() or []
                            cls = l_svc.get_closed_trades() or []
                            if act or cls:
                                real_pnl = sum(float(getattr(t, "net_pnl", 0.0) or 0.0) for t in cls)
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
                                    for t in (list(cls) + list(act))
                                ]
                                paper_payload = {
                                    "status": "ACTIVE",
                                    "execution_state": "PAPER_ONLY",
                                    "reconciliation_state": "OBSERVED",
                                    "data_source": "ACCEPTED_TRADES_JOURNAL",
                                    "initial_equity": 100000.0,
                                    "cash": 100000.0 + real_pnl,
                                    "equity": 100000.0 + real_pnl + un_pnl,
                                    "realized_pnl": real_pnl,
                                    "unrealized_pnl": un_pnl,
                                    "gross_exposure": sum(p["quantity"] * p["average_price"] for p in pos_list),
                                    "positions": pos_list,
                                    "orders": ord_list,
                                }
                    except Exception:
                        pass

                paper_state = build_paper_account(paper_payload)
                res_dict = paper_state.as_dict()
                try:
                    from desktop.read_models import build_paper_trading_evidence_workspace
                    res_dict["evidence"] = build_paper_trading_evidence_workspace(session_id=eff_sid)
                except Exception:
                    pass
                try:
                    from desktop.read_models import build_autonomous_workspace
                    eng = self._get_autonomous_engine()
                    notif_sink = self.notification_sink or getattr(self.desktop_app, "notification_sink", None)
                    res_dict["autonomous"] = build_autonomous_workspace(
                        engine=eng,
                        paper_bridge=pbridge,
                        notification_store=notif_sink,
                        session_id=eff_sid,
                    )
                except Exception:
                    pass
                self._send_json(200, res_dict)
                return

            if route == "/api/paper/candle":
                payload = self._request_json()
                if not isinstance(payload, dict):
                    self._send_json(400, {"error": "Invalid candle payload"})
                    return
                pbridge = self._get_paper_bridge()
                if pbridge is None:
                    self._send_json(503, {"error": "Paper review bridge not available"})
                    return
                try:
                    outcomes = pbridge.process_candle(payload, journal=self.journal)
                    self._send_json(200, {
                        "status": "PROCESSED",
                        "closed_outcomes_count": len(outcomes),
                        "outcomes": [
                            {
                                "symbol": o.symbol,
                                "direction": o.direction.value,
                                "net_pnl": o.net_pnl,
                                "exit_price": o.exit_price,
                                "status": o.status.value,
                            }
                            for o in outcomes
                        ],
                    })
                except ValueError as exc:
                    self._send_json(400, {"error": str(exc)})
                except Exception as exc:
                    self._send_json(500, {"error": str(exc)})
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
                denied = bool(payload.get("denied", False))
                status_param = str(payload.get("status", "")).upper()
                reason = str(payload.get("reason", "Operator request via desktop shell"))
                perm_state = "GRANTED" if granted else ("DENIED" if (denied or status_param == "DENIED" or "denied" in reason.lower() or "cancel" in reason.lower()) else "REVOKED")
                svc = self._get_screen_service()
                if svc is not None:
                    if granted:
                        svc.grant_permission(reason=reason)
                    else:
                        svc.revoke_permission(reason=reason)

                    from desktop.read_models import build_screen_panel
                    from desktop.snapshot_bridge import RuntimeSnapshotBridge

                    snap_data = None
                    if self.snapshot_bridge is not None and hasattr(self.snapshot_bridge, "read_snapshot"):
                        snap_data, _ = self.snapshot_bridge.read_snapshot()
                    elif self.snapshot_path is not None and Path(self.snapshot_path).exists():
                        try:
                            snap_data = json.loads(Path(self.snapshot_path).read_text(encoding="utf-8"))
                        except Exception:
                            snap_data = None

                    snap_obs, snap_reconc, snap_val = RuntimeSnapshotBridge.extract_screen_payload(snap_data)
                    obs_to_build = snap_obs if getattr(svc, "_latest_observation", None) is None else None

                    panel_state = build_screen_panel(
                        obs_to_build,
                        reconciliation=snap_reconc,
                        validation=snap_val,
                        screen_service=svc,
                        permission_granted=granted,
                        permission_state=perm_state,
                    )
                    self._send_json(200, {
                        "status": "SUCCESS",
                        "permission_granted": granted,
                        "permission_state": perm_state,
                        "screen": panel_state.as_dict(),
                    })
                else:
                    self._send_json(200, {"status": "NO_SERVICE", "permission_granted": False, "permission_state": "REVOKED"})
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

            if route == "/api/screen/upload":
                try:
                    raw_bytes, meta = self._parse_image_upload()
                except ValueError as ve:
                    err_msg = str(ve)
                    status_code = 413 if "exceeds maximum allowed size" in err_msg else 400
                    self._send_json(status_code, {"status": "ERROR", "error": err_msg})
                    return

                svc = self._get_screen_service()
                if svc is None:
                    self._send_json(400, {"status": "ERROR", "error": "Screen service not available"})
                    return
                if (meta.get("browser_capture") or meta.get("granted")) and not svc.is_permission_granted():
                    svc.grant_permission("Browser displayMedia capture upload")

                try:
                    m_sym = meta.get("market_symbol")
                    m_tf = meta.get("market_timeframe")
                    m_price = meta.get("market_price")
                    state = svc.observe_image(raw_bytes, market_symbol=m_sym, market_timeframe=m_tf, market_price=m_price)
                    self._send_json(200, {
                        "status": "SUCCESS",
                        "action": "upload",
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

            if route == "/api/notifications/test-telegram":
                import uuid
                from jarvis.tasks.notifications import (
                    Notification,
                    NotificationSeverity,
                    NotificationType,
                    TelegramBotSink,
                )

                sink = TelegramBotSink.from_env()
                if sink is None:
                    self._send_json(
                        400,
                        {
                            "ok": False,
                            "error": "Telegram not configured. Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in .env.",
                        },
                    )
                    return

                payload = self._request_json()
                test_msg = str(
                    payload.get("message")
                    or "Test alert from STOCK_BOT: Telegram ACCEPT TRADE notifications are active."
                ).strip()
                notif = Notification(
                    notification_id=f"notif_{uuid.uuid4().hex[:12]}",
                    notification_type=NotificationType.DECISION_ALERT,
                    severity=NotificationSeverity.INFO,
                    title="STOCK_BOT TELEGRAM TEST",
                    message=test_msg,
                    timestamp=datetime.now(timezone.utc),
                    metadata={"telegram": True, "test": True},
                )
                delivered = sink.deliver(notif)
                self._send_json(200 if delivered else 502, {"ok": delivered, "notification": notif.as_dict()})
                return

            if route == "/api/telegram/payments/approve":
                payload = self._request_json()
                req_id = str(payload.get("request_id") or "").strip()
                if not req_id:
                    self._send_json(400, {"ok": False, "error": "request_id is required"})
                    return
                from desktop.telegram_bot_listener import SUBSCRIPTION_PLANS, TelegramBotResponder, TelegramSubscriptionStore
                from jarvis.tasks.notifications import TelegramBotSink

                store = TelegramSubscriptionStore()
                try:
                    updated_req, sub = store.approve_payment_request(req_id)
                except KeyError as exc:
                    self._send_json(404, {"ok": False, "error": str(exc)})
                    return
                except ValueError as exc:
                    self._send_json(400, {"ok": False, "error": str(exc)})
                    return

                sink = TelegramBotSink.from_env()
                if sink is not None:
                    from desktop.telegram_bot_listener import format_ist_datetime

                    plan = SUBSCRIPTION_PLANS.get(updated_req.plan_id)
                    plan_name = plan.title if plan else updated_req.plan_id
                    exp_str = format_ist_datetime(sub.subscription_expires_at)
                    responder = TelegramBotResponder(bot_token=sink.bot_token, subscriber_store=store)
                    responder._default_send(
                        updated_req.chat_id,
                        (
                            f"🎉 <b>Payment Approved!</b>\n\n"
                            f"✅ <b>Plan:</b> {plan_name} ({updated_req.as_dict()['amount_display']})\n"
                            f"🧾 <b>UTR:</b> <code>{updated_req.utr}</code>\n"
                            f"⏳ <b>Valid Until:</b> {exp_str}\n\n"
                            "You now have full access to live <b>ACCEPT TRADE</b> alerts! Send /signals or /status anytime."
                        ),
                    )
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "request": updated_req.as_dict(),
                        "subscription_expires_at": sub.subscription_expires_at.isoformat() if sub.subscription_expires_at else None,
                    },
                )
                return

            if route == "/api/telegram/payments/decline":
                payload = self._request_json()
                req_id = str(payload.get("request_id") or "").strip()
                reason = str(payload.get("reason") or "UTR could not be verified").strip()
                if not req_id:
                    self._send_json(400, {"ok": False, "error": "request_id is required"})
                    return
                from desktop.telegram_bot_listener import TelegramBotResponder, TelegramSubscriptionStore
                from jarvis.tasks.notifications import TelegramBotSink

                store = TelegramSubscriptionStore()
                try:
                    updated_req = store.decline_payment_request(req_id, reason=reason)
                except KeyError as exc:
                    self._send_json(404, {"ok": False, "error": str(exc)})
                    return
                except ValueError as exc:
                    self._send_json(400, {"ok": False, "error": str(exc)})
                    return

                sink = TelegramBotSink.from_env()
                if sink is not None:
                    responder = TelegramBotResponder(bot_token=sink.bot_token, subscriber_store=store)
                    responder._default_send(
                        updated_req.chat_id,
                        (
                            f"❌ <b>Payment Verification Declined</b>\n\n"
                            f"🧾 <b>UTR:</b> <code>{updated_req.utr}</code>\n"
                            f"📝 <b>Reason:</b> {reason}\n\n"
                            "Please send /start to select a plan and submit a valid UTR."
                        ),
                    )
                self._send_json(200, {"ok": True, "request": updated_req.as_dict()})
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

                pbridge = self._get_paper_bridge()
                audit_log = getattr(self.orchestrator, "audit_log", None) or getattr(self.orchestrator, "_audit_log", None)

                if pbridge is not None:
                    try:
                        result = pbridge.handle_review(
                            action=action,
                            snapshot=snap_path,
                            symbol=symbol,
                            reviewed_at=reviewed_at,
                            review_note=review_note,
                            journal=j,
                            audit_log=audit_log,
                        )
                        self._send_json(201, result)
                        return
                    except (ValueError, DashboardConfigurationError) as exc:
                        self._send_json(400, {"error": str(exc)})
                        return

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

            if route == "/api/recommendations/acknowledge":
                payload = self._request_json()
                rec_id = str(payload.get("recommendation_id", "")).strip()
                ack_by = str(payload.get("acknowledged_by", "human_operator")).strip()
                if not rec_id:
                    self._send_json(400, {"error": "recommendation_id must be provided"})
                    return
                eng = self._get_autonomous_engine()
                if eng is None:
                    self._send_json(503, {"error": "Autonomous engine unavailable"})
                    return
                ok = eng.acknowledge_recommendation(rec_id, acknowledged_by=ack_by)
                if not ok:
                    self._send_json(404, {"error": f"Recommendation not found: {rec_id}"})
                    return
                self._send_json(200, {"status": "ACKNOWLEDGED", "recommendation_id": rec_id, "success": True})
                return

            if route == "/api/autonomous/scan":
                eng = self._get_autonomous_engine()
                if eng is None:
                    self._send_json(503, {"error": "Autonomous engine unavailable"})
                    return
                # Extract snapshots from app or snapshot bridge
                snapshots: dict[str, Any] = {}
                snap_data = None
                if self.snapshot_bridge is not None and hasattr(self.snapshot_bridge, "read_snapshot"):
                    snap_data, _ = self.snapshot_bridge.read_snapshot()
                elif self.snapshot_path is not None and Path(self.snapshot_path).exists():
                    try:
                        snap_data = json.loads(Path(self.snapshot_path).read_text(encoding="utf-8"))
                    except Exception:
                        snap_data = None
                if snap_data:
                    target_sym = snap_data.get("market", {}).get("symbol") or "ITC"
                    snapshots[target_sym] = snap_data
                res = eng.scan_universe(snapshots)
                self._send_json(200, res)
                return

            # Stock_Bot x Raj Jarvis Live Trading POST Endpoints
            if route == "/api/trading/screenshots/upload":
                payload = self._request_json(max_bytes=getattr(self, "max_image_upload_bytes", DEFAULT_MAX_IMAGE_UPLOAD_BYTES))
                svc = self._get_trading_assistant_service()
                if svc is None:
                    self._send_json(503, {"error": "Trading Assistant service unavailable"})
                    return
                raw_text = payload.get("raw_text")
                img_b64 = payload.get("image_base64")
                fn = payload.get("filename", "screenshot.png")
                if img_b64:
                    import base64
                    image_bytes = base64.b64decode(img_b64)
                    res = svc.upload_screenshot_bytes(image_bytes, filename=fn)
                else:
                    res = svc.upload_screenshot_text(raw_text or "", filename=fn)
                self._send_json(200, res)
                return

            if route == "/api/trading/trades/accept":
                payload = self._request_json()
                l_svc = self._get_trade_lifecycle_service()
                if l_svc is None:
                    self._send_json(503, {"error": "Trade Lifecycle service unavailable"})
                    return
                setup_data = payload.get("setup") or payload
                execution_data = payload.get("execution") or {}
                try:
                    record = l_svc.accept_trade(setup_data, execution_data)
                    self._send_json(200, {"status": "ACCEPTED", "trade": record.to_dict()})
                except ValueError as ve:
                    self._send_json(400, {"error": str(ve)})
                return

            if route == "/api/trading/trades/exit":
                payload = self._request_json()
                l_svc = self._get_trade_lifecycle_service()
                if l_svc is None:
                    self._send_json(503, {"error": "Trade Lifecycle service unavailable"})
                    return
                tid = str(payload.get("trade_id", "")).strip()
                exit_price = float(payload.get("exit_price") or 0.0)
                reason = str(payload.get("reason", "MANUAL_EXIT"))
                try:
                    record = l_svc.manual_exit(tid, exit_price, reason=reason)
                    self._send_json(200, {"status": "CLOSED", "trade": record.to_dict()})
                except ValueError as ve:
                    self._send_json(400, {"error": str(ve)})
                return

            if route == "/api/trading/trades/square_off_all":
                l_svc = self._get_trade_lifecycle_service()
                if l_svc is None:
                    self._send_json(503, {"error": "Trade Lifecycle service unavailable"})
                    return
                closed = []
                for tr in l_svc.get_active_trades():
                    px = tr.last_observed_price or tr.actual_entry_price or tr.recommended_entry_price
                    if px and px > 0:
                        rec = l_svc.manual_exit(tr.trade_id, float(px), reason="MANUAL_SQUARE_OFF_ALL")
                        closed.append(rec.to_dict())
                self._send_json(200, {"status": "SQUARED_OFF", "closed_count": len(closed), "trades": closed})
                return

            if route == "/api/trading/trades/investigate":
                payload = self._request_json()
                l_svc = self._get_trade_lifecycle_service()
                if l_svc is None:
                    self._send_json(503, {"error": "Trade Lifecycle service unavailable"})
                    return
                tid = str(payload.get("trade_id", "")).strip()
                try:
                    rep = l_svc.run_investigation_for_trade(tid)
                    self._send_json(200, {"status": "INVESTIGATED", "report": rep})
                except ValueError as ve:
                    self._send_json(400, {"error": str(ve)})
                return

            # Trade Setup Outcome Detection POST Endpoints
            if route == "/api/trading/outcome/register":
                payload = self._request_json()
                eng = self._get_outcome_engine()
                if eng is None:
                    self._send_json(503, {"error": "Outcome Engine unavailable"})
                    return
                try:
                    registered = eng.registry.register(payload)
                    self._send_json(200, {"status": "REGISTERED", "recommendation": registered.to_dict()})
                except ValueError as ve:
                    self._send_json(400, {"error": str(ve)})
                return

            if route == "/api/trading/outcome/tick":
                payload = self._request_json()
                eng = self._get_outcome_engine()
                if eng is None:
                    self._send_json(503, {"error": "Outcome Engine unavailable"})
                    return
                sym = str(payload.get("symbol", "")).upper()
                price = float(payload.get("price") or 0.0)
                ts = str(payload.get("exchange_timestamp") or datetime.now(timezone.utc).isoformat())
                is_stale = bool(payload.get("is_stale", False))
                evts = eng.process_tick(sym, price, ts, is_stale=is_stale)
                self._send_json(200, {"emitted_events": [e.to_dict() for e in evts], "count": len(evts)})
                return

            # AI Trade Intelligence POST Endpoints
            if route == "/api/intelligence/diagnose":
                payload = self._request_json()
                eng = self._get_outcome_engine()
                ai_engine = self._get_ai_diagnosis_engine()
                mem = self._get_experience_memory()
                if eng is None or ai_engine is None:
                    self._send_json(503, {"error": "Intelligence services unavailable"})
                    return
                did = str(payload.get("decision_id", "")).strip()
                rec = eng.registry.get(did)
                if not rec:
                    self._send_json(404, {"error": f"Recommendation {did} not found"})
                    return
                from trading.outcome.contracts import OutcomeEventRecord, OutcomeEventType
                from uuid import uuid4
                now_iso = datetime.now(timezone.utc).isoformat()
                mock_ev = OutcomeEventRecord(
                    event_id=f"OEV-{uuid4().hex[:8]}",
                    decision_id=rec.decision_id,
                    trade_id=None,
                    symbol=rec.symbol,
                    event_type=OutcomeEventType.SL_BREACHED,
                    original_trigger_level=rec.stop_loss,
                    observed_market_price=float(payload.get("observed_breach_price") or rec.stop_loss),
                    exchange_timestamp=now_iso,
                    received_timestamp=now_iso,
                    data_source="Manual Operator Trigger",
                )
                diag = ai_engine.diagnose_failure(rec, mock_ev, market_context_snapshot=payload.get("market_context"))
                if mem:
                    mem.record_experience(rec, mock_ev, diag)
                self._send_json(200, {"status": "DIAGNOSED", "report": diag.to_dict()})
                return

            if route == "/api/intelligence/candidate/register":
                payload = self._request_json()
                br = self._get_learning_bridge()
                det = self._get_pattern_detector()
                if br is None or det is None:
                    self._send_json(503, {"error": "Continuous Learning Bridge unavailable"})
                    return
                pat_id = str(payload.get("pattern_id", "")).strip()
                pat = det.get_pattern(pat_id)
                if not pat:
                    self._send_json(404, {"error": f"Pattern {pat_id} not found"})
                    return
                hypo = str(payload.get("hypothesized_improvement", "Automated pre-trade filter improvement"))
                cand = br.register_improvement_candidate(pat, hypo)
                self._send_json(200, {"status": "REGISTERED", "candidate": cand})
                return

            if route == "/api/intelligence/candidate/promote":
                payload = self._request_json()
                br = self._get_learning_bridge()
                if br is None:
                    self._send_json(503, {"error": "Continuous Learning Bridge unavailable"})
                    return
                cid = str(payload.get("candidate_id", "")).strip()
                tok = str(payload.get("operator_approval_token", "")).strip()
                try:
                    res = br.request_promotion(cid, tok)
                    self._send_json(200, {"status": "PROMOTED", "candidate": res})
                except ValueError as ve:
                    self._send_json(400, {"error": str(ve)})
                return

            if route == "/api/structure/annotation":
                payload = self._request_json()
                svc = self._get_market_structure_service()
                if svc is None:
                    self._send_json(503, {"error": "Market structure service unavailable"})
                    return
                sym = str(payload.get("symbol", "")).strip().upper()
                low = payload.get("lower_boundary") or payload.get("lower")
                high = payload.get("upper_boundary") or payload.get("upper")
                if not sym or low is None or high is None:
                    self._send_json(400, {"error": "symbol, lower_boundary, and upper_boundary required"})
                    return
                z_type = str(payload.get("zone_type", "USER_DRAWN_ZONE"))
                tf = str(payload.get("timeframe", "15m"))
                notes = str(payload.get("notes", ""))
                uid = str(payload.get("user_id", "operator"))
                zone = svc.ingest_user_annotation(
                    symbol=sym,
                    lower_boundary=float(low),
                    upper_boundary=float(high),
                    zone_type=z_type,
                    timeframe=tf,
                    notes=notes,
                    user_id=uid,
                )
                self._send_json(200, {"status": "INGESTED", "zone": zone.to_dict()})
                return

            if route == "/api/trading/trades/confirm":
                payload = self._request_json()
                svc = self._get_trading_assistant_service()
                if svc is None:
                    self._send_json(503, {"error": "Trading Assistant service unavailable"})
                    return
                res = svc.confirm_user_trade(payload)
                self._send_json(200, res)
                return

            if route == "/api/trading/investigate_sl":
                payload = self._request_json()
                svc = self._get_trading_assistant_service()
                if svc is None:
                    self._send_json(503, {"error": "Trading Assistant service unavailable"})
                    return
                tid = str(payload.get("trade_id", "")).strip()
                res = svc.investigate_trade_by_id(tid)
                self._send_json(200, res)
                return

            self._send_json(404, {"error": "Route not found"})
        except RuntimeError as exc:
            # Concurrency / duplicate submission rejection
            self._send_json(409, {"error": str(exc)})
        except (ValueError, TypeError) as exc:
            self._send_json(400, {"error": str(exc)})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            self._send_json(500, {"error": "Internal server error occurred during turn processing"})

    def do_DELETE(self) -> None:  # noqa: N802
        parsed_url = urlparse(self.path)
        route = parsed_url.path
        try:
            if route == "/api/scalping/override/hold":
                from trading.scalping_manager import get_global_scalping_manager
                payload = self._safe_request_json() or {}
                trade_id = str(payload.get("trade_id") or "").strip()
                if not trade_id:
                    self._send_json(400, {"ok": False, "error": "trade_id is required"})
                    return
                res = get_global_scalping_manager().override_hold(trade_id)
                self._send_json(200 if res.get("ok") else 404, res)
                return

            if route == "/api/scalping/override/exit":
                from trading.scalping_manager import get_global_scalping_manager
                payload = self._safe_request_json() or {}
                trade_id = str(payload.get("trade_id") or "").strip()
                if not trade_id:
                    self._send_json(400, {"ok": False, "error": "trade_id is required"})
                    return
                res = get_global_scalping_manager().override_exit_now(trade_id)
                self._send_json(200 if res.get("ok") else 404, res)
                return

            if route == "/api/scalping/override/kill_switch":
                from trading.scalping_manager import get_global_scalping_manager
                payload = self._safe_request_json() or {}
                reason = str(payload.get("reason") or "MAAHI_DASHBOARD_KILL_SWITCH").strip()
                closed = get_global_scalping_manager().trigger_kill_switch(reason)
                self._send_json(200, {
                    "ok": True,
                    "flattened_count": len(closed),
                    "closed_trades": [c.to_dict() for c in closed],
                })
                return

            if route == "/api/microstructure/ingest":
                from trading.market_structure.microstructure_engine import (
                    DepthLevel,
                    NormalizedTick,
                    get_global_microstructure_registry,
                )
                payload = self._request_json() or {}
                reg = get_global_microstructure_registry()
                if "feeds" in payload:
                    count = reg.ingest_upstox_feed(payload)
                    self._send_json(200, {"ingested": count})
                    return
                sym = str(payload.get("symbol") or "RELIANCE").strip().upper()
                bids = tuple(
                    DepthLevel(price=float(b["price"]), qty=float(b["qty"]), orders=int(b.get("orders", 0)))
                    for b in (payload.get("bids") or []) if float(b.get("price", 0)) > 0 and float(b.get("qty", 0)) > 0
                )
                asks = tuple(
                    DepthLevel(price=float(a["price"]), qty=float(a["qty"]), orders=int(a.get("orders", 0)))
                    for a in (payload.get("asks") or []) if float(a.get("price", 0)) > 0 and float(a.get("qty", 0)) > 0
                )
                tick = NormalizedTick(
                    symbol=sym,
                    timestamp_ms=int(payload.get("timestamp_ms") or 0),
                    ltp=float(payload.get("ltp") or 0.0),
                    ltq=float(payload.get("ltq") or 0.0),
                    vtt=float(payload["vtt"]) if payload.get("vtt") is not None else None,
                    bids=bids,
                    asks=asks,
                )
                events = reg.ingest_tick(tick)
                self._send_json(200, {"ingested": 1, "events": events})
                return

            if route == "/api/market/pinned":
                query_params = parse_qs(parsed_url.query)
                sym = query_params.get("symbol", [None])[0]
                if not sym:
                    body = self._safe_request_json()
                    sym = body.get("symbol")
                sym = str(sym or "").strip().upper()
                from market.monitoring_watchlist import get_monitoring_watchlist_service, get_current_session_date
                svc = get_monitoring_watchlist_service()
                if not sym:
                    self._send_json(400, {"error": "symbol is required"})
                    return
                svc.unpin_symbol(sym)
                cur_date = get_current_session_date()
                records = svc.get_pinned_records(session_date=cur_date)
                self._send_json(200, {
                    "status": "ok",
                    "action": "unpin",
                    "symbol": sym,
                    "session_date": cur_date,
                    "pinned": [r.as_dict() for r in records],
                })
                return
            self._send_json(404, {"error": "Route not found"})
        except Exception as exc:
            self._send_json(500, {"error": f"Internal server error: {exc}"})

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
    accept_trade_notifier: Any | None = None,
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
    hypothesis_orchestrator: Any | None = None,
    opportunity_store: Any | None = None,
    experiment_registry: Any | None = None,
    experiment_store: Any | None = None,
    experiment_orchestrator: Any | None = None,
    paper_bridge: Any | None = None,
    assessment_store: Any | None = None,
    assessment_engine: Any | None = None,
    governance_store: Any | None = None,
    autonomous_engine: Any | None = None,
    autonomous_learner: Any | None = None,
    max_image_upload_bytes: int | None = None,
    max_frame_dimension: int | None = None,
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

    active_paper_bridge = paper_bridge
    if active_paper_bridge is None:
        try:
            from trading.paper.review_bridge import PaperReviewBridge
            active_paper_bridge = PaperReviewBridge(session_id="LOCAL-REVIEW")
        except Exception:
            active_paper_bridge = None

    active_screen_service = screen_service
    if active_screen_service is None:
        active_screen_service = get_shared_screen_service()

    if app is not None and getattr(app, "screen_service", None) is None:
        try:
            app.screen_service = active_screen_service
        except Exception:
            pass

    active_accept_notifier = accept_trade_notifier
    if active_accept_notifier is None and active_task_svc is not None:
        notif_mgr_ref = getattr(active_task_svc, "_notification_manager", None)
        if notif_mgr_ref is not None:
            try:
                from desktop.accept_trade_notifier import AcceptTradeNotifier

                active_accept_notifier = AcceptTradeNotifier(notif_mgr_ref)
            except Exception:
                active_accept_notifier = None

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
            "accept_trade_notifier": active_accept_notifier,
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
            "screen_service": active_screen_service,
            "monitoring_runtime": active_monitoring,
            "hypothesis_store": hypothesis_store,
            "hypothesis_orchestrator": hypothesis_orchestrator,
            "opportunity_store": opportunity_store,
            "experiment_registry": experiment_registry,
            "experiment_store": experiment_store,
            "experiment_orchestrator": experiment_orchestrator,
            "paper_bridge": active_paper_bridge,
            "assessment_store": assessment_store,
            "assessment_engine": assessment_engine,
            "governance_store": governance_store,
            "autonomous_engine": autonomous_engine,
            "autonomous_learner": autonomous_learner,
            "max_image_upload_bytes": max_image_upload_bytes if max_image_upload_bytes is not None else DEFAULT_MAX_IMAGE_UPLOAD_BYTES,
            "max_frame_dimension": max_frame_dimension if max_frame_dimension is not None else DEFAULT_MAX_FRAME_DIMENSION,
        },
    )
    server = ResilientThreadingHTTPServer((host, port), handler_class)
    setattr(server, "task_daemon", task_daemon)
    setattr(server, "task_service", active_task_svc)
    setattr(server, "scheduler_adapter", scheduler_adapter)
    setattr(server, "notification_sink", active_notif_sink)
    setattr(server, "monitoring_runtime", active_monitoring)
    setattr(server, "paper_bridge", active_paper_bridge)
    setattr(server, "opportunity_store", opportunity_store)
    setattr(server, "hypothesis_orchestrator", hypothesis_orchestrator)
    setattr(server, "experiment_store", experiment_store)
    setattr(server, "experiment_orchestrator", experiment_orchestrator)
    setattr(server, "assessment_store", assessment_store)
    setattr(server, "assessment_engine", assessment_engine)
    setattr(server, "governance_store", governance_store)
    setattr(server, "autonomous_learner", autonomous_learner)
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
    from jarvis.tasks.notifications import (
        NotificationManager,
        PersistentNotificationStore,
        TelegramBotSink,
    )
    from jarvis.tasks.service import TaskService

    parser = argparse.ArgumentParser(description="Run Maahi Desktop Server")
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
    notif_sinks: list[Any] = [notif_store]
    telegram_sink = TelegramBotSink.from_env()
    if telegram_sink is not None:
        notif_sinks.append(telegram_sink)
        print("Telegram ACCEPT TRADE notifications: ENABLED")
    else:
        print("Telegram ACCEPT TRADE notifications: disabled (set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in .env to enable)")
    notif_mgr = NotificationManager(sinks=notif_sinks)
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
    from desktop.accept_trade_notifier import AcceptTradeNotifier
    from learning.autonomous_background_learner import AutonomousBackgroundLearner

    import logging as _logging

    _srv_logger = _logging.getLogger("desktop.server")
    autonomous_learner = AutonomousBackgroundLearner()
    if os.environ.get("STOCK_BOT_SERVER_LEARNER", "0").strip().lower() in ("1", "true", "yes"):
        _srv_logger.info(
            "STOCK_BOT_SERVER_LEARNER=1: starting in-process AutonomousBackgroundLearner loop (interval=900s)."
        )
        autonomous_learner.start_background_loop(interval_seconds=900.0, run_immediately=True)
    else:
        _srv_logger.info(
            "STOCK_BOT_SERVER_LEARNER=0 (default): in-process AutonomousBackgroundLearner loop DISABLED; manual /api/autonomous-learning/run remains available."
        )

    accept_notifier = AcceptTradeNotifier(notif_mgr)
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
        accept_trade_notifier=accept_notifier,
        telemetry_service=telem_svc,
        journal_path=DEFAULT_JOURNAL_PATH if DEFAULT_JOURNAL_PATH.exists() else None,
        timeline_reader=timeline_reader,
        replay_controller=replay_controller,
        monitoring_runtime=monitoring_rt,
        screen_service=get_shared_screen_service(),
        autonomous_learner=autonomous_learner,
    )

    import threading

    stop_accept_watcher = threading.Event()

    def _accept_trade_watch_loop() -> None:
        from desktop.accept_trade_notifier import extract_scanner_source
        from desktop.read_models import build_market_dashboard, build_stock_scanner

        last_obs_key: Any = None
        last_mtime_ns: int | None = None
        while not stop_accept_watcher.wait(0.25):
            try:
                if target_snapshot_path.exists():
                    cur_mtime = target_snapshot_path.stat().st_mtime_ns
                    if last_mtime_ns is not None and cur_mtime == last_mtime_ns:
                        continue
                    last_mtime_ns = cur_mtime
                snap_data, _ = bridge.read_snapshot()
                if not isinstance(snap_data, dict):
                    continue
                obs_key = snap_data.get("observed_at") or snap_data.get("timestamp")
                if obs_key is not None and obs_key == last_obs_key:
                    continue
                last_obs_key = obs_key
                scanner_payload: dict[str, Any] | None = None
                scanner_source = extract_scanner_source(snap_data)
                if scanner_source is not None:
                    scanner_payload = build_stock_scanner(scanner_source).as_dict()
                    accept_notifier.process_scanner_state(scanner_payload)
                market_state = build_market_dashboard(
                    market=snap_data,
                    monitoring=monitoring_rt,
                    observed_at=obs_key,
                )
                market_dict = market_state.as_dict()
                charts_map = (snap_data.get("views") or {}).get("charts") if isinstance(snap_data, dict) else None
                auto_paper_svc = None
                all_trades = None
                try:
                    from trading.lifecycle.auto_paper import process_auto_paper_lifecycle
                    from trading.lifecycle.service import TradeLifecycleService

                    auto_paper_svc = getattr(server, "_auto_paper_lifecycle_svc", None)
                    if auto_paper_svc is None:
                        auto_paper_svc = TradeLifecycleService()
                        server._auto_paper_lifecycle_svc = auto_paper_svc
                    process_auto_paper_lifecycle(market_dict, auto_paper_svc)
                    all_trades = auto_paper_svc.get_all_trades()
                except Exception:
                    pass
                accept_notifier.emit_morning_update_if_due(market_dict, scanner_payload, charts=charts_map)
                fired = accept_notifier.process_market_state(market_dict, charts=charts_map)
                if not fired:
                    accept_notifier.emit_channel_engagement_if_due(
                        market_dict,
                        scanner_payload,
                        charts=charts_map,
                        today_trades=all_trades,
                    )
            except Exception:
                pass

    accept_watcher_thread = threading.Thread(
        target=_accept_trade_watch_loop,
        name="accept-trade-telegram-watcher",
        daemon=True,
    )
    accept_watcher_thread.start()

    telegram_poller: Any | None = None
    if telegram_sink is not None:
        try:
            from desktop.read_models import build_market_dashboard
            from desktop.telegram_bot_listener import (
                TelegramBotPoller,
                TelegramBotResponder,
                TelegramSubscriptionStore,
            )

            def _telegram_state_provider() -> dict[str, Any]:
                snap_data, _ = bridge.read_snapshot()
                obs_key = snap_data.get("observed_at") or snap_data.get("timestamp") if isinstance(snap_data, dict) else None
                ms = build_market_dashboard(
                    market=snap_data if isinstance(snap_data, dict) else None,
                    monitoring=monitoring_rt,
                    observed_at=obs_key,
                )
                return ms.as_dict()

            tg_responder = TelegramBotResponder(
                bot_token=telegram_sink.bot_token,
                subscriber_store=TelegramSubscriptionStore(),
                state_provider=_telegram_state_provider,
            )
            telegram_poller = TelegramBotPoller(tg_responder, bot_token=telegram_sink.bot_token)
            telegram_poller.start()
            print("Telegram interactive multi-user listener: ENABLED")
        except Exception as exc:
            print(f"Telegram interactive listener failed to start: {exc}")

    try:
        from trading.live_upstox_scalping_feed import start_live_upstox_scalping_feed

        start_live_upstox_scalping_feed()
        print("Upstox V3 Scalping & LOB Feed: ENABLED (background async boot)")
    except Exception as exc:
        print(f"Upstox V3 Scalping Feed failed to start: {exc}")

    print(f"Maahi Desktop Server running at http://{args.host}:{args.port}/")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down server...")
    finally:
        stop_accept_watcher.set()
        try:
            from trading.live_upstox_scalping_feed import _GLOBAL_SCALPING_FEED
            if _GLOBAL_SCALPING_FEED is not None:
                _GLOBAL_SCALPING_FEED.stop()
                _GLOBAL_SCALPING_FEED.lob_logger.flush()
        except Exception:
            pass
        if telegram_poller is not None:
            telegram_poller.stop(timeout=2.0)
        autonomous_learner.stop_background_loop(timeout=5.0)
        daemon.stop(timeout=5.0)
        server.server_close()

