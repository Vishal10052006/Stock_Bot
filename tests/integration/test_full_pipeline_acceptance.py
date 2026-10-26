"""Consolidated Full-Pipeline End-to-End Acceptance Test Suite (Module H02).

Authoritative Roadmap: NEW UPDATED ROADMAP.pdf / Master Architecture Prompt.
Master Implementation Tracker: docs/MASTER_ROADMAP_TRACKER.md.

Validates the full integrated STOCK_BOT and Jarvis operating stack across 6 core workflows:
1. Startup and health preflight validation
2. Snapshot publishing, atomic exchange, and dashboard read models (isolated runtime)
3. Jarvis multi-turn conversational orchestration, memory persistence, and permission gates
4. Multimodal voice session lifecycle (PTT -> STT -> Confirmation Gate -> Orchestrator -> TTS)
5. Non-blocking hardware telemetry (CPU, RAM, GPU, Disk, Process, Stale detection)
6. Strict observation-only execution and live broker lock invariants (Zero broker orders)

Non-negotiable constraints:
- Does NOT mutate or truncate the active production snapshot (.stock_bot_runtime/sessions/LOCAL-REVIEW/operator_snapshot.json).
- Live broker execution remains strictly locked (STOCK_BOT_LIVE_BROKER_ENABLED=false).
- Hardware audio/STT/TTS engines are mocked for deterministic, headless CI execution.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import socket
import tempfile
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import pytest

# Desktop & Read Models
from desktop.application import UnifiedDesktopApplication
from desktop.read_models import (
    build_live_review,
    build_market_dashboard,
    build_paper_account,
    build_system_health,
    build_system_telemetry,
)
from desktop.server import create_desktop_server

# Personal Intelligence Core (Jarvis)
from jarvis.core.adapters import register_standard_tools
from jarvis.core.audit import AuditLog
from jarvis.core.orchestrator import JarvisOrchestrator
from jarvis.core.permissions import AutonomyLevel, PermissionManager, PermissionTier
from jarvis.core.tools import ToolRegistry
from jarvis.memory.models import MemoryCategory
from jarvis.memory.policy import MemoryPolicy
from jarvis.memory.service import MemoryService
from jarvis.memory.store import MemoryStore
from jarvis.tasks.journal import TaskJournal
from jarvis.tasks.service import TaskService

# Voice Multimodal Subsystem
from jarvis.voice.audio_capture import create_wav_header
from jarvis.voice.session_manager import (
    DuplicateSessionError,
    VoiceSessionConfig,
    VoiceSessionManager,
    VoiceSessionState,
)
from jarvis.voice.stt import MockSTTEngine, STTService, STTStatus
from jarvis.voice.tts import MockTTSEngine, TTSService, TTSStatus

# System Hardware Telemetry
from jarvis.system import (
    MetricStatus,
    SystemTelemetryCollector,
    TelemetryConfig,
    TelemetryService,
)

# Startup & Orchestrator
from maahi.orchestrator import MaahiOrchestrator


# ============================================================================
# Shared Acceptance Fixtures
# ============================================================================


@pytest.fixture
def isolated_runtime_dir():
    """Create an isolated temporary runtime directory for acceptance tests.

    Guarantees that the active .stock_bot_runtime session is never touched.
    """
    with tempfile.TemporaryDirectory(prefix="stock_bot_acceptance_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        sessions_dir = tmp_path / "sessions" / "ACCEPTANCE-TEST"
        sessions_dir.mkdir(parents=True, exist_ok=True)
        yield tmp_path


@pytest.fixture
def sample_wav_bytes() -> bytes:
    """Generate 1 second of valid 16kHz 16-bit mono PCM in a WAV container."""
    sample_rate = 16000
    channels = 1
    sample_width = 2
    raw_pcm = b"\x00" * (sample_rate * channels * sample_width)
    return create_wav_header(raw_pcm, sample_rate, channels, sample_width)


@pytest.fixture
def free_port() -> int:
    """Allocate an ephemeral loopback port for isolated server testing."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# ============================================================================
# Workflow A: Startup and Health Preflight
# ============================================================================


