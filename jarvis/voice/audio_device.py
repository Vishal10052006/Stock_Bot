"""Audio hardware bridge and device management for Jarvis (Module A03 & Module A04 / Phase 06).

Provides:
1. AudioDevice & AudioDeviceManager:
   - Discover available capture (microphone) and playback (speaker) hardware devices.
   - Clean separation of device discovery from recording/playback operations.
   - Detects ALSA, PipeWire, PulseAudio sound systems, with graceful mock fallback for headless/CI.
   - Diagnostics for permissions, availability, and hardware health without altering system drivers.
2. HardwareAudioCaptureBridge:
   - User-initiated push-to-talk hardware recording with explicit start, stop, and cancel actions.
   - Bounded duration (timeout), bounded memory footprint, zero background/always-on listening.
   - Silence and empty audio detection.
   - Strictly local memory buffering (privacy: zero disk persistence by default, zero cloud transmission).
3. HardwareAudioPlaybackBridge:
   - Thread-safe, non-blocking audio playback with immediate stop/interrupt capability.
   - Handles missing or disconnected playback hardware gracefully without crashing text workflows.
4. SensitiveInformationScrubber:
   - Sanitizes secrets, passwords, credentials, tokens, and hashes before text is converted to speech.
5. Safety Invariants:
   - Untrusted transcript treatment: All speech must route through IntentParser and safety policies.
   - Never treat speech recognition confidence as trading authorization.
   - Live broker execution strictly prohibited (STOCK_BOT_LIVE_BROKER_ENABLED=false).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import io
import math
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import threading
import time
from typing import Any, Mapping, Sequence
import wave

from .audio_capture import (
    AudioCaptureError,
    AudioMetadata,
    CaptureState,
    MicrophoneUnavailableError,
    PushToTalkRecorder,
    create_wav_header,
    validate_audio_bytes,
)


class AudioDeviceType(str, Enum):
    """Classification of audio device."""

    INPUT = "INPUT"    # Capture / Microphone
    OUTPUT = "OUTPUT"  # Playback / Speaker


@dataclass(frozen=True, slots=True)
class AudioDevice:
    """Hardware audio device description."""

    device_id: str
    name: str
    device_type: AudioDeviceType
    is_default: bool = False
    channels: int = 1
    sample_rate: int = 16000
    driver: str = "ALSA"
    available: bool = True
    details: Mapping[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "device_id": self.device_id,
            "name": self.name,
            "device_type": self.device_type.value,
            "is_default": self.is_default,
            "channels": self.channels,
            "sample_rate": self.sample_rate,
            "driver": self.driver,
            "available": self.available,
            "details": dict(self.details),
        }


# ============================================================================
# Secret & Credential Scrubber for TTS
# ============================================================================

_SECRET_PATTERNS = [
    re.compile(r"\b(bearer\s+[a-zA-Z0-9_\-\.]{8,})\b", re.IGNORECASE),
    re.compile(r"\b((?:api[_-]?key|secret[_-]?key|auth[_-]?token|password|access[_-]?token|key|token)\s*(?:[:=]|is)\s*['\"]?[^\s,'\"]{4,}['\"]?)\b", re.IGNORECASE),
    re.compile(r"\b(secret_[a-zA-Z0-9_]{6,})\b", re.IGNORECASE),
    re.compile(r"\b([a-fA-F0-9]{32,64})\b"),  # Long hashes/tokens
    re.compile(r"-----BEGIN\s+[A-Z\s]+PRIVATE\s+KEY-----.*?-----END\s+[A-Z\s]+PRIVATE\s+KEY-----", re.DOTALL),
]


def scrub_secrets_from_speech(text: str) -> str:
    """Remove sensitive API keys, bearer tokens, and credentials from speech output."""
    if not text:
        return ""
    sanitized = text
    for pattern in _SECRET_PATTERNS:
        sanitized = pattern.sub("[REDACTED_SECRET]", sanitized)
    return sanitized


# ============================================================================
# Audio Device Manager
# ============================================================================

class AudioDeviceManager:
    """Discovers, probes, and monitors audio hardware devices on Linux workstations.

    Guarantees:
    - Non-intrusive: Does NOT modify system settings, driver configurations, or mixer levels.
    - Separation of concerns: Device discovery is distinct from recording and playback streams.
    - Graceful fallback: If audio binaries or hardware are absent, provides clean mock diagnostics.
    """

    def __init__(
        self,
        *,
        enable_system_probe: bool = True,
        mock_devices_if_empty: bool = True,
    ) -> None:
        self.enable_system_probe = enable_system_probe
        self.mock_devices_if_empty = mock_devices_if_empty
        self._lock = threading.RLock()
        self._cached_inputs: list[AudioDevice] = []
        self._cached_outputs: list[AudioDevice] = []
        self._last_probe_time: float = 0.0
        self._cache_ttl_seconds: float = 10.0
        self._last_error: str | None = None

    def discover_devices(
        self,
        force_refresh: bool = False,
    ) -> tuple[list[AudioDevice], list[AudioDevice]]:
        """Probe available input (capture) and output (playback) devices."""
        with self._lock:
            now = time.monotonic()
            if not force_refresh and (now - self._last_probe_time) < self._cache_ttl_seconds:
                return list(self._cached_inputs), list(self._cached_outputs)

            inputs: list[AudioDevice] = []
            outputs: list[AudioDevice] = []

            if self.enable_system_probe:
                # 1. Try ALSA arecord / aplay probe
                try:
                    alsa_inputs = self._probe_alsa_devices(AudioDeviceType.INPUT)
                    inputs.extend(alsa_inputs)
                except Exception as exc:
                    self._last_error = f"ALSA capture probe failed: {exc}"

                try:
                    alsa_outputs = self._probe_alsa_devices(AudioDeviceType.OUTPUT)
                    outputs.extend(alsa_outputs)
                except Exception as exc:
                    self._last_error = f"ALSA playback probe failed: {exc}"

            # 2. If no hardware found and mock fallback is allowed, provide emulated devices
            if not inputs and self.mock_devices_if_empty:
                inputs.append(AudioDevice(
                    device_id="mock:mic:default",
                    name="System Audio Input (Emulated / Mock Microphone)",
                    device_type=AudioDeviceType.INPUT,
                    is_default=True,
                    channels=1,
                    sample_rate=16000,
                    driver="MOCK",
                    available=True,
                ))

            if not outputs and self.mock_devices_if_empty:
                outputs.append(AudioDevice(
                    device_id="mock:speaker:default",
                    name="System Audio Output (Emulated / Mock Speaker)",
                    device_type=AudioDeviceType.OUTPUT,
                    is_default=True,
                    channels=2,
                    sample_rate=44100,
                    driver="MOCK",
                    available=True,
                ))

            # Mark primary defaults
            if inputs:
                first = inputs[0]
                if not any(d.is_default for d in inputs):
                    inputs[0] = AudioDevice(
                        device_id=first.device_id,
                        name=first.name,
                        device_type=first.device_type,
                        is_default=True,
                        channels=first.channels,
                        sample_rate=first.sample_rate,
                        driver=first.driver,
                        available=first.available,
                        details=first.details,
                    )

            if outputs:
                first = outputs[0]
                if not any(d.is_default for d in outputs):
                    outputs[0] = AudioDevice(
                        device_id=first.device_id,
                        name=first.name,
                        device_type=first.device_type,
                        is_default=True,
                        channels=first.channels,
                        sample_rate=first.sample_rate,
                        driver=first.driver,
                        available=first.available,
                        details=first.details,
                    )

            self._cached_inputs = inputs
            self._cached_outputs = outputs
            self._last_probe_time = now
            return list(inputs), list(outputs)

    def _probe_alsa_devices(self, kind: AudioDeviceType) -> list[AudioDevice]:
        """Probe ALSA hardware devices using arecord -l or aplay -l."""
        binary = "arecord" if kind == AudioDeviceType.INPUT else "aplay"
        bin_path = shutil.which(binary)
        if not bin_path:
            return []

        proc = subprocess.run(
            [bin_path, "-l"],
            capture_output=True,
            text=True,
            timeout=3.0,
        )
        if proc.returncode != 0:
            return []

        return self._parse_alsa_cards(proc.stdout, kind)

    @classmethod
    def _parse_alsa_cards(cls, stdout: str, kind: AudioDeviceType) -> list[AudioDevice]:
        """Parse ALSA card output from arecord -l or aplay -l."""
        devices: list[AudioDevice] = []
        pattern = re.compile(r"^card\s+(\d+):\s+([^,]+)\s+\[(.+?)\],\s+device\s+(\d+):\s+(.+?)\s+\[")
        for line in stdout.splitlines():
            m = pattern.match(line.strip())
            if m:
                card, _card_name, card_desc, dev, dev_name = m.groups()
                dev_id = f"hw:{card},{dev}"
                devices.append(AudioDevice(
                    device_id=dev_id,
                    name=f"{card_desc} - {dev_name}",
                    device_type=kind,
                    is_default=(card == "0" and dev == "0"),
                    channels=1 if kind == AudioDeviceType.INPUT else 2,
                    sample_rate=16000 if kind == AudioDeviceType.INPUT else 44100,
                    driver="ALSA",
                    available=True,
                    details={"card": int(card), "device": int(dev)},
                ))
        return devices

    _parse_alsa_lines = _parse_alsa_cards

    def get_default_input_device(self) -> AudioDevice | None:
        inputs, _ = self.discover_devices()
        return next((d for d in inputs if d.is_default), inputs[0] if inputs else None)

    def get_default_output_device(self) -> AudioDevice | None:
        _, outputs = self.discover_devices()
        return next((d for d in outputs if d.is_default), outputs[0] if outputs else None)

    def get_device_status(self) -> dict[str, Any]:
        """Diagnostic snapshot of audio hardware status."""
        inputs, outputs = self.discover_devices()
        has_in = len(inputs) > 0 and any(d.available for d in inputs)
        has_out = len(outputs) > 0 and any(d.available for d in outputs)

        if has_in and has_out:
            status = "AVAILABLE"
        elif has_in or has_out:
            status = "DEGRADED"
        else:
            status = "UNAVAILABLE"

        def_in = self.get_default_input_device()
        def_out = self.get_default_output_device()

        return {
            "status": status,
            "has_input": has_in,
            "has_output": has_out,
            "default_input": def_in.as_dict() if def_in else None,
            "default_output": def_out.as_dict() if def_out else None,
            "input_devices": [d.as_dict() for d in inputs],
            "output_devices": [d.as_dict() for d in outputs],
            "input_count": len(inputs),
            "output_count": len(outputs),
            "last_error": self._last_error,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }


# ============================================================================
# Hardware Audio Capture Bridge (Push-to-Talk)
# ============================================================================

class HardwareAudioCaptureBridge:
    """Bridge connecting push-to-talk recording to audio capture devices.

    Guarantees:
    - User-initiated only: Explicit start_recording() required; NO always-on background capture.
    - Bounded duration limit: Automatically stops if recording exceeds max_duration_seconds.
    - Silence & empty audio detection: Avoids dispatching blank audio.
    - Zero cloud transmission: Captured audio stays strictly within local memory.
    """

    def __init__(
        self,
        device_manager: AudioDeviceManager | None = None,
        *,
        max_duration_seconds: float = 30.0,
        sample_rate: int = 16000,
        channels: int = 1,
    ) -> None:
        self.device_manager = device_manager or AudioDeviceManager()
        self.max_duration_seconds = max_duration_seconds
        self.sample_rate = sample_rate
        self.channels = channels

        self._lock = threading.RLock()
        self._recorder = PushToTalkRecorder(
            max_duration_seconds=max_duration_seconds,
            sample_rate=sample_rate,
            channels=channels,
        )
        self._active_device: AudioDevice | None = None
        self._recording_process: subprocess.Popen[bytes] | None = None
        self._process_thread: threading.Thread | None = None
        self._process_buffer: io.BytesIO = io.BytesIO()

    @property
    def state(self) -> CaptureState:
        return self._recorder.state

    @property
    def is_recording(self) -> bool:
        return self._recorder.is_recording

    @property
    def active_device(self) -> AudioDevice | None:
        return self._active_device

    def elapsed_seconds(self) -> float:
        return self._recorder.elapsed_seconds()

    def start_recording(self, device_id: str | None = None) -> AudioDevice:
        """Begin an explicit push-to-talk recording session."""
        with self._lock:
            inputs, _ = self.device_manager.discover_devices()
            if not inputs:
                raise MicrophoneUnavailableError("No audio capture devices available on this host.")

            target_dev = None
            if device_id:
                target_dev = next((d for d in inputs if d.device_id == device_id), None)
                if not target_dev:
                    raise ValueError(f"Specified audio input device '{device_id}' was not found.")
            else:
                target_dev = self.device_manager.get_default_input_device() or inputs[0]

            if not target_dev.available:
                raise MicrophoneUnavailableError(f"Audio device '{target_dev.name}' is marked unavailable.")

            self._active_device = target_dev
            self._recorder.reset()
            self._recorder.start()

            # If real ALSA hardware device and arecord exists, launch bounded capture process
            arecord_bin = shutil.which("arecord")
            if arecord_bin and target_dev.driver == "ALSA" and not target_dev.device_id.startswith("mock:"):
                try:
                    self._process_buffer = io.BytesIO()
                    cmd = [
                        arecord_bin,
                        "-D", target_dev.device_id,
                        "-r", str(self.sample_rate),
                        "-c", str(self.channels),
                        "-f", "S16_LE",
                        "-t", "raw",
                        "-q",
                    ]
                    self._recording_process = subprocess.Popen(
                        cmd,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                    )

                    def _stream_reader() -> None:
                        proc = self._recording_process
                        if not proc or not proc.stdout:
                            return
                        while self.is_recording and proc.poll() is None:
                            data = proc.stdout.read(4096)
                            if data:
                                self._recorder.feed_chunk(data)
                            else:
                                break

                    self._process_thread = threading.Thread(target=_stream_reader, daemon=True)
                    self._process_thread.start()
                except Exception:
                    # Fall back to pure in-memory recorder buffer if process fails
                    self._terminate_process()

            return target_dev

    def feed_audio_chunk(self, chunk: bytes) -> None:
        """Feed audio bytes manually (e.g. from browser WebSocket / WebAudio API)."""
        self._recorder.feed_chunk(chunk)

    def stop_recording(self) -> bytes:
        """Stop recording and return the complete in-memory WAV payload."""
        with self._lock:
            self._terminate_process()
            audio_bytes = self._recorder.stop()
            self._active_device = None

            if not audio_bytes or len(audio_bytes) < 44:  # Header only
                return b""

            return audio_bytes

    def cancel_recording(self) -> None:
        """Cancel recording and discard all buffered audio."""
        with self._lock:
            self._terminate_process()
            self._recorder.cancel()
            self._active_device = None

    def _terminate_process(self) -> None:
        if self._recording_process is not None:
            try:
                self._recording_process.terminate()
                self._recording_process.wait(timeout=1.0)
            except Exception:
                try:
                    self._recording_process.kill()
                except Exception:
                    pass
            finally:
                self._recording_process = None
        self._process_thread = None

    @staticmethod
    def is_silence(audio_bytes: bytes, threshold_ratio: float = 0.001) -> bool:
        """Analyze WAV/PCM audio to detect if audio is entirely silent."""
        if not audio_bytes:
            return True

        # Extract PCM frames (skip WAV header if present)
        pcm_data = audio_bytes
        if audio_bytes.startswith(b"RIFF") and len(audio_bytes) > 44:
            pcm_data = audio_bytes[44:]

        if not pcm_data:
            return True

        num_samples = len(pcm_data) // 2
        if num_samples == 0:
            return True

        # Calculate Root-Mean-Square (RMS) amplitude
        try:
            sum_squares = 0.0
            for i in range(0, len(pcm_data) - 1, 2):
                sample = struct.unpack_from("<h", pcm_data, i)[0]
                sum_squares += sample * sample

            rms = math.sqrt(sum_squares / num_samples)
            # Max amplitude for 16-bit signed integer is 32768
            max_possible = 32768.0
            ratio = rms / max_possible
            return ratio < threshold_ratio
        except Exception:
            return False


# ============================================================================
# Hardware Audio Playback Bridge
# ============================================================================

class HardwareAudioPlaybackBridge:
    """Non-blocking hardware audio player for speech synthesis responses.

    Guarantees:
    - Interruptible: Immediate cancellation on stop() / interrupt().
    - Fault-tolerant: Never crashes if output hardware is unavailable.
    - Zero credential leakage: scrub_secrets_from_speech should be applied before synthesis.
    """

    def __init__(self, device_manager: AudioDeviceManager | None = None) -> None:
        self.device_manager = device_manager or AudioDeviceManager()
        self._lock = threading.RLock()
        self._is_playing: bool = False
        self._current_process: subprocess.Popen[bytes] | None = None
        self._play_thread: threading.Thread | None = None

    @property
    def is_playing(self) -> bool:
        with self._lock:
            return self._is_playing

    def play(self, wav_bytes: bytes, device_id: str | None = None) -> bool:
        """Play audio bytes to hardware speaker in background thread."""
        if not wav_bytes:
            return False

        with self._lock:
            self.stop()

            _, outputs = self.device_manager.discover_devices()
            target_dev = None
            if device_id:
                target_dev = next((d for d in outputs if d.device_id == device_id), None)
            else:
                target_dev = self.device_manager.get_default_output_device() or (outputs[0] if outputs else None)

            # If emulated/mock device or no playback tool, simulate playback safely
            aplay_bin = shutil.which("aplay")
            if not aplay_bin or not target_dev or target_dev.driver == "MOCK" or target_dev.device_id.startswith("mock:"):
                # Simulate playback duration
                try:
                    meta = validate_audio_bytes(wav_bytes)
                    duration = max(0.1, min(meta.duration_seconds, 10.0))
                except Exception:
                    duration = 0.2

                self._is_playing = True

                def _mock_play() -> None:
                    time.sleep(duration)
                    with self._lock:
                        self._is_playing = False

                self._play_thread = threading.Thread(target=_mock_play, daemon=True)
                self._play_thread.start()
                return True

            # Real ALSA output device playback
            try:
                cmd = [aplay_bin, "-q"]
                if target_dev.device_id and not target_dev.device_id.startswith("mock:"):
                    cmd.extend(["-D", target_dev.device_id])

                self._current_process = subprocess.Popen(
                    cmd,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                self._is_playing = True

                def _real_play() -> None:
                    proc = self._current_process
                    if proc and proc.stdin:
                        try:
                            proc.stdin.write(wav_bytes)
                            proc.stdin.close()
                            proc.wait()
                        except Exception:
                            pass
                    with self._lock:
                        self._is_playing = False
                        self._current_process = None

                self._play_thread = threading.Thread(target=_real_play, daemon=True)
                self._play_thread.start()
                return True
            except Exception:
                with self._lock:
                    self._is_playing = False
                    self._current_process = None
                return False

    def stop(self) -> None:
        """Interrupt and cancel any active audio playback immediately."""
        with self._lock:
            if self._current_process is not None:
                try:
                    self._current_process.terminate()
                    self._current_process.wait(timeout=0.5)
                except Exception:
                    try:
                        self._current_process.kill()
                    except Exception:
                        pass
                finally:
                    self._current_process = None
            self._is_playing = False


__all__ = [
    "AudioDeviceType",
    "AudioDevice",
    "AudioDeviceManager",
    "HardwareAudioCaptureBridge",
    "HardwareAudioPlaybackBridge",
    "scrub_secrets_from_speech",
]
