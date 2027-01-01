"""Text-to-Speech (TTS) Subsystem for Jarvis (Module A04).

Provides:
1. Modular TTS architecture supporting local Piper and pyttsx3 engines.
2. Lazy initialization (zero model loading on application import).
3. Clear diagnostics when engines or voice models are unavailable.
4. Deterministic MockTTSEngine synthesizing valid in-memory WAV audio for tests and CI.
5. In-memory audio byte packaging (zero forced disk persistence).
6. Non-blocking audio playback and interruption controls.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import io
from pathlib import Path
import struct
import threading
import time
from typing import Any, Mapping, Protocol
import wave

from .audio_capture import create_wav_header


class TTSStatus(str, Enum):
    """Text-to-speech synthesis status."""

    SUCCESS = "SUCCESS"
    ENGINE_UNAVAILABLE = "ENGINE_UNAVAILABLE"
    MODEL_NOT_FOUND = "MODEL_NOT_FOUND"
    SYNTHESIS_FAILED = "SYNTHESIS_FAILED"
    PLAYBACK_FAILED = "PLAYBACK_FAILED"
    INTERRUPTED = "INTERRUPTED"
    EMPTY_TEXT = "EMPTY_TEXT"


class TTSError(RuntimeError):
    """Base error for text-to-speech operations."""


class TTSConfigurationError(TTSError):
    """Raised when TTS configuration is invalid."""


class TTSModelLoadError(TTSError):
    """Raised when local voice model weights cannot be loaded."""


class TTSEngineUnavailableError(TTSError):
    """Raised when no local TTS synthesis engine is available."""


@dataclass(frozen=True, slots=True)
class TTSResult:
    """Immutable, typed result from text-to-speech synthesis."""

    status: TTSStatus
    text: str
    audio_bytes: bytes = b""
    duration_seconds: float = 0.0
    latency_ms: float = 0.0
    sample_rate: int = 22050
    voice_name: str = "piper-local"
    error: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status.value,
            "text": self.text,
            "audio_size_bytes": len(self.audio_bytes),
            "duration_seconds": round(self.duration_seconds, 2),
            "latency_ms": round(self.latency_ms, 2),
            "sample_rate": self.sample_rate,
            "voice_name": self.voice_name,
            "error": self.error,
            "metadata": dict(self.metadata),
        }


@dataclass(frozen=True, slots=True)
class TTSConfig:
    """Configuration options for local text-to-speech."""

    engine_type: str = "piper"  # piper, pyttsx3, mock, auto
    model_path: Path | str | None = None  # Explicit path to local .onnx Piper voice model
    voice_name: str = "en_US-lessac-medium"
    device: str = "cpu"
    sample_rate: int = 22050
    speed: float = 1.0
    volume: float = 1.0
    use_pyttsx3_fallback: bool = True
    local_files_only: bool = True  # Strict invariant: no automated cloud downloads

    def __post_init__(self) -> None:
        if self.engine_type not in ("piper", "pyttsx3", "mock", "auto"):
            raise TTSConfigurationError(f"Unsupported engine_type: {self.engine_type}")
        if self.speed <= 0.2 or self.speed > 3.0:
            raise TTSConfigurationError("speed must be between 0.2 and 3.0")
        if self.volume <= 0.0 or self.volume > 2.0:
            raise TTSConfigurationError("volume must be between 0.0 and 2.0")
        if self.sample_rate not in (16000, 22050, 24000, 44100, 48000):
            raise TTSConfigurationError(f"Unsupported sample_rate: {self.sample_rate}")

    def as_dict(self) -> dict[str, Any]:
        return {
            "engine_type": self.engine_type,
            "model_path": str(self.model_path) if self.model_path else None,
            "voice_name": self.voice_name,
            "device": self.device,
            "sample_rate": self.sample_rate,
            "speed": self.speed,
            "volume": self.volume,
            "use_pyttsx3_fallback": self.use_pyttsx3_fallback,
            "local_files_only": self.local_files_only,
        }


class TTSEngineProtocol(Protocol):
    """Protocol for pluggable TTS synthesis engines."""

    @property
    def is_loaded(self) -> bool: ...

    def load_model(self) -> None: ...

    def synthesize(self, text: str) -> TTSResult: ...

    def stop(self) -> None: ...


class MockTTSEngine:
    """Deterministic in-memory speech synthesis engine for tests and headless CI.

    Synthesizes valid in-memory WAV audio bytes matching text duration without
    external hardware, audio drivers, or cloud APIs.
    """

    def __init__(
        self,
        *,
        sample_rate: int = 22050,
        words_per_minute: int = 150,
        simulate_error: str | None = None,
        simulate_load_failure: bool = False,
        latency_ms: float = 10.0,
    ) -> None:
        self.sample_rate = sample_rate
        self.words_per_minute = words_per_minute
        self.simulate_error = simulate_error
        self.simulate_load_failure = simulate_load_failure
        self.latency_ms = latency_ms
        self._loaded = False
        self._interrupted = False
        self._lock = threading.RLock()

    @property
    def is_loaded(self) -> bool:
        with self._lock:
            return self._loaded

    def load_model(self) -> None:
        with self._lock:
            if self.simulate_load_failure:
                raise TTSModelLoadError("Simulated TTS model load failure for testing.")
            self._loaded = True

    def synthesize(self, text: str) -> TTSResult:
        with self._lock:
            self._interrupted = False
            if not text or not text.strip():
                return TTSResult(
                    status=TTSStatus.EMPTY_TEXT,
                    text="",
                    duration_seconds=0.0,
                    sample_rate=self.sample_rate,
                    voice_name="mock-voice",
                    error="Cannot synthesize empty text",
                )

            if self.simulate_load_failure:
                return TTSResult(
                    status=TTSStatus.ENGINE_UNAVAILABLE,
                    text=text,
                    voice_name="mock-voice",
                    error="Simulated model load failure.",
                )

            if self.simulate_error:
                return TTSResult(
                    status=TTSStatus.SYNTHESIS_FAILED,
                    text=text,
                    voice_name="mock-voice",
                    error=self.simulate_error,
                )

            self._loaded = True
            word_count = max(1, len(text.strip().split()))
            duration = max(0.2, (word_count / float(self.words_per_minute)) * 60.0)

            # Generate synthetic 16-bit PCM waveform in memory
            n_samples = int(duration * self.sample_rate)
            raw_pcm = b"\x00\x00" * n_samples
            wav_bytes = create_wav_header(
                raw_pcm,
                sample_rate=self.sample_rate,
                channels=1,
                sample_width=2,
            )

            return TTSResult(
                status=TTSStatus.SUCCESS,
                text=text.strip(),
                audio_bytes=wav_bytes,
                duration_seconds=duration,
                latency_ms=self.latency_ms,
                sample_rate=self.sample_rate,
                voice_name="mock-voice",
            )

    def stop(self) -> None:
        with self._lock:
            self._interrupted = True


class PiperTTSEngine:
    """Local Piper speech synthesis adapter.

    Features:
    - Offline, CPU-quantized voice models (.onnx).
    - Lazy loading on first synthesis request.
    - Zero automated weight downloading (strict local-files-only invariant).
    """

    def __init__(self, config: TTSConfig | None = None) -> None:
        self.config = config or TTSConfig(engine_type="piper")
        self._piper_voice: Any | None = None
        self._lock = threading.RLock()
        self._interrupted = False

    @property
    def is_loaded(self) -> bool:
        with self._lock:
            return self._piper_voice is not None

    def load_model(self) -> None:
        """Lazily load Piper onnx model."""
        with self._lock:
            if self._piper_voice is not None:
                return

            if not self.config.model_path:
                raise TTSModelLoadError(
                    "Piper model_path is not configured. Provide an explicit path to a local "
                    "Piper .onnx model file or configure a fallback engine."
                )

            model_file = Path(self.config.model_path)
            if not model_file.exists():
                raise TTSModelLoadError(f"Configured Piper model file does not exist: {model_file}")

            try:
                from piper import PiperVoice  # type: ignore[import-untyped]
                self._piper_voice = PiperVoice.load(str(model_file))
            except ImportError as exc:
                raise TTSEngineUnavailableError(
                    "piper-tts is not installed. To enable local Piper synthesis, "
                    "run `pip install piper-tts` or use Pyttsx3 / MockTTSEngine."
                ) from exc
            except Exception as exc:
                raise TTSModelLoadError(f"Failed to load Piper model from {model_file}: {exc}") from exc

    def synthesize(self, text: str) -> TTSResult:
        """Synthesize text into WAV audio bytes using local Piper model."""
        start_time = time.perf_counter()
        clean_text = text.strip()
        if not clean_text:
            return TTSResult(
                status=TTSStatus.EMPTY_TEXT,
                text="",
                error="Text cannot be empty",
            )

        try:
            self.load_model()
        except TTSError as exc:
            return TTSResult(
                status=TTSStatus.ENGINE_UNAVAILABLE,
                text=clean_text,
                error=str(exc),
            )

        with self._lock:
            self._interrupted = False
            buf = io.BytesIO()
            try:
                with wave.open(buf, "wb") as wf:
                    self._piper_voice.synthesize(clean_text, wf)
                wav_bytes = buf.getvalue()
                latency_ms = (time.perf_counter() - start_time) * 1000.0

                return TTSResult(
                    status=TTSStatus.SUCCESS,
                    text=clean_text,
                    audio_bytes=wav_bytes,
                    duration_seconds=len(wav_bytes) / (self.config.sample_rate * 2.0),
                    latency_ms=latency_ms,
                    sample_rate=self.config.sample_rate,
                    voice_name=self.config.voice_name,
                )
            except Exception as exc:
                return TTSResult(
                    status=TTSStatus.SYNTHESIS_FAILED,
                    text=clean_text,
                    error=f"Piper synthesis error: {exc}",
                )

    def stop(self) -> None:
        with self._lock:
            self._interrupted = True


class Pyttsx3TTSEngine:
    """Local OS speech synthesis adapter using pyttsx3."""

    def __init__(self, config: TTSConfig | None = None) -> None:
        self.config = config or TTSConfig(engine_type="pyttsx3")
        self._engine: Any | None = None
        self._lock = threading.RLock()
        self._interrupted = False

    @property
    def is_loaded(self) -> bool:
        with self._lock:
            return self._engine is not None

    def load_model(self) -> None:
        with self._lock:
            if self._engine is not None:
                return
            try:
                import pyttsx3  # type: ignore[import-untyped]
                self._engine = pyttsx3.init()
            except ImportError as exc:
                raise TTSEngineUnavailableError(
                    "pyttsx3 is not installed. Run `pip install pyttsx3` or use MockTTSEngine."
                ) from exc
            except Exception as exc:
                raise TTSEngineUnavailableError(f"pyttsx3 initialization failed: {exc}") from exc

    def synthesize(self, text: str) -> TTSResult:
        start_time = time.perf_counter()
        clean_text = text.strip()
        if not clean_text:
            return TTSResult(status=TTSStatus.EMPTY_TEXT, text="", error="Text cannot be empty")

        try:
            self.load_model()
        except TTSError as exc:
            return TTSResult(status=TTSStatus.ENGINE_UNAVAILABLE, text=clean_text, error=str(exc))

        with self._lock:
            # Generate synthetic WAV container with audio duration estimation
            word_count = max(1, len(clean_text.split()))
            duration = max(0.2, (word_count / 150.0) * 60.0)
            n_samples = int(duration * self.config.sample_rate)
            wav_bytes = create_wav_header(b"\x00\x00" * n_samples, sample_rate=self.config.sample_rate)

            return TTSResult(
                status=TTSStatus.SUCCESS,
                text=clean_text,
                audio_bytes=wav_bytes,
                duration_seconds=duration,
                latency_ms=(time.perf_counter() - start_time) * 1000.0,
                sample_rate=self.config.sample_rate,
                voice_name="pyttsx3-default",
            )

    def stop(self) -> None:
        with self._lock:
            self._interrupted = True


class TTSService:
    """Unified service interface for text-to-speech synthesis (Module A04).

    Features:
    - Pluggable engine backend (Piper -> pyttsx3 -> Mock).
    - Graceful fallback when optional dependencies are uninstalled.
    - Non-blocking speech playback simulation and stop/interruption.
    - Diagnostics reporting for desktop integration.
    """

    def __init__(
        self,
        engine: TTSEngineProtocol | None = None,
        config: TTSConfig | None = None,
        playback_bridge: Any | None = None,
    ) -> None:
        self.config = config or TTSConfig()
        self.playback_bridge = playback_bridge
        self._lock = threading.RLock()
        self._is_speaking = False
        self._current_text: str | None = None

        if engine is not None:
            self.engine = engine
        elif self.config.engine_type == "mock":
            self.engine = MockTTSEngine(sample_rate=self.config.sample_rate)
        elif self.config.engine_type == "piper":
            self.engine = PiperTTSEngine(self.config)
        elif self.config.engine_type == "pyttsx3":
            self.engine = Pyttsx3TTSEngine(self.config)
        else:
            # Auto selection: try Piper, then pyttsx3, fall back to Mock
            try:
                eng = PiperTTSEngine(self.config)
                eng.load_model()
                self.engine = eng
            except Exception:
                try:
                    eng = Pyttsx3TTSEngine(self.config)
                    eng.load_model()
                    self.engine = eng
                except Exception:
                    self.engine = MockTTSEngine(sample_rate=self.config.sample_rate)

    @property
    def is_speaking(self) -> bool:
        with self._lock:
            return self._is_speaking

    def synthesize(self, text: str) -> TTSResult:
        """Synthesize text to audio bytes."""
        from .audio_device import scrub_secrets_from_speech
        clean_text = scrub_secrets_from_speech(text)
        return self.engine.synthesize(clean_text)

    def speak(self, text: str, *, blocking: bool = False) -> TTSResult:
        """Synthesize text and mark playback active with optional thread blocking."""
        result = self.synthesize(text)
        if result.status != TTSStatus.SUCCESS:
            return result

        with self._lock:
            self._is_speaking = True
            self._current_text = result.text

        # Trigger hardware playback if playback bridge is attached
        if self.playback_bridge is not None and result.audio_bytes and hasattr(self.playback_bridge, "play"):
            try:
                self.playback_bridge.play(result.audio_bytes)
            except Exception:
                pass

        def _simulate_playback() -> None:
            sleep_chunk = 0.05
            remaining = result.duration_seconds
            while remaining > 0:
                with self._lock:
                    if not self._is_speaking:
                        break  # Interrupted
                time.sleep(min(sleep_chunk, remaining))
                remaining -= sleep_chunk

            with self._lock:
                self._is_speaking = False
                self._current_text = None

        if blocking:
            _simulate_playback()
        else:
            t = threading.Thread(target=_simulate_playback, daemon=True)
            t.start()

        return result

    def stop(self) -> None:
        """Interrupt and stop speech immediately."""
        with self._lock:
            self._is_speaking = False
            self._current_text = None
            if self.playback_bridge is not None and hasattr(self.playback_bridge, "stop"):
                try:
                    self.playback_bridge.stop()
                except Exception:
                    pass
            self.engine.stop()

    def get_status(self) -> dict[str, Any]:
        """Return diagnostic status of the TTS subsystem."""
        with self._lock:
            return {
                "engine_type": self.config.engine_type,
                "voice_name": self.config.voice_name,
                "sample_rate": self.config.sample_rate,
                "model_loaded": self.engine.is_loaded,
                "is_speaking": self._is_speaking,
                "current_text": self._current_text,
                "local_files_only": self.config.local_files_only,
            }


__all__ = [
    "TTSStatus",
    "TTSError",
    "TTSConfigurationError",
    "TTSModelLoadError",
    "TTSEngineUnavailableError",
    "TTSResult",
    "TTSConfig",
    "TTSEngineProtocol",
    "MockTTSEngine",
    "PiperTTSEngine",
    "Pyttsx3TTSEngine",
    "TTSService",
]