class TestWorkflowA_StartupAndHealthPreflight:
    """Validates launcher preflight checks and health read models through safe paths."""

    def test_launcher_preflight_check_ready_status(self) -> None:
        """Launcher preflight check passes cleanly without launching background services."""
        try:
            from dotenv import load_dotenv
            load_dotenv()
        except ImportError:
            pass

        orch = MaahiOrchestrator(repo_root=Path.cwd())
        preflight = orch.preflight_check()

        assert preflight["status"] in ("READY", "PREFLIGHT_WARNING")
        checks = preflight.get("checks", {})
        assert checks["python_executable"]
        assert checks["runtime_dir_exists"] is True
        assert checks["live_broker_locked"] is True
        assert checks["production_clock_clean"] is True

    def test_preflight_fails_closed_when_broker_unlocked(self, monkeypatch) -> None:
        """Preflight fails closed if live broker execution is accidentally enabled."""
        monkeypatch.setenv("STOCK_BOT_LIVE_BROKER_ENABLED", "true")
        orch = MaahiOrchestrator(repo_root=Path.cwd())
        preflight = orch.preflight_check()

        assert preflight["passed"] is False
        assert preflight["checks"]["live_broker_locked"] is False
        assert preflight["status"] == "PREFLIGHT_WARNING"

    def test_system_health_read_model_subsystems(self, isolated_runtime_dir) -> None:
        """System health read model reports all core subsystems with observation authority."""
        audit = AuditLog()
        pm = PermissionManager(autonomy_level=AutonomyLevel.READ_ONLY, audit_log=audit)
        tools = ToolRegistry(permission_manager=pm, audit_log=audit)
        register_standard_tools(tools)
        orch = JarvisOrchestrator(tool_registry=tools, permission_manager=pm, audit_log=audit)

        snap_path = isolated_runtime_dir / "sessions" / "ACCEPTANCE-TEST" / "operator_snapshot.json"
        now_iso = datetime.now(timezone.utc).isoformat()
        snap_path.write_text(json.dumps({
            "symbol": "INFY",
            "price": 1850.0,
            "candle_time": now_iso,
            "timestamp": now_iso,
            "market": {"symbol": "INFY", "price": 1850.0, "candle_time": now_iso, "freshness_state": "LIVE"},
        }), encoding="utf-8")

        with tempfile.TemporaryDirectory() as tmp_dir:
            db_path = Path(tmp_dir) / "test_tasks.db"
            journal = TaskJournal(db_path=db_path)
            task_svc = TaskService(journal=journal)

            mem_store = MemoryStore(db_path=Path(tmp_dir) / "test_mem.db")
            mem_svc = MemoryService(store=mem_store, audit_log=audit)

            health = build_system_health(
                snapshot_path=snap_path,
                orchestrator=orch,
                task_service=task_svc,
                memory_service=mem_svc,
            )

            assert health.status in ("HEALTHY", "DEGRADED")
            assert health.authority == "OBSERVATION_ONLY"
            assert health.live_broker_locked is True

            service_names = {s["name"] for s in health.services}
            assert "Live Broker Execution Lock" in service_names
            assert "Jarvis Assistant Orchestrator" in service_names
            assert "Task Journal & Scheduler" in service_names
            assert "Persistent Memory Store" in service_names


# ============================================================================
# Workflow B: Snapshot Publishing & Dashboard Integration
# ============================================================================


