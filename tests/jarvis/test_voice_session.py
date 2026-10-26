"""Comprehensive unit and integration tests for Module A04: Text-to-Speech & Voice Session Manager.

Verifies:
1. TTSConfig validation and engine adapters (MockTTSEngine, PiperTTSEngine, TTSService).
2. VoiceSessionState finite state machine transitions and invalid transition rejection.
3. Duplicate concurrent session prevention (DuplicateSessionError).
4. End-to-end orchestration: Audio capture -> STT -> WAITING_CONFIRMATION -> User Confirmation -> Orchestrator -> TTS.
5. Strict safety invariant: Human review and explicit confirmation before turn execution; no direct execution of raw speech.
6. Speech playback interruption and session cancellation.
7. Missing dependency and audio device failure diagnostics.
8. Desktop HTTP server endpoints for voice session management and TTS synthesis.
9. HTML template session controls and interruption button.
"""

from __future__ import annotations

import base64
from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
import time
from urllib.request import Request, urlopen
from urllib.error import HTTPError
import pytest

from desktop.application import UnifiedDesktopApplication
from desktop.server import create_desktop_server
from jarvis.core.adapters import register_standard_tools
from jarvis.core.audit import AuditLog
from jarvis.core.orchestrator import JarvisOrchestrator
from jarvis.core.permissions import AutonomyLevel, PermissionManager
from jarvis.core.tools import ToolRegistry
from jarvis.tasks.journal import TaskJournal
from jarvis.tasks.service import TaskService
from jarvis.voice.audio_capture import PushToTalkRecorder, create_wav_header
from jarvis.voice.session_manager import (
    ConfirmationRequiredError,
    DuplicateSessionError,
    InvalidStateTransitionError,
    VALID_TRANSITIONS,
    VoiceSessionConfig,
    VoiceSessionManager,
    VoiceSessionState,
)
from jarvis.voice.stt import MockSTTEngine, STTService, STTStatus, WhisperConfig
from jarvis.voice.tts import (
    MockTTSEngine,
    PiperTTSEngine,
    TTSConfig,
    TTSConfigurationError,
    TTSModelLoadError,
    TTSService,
    TTSStatus,
)


@pytest.fixture
def sample_wav_bytes() -> bytes:
    """Generate 1 second of silent 16kHz 16-bit mono PCM audio in a valid WAV container."""
    sample_rate = 16000
    channels = 1
    sample_width = 2
    n_samples = sample_rate
    raw_pcm = b"\x00" * (n_samples * channels * sample_width)
    return create_wav_header(raw_pcm, sample_rate, channels, sample_width)


@pytest.fixture
def orchestrator_bundle():
    audit = AuditLog(":memory:")
    pm = PermissionManager(autonomy_level=AutonomyLevel.ASSISTED, audit_log=audit)
    registry = ToolRegistry(permission_manager=pm, audit_log=audit)
    register_standard_tools(registry)

    journal = TaskJournal(":memory:")
    task_svc = TaskService(journal)

    orchestrator = JarvisOrchestrator(
        tool_registry=registry,
        permission_manager=pm,
        audit_log=audit,
        task_service=task_svc,
    )
    return orchestrator, registry, pm, audit, task_svc


@pytest.fixture
def mock_voice_session(orchestrator_bundle):
    orchestrator, _, _, _, _ = orchestrator_bundle
    stt_engine = MockSTTEngine(default_transcript="check market status for INFY 15m")
    stt_svc = STTService(engine=stt_engine)
    tts_engine = MockTTSEngine()
    tts_svc = TTSService(engine=tts_engine)

    manager = VoiceSessionManager(
        stt_service=stt_svc,
        tts_service=tts_svc,
        orchestrator=orchestrator,
        config=VoiceSessionConfig(require_manual_confirmation=True, auto_speak_response=True),
    )
    return manager, stt_svc, tts_svc, orchestrator


# ============================================================================
# 1. TTS Configuration & Engine Adapter Tests
# ============================================================================


