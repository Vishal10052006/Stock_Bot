"""Comprehensive unit and integration tests for Module A03: Offline Speech-to-Text.

Verifies:
1. WhisperConfig validation and strict local-only enforcement.
2. PushToTalkRecorder lifecycle, duration limits, buffer limits, cancellation, and mic errors.
3. Audio byte inspection, WAV header generation, and validation.
4. MockSTTEngine deterministic transcription, confidence, language, empty audio, errors, and timeouts.
5. FasterWhisperEngine lazy loading and diagnostic error reporting.
6. STTService end-to-end push-to-talk to transcription integration.
7. Safety invariant: Transcription never executes commands directly; requires manual review.
8. Desktop server HTTP endpoints (/api/voice/status, /api/voice/transcribe).
9. Desktop HTML push-to-talk UI, preview banner, and escaping.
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
from jarvis.voice.audio_capture import (
    AudioMetadata,
    AudioSizeExceededError,
    CaptureState,
    MicrophoneUnavailableError,
    PushToTalkRecorder,
    RecordingDurationExceededError,
    create_wav_header,
    validate_audio_bytes,
)
from jarvis.voice.stt import (
    FasterWhisperEngine,
    MockSTTEngine,
    STTConfigurationError,
    STTModelLoadError,
    STTService,
    STTStatus,
    TranscriptionResult,
    WhisperConfig,
)


@pytest.fixture
def sample_wav_bytes() -> bytes:
    """Generate 1 second of silent 16kHz 16-bit mono PCM audio in a valid WAV container."""
    sample_rate = 16000
    channels = 1
    sample_width = 2
    n_samples = sample_rate  # 1 second
    raw_pcm = b"\x00" * (n_samples * channels * sample_width)
    return create_wav_header(raw_pcm, sample_rate, channels, sample_width)


# ============================================================================
# 1. Configuration Validation & Offline Behavior Tests
# ============================================================================


class TestWhisperConfig:
    def test_default_config_is_cpu_friendly_and_local_only(self) -> None:
        config = WhisperConfig()
        assert config.device == "cpu"
        assert config.compute_type == "int8"
        assert config.local_files_only is True
        assert config.cpu_threads == 4
        assert config.model_size == "base"
        assert config.timeout_seconds == 30.0

    def test_invalid_model_size_raises_error(self) -> None:
        with pytest.raises(STTConfigurationError, match="Unsupported model_size"):
            WhisperConfig(model_size="ultra-huge-99b")

    def test_invalid_device_raises_error(self) -> None:
        with pytest.raises(STTConfigurationError, match="Unsupported device"):
            WhisperConfig(device="tpu")

    def test_invalid_compute_type_raises_error(self) -> None:
        with pytest.raises(STTConfigurationError, match="Unsupported compute_type"):
            WhisperConfig(compute_type="complex128")

    def test_cpu_threads_boundary_validation(self) -> None:
        with pytest.raises(STTConfigurationError, match="cpu_threads"):
            WhisperConfig(cpu_threads=0)
        with pytest.raises(STTConfigurationError, match="cpu_threads"):
            WhisperConfig(cpu_threads=128)

    def test_timeout_boundary_validation(self) -> None:
        with pytest.raises(STTConfigurationError, match="timeout_seconds"):
            WhisperConfig(timeout_seconds=0.0)
        with pytest.raises(STTConfigurationError, match="timeout_seconds"):
            WhisperConfig(timeout_seconds=500.0)


# ============================================================================
# 2. Audio Capture & Push-to-Talk Recording Tests
# ============================================================================


class TestAudioCaptureAndPushToTalk:
    def test_create_and_validate_wav_bytes(self, sample_wav_bytes: bytes) -> None:
        meta = validate_audio_bytes(sample_wav_bytes)
        assert meta.format == "WAV"
        assert meta.sample_rate == 16000
        assert meta.channels == 1
        assert meta.duration_seconds == 1.0
        assert meta.size_bytes == len(sample_wav_bytes)

    def test_validate_raw_pcm_bytes(self) -> None:
        raw_pcm = b"\x00" * 32000  # 1 second of 16kHz 16-bit mono
        meta = validate_audio_bytes(raw_pcm)
        assert meta.format == "RAW_PCM"
        assert meta.sample_rate == 16000
        assert meta.duration_seconds == 1.0

    def test_validate_empty_audio_fails_closed(self) -> None:
        with pytest.raises(ValueError, match="Audio payload cannot be empty"):
            validate_audio_bytes(b"")

    def test_validate_oversized_audio_fails_closed(self) -> None:
        large_bytes = b"\x00" * 1000
        with pytest.raises(AudioSizeExceededError, match="exceeds maximum limit"):
            validate_audio_bytes(large_bytes, max_size_bytes=500)

    def test_push_to_talk_recorder_lifecycle(self) -> None:
        recorder = PushToTalkRecorder(max_duration_seconds=5.0)
        assert recorder.state == CaptureState.IDLE
        assert not recorder.is_recording

        recorder.start()
        assert recorder.state == CaptureState.RECORDING
        assert recorder.is_recording

        # Feed 1 second chunk
        chunk = b"\x00" * 32000
        recorder.feed_chunk(chunk)
        assert recorder.elapsed_seconds() >= 0.0

        wav_bytes = recorder.stop()
        assert recorder.state == CaptureState.STOPPED
        assert not recorder.is_recording
        assert len(wav_bytes) > len(chunk)  # WAV header added

        meta = validate_audio_bytes(wav_bytes)
        assert meta.format == "WAV"
        assert meta.duration_seconds == 1.0

    def test_push_to_talk_recording_duration_limit(self) -> None:
        recorder = PushToTalkRecorder(max_duration_seconds=0.1)
        recorder.start()
        time.sleep(0.15)

        with pytest.raises(RecordingDurationExceededError, match="exceeded maximum allowed duration"):
            recorder.feed_chunk(b"\x00" * 100)

    def test_push_to_talk_recording_cancellation(self) -> None:
        recorder = PushToTalkRecorder()
        recorder.start()
        recorder.feed_chunk(b"\x00" * 1000)
        recorder.cancel()

        assert recorder.state == CaptureState.CANCELLED
        with pytest.raises(RuntimeError, match="was cancelled"):
            recorder.stop()

    def test_microphone_unavailable_error(self) -> None:
        recorder = PushToTalkRecorder(mic_available=False)
        with pytest.raises(MicrophoneUnavailableError, match="Hardware microphone is unavailable"):
            recorder.start()
        assert recorder.state == CaptureState.ERROR

    def test_concurrent_recording_start_rejected(self) -> None:
        recorder = PushToTalkRecorder()
        recorder.start()
        with pytest.raises(RuntimeError, match="already in progress"):
            recorder.start()


# ============================================================================
# 3. MockSTTEngine Deterministic Transcription Tests
# ============================================================================


class TestMockSTTEngine:
    def test_transcription_success(self, sample_wav_bytes: bytes) -> None:
        engine = MockSTTEngine(default_transcript="check reliance 5m market status")
        result = engine.transcribe(sample_wav_bytes)

        assert result.status == STTStatus.SUCCESS
        assert result.text == "check reliance 5m market status"
        assert result.confidence == 0.98
        assert result.language == "en"
        assert result.duration_seconds == 1.0
        assert result.error is None
        assert engine.is_loaded is True

    def test_empty_or_too_short_audio(self) -> None:
        engine = MockSTTEngine()
        tiny_audio = create_wav_header(b"\x00" * 100)  # ~0.003s duration
        result = engine.transcribe(tiny_audio)

        assert result.status == STTStatus.EMPTY_AUDIO
        assert result.text == ""
        assert "too short" in (result.error or "")

    def test_simulated_error_handling(self, sample_wav_bytes: bytes) -> None:
        engine = MockSTTEngine(simulate_error="Acoustic model decoding failed")
        result = engine.transcribe(sample_wav_bytes)

        assert result.status == STTStatus.TRANSCRIPTION_FAILED
        assert result.text == ""
        assert result.error == "Acoustic model decoding failed"

    def test_simulated_timeout_handling(self, sample_wav_bytes: bytes) -> None:
        engine = MockSTTEngine(simulate_timeout=True)
        result = engine.transcribe(sample_wav_bytes)

        assert result.status == STTStatus.TIMEOUT
        assert result.text == ""
        assert "timeout" in (result.error or "").lower()

    def test_simulated_model_load_failure(self, sample_wav_bytes: bytes) -> None:
        engine = MockSTTEngine(simulate_load_failure=True)
        with pytest.raises(STTModelLoadError, match="Simulated model load failure"):
            engine.load_model()

        result = engine.transcribe(sample_wav_bytes)
        assert result.status == STTStatus.MODEL_UNAVAILABLE
        assert "load failure" in (result.error or "").lower()


# ============================================================================
# 4. FasterWhisperEngine Adapter Contract Tests
# ============================================================================


class TestFasterWhisperEngineContracts:
    def test_lazy_loading_not_loaded_on_init(self) -> None:
        engine = FasterWhisperEngine(WhisperConfig())
        assert engine.is_loaded is False

    def test_model_load_fails_cleanly_when_package_or_weights_missing(self) -> None:
        engine = FasterWhisperEngine(WhisperConfig(model_path=Path("/tmp/non_existent_whisper_weights")))
        assert engine.is_loaded is False

        with pytest.raises(STTModelLoadError) as exc_info:
            engine.load_model()
        assert "faster-whisper is not installed" in str(exc_info.value) or "does not exist" in str(exc_info.value)

    def test_empty_audio_rejected_before_loading_weights(self) -> None:
        engine = FasterWhisperEngine(WhisperConfig(model_path=Path("/tmp/non_existent_weights")))
        # Empty audio should fail closed immediately without attempting model loading
        result = engine.transcribe(b"")
        assert result.status == STTStatus.EMPTY_AUDIO
        assert engine.is_loaded is False


# ============================================================================
# 5. STTService Integration Tests
# ============================================================================


class TestSTTServiceIntegration:
    def test_service_push_to_talk_to_transcription(self) -> None:
        engine = MockSTTEngine(default_transcript="show paper portfolio")
        recorder = PushToTalkRecorder()
        service = STTService(engine=engine, recorder=recorder)

        service.start_recording()
        # Feed 1 second of audio
        service.feed_audio(b"\x00" * 32000)
        result = service.stop_and_transcribe()

        assert result.status == STTStatus.SUCCESS
        assert result.text == "show paper portfolio"
        assert result.duration_seconds == 1.0

    def test_service_transcribe_local_file(self, sample_wav_bytes: bytes) -> None:
        engine = MockSTTEngine(default_transcript="check system health")
        service = STTService(engine=engine)

        with tempfile.NamedTemporaryFile("wb", suffix=".wav", delete=False) as f:
            f.write(sample_wav_bytes)
            tmp_path = Path(f.name)

        try:
            result = service.transcribe_file(tmp_path)
            assert result.status == STTStatus.SUCCESS
            assert result.text == "check system health"
        finally:
            tmp_path.unlink(missing_ok=True)

    def test_service_transcribe_nonexistent_file(self) -> None:
        service = STTService(engine=MockSTTEngine())
        result = service.transcribe_file(Path("/tmp/does_not_exist_voice.wav"))
        assert result.status == STTStatus.TRANSCRIPTION_FAILED
        assert "does not exist" in (result.error or "")

    def test_service_diagnostics_status(self) -> None:
        service = STTService(engine=MockSTTEngine())
        status = service.get_status()
        assert status["model_size"] == "base"
        assert status["device"] == "cpu"
        assert status["local_files_only"] is True
        assert status["mic_available"] is True
        assert status["recorder_state"] == "IDLE"


# ============================================================================
# 6. Safety & Non-Execution Invariant Tests
# ============================================================================


class TestSTTSafetyAndNonExecutionInvariant:
    def test_stt_transcription_never_executes_prohibited_command(
        self, sample_wav_bytes: bytes
    ) -> None:
        """Crucial invariant: transcribing a prohibited live broker command

        produces ONLY text, NEVER executes orders or mutates broker state.
        """
        engine = MockSTTEngine(default_transcript="BUY 100 shares RELIANCE at market")
        service = STTService(engine=engine)

        result = service.transcribe_audio_bytes(sample_wav_bytes)

        # 1. Output is raw text string only
        assert result.status == STTStatus.SUCCESS
        assert result.text == "BUY 100 shares RELIANCE at market"

        # 2. TranscriptionResult has no execution capability or order side-effects
        assert not hasattr(result, "execute")
        assert not hasattr(result, "order_id")

        # 3. Execution safety invariant remains intact
        import os
        assert os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower() == "false"


# ============================================================================
# 7. Desktop HTTP Endpoints for Voice Tests
# ============================================================================


class TestDesktopVoiceHttpEndpoints:
    @pytest.fixture
    def server_port(self) -> int:
        import socket
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            return s.getsockname()[1]

    @pytest.fixture
    def voice_server(self, server_port: int):
        import threading
        engine = MockSTTEngine(default_transcript="check Reliance 5m")
        stt_svc = STTService(engine=engine)
        app = UnifiedDesktopApplication()

        server = create_desktop_server(
            host="127.0.0.1",
            port=server_port,
            desktop_app=app,
            stt_service=stt_svc,
        )
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        yield f"http://127.0.0.1:{server_port}"
        server.shutdown()
        server.server_close()

    def test_get_voice_status_endpoint(self, voice_server: str) -> None:
        with urlopen(f"{voice_server}/api/voice/status") as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["device"] == "cpu"
            assert data["mic_available"] is True
            assert data["local_files_only"] is True

    def test_post_voice_transcribe_raw_binary_audio(
        self, voice_server: str, sample_wav_bytes: bytes
    ) -> None:
        req = Request(
            f"{voice_server}/api/voice/transcribe",
            data=sample_wav_bytes,
            headers={"Content-Type": "audio/wav"},
            method="POST",
        )
        with urlopen(req) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["status"] == "SUCCESS"
            assert data["text"] == "check Reliance 5m"
            assert data["duration_seconds"] == 1.0

    def test_post_voice_transcribe_json_base64_audio(
        self, voice_server: str, sample_wav_bytes: bytes
    ) -> None:
        payload = {
            "audio_base64": base64.b64encode(sample_wav_bytes).decode("ascii"),
        }
        req = Request(
            f"{voice_server}/api/voice/transcribe",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(req) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["status"] == "SUCCESS"
            assert data["text"] == "check Reliance 5m"

    def test_post_voice_transcribe_empty_payload_rejected(
        self, voice_server: str
    ) -> None:
        req = Request(
            f"{voice_server}/api/voice/transcribe",
            data=b"",
            headers={"Content-Type": "audio/wav"},
            method="POST",
        )
        with pytest.raises(HTTPError) as exc_info:
            urlopen(req)
        assert exc_info.value.code == 400


# ============================================================================
# 8. Desktop HTML Push-to-Talk UI & Safety Checks
# ============================================================================


class TestDesktopHtmlVoiceComponents:
    def test_html_contains_push_to_talk_and_preview_elements(self) -> None:
        html_path = Path(__file__).resolve().parents[2] / "desktop" / "index.html"
        assert html_path.exists()
        content = html_path.read_text(encoding="utf-8")

        # Push-to-Talk button & preview banner
        assert 'id="voice-record-btn"' in content
        assert 'id="voice-preview-banner"' in content
        assert "toggleVoiceRecord()" in content

        # Transcription preview instruction (review before sending)
        assert "Please review above and click Send" in content
        assert "Transcribed:" in content

        # Escaping of transcribed text
        assert 'esc(data.text)' in content

        # Live broker lock preservation
        assert "LIVE BROKER: LOCKED" in content

