"""Audio capture and push-to-talk recording subsystem for Jarvis STT (Module A03).

Provides:
1. Microphone capture abstraction separating hardware/input from transcription.
2. Push-to-talk recording session management with bounded limits.
3. In-memory audio buffering (privacy: zero disk persistence by default).
4. Audio format validation (WAV, PCM, sample rates).
5. State transitions: IDLE -> RECORDING -> STOPPED / CANCELLED / ERROR.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import io
import struct
import threading
import time
from typing import Any, Mapping
import wave


class CaptureState(str, Enum):
    """Audio recorder state lifecycle."""

    IDLE = "IDLE"
    RECORDING = "RECORDING"
    STOPPED = "STOPPED"
    CANCELLED = "CANCELLED"
    ERROR = "ERROR"


class AudioCaptureError(RuntimeError):
    """Base error for audio recording failures."""


class MicrophoneUnavailableError(AudioCaptureError):
    """Raised when hardware microphone is not accessible."""


class RecordingDurationExceededError(AudioCaptureError):
    """Raised when a recording exceeds the maximum allowable duration."""


class AudioSizeExceededError(AudioCaptureError):
    """Raised when buffered audio exceeds memory limits."""


@dataclass(frozen=True, slots=True)
class AudioMetadata:
    """Technical audio specifications."""

    sample_rate: int
    channels: int
    sample_width_bytes: int
    format: str
    duration_seconds: float
    size_bytes: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "sample_rate": self.sample_rate,
            "channels": self.channels,
            "sample_width_bytes": self.sample_width_bytes,
            "format": self.format,
            "duration_seconds": round(self.duration_seconds, 2),
            "size_bytes": self.size_bytes,
        }


def create_wav_header(
    pcm_data: bytes,
    sample_rate: int = 16000,
    channels: int = 1,
    sample_width: int = 2,
) -> bytes:
    """Wrap raw PCM bytes in a standard in-memory WAV container."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(sample_width)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_data)
    return buf.getvalue()


def validate_audio_bytes(
    audio_bytes: bytes,
    *,
    max_size_bytes: int = 10 * 1024 * 1024,
) -> AudioMetadata:
    """Inspect and validate audio payload without writing to disk."""
    if not audio_bytes:
        raise ValueError("Audio payload cannot be empty")
    if len(audio_bytes) > max_size_bytes:
        raise AudioSizeExceededError(
            f"Audio payload size ({len(audio_bytes)} bytes) exceeds maximum limit of {max_size_bytes} bytes"
        )

    # Check for WAV signature (RIFF ... WAVE)
    if audio_bytes.startswith(b"RIFF") and b"WAVE" in audio_bytes[:16]:
        try:
            with wave.open(io.BytesIO(audio_bytes), "rb") as wf:
                channels = wf.getnchannels()
                sample_width = wf.getsampwidth()
                sample_rate = wf.getframerate()
                n_frames = wf.getnframes()
                duration = n_frames / float(sample_rate) if sample_rate > 0 else 0.0
                return AudioMetadata(
                    sample_rate=sample_rate,
                    channels=channels,
                    sample_width_bytes=sample_width,
                    format="WAV",
                    duration_seconds=duration,
                    size_bytes=len(audio_bytes),
                )
        except Exception as exc:
            raise ValueError(f"Malformed WAV audio header: {exc}") from exc

    # Treat as raw 16kHz 16-bit mono PCM by default
    sample_rate = 16000
    channels = 1
    sample_width = 2
    bytes_per_sec = sample_rate * channels * sample_width
    duration = len(audio_bytes) / float(bytes_per_sec) if bytes_per_sec > 0 else 0.0
    return AudioMetadata(
        sample_rate=sample_rate,
        channels=channels,
        sample_width_bytes=sample_width,
        format="RAW_PCM",
        duration_seconds=duration,
        size_bytes=len(audio_bytes),
    )