class TestTTSConfigAndEngines:
    def test_tts_config_defaults(self) -> None:
        cfg = TTSConfig()
        assert cfg.engine_type == "piper"
        assert cfg.device == "cpu"
        assert cfg.sample_rate == 22050
        assert cfg.speed == 1.0
        assert cfg.local_files_only is True

    def test_tts_config_invalid_engine_type(self) -> None:
        with pytest.raises(TTSConfigurationError, match="Unsupported engine_type"):
            TTSConfig(engine_type="cloud_azure_tts")

    def test_tts_config_boundary_validation(self) -> None:
        with pytest.raises(TTSConfigurationError, match="speed"):
            TTSConfig(speed=0.0)
        with pytest.raises(TTSConfigurationError, match="volume"):
            TTSConfig(volume=-1.0)
        with pytest.raises(TTSConfigurationError, match="sample_rate"):
            TTSConfig(sample_rate=12345)

    def test_mock_tts_engine_synthesizes_valid_wav(self) -> None:
        engine = MockTTSEngine(sample_rate=22050)
        res = engine.synthesize("Reliance is trading at 2850 rupees with bullish momentum.")

        assert res.status == TTSStatus.SUCCESS
        assert len(res.audio_bytes) > 44  # Valid WAV header + PCM samples
        assert res.duration_seconds > 0.0
        assert res.sample_rate == 22050
        assert res.error is None
        assert engine.is_loaded is True

    def test_mock_tts_engine_rejects_empty_text(self) -> None:
        engine = MockTTSEngine()
        res = engine.synthesize("   \n\t ")
        assert res.status == TTSStatus.EMPTY_TEXT
        assert res.audio_bytes == b""
        assert "empty" in (res.error or "").lower()

    def test_mock_tts_engine_simulated_error(self) -> None:
        engine = MockTTSEngine(simulate_error="Audio buffer output underrun")
        res = engine.synthesize("test error text")
        assert res.status == TTSStatus.SYNTHESIS_FAILED
        assert res.error == "Audio buffer output underrun"

    def test_piper_engine_lazy_loading_and_diagnostics(self) -> None:
        # Configured without model_path raises clear diagnostic error
        piper_eng = PiperTTSEngine(TTSConfig(engine_type="piper", model_path=None))
        assert piper_eng.is_loaded is False

        with pytest.raises(TTSModelLoadError, match="model_path is not configured"):
            piper_eng.load_model()

    def test_tts_service_speak_and_stop(self) -> None:
        mock_engine = MockTTSEngine()
        svc = TTSService(engine=mock_engine)
        assert svc.is_speaking is False

        res = svc.speak("Jarvis ready for voice operations.", blocking=False)
        assert res.status == TTSStatus.SUCCESS
        assert svc.is_speaking is True

        svc.stop()
        assert svc.is_speaking is False


# ============================================================================
# 2. Voice Session State Machine & Invariant Tests
# ============================================================================


class TestVoiceSessionStateMachine:
    def test_initial_state_is_idle(self, mock_voice_session) -> None:
        manager, _, _, _ = mock_voice_session
        assert manager.state == VoiceSessionState.IDLE

    def test_valid_transitions_from_idle(self, mock_voice_session) -> None:
        manager, _, _, _ = mock_voice_session
        manager.start_listening()
        assert manager.state == VoiceSessionState.LISTENING

    def test_invalid_transition_fails_closed(self, mock_voice_session) -> None:
        manager, _, _, _ = mock_voice_session
        # Cannot confirm turn while in IDLE state without transcript
        with pytest.raises(InvalidStateTransitionError, match="Illegal state transition|Cannot confirm"):
            manager.confirm_and_execute_turn("some text")

    def test_duplicate_session_start_rejected(self, mock_voice_session) -> None:
        manager, _, _, _ = mock_voice_session
        manager.start_listening()
        assert manager.state == VoiceSessionState.LISTENING

        # Starting a new session while active session is running must fail
        with pytest.raises(DuplicateSessionError, match="Cannot start a new session while current session"):
            manager.start_session("new_session_id")

    def test_session_cancellation_resets_to_idle(self, mock_voice_session) -> None:
        manager, _, _, _ = mock_voice_session
        manager.start_listening()
        assert manager.state == VoiceSessionState.LISTENING

        manager.cancel()
        assert manager.state == VoiceSessionState.IDLE
        assert manager._transcript is None

    def test_session_shutdown_terminal_state(self, mock_voice_session) -> None:
        manager, _, _, _ = mock_voice_session
        manager.shutdown()
        assert manager.state == VoiceSessionState.SHUTDOWN

        with pytest.raises(InvalidStateTransitionError):
            manager.start_listening()