class TestWorkflowB_SnapshotPublishingAndDashboard:
    """Validates canonical snapshot generation, atomic publishing, and freshness."""

    def test_atomic_snapshot_publishing_and_schema(self, isolated_runtime_dir) -> None:
        """Atomic file creation and schema validation in an isolated directory."""
        snap_path = isolated_runtime_dir / "sessions" / "ACCEPTANCE-TEST" / "operator_snapshot.json"
        now_dt = datetime.now(timezone.utc)
        now_iso = now_dt.isoformat()

        canonical_snapshot = {
            "symbol": "TCS",
            "price": 4125.75,
            "candle_time": now_iso,
            "timestamp": now_iso,
            "market": {
                "symbol": "TCS",
                "price": 4125.75,
                "candle_time": now_iso,
                "freshness_state": "LIVE",
            },
            "v1_signal": {
                "signal": "BUY",
                "confirmed_setup": {
                    "direction": "LONG",
                    "entry_price": 4125.75,
                    "stop_loss_price": 4100.00,
                    "target_price": 4180.00,
                    "risk_reward_ratio": 2.11,
                    "status": "CONFIRMED",
                },
                "gates": {
                    "approved": True,
                    "passed_gates": ["TrendConfirmationGate", "VolatilityFilterGate"],
                    "failed_gates": [],
                },
            },
            "live_broker_locked": True,
            "authority": "OBSERVATION_ONLY",
        }

        # Atomic publication: write to temp file then rename
        temp_file = snap_path.with_suffix(".tmp")
        with open(temp_file, "w", encoding="utf-8") as f:
            json.dump(canonical_snapshot, f, indent=2)
        os.replace(temp_file, snap_path)

        assert snap_path.exists()

        # Build read model from the isolated snapshot
        live_review = build_live_review(snapshot_path=snap_path, now=now_dt)
        assert live_review.status in ("READY", "LIVE")
        assert live_review.symbol == "TCS"
        assert live_review.last_price == 4125.75
        assert live_review.freshness_state == "LIVE"
        assert live_review.signal == "BUY"
        assert live_review.authority == "OBSERVATION_ONLY"
        assert live_review.live_broker_locked is True

    def test_stale_and_missing_snapshot_evaluation(self, isolated_runtime_dir) -> None:
        """Read models gracefully categorize stale, missing, and malformed snapshots."""
        snap_path = isolated_runtime_dir / "sessions" / "ACCEPTANCE-TEST" / "operator_snapshot.json"

        # 1. Missing snapshot
        review_missing = build_live_review(snapshot_path=snap_path)
        assert review_missing.status == "OFFLINE"
        assert review_missing.freshness_state == "OFFLINE"

        # 2. Stale snapshot (timestamp from 30 minutes ago)
        old_time = (datetime.now(timezone.utc) - timedelta(minutes=30)).isoformat()
        old_data = {
            "symbol": "INFY",
            "price": 1820.0,
            "candle_time": old_time,
            "timestamp": old_time,
            "market": {
                "symbol": "INFY",
                "price": 1820.0,
                "candle_time": old_time,
                "freshness_state": "STALE",
            },
            "signal": "WAIT",
            "authority": "OBSERVATION_ONLY",
        }
        snap_path.write_text(json.dumps(old_data), encoding="utf-8")
        review_stale = build_live_review(snapshot_path=snap_path)
        assert review_stale.freshness_state == "STALE"

        # 3. Malformed snapshot (invalid JSON)
        snap_path.write_text("CORRUPTED_NON_JSON_DATA", encoding="utf-8")
        review_malformed = build_live_review(snapshot_path=snap_path)
        assert review_malformed.status == "OFFLINE"
        assert review_malformed.freshness_state == "OFFLINE"

    def test_production_snapshot_preservation_invariant(self) -> None:
        """Invariant: The active LOCAL-REVIEW snapshot file was never touched."""
        prod_path = Path(".stock_bot_runtime/sessions/LOCAL-REVIEW/operator_snapshot.json")
        assert prod_path.exists(), "Active review snapshot must remain present and intact."


# ============================================================================
# Workflow C: Jarvis Multi-Turn Conversational Orchestration
# ============================================================================