class PushToTalkRecorder:
    """Thread-safe push-to-talk in-memory audio recording interface.

    Guarantees:
    - Bounded maximum recording duration (fails safe if user forgets to release).
    - Bounded memory usage (max_size_bytes).
    - Zero automated disk persistence of raw audio.
    - Explicit state transitions and cancellation support.
    """

    def __init__(
        self,
        *,
        max_duration_seconds: float = 30.0,
        max_size_bytes: int = 10 * 1024 * 1024,  # 10 MB limit
        sample_rate: int = 16000,
        channels: int = 1,
        sample_width: int = 2,
        mic_available: bool = True,
    ) -> None:
        if max_duration_seconds <= 0 or max_duration_seconds > 120.0:
            raise ValueError("max_duration_seconds must be between 1.0 and 120.0 seconds")
        self.max_duration_seconds = max_duration_seconds
        self.max_size_bytes = max_size_bytes
        self.sample_rate = sample_rate
        self.channels = channels
        self.sample_width = sample_width
        self.mic_available = mic_available

        self._lock = threading.RLock()
        self._state: CaptureState = CaptureState.IDLE
        self._start_time: float | None = None
        self._buffer = io.BytesIO()
        self._last_error: str | None = None

    @property
    def state(self) -> CaptureState:
        with self._lock:
            # Check for duration overflow while recording
            if self._state == CaptureState.RECORDING and self._start_time is not None:
                elapsed = time.monotonic() - self._start_time
                if elapsed > self.max_duration_seconds:
                    self._state = CaptureState.STOPPED
            return self._state

    @property
    def is_recording(self) -> bool:
        return self.state == CaptureState.RECORDING

    def elapsed_seconds(self) -> float:
        with self._lock:
            if self._start_time is None:
                return 0.0
            return max(0.0, time.monotonic() - self._start_time)

    def start(self) -> None:
        """Begin an in-memory push-to-talk recording session."""
        with self._lock:
            if not self.mic_available:
                self._state = CaptureState.ERROR
                self._last_error = "Hardware microphone is unavailable or access was denied."
                raise MicrophoneUnavailableError(self._last_error)

            if self._state == CaptureState.RECORDING:
                raise RuntimeError("Recording session is already in progress.")

            self._buffer = io.BytesIO()
            self._start_time = time.monotonic()
            self._state = CaptureState.RECORDING
            self._last_error = None

    def feed_chunk(self, chunk: bytes) -> None:
        """Feed raw PCM audio chunk into the in-memory buffer."""
        with self._lock:
            if self._state != CaptureState.RECORDING:
                return

            elapsed = self.elapsed_seconds()
            if elapsed > self.max_duration_seconds:
                self._state = CaptureState.STOPPED
                raise RecordingDurationExceededError(
                    f"Recording exceeded maximum allowed duration of {self.max_duration_seconds}s"
                )

            current_size = self._buffer.tell()
            if current_size + len(chunk) > self.max_size_bytes:
                self._state = CaptureState.ERROR
                self._last_error = f"Audio buffer exceeded memory limit ({self.max_size_bytes} bytes)"
                raise AudioSizeExceededError(self._last_error)

            self._buffer.write(chunk)

    def stop(self) -> bytes:
        """Stop recording and return complete WAV bytes payload."""
        with self._lock:
            if self._state not in (CaptureState.RECORDING, CaptureState.STOPPED):
                if self._state == CaptureState.CANCELLED:
                    raise RuntimeError("Recording session was cancelled.")
                raise RuntimeError(f"Cannot stop recorder from state: {self._state.value}")

            raw_pcm = self._buffer.getvalue()
            self._state = CaptureState.STOPPED
            self._start_time = None

            if not raw_pcm:
                return b""

            return create_wav_header(
                raw_pcm,
                sample_rate=self.sample_rate,
                channels=self.channels,
                sample_width=self.sample_width,
            )

    def cancel(self) -> None:
        """Cancel recording and discard all buffered audio."""
        with self._lock:
            self._buffer = io.BytesIO()
            self._start_time = None
            self._state = CaptureState.CANCELLED
            self._last_error = "Recording cancelled by user."

    def reset(self) -> None:
        """Reset state back to IDLE."""
        with self._lock:
            self._buffer = io.BytesIO()
            self._start_time = None
            self._state = CaptureState.IDLE
            self._last_error = None


__all__ = [
    "CaptureState",
    "AudioCaptureError",
    "MicrophoneUnavailableError",
    "RecordingDurationExceededError",
    "AudioSizeExceededError",
    "AudioMetadata",
    "create_wav_header",
    "validate_audio_bytes",
    "PushToTalkRecorder",
]