# ============================================================================
# 3. End-to-End Voice Orchestration Tests
# ============================================================================


class TestVoiceSessionOrchestrationFlow:
    def test_full_stt_confirmation_orchestrator_tts_flow(
        self, mock_voice_session, sample_wav_bytes
    ) -> None:
        manager, stt_svc, tts_svc, orchestrator = mock_voice_session

        # 1. Start listening
        manager.start_session("sess_e2e_1")
        manager.start_listening()
        assert manager.state == VoiceSessionState.LISTENING

        # 2. Feed audio chunk (1 second)
        manager.feed_audio(sample_wav_bytes[44:])

        # 3. Stop listening and transcribe
        stt_res = manager.stop_listening_and_transcribe()
        assert stt_res.status == STTStatus.SUCCESS
        assert stt_res.text == "check market status for INFY 15m"

        # 4. Critical invariant: Enters WAITING_CONFIRMATION, NOT executed yet!
        assert manager.state == VoiceSessionState.WAITING_CONFIRMATION
        assert manager._transcript == "check market status for INFY 15m"
        assert manager._assistant_response is None

        # 5. Operator reviews preview and authorizes turn submission
        turn_res = manager.confirm_and_execute_turn()
        assert turn_res["status"] == "SUCCESS"
        assert "INFY" in turn_res["response_text"]

        # 6. Assistant response synthesized via TTS
        assert manager.state in (VoiceSessionState.SPEAKING, VoiceSessionState.IDLE)
        assert manager._assistant_response is not None

    def test_operator_can_edit_transcribed_text_before_confirmation(
        self, mock_voice_session, sample_wav_bytes
    ) -> None:
        manager, _, _, _ = mock_voice_session
        manager.start_session("sess_e2e_2")
        manager.start_listening()
        manager.feed_audio(sample_wav_bytes[44:])
        manager.stop_listening_and_transcribe()

        assert manager.state == VoiceSessionState.WAITING_CONFIRMATION

        # User edits text before confirming (e.g. corrected ticker)
        edited = "what is the market status for RELIANCE 15m"
        turn_res = manager.confirm_and_execute_turn(confirmed_text=edited)

        assert turn_res["status"] == "SUCCESS"
        assert "RELIANCE" in turn_res["response_text"]
        assert manager._transcript == edited

    def test_interruption_stops_speaking(self, mock_voice_session) -> None:
        manager, _, tts_svc, _ = mock_voice_session
        manager.speak_text("Attention: Long market update being announced now.", blocking=False)
        assert tts_svc.is_speaking is True

        manager.interrupt()
        assert tts_svc.is_speaking is False
        assert manager.state == VoiceSessionState.IDLE


# ============================================================================
# 4. Safety & Non-Execution Invariant Tests
# ============================================================================


class TestVoiceSessionSafetyInvariants:
    def test_raw_speech_never_directly_executes_prohibited_order(
        self, mock_voice_session, sample_wav_bytes
    ) -> None:
        """Safety Invariant: Spoken commands are never automatically routed

        to execution without human review, and broker trading remains locked.
        """
        manager, stt_svc, _, orchestrator = mock_voice_session
        # Configure STT mock to recognize a prohibited broker command
        stt_svc.engine = MockSTTEngine(default_transcript="BUY 100 shares RELIANCE at market")

        manager.start_session("sess_safety_1")
        manager.start_listening()
        manager.feed_audio(sample_wav_bytes[44:])
        stt_res = manager.stop_listening_and_transcribe()

        # Transcript recognized
        assert stt_res.text == "BUY 100 shares RELIANCE at market"
        # Must wait in WAITING_CONFIRMATION; NEVER auto-submitted
        assert manager.state == VoiceSessionState.WAITING_CONFIRMATION

        # Even when manually confirmed by operator, the orchestrator's permission
        # policy rejects the prohibited broker action fail-closed!
        turn_res = manager.confirm_and_execute_turn()
        assert turn_res["status"] in ("REJECTED", "PERMISSION_DENIED")
        assert "prohibited" in turn_res["response_text"].lower() or "rejected" in turn_res["response_text"].lower()

        # Invariant: live broker order routing remains hard locked
        import os
        assert os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower() == "false"


