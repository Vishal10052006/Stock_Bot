"""Offline Speech-to-Text (STT) Subsystem for Jarvis (Module A03).

Provides:
1. Modular Faster-Whisper model adapter with strict local-only inference.
2. Lazy model loading (zero weight loading on application import).
3. Explicit configuration for model size, compute type (int8/float32), CPU threads, and language.
4. Typed transcription results with duration, latency, confidence, and error contracts.
5. MockSTTEngine for deterministic, offline testing without GPU or network access.
6. STTService interface separating transcription from hardware recording, ready for A04 session management.
7. Strict safety: Transcription outputs text ONLY; never automatically dispatches to execution pipeline.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import io
from pathlib import Path
import threading
import time
from typing import Any, Mapping, Protocol, Sequence

from .audio_capture import (
    AudioCaptureError,
    AudioMetadata,
    MicrophoneUnavailableError,
    PushToTalkRecorder,
    validate_audio_bytes,
)


class STTStatus(str, Enum):
    """Transcription execution status."""

    SUCCESS = "SUCCESS"
    EMPTY_AUDIO = "EMPTY_AUDIO"
    UNSUPPORTED_FORMAT = "UNSUPPORTED_FORMAT"
    MODEL_UNAVAILABLE = "MODEL_UNAVAILABLE"
    TRANSCRIPTION_FAILED = "TRANSCRIPTION_FAILED"
    TIMEOUT = "TIMEOUT"
    CANCELLED = "CANCELLED"


class STTError(RuntimeError):
    """Base error for speech-to-text operations."""


class STTConfigurationError(STTError):
    """Raised when STT configuration is invalid or inconsistent."""


class STTModelLoadError(STTError):
    """Raised when the Whisper model cannot be loaded locally."""


class STTTranscriptionTimeoutError(STTError):
    """Raised when transcription exceeds the maximum allowable timeout."""


@dataclass(frozen=True, slots=True)
class TranscriptionResult:
    """Immutable, typed result from a speech-to-text transcription."""

    status: STTStatus
    text: str
    language: str | None = None
    confidence: float | None = None
    duration_seconds: float = 0.0
    latency_ms: float = 0.0
    model_name: str = "whisper-local"
    error: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status.value,
            "text": self.text,
            "language": self.language,
            "confidence": round(self.confidence, 4) if self.confidence is not None else None,
            "duration_seconds": round(self.duration_seconds, 2),
            "latency_ms": round(self.latency_ms, 2),
            "model_name": self.model_name,
            "error": self.error,
            "metadata": dict(self.metadata),
        }


@dataclass(frozen=True, slots=True)
class WhisperConfig:
    """Configuration parameters for offline Faster-Whisper inference."""

    model_size: str = "base"  # tiny, base, small, medium, large-v3
    model_path: Path | str | None = None
    device: str = "cpu"  # cpu by default; no GPU required
    compute_type: str = "int8"  # int8, float32, float16 (cpu-friendly int8 default)
    cpu_threads: int = 4
    language: str | None = "en"
    beam_size: int = 5
    timeout_seconds: float = 30.0
    local_files_only: bool = True  # Strict invariant: no automated cloud downloads

    def __post_init__(self) -> None:
        if self.model_size not in ("tiny", "base", "small", "medium", "large-v3", "custom"):
            raise STTConfigurationError(f"Unsupported model_size: {self.model_size}")
        if self.device not in ("cpu", "cuda", "auto"):
            raise STTConfigurationError(f"Unsupported device: {self.device}")
        if self.compute_type not in ("int8", "float32", "float16", "int8_float32", "default"):
            raise STTConfigurationError(f"Unsupported compute_type: {self.compute_type}")
        if self.cpu_threads < 1 or self.cpu_threads > 64:
            raise STTConfigurationError("cpu_threads must be between 1 and 64")
        if self.timeout_seconds <= 0 or self.timeout_seconds > 300.0:
            raise STTConfigurationError("timeout_seconds must be between 1.0 and 300.0")

    def as_dict(self) -> dict[str, Any]:
        return {
            "model_size": self.model_size,
            "model_path": str(self.model_path) if self.model_path else None,
            "device": self.device,
            "compute_type": self.compute_type,
            "cpu_threads": self.cpu_threads,
            "language": self.language,
            "beam_size": self.beam_size,
            "timeout_seconds": self.timeout_seconds,
            "local_files_only": self.local_files_only,
        }


class STTEngineProtocol(Protocol):
    """Protocol for pluggable STT transcription engines."""

    @property
    def is_loaded(self) -> bool: ...

    def load_model(self) -> None: ...

    def transcribe(
        self,
        audio_bytes: bytes,
        *,
        language: str | None = None,
        timeout_seconds: float | None = None,
    ) -> TranscriptionResult: ...


class FasterWhisperEngine:
    """Offline Faster-Whisper transcription engine adapter.

    Features:
    - Lazy loading (weights loaded only upon first transcription or explicit load_model()).
    - Strict local-files-only constraint (no silent internet downloads).
    - CPU-optimized execution with configurable threads and quantization.
    - Hallucination filtering and whitespace trimming.
    """

    def __init__(self, config: WhisperConfig | None = None) -> None:
        self.config = config or WhisperConfig()
        self._model: Any | None = None
        self._lock = threading.RLock()

    @property
    def is_loaded(self) -> bool:
        with self._lock:
            return self._model is not None

    def load_model(self) -> None:
        """Load the local Whisper weights into memory lazily."""
        with self._lock:
            if self._model is not None:
                return

            try:
                from faster_whisper import WhisperModel  # type: ignore[import-untyped]
            except ImportError as exc:
                raise STTModelLoadError(
                    "faster-whisper is not installed. To enable local STT inference, "
                    "install it via `pip install faster-whisper` or inject a MockSTTEngine."
                ) from exc

            model_identifier = str(self.config.model_path) if self.config.model_path else self.config.model_size
            if self.config.model_path:
                p = Path(self.config.model_path)
                if not p.exists():
                    raise STTModelLoadError(f"Configured model_path does not exist: {p}")

            try:
                self._model = WhisperModel(
                    model_identifier,
                    device=self.config.device,
                    compute_type=self.config.compute_type,
                    cpu_threads=self.config.cpu_threads,
                    local_files_only=self.config.local_files_only,
                )
            except Exception as exc:
                raise STTModelLoadError(
                    f"Failed to load Faster-Whisper model '{model_identifier}': {exc}"
                ) from exc

    def transcribe(
        self,
        audio_bytes: bytes,
        *,
        language: str | None = None,
        timeout_seconds: float | None = None,
    ) -> TranscriptionResult:
        """Perform offline speech-to-text transcription on raw audio bytes."""
        start_time = time.perf_counter()
        timeout = timeout_seconds or self.config.timeout_seconds

        # 1. Inspect and validate audio payload
        try:
            metadata = validate_audio_bytes(audio_bytes)
        except ValueError as exc:
            return TranscriptionResult(
                status=STTStatus.UNSUPPORTED_FORMAT if "Malformed" in str(exc) else STTStatus.EMPTY_AUDIO,
                text="",
                duration_seconds=0.0,
                latency_ms=(time.perf_counter() - start_time) * 1000.0,
                model_name=self.config.model_size,
                error=str(exc),
            )
        except Exception as exc:
            return TranscriptionResult(
                status=STTStatus.TRANSCRIPTION_FAILED,
                text="",
                duration_seconds=0.0,
                latency_ms=(time.perf_counter() - start_time) * 1000.0,
                model_name=self.config.model_size,
                error=str(exc),
            )

        if metadata.duration_seconds < 0.2:
            return TranscriptionResult(
                status=STTStatus.EMPTY_AUDIO,
                text="",
                duration_seconds=metadata.duration_seconds,
                latency_ms=(time.perf_counter() - start_time) * 1000.0,
                model_name=self.config.model_size,
                error="Audio duration is too short for speech recognition (< 0.2s)",
            )

        # 2. Ensure model is loaded
        try:
            self.load_model()
        except STTModelLoadError as exc:
            return TranscriptionResult(
                status=STTStatus.MODEL_UNAVAILABLE,
                text="",
                duration_seconds=metadata.duration_seconds,
                latency_ms=(time.perf_counter() - start_time) * 1000.0,
                model_name=self.config.model_size,
                error=str(exc),
            )

        # 3. Transcribe with timeout guard
        target_lang = language or self.config.language
        result_holder: list[Any] = []
        error_holder: list[Exception] = []

        def _do_transcribe() -> None:
            try:
                segments, info = self._model.transcribe(
                    io.BytesIO(audio_bytes),
                    language=target_lang,
                    beam_size=self.config.beam_size,
                    vad_filter=True,
                )
                text = " ".join(seg.text.strip() for seg in segments).strip()
                result_holder.append((text, info))
            except Exception as e:
                error_holder.append(e)

        worker = threading.Thread(target=_do_transcribe, daemon=True)
        worker.start()
        worker.join(timeout=timeout)

        latency_ms = (time.perf_counter() - start_time) * 1000.0

        if worker.is_alive():
            return TranscriptionResult(
                status=STTStatus.TIMEOUT,
                text="",
                duration_seconds=metadata.duration_seconds,
                latency_ms=latency_ms,
                model_name=self.config.model_size,
                error=f"Transcription exceeded timeout of {timeout}s",
            )

        if error_holder:
            return TranscriptionResult(
                status=STTStatus.TRANSCRIPTION_FAILED,
                text="",
                duration_seconds=metadata.duration_seconds,
                latency_ms=latency_ms,
                model_name=self.config.model_size,
                error=str(error_holder[0]),
            )

        if not result_holder:
            return TranscriptionResult(
                status=STTStatus.TRANSCRIPTION_FAILED,
                text="",
                duration_seconds=metadata.duration_seconds,
                latency_ms=latency_ms,
                model_name=self.config.model_size,
                error="No transcription segments generated.",
            )

        text, info = result_holder[0]
        detected_lang = getattr(info, "language", target_lang)
        prob = getattr(info, "language_probability", 1.0)

        if not text:
            return TranscriptionResult(
                status=STTStatus.EMPTY_AUDIO,
                text="",
                language=detected_lang,
                confidence=prob,
                duration_seconds=metadata.duration_seconds,
                latency_ms=latency_ms,
                model_name=self.config.model_size,
                error="No audible speech detected in recording.",
            )

        return TranscriptionResult(
            status=STTStatus.SUCCESS,
            text=text,
            language=detected_lang,
            confidence=prob,
            duration_seconds=metadata.duration_seconds,
            latency_ms=latency_ms,
            model_name=self.config.model_size,
            metadata={"metadata_format": metadata.format},
        )


class MockSTTEngine:
    """Deterministic, CPU-only test engine for unit and integration testing."""

    def __init__(
        self,
        *,
        default_transcript: str = "check market status for INFY 15m",
        confidence: float = 0.98,
        language: str = "en",
        simulate_error: str | None = None,
        simulate_timeout: bool = False,
        simulate_load_failure: bool = False,
        latency_ms: float = 12.0,
    ) -> None:
        self.default_transcript = default_transcript
        self.confidence = confidence
        self.language = language
        self.simulate_error = simulate_error
        self.simulate_timeout = simulate_timeout
        self.simulate_load_failure = simulate_load_failure
        self.latency_ms = latency_ms
        self._loaded = False

    @property
    def is_loaded(self) -> bool:
        return self._loaded

    def load_model(self) -> None:
        if self.simulate_load_failure:
            raise STTModelLoadError("Simulated model load failure for testing.")
        self._loaded = True

    def transcribe(
        self,
        audio_bytes: bytes,
        *,
        language: str | None = None,
        timeout_seconds: float | None = None,
    ) -> TranscriptionResult:
        if self.simulate_load_failure:
            return TranscriptionResult(
                status=STTStatus.MODEL_UNAVAILABLE,
                text="",
                model_name="mock-engine",
                error="Simulated model load failure.",
            )

        if self.simulate_timeout:
            return TranscriptionResult(
                status=STTStatus.TIMEOUT,
                text="",
                latency_ms=self.latency_ms,
                model_name="mock-engine",
                error="Transcription exceeded timeout limit.",
            )

        if self.simulate_error:
            return TranscriptionResult(
                status=STTStatus.TRANSCRIPTION_FAILED,
                text="",
                latency_ms=self.latency_ms,
                model_name="mock-engine",
                error=self.simulate_error,
            )

        try:
            metadata = validate_audio_bytes(audio_bytes)
        except ValueError as exc:
            return TranscriptionResult(
                status=STTStatus.UNSUPPORTED_FORMAT if "Malformed" in str(exc) else STTStatus.EMPTY_AUDIO,
                text="",
                duration_seconds=0.0,
                latency_ms=self.latency_ms,
                model_name="mock-engine",
                error=str(exc),
            )

        if metadata.duration_seconds < 0.2:
            return TranscriptionResult(
                status=STTStatus.EMPTY_AUDIO,
                text="",
                duration_seconds=metadata.duration_seconds,
                latency_ms=self.latency_ms,
                model_name="mock-engine",
                error="Audio duration is too short (< 0.2s)",
            )

        self._loaded = True
        return TranscriptionResult(
            status=STTStatus.SUCCESS,
            text=self.default_transcript,
            language=language or self.language,
            confidence=self.confidence,
            duration_seconds=metadata.duration_seconds,
            latency_ms=self.latency_ms,
            model_name="mock-engine",
        )


class STTService:
    """Unified service interface for speech recognition (Module A03).

    Bridges push-to-talk recording and offline transcription.
    Clean interface designed for future Module A04 voice-session manager consumption.

    Safety:
    - Never auto-executes transcribed commands.
    - Yields clean TranscriptionResult for review and manual submission.
    """

    def __init__(
        self,
        engine: STTEngineProtocol | None = None,
        recorder: PushToTalkRecorder | None = None,
        config: WhisperConfig | None = None,
    ) -> None:
        self.config = config or WhisperConfig()
        self.engine = engine or FasterWhisperEngine(self.config)
        self.recorder = recorder or PushToTalkRecorder()
        self._lock = threading.RLock()

    def transcribe_audio_bytes(
        self,
        audio_bytes: bytes,
        *,
        language: str | None = None,
    ) -> TranscriptionResult:
        """Transcribe in-memory audio bytes directly."""
        return self.engine.transcribe(audio_bytes, language=language)

    def transcribe_file(
        self,
        audio_path: Path | str,
        *,
        language: str | None = None,
    ) -> TranscriptionResult:
        """Transcribe an audio file from a local path."""
        p = Path(audio_path)
        if not p.exists():
            return TranscriptionResult(
                status=STTStatus.TRANSCRIPTION_FAILED,
                text="",
                model_name="whisper-file",
                error=f"Audio file does not exist: {p}",
            )
        try:
            raw_bytes = p.read_bytes()
            return self.transcribe_audio_bytes(raw_bytes, language=language)
        except Exception as exc:
            return TranscriptionResult(
                status=STTStatus.TRANSCRIPTION_FAILED,
                text="",
                model_name="whisper-file",
                error=f"Failed to read audio file {p}: {exc}",
            )

    def start_recording(self) -> None:
        """Start push-to-talk microphone capture session."""
        self.recorder.start()

    def feed_audio(self, chunk: bytes) -> None:
        """Feed audio chunk into push-to-talk buffer."""
        self.recorder.feed_chunk(chunk)

    def stop_and_transcribe(
        self,
        *,
        language: str | None = None,
    ) -> TranscriptionResult:
        """Stop push-to-talk recording and transcribe captured audio."""
        with self._lock:
            try:
                audio_bytes = self.recorder.stop()
            except Exception as exc:
                return TranscriptionResult(
                    status=STTStatus.TRANSCRIPTION_FAILED,
                    text="",
                    model_name="push-to-talk",
                    error=f"Recorder failed: {exc}",
                )

            if not audio_bytes:
                return TranscriptionResult(
                    status=STTStatus.EMPTY_AUDIO,
                    text="",
                    model_name="push-to-talk",
                    error="No audio was recorded.",
                )

            return self.transcribe_audio_bytes(audio_bytes, language=language)

    def cancel_recording(self) -> None:
        """Cancel current recording and discard audio."""
        self.recorder.cancel()

    def get_status(self) -> dict[str, Any]:
        """Return diagnostic status of the STT subsystem."""
        return {
            "model_size": self.config.model_size,
            "device": self.config.device,
            "compute_type": self.config.compute_type,
            "model_loaded": self.engine.is_loaded,
            "local_files_only": self.config.local_files_only,
            "mic_available": self.recorder.mic_available,
            "recorder_state": self.recorder.state.value,
        }


__all__ = [
    "STTStatus",
    "STTError",
    "STTConfigurationError",
    "STTModelLoadError",
    "STTTranscriptionTimeoutError",
    "TranscriptionResult",
    "WhisperConfig",
    "STTEngineProtocol",
    "FasterWhisperEngine",
    "MockSTTEngine",
    "STTService",
]