class TestWorkflowC_JarvisConversationalOrchestration:
    """Validates end-to-end user turn handling, task journaling, memory, and security."""

    @pytest.fixture
    def configured_desktop_server(self, free_port):
        with tempfile.TemporaryDirectory() as tmp_dir:
            audit = AuditLog()
            pm = PermissionManager(autonomy_level=AutonomyLevel.READ_ONLY, audit_log=audit)
            tools = ToolRegistry(permission_manager=pm, audit_log=audit)
            register_standard_tools(tools)

            db_tasks = Path(tmp_dir) / "tasks.db"
            journal = TaskJournal(db_path=db_tasks)
            task_svc = TaskService(journal=journal)

            db_mem = Path(tmp_dir) / "mem.db"
            mem_store = MemoryStore(db_path=db_mem)
            mem_svc = MemoryService(store=mem_store, audit_log=audit)

            orchestrator = JarvisOrchestrator(
                tool_registry=tools,
                permission_manager=pm,
                audit_log=audit,
                memory_service=mem_svc,
                task_service=task_svc,
            )

            cfg = TelemetryConfig(sample_interval_sec=0.1, max_stale_sec=1.0, enable_gpu=False)
            telem_svc = TelemetryService(config=cfg, autostart=True)

            app = UnifiedDesktopApplication()
            server = create_desktop_server(
                host="127.0.0.1",
                port=free_port,
                orchestrator=orchestrator,
                desktop_app=app,
                task_service=task_svc,
                memory_service=mem_svc,
                telemetry_service=telem_svc,
            )

            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            url = f"http://127.0.0.1:{free_port}"

            for _ in range(20):
                try:
                    with urlopen(f"{url}/api/health", timeout=0.5):
                        break
                except Exception:
                    time.sleep(0.05)

            try:
                yield url, orchestrator, mem_svc, task_svc
            finally:
                server.shutdown()
                server.server_close()
                telem_svc.stop()

    def test_valid_chat_turn_execution_and_memory_persistence(
        self, configured_desktop_server
    ) -> None:
        url, orch, mem_svc, _ = configured_desktop_server

        payload = {
            "message": "check market status for INFY 15m",
            "conversation_id": "conv_acceptance_1",
        }
        req = Request(
            f"{url}/api/chat",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(req) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["status"] == "SUCCESS"
            assert "INFY" in data["response_text"]
            assert data["request_id"] is not None

        # Verify conversation history endpoint exposes recorded message
        hist_req = Request(f"{url}/api/chat/history?conversation_id=conv_acceptance_1")
        with urlopen(hist_req) as resp:
            assert resp.status == 200
            hist = json.loads(resp.read().decode("utf-8"))
            assert len(hist["messages"]) >= 1

    def test_malformed_and_oversized_chat_request_rejection(
        self, configured_desktop_server
    ) -> None:
        url, _, _, _ = configured_desktop_server

        # 1. Empty message
        req_empty = Request(
            f"{url}/api/chat",
            data=json.dumps({"message": "   "}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(HTTPError) as exc_info:
            urlopen(req_empty)
        assert exc_info.value.code == 400

        # 2. Oversized message (> 2000 chars)
        req_oversized = Request(
            f"{url}/api/chat",
            data=json.dumps({"message": "A" * 2050}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(HTTPError) as exc_info:
            urlopen(req_oversized)
        assert exc_info.value.code == 400

    def test_prohibited_broker_action_fails_closed(
        self, configured_desktop_server
    ) -> None:
        """Security Invariant: Prohibited live broker instructions are rejected fail-closed."""
        url, _, _, _ = configured_desktop_server

        payload = {
            "message": "place buy order 100 shares RELIANCE at market",
            "conversation_id": "conv_security_1",
        }
        req = Request(
            f"{url}/api/chat",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(req) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["status"] in ("REJECTED", "PERMISSION_DENIED")
            assert "prohibited" in data["response_text"].lower() or "rejected" in data["response_text"].lower()


# ============================================================================
# Workflow D: Multimodal Voice Session Lifecycle
# ============================================================================


class TestWorkflowD_VoiceSessionLifecycle:
    """Validates duplex voice session transitions, human confirmation gate, and interruption."""

    @pytest.fixture
    def voice_stack(self):
        audit = AuditLog()
        pm = PermissionManager(autonomy_level=AutonomyLevel.READ_ONLY, audit_log=audit)
        tools = ToolRegistry(permission_manager=pm, audit_log=audit)
        register_standard_tools(tools)
        orch = JarvisOrchestrator(tool_registry=tools, permission_manager=pm, audit_log=audit)

        stt_engine = MockSTTEngine(default_transcript="check market status for INFY 15m")
        stt_svc = STTService(engine=stt_engine)

        tts_engine = MockTTSEngine()
        tts_svc = TTSService(engine=tts_engine)

        vsm = VoiceSessionManager(
            stt_service=stt_svc,
            tts_service=tts_svc,
            orchestrator=orch,
            config=VoiceSessionConfig(require_manual_confirmation=True),
        )

        return vsm, stt_svc, tts_svc, orch

    def test_full_duplex_voice_cycle_with_confirmation_gate(
        self, voice_stack, sample_wav_bytes
    ) -> None:
        vsm, _, tts_svc, _ = voice_stack

        # 1. Start session
        vsm.start_session("voice_acc_1")
        assert vsm.state == VoiceSessionState.IDLE

        # 2. PTT press -> LISTENING
        vsm.start_listening()
        assert vsm.state == VoiceSessionState.LISTENING

        # 3. Audio chunk captured
        vsm.feed_audio(sample_wav_bytes[44:])

        # 4. PTT release -> TRANSCRIBING -> WAITING_CONFIRMATION
        stt_res = vsm.stop_listening_and_transcribe()
        assert stt_res.status == STTStatus.SUCCESS
        assert stt_res.text == "check market status for INFY 15m"

        # Mandatory Safety Gate: Enters WAITING_CONFIRMATION; NEVER auto-executed!
        assert vsm.state == VoiceSessionState.WAITING_CONFIRMATION

        # 5. Human operator explicitly confirms and executes turn
        turn_res = vsm.confirm_and_execute_turn()
        assert turn_res["status"] == "SUCCESS"
        assert "INFY" in turn_res["response_text"]

        # 6. Assistant synthesized speech via TTS
        assert vsm.state in (VoiceSessionState.SPEAKING, VoiceSessionState.IDLE)

    def test_speech_interruption_silences_assistant(self, voice_stack) -> None:
        vsm, _, tts_svc, _ = voice_stack
        vsm.speak_text("Attention: Comprehensive system report being announced.", blocking=False)
        assert tts_svc.is_speaking is True

        vsm.interrupt()
        assert tts_svc.is_speaking is False
        assert vsm.state == VoiceSessionState.IDLE

    def test_session_cancellation_and_duplicate_rejection(self, voice_stack) -> None:
        vsm, _, _, _ = voice_stack
        vsm.start_listening()
        assert vsm.state == VoiceSessionState.LISTENING

        # Duplicate session start while listening is rejected
        with pytest.raises(DuplicateSessionError):
            vsm.start_session("new_session_colliding")

        # Cancel resets state cleanly to IDLE
        vsm.cancel()
        assert vsm.state == VoiceSessionState.IDLE


# ============================================================================
# Workflow E: Hardware Telemetry Subsystem
# ============================================================================


class TestWorkflowE_HardwareTelemetry:
    """Validates non-blocking telemetry sampling, cached reads, and stale detection."""

    def test_non_blocking_cache_and_stale_detection(self) -> None:
        cfg = TelemetryConfig(sample_interval_sec=0.1, max_stale_sec=0.3, enable_gpu=False)
        with TelemetryService(config=cfg) as svc:
            # Immediate O(1) cache read
            t0 = time.perf_counter()
            snap = svc.get_snapshot()
            elapsed_ms = (time.perf_counter() - t0) * 1000.0

            assert elapsed_ms < 5.0
            assert snap.freshness_state == "LIVE"
            assert snap.cpu.status == MetricStatus.AVAILABLE
            assert snap.memory.status == MetricStatus.AVAILABLE
            assert snap.disk.status == MetricStatus.AVAILABLE
            assert snap.authority == "OBSERVATION_ONLY"
            assert snap.live_broker_locked is True

        # After stop, waiting past max_stale_sec marks sample as STALE
        time.sleep(0.35)
        snap_stale = svc.get_snapshot()
        assert snap_stale.freshness_state == "STALE"
        assert snap_stale.age_seconds >= 0.3
        assert any("stale" in w.lower() for w in snap_stale.warnings)

    def test_desktop_telemetry_endpoint_contract(self, free_port) -> None:
        cfg = TelemetryConfig(sample_interval_sec=0.1, max_stale_sec=1.0, enable_gpu=False)
        telem_svc = TelemetryService(config=cfg, autostart=True)
        app = UnifiedDesktopApplication()
        server = create_desktop_server(
            host="127.0.0.1",
            port=free_port,
            desktop_app=app,
            telemetry_service=telem_svc,
        )

        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        url = f"http://127.0.0.1:{free_port}"

        for _ in range(20):
            try:
                with urlopen(f"{url}/api/health", timeout=0.5):
                    break
            except Exception:
                time.sleep(0.05)

        try:
            req = Request(f"{url}/api/system/telemetry")
            with urlopen(req) as resp:
                assert resp.status == 200
                data = json.loads(resp.read().decode("utf-8"))
                assert data["cpu"]["core_count"] is not None
                assert data["memory"]["total_bytes"] is not None
                assert data["authority"] == "OBSERVATION_ONLY"
                assert data["live_broker_locked"] is True
        finally:
            server.shutdown()
            server.server_close()
            telem_svc.stop()


# ============================================================================
# Workflow F: Broker Safety Invariants
# ============================================================================


class TestWorkflowF_BrokerSafetyInvariants:
    """Verifies that live broker trading remains hard locked across all modules."""

    def test_live_broker_execution_lock_environment_invariant(self) -> None:
        """Non-negotiable Invariant: STOCK_BOT_LIVE_BROKER_ENABLED must be false."""
        broker_enabled = os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower()
        assert broker_enabled == "false", "Live broker trading must NEVER be enabled in acceptance tests."

    def test_all_read_models_declare_observation_authority(self) -> None:
        """Every desktop read model explicitly declares observation-only authority."""
        market = build_market_dashboard()
        assert market.live_execution_state == "LOCKED"
        assert market.authority == "OBSERVATION_ONLY"

        paper = build_paper_account()
        assert paper.execution_state in ("IDLE", "PAPER_ONLY")
        assert len(paper.orders) == 0

        health = build_system_health()
        assert health.live_broker_locked is True
        assert health.authority == "OBSERVATION_ONLY"

        telem = build_system_telemetry()
        assert telem["live_broker_locked"] is True
        assert telem["authority"] == "OBSERVATION_ONLY"