# ============================================================================
# 5. Desktop HTTP Endpoints for Voice Session Tests
# ============================================================================


class TestDesktopVoiceSessionHttpEndpoints:
    @pytest.fixture
    def server_port(self) -> int:
        import socket
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            return s.getsockname()[1]

    @pytest.fixture
    def voice_session_server(self, server_port: int, orchestrator_bundle):
        import threading
        orchestrator, _, _, _, _ = orchestrator_bundle
        stt_engine = MockSTTEngine(default_transcript="check INFY 15m")
        stt_svc = STTService(engine=stt_engine)
        tts_engine = MockTTSEngine()
        tts_svc = TTSService(engine=tts_engine)

        vsm = VoiceSessionManager(
            stt_service=stt_svc,
            tts_service=tts_svc,
            orchestrator=orchestrator,
        )

        app = UnifiedDesktopApplication()
        server = create_desktop_server(
            host="127.0.0.1",
            port=server_port,
            desktop_app=app,
            stt_service=stt_svc,
            tts_service=tts_svc,
            voice_session_manager=vsm,
        )
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        yield f"http://127.0.0.1:{server_port}", vsm
        server.shutdown()
        server.server_close()

    def test_get_session_state_endpoint(self, voice_session_server) -> None:
        url, _ = voice_session_server
        with urlopen(f"{url}/api/voice/session/state") as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["state"] == "IDLE"
            assert "session_id" in data

    def test_post_session_start_endpoint(self, voice_session_server) -> None:
        url, _ = voice_session_server
        req = Request(
            f"{url}/api/voice/session/start",
            data=json.dumps({"session_id": "sess_test_101"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(req) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["session_id"] == "sess_test_101"
            assert data["state"] == "IDLE"

    def test_post_session_confirm_endpoint(self, voice_session_server, sample_wav_bytes) -> None:
        url, vsm = voice_session_server
        # Transition VSM to WAITING_CONFIRMATION
        vsm.start_listening()
        vsm.feed_audio(sample_wav_bytes[44:])
        vsm.stop_listening_and_transcribe()

        req = Request(
            f"{url}/api/voice/session/confirm",
            data=json.dumps({"text": "check INFY 15m"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(req) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["status"] == "SUCCESS"

    def test_post_session_interrupt_endpoint(self, voice_session_server) -> None:
        url, _ = voice_session_server
        req = Request(f"{url}/api/voice/session/interrupt", data=b"", method="POST")
        with urlopen(req) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["status"] == "INTERRUPTED"

    def test_post_session_cancel_endpoint(self, voice_session_server) -> None:
        url, _ = voice_session_server
        req = Request(f"{url}/api/voice/session/cancel", data=b"", method="POST")
        with urlopen(req) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["status"] == "CANCELLED"

    def test_post_tts_speak_endpoint(self, voice_session_server) -> None:
        url, _ = voice_session_server
        req = Request(
            f"{url}/api/voice/tts/speak",
            data=json.dumps({"text": "System alert: Breakout detected on NIFTY."}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(req) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["status"] == "SUCCESS"
            assert data["audio_size_bytes"] > 44
            assert data["duration_seconds"] > 0.0


# ============================================================================
# 6. Desktop HTML Voice Interruption & Safety UI Tests
# ============================================================================


class TestDesktopHtmlVoiceSessionUI:
    def test_html_contains_session_controls_and_interruption(self) -> None:
        html_path = Path(__file__).resolve().parents[2] / "desktop" / "index.html"
        assert html_path.exists()
        content = html_path.read_text(encoding="utf-8")

        # Voice session controls
        assert 'id="voice-record-btn"' in content
        assert 'id="voice-interrupt-btn"' in content
        assert "voiceInterrupt()" in content
        assert 'title="Interrupt &amp; Stop Assistant Speech"' in content or 'title="Interrupt & Stop Assistant Speech"' in content

        # Transcription preview instructions
        assert "Please review above and click Send" in content

        # Strict Live Broker Lock
        assert "LIVE BROKER: LOCKED" in content
