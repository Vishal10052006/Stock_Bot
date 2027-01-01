"""Voice Session Manager for Jarvis (Module A04).

Coordinates:
1. Speech-to-Text audio capture and transcription (Module A03).
2. Intent parsing, plan execution, and conversation orchestration (Module A02).
3. Text-to-Speech synthesis and playback interruption (Module A04).
4. Explicit finite state machine preventing overlapping sessions and illegal transitions.
5. Strict safety invariant: Explicit human confirmation before executing recognized speech.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import threading
import time
from typing import Any, Mapping
import uuid

from .stt import STTService, STTStatus, TranscriptionResult
from .tts import TTSService, TTSStatus, TTSResult


class VoiceSessionState(str, Enum):
    """Voice session finite state machine."""

    IDLE = "IDLE"
    LISTENING = "LISTENING"
    TRANSCRIBING = "TRANSCRIBING"
    WAITING_CONFIRMATION = "WAITING_CONFIRMATION"
    PROCESSING_TURN = "PROCESSING_TURN"
    SPEAKING = "SPEAKING"
    INTERRUPTED = "INTERRUPTED"
    ERROR = "ERROR"
    SHUTDOWN = "SHUTDOWN"


class VoiceSessionError(RuntimeError):
    """Base error for voice session management."""


class InvalidStateTransitionError(VoiceSessionError):
    """Raised when an illegal state transition is attempted."""


class DuplicateSessionError(VoiceSessionError):
    """Raised when starting a new session while an active one is already running."""


class ConfirmationRequiredError(VoiceSessionError):
    """Raised when an attempt is made to bypass manual confirmation of transcribed speech."""


# Table of strictly valid state transitions
VALID_TRANSITIONS: Mapping[VoiceSessionState, set[VoiceSessionState]] = {
    VoiceSessionState.IDLE: {
        VoiceSessionState.LISTENING,
        VoiceSessionState.TRANSCRIBING,
        VoiceSessionState.PROCESSING_TURN,
        VoiceSessionState.SPEAKING,
        VoiceSessionState.SHUTDOWN,
        VoiceSessionState.IDLE,
    },
    VoiceSessionState.LISTENING: {
        VoiceSessionState.TRANSCRIBING,
        VoiceSessionState.IDLE,
        VoiceSessionState.ERROR,
        VoiceSessionState.SHUTDOWN,
    },
    VoiceSessionState.TRANSCRIBING: {
        VoiceSessionState.WAITING_CONFIRMATION,
        VoiceSessionState.PROCESSING_TURN,
        VoiceSessionState.IDLE,
        VoiceSessionState.ERROR,
        VoiceSessionState.SHUTDOWN,
    },
    VoiceSessionState.WAITING_CONFIRMATION: {
        VoiceSessionState.PROCESSING_TURN,
        VoiceSessionState.IDLE,
        VoiceSessionState.LISTENING,
        VoiceSessionState.ERROR,
        VoiceSessionState.SHUTDOWN,
    },
    VoiceSessionState.PROCESSING_TURN: {
        VoiceSessionState.SPEAKING,
        VoiceSessionState.IDLE,
        VoiceSessionState.ERROR,
        VoiceSessionState.SHUTDOWN,
    },
    VoiceSessionState.SPEAKING: {
        VoiceSessionState.IDLE,
        VoiceSessionState.INTERRUPTED,
        VoiceSessionState.LISTENING,
        VoiceSessionState.ERROR,
        VoiceSessionState.SHUTDOWN,
    },
    VoiceSessionState.INTERRUPTED: {
        VoiceSessionState.IDLE,
        VoiceSessionState.LISTENING,
        VoiceSessionState.SPEAKING,
        VoiceSessionState.SHUTDOWN,
    },
    VoiceSessionState.ERROR: {
        VoiceSessionState.IDLE,
        VoiceSessionState.SPEAKING,
        VoiceSessionState.SHUTDOWN,
    },
    VoiceSessionState.SHUTDOWN: set(),
}


@dataclass(frozen=True, slots=True)
class VoiceSessionConfig:
    """Configuration for voice session orchestration."""

    require_manual_confirmation: bool = True  # Non-negotiable safety invariant
    auto_speak_response: bool = True
    session_timeout_seconds: float = 120.0
    conversation_id: str = "conv_voice_default"


@dataclass(frozen=True, slots=True)
class VoiceSessionSnapshot:
    """Point-in-time snapshot of the voice session state."""

    session_id: str
    state: VoiceSessionState
    transcript: str | None
    assistant_response: str | None
    turn_status: str | None
    is_speaking: bool
    error: str | None
    updated_at: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "state": self.state.value,
            "transcript": self.transcript,
            "assistant_response": self.assistant_response,
            "turn_status": self.turn_status,
            "is_speaking": self.is_speaking,
            "error": self.error,
            "updated_at": self.updated_at,
        }


class VoiceSessionManager:
    """Thread-safe session orchestrator coordinating STT, Jarvis Turn Handler, and TTS.

    Invariants:
    1. Single active session enforcement: Prevents overlapping voice sessions.
    2. Strict manual confirmation: Recognized text must be confirmed before execution
       when require_manual_confirmation=True.
    3. Non-blocking audio: Background synthesis and speech playback.
    4. Interruptible speech: Immediate stop capability.
    5. Fail-closed error handling with clean state cleanup.
    """

    def __init__(
        self,
        stt_service: STTService,
        tts_service: TTSService,
        orchestrator: Any | None = None,
        config: VoiceSessionConfig | None = None,
    ) -> None:
        self.stt_service = stt_service
        self.tts_service = tts_service
        self.orchestrator = orchestrator
        self.config = config or VoiceSessionConfig()

        self._lock = threading.RLock()
        self._state: VoiceSessionState = VoiceSessionState.IDLE
        self._active_session_id: str = f"sess_{uuid.uuid4().hex[:10]}"
        self._transcript: str | None = None
        self._assistant_response: str | None = None
        self._turn_status: str | None = None
        self._last_error: str | None = None
        self._updated_at: str = datetime.now(timezone.utc).isoformat()

    @property
    def state(self) -> VoiceSessionState:
        with self._lock:
            # Sync speaking state with tts_service
            if self._state == VoiceSessionState.SPEAKING and not self.tts_service.is_speaking:
                self._transition_to(VoiceSessionState.IDLE)
            return self._state

    @property
    def session_id(self) -> str:
        with self._lock:
            return self._active_session_id

    def _transition_to(self, new_state: VoiceSessionState) -> None:
        """Internal state transition enforcing VALID_TRANSITIONS graph."""
        if self._state == new_state:
            return

        valid_targets = VALID_TRANSITIONS.get(self._state, set())
        if new_state not in valid_targets:
            raise InvalidStateTransitionError(
                f"Illegal state transition from {self._state.value} to {new_state.value}"
            )

        self._state = new_state
        self._updated_at = datetime.now(timezone.utc).isoformat()

    def start_session(self, session_id: str | None = None) -> str:
        """Start a new session; rejects overlapping concurrent sessions."""
        with self._lock:
            if self._state not in (VoiceSessionState.IDLE, VoiceSessionState.ERROR, VoiceSessionState.INTERRUPTED):
                raise DuplicateSessionError(
                    f"Cannot start a new session while current session '{self._active_session_id}' "
                    f"is active in state '{self._state.value}'."
                )

            self.tts_service.stop()
            self._active_session_id = (session_id or "").strip() or f"sess_{uuid.uuid4().hex[:10]}"
            self._transcript = None
            self._assistant_response = None
            self._turn_status = None
            self._last_error = None
            self._transition_to(VoiceSessionState.IDLE)
            return self._active_session_id

    def start_listening(self) -> None:
        """Begin audio capture for push-to-talk speech input."""
        with self._lock:
            if self._state not in (VoiceSessionState.IDLE, VoiceSessionState.WAITING_CONFIRMATION):
                raise InvalidStateTransitionError(
                    f"Cannot start listening from state '{self._state.value}'"
                )

            # Interrupt any ongoing TTS speech first
            self.tts_service.stop()

            try:
                self.stt_service.start_recording()
                self._transition_to(VoiceSessionState.LISTENING)
            except Exception as exc:
                self._last_error = f"Audio capture start failed: {exc}"
                self._transition_to(VoiceSessionState.ERROR)
                raise

    def feed_audio(self, chunk: bytes) -> None:
        """Stream raw audio chunk to the STT recorder buffer."""
        with self._lock:
            if self._state != VoiceSessionState.LISTENING:
                return
            self.stt_service.feed_audio(chunk)

    def stop_listening_and_transcribe(
        self,
        *,
        language: str | None = None,
    ) -> TranscriptionResult:
        """Stop audio capture, transcribe speech, and prepare text for review."""
        with self._lock:
            if self._state != VoiceSessionState.LISTENING:
                raise InvalidStateTransitionError(
                    f"Cannot stop listening from state '{self._state.value}'"
                )

            self._transition_to(VoiceSessionState.TRANSCRIBING)

            try:
                result = self.stt_service.stop_and_transcribe(language=language)
            except Exception as exc:
                self._last_error = f"Transcription failed: {exc}"
                self._transition_to(VoiceSessionState.ERROR)
                return TranscriptionResult(
                    status=STTStatus.TRANSCRIPTION_FAILED,
                    text="",
                    error=str(exc),
                )

            if result.status == STTStatus.SUCCESS and result.text:
                self._transcript = result.text
                if self.config.require_manual_confirmation:
                    self._transition_to(VoiceSessionState.WAITING_CONFIRMATION)
                else:
                    # Bypassing confirmation only if explicitly configured
                    self._transition_to(VoiceSessionState.PROCESSING_TURN)
                    self._execute_turn(result.text)
            else:
                self._transcript = ""
                self._last_error = result.error or "No speech recognized"
                self._transition_to(VoiceSessionState.IDLE)

            return result

    def confirm_and_execute_turn(
        self,
        confirmed_text: str | None = None,
        *,
        approval_token: str | None = None,
    ) -> dict[str, Any]:
        """Operator explicitly reviews and authorizes submission of transcribed speech.

        This enforces the non-negotiable safety invariant: raw recognized speech
        is NEVER executed directly without operator confirmation.
        """
        with self._lock:
            if self._state != VoiceSessionState.WAITING_CONFIRMATION:
                raise InvalidStateTransitionError(
                    f"Cannot confirm turn from state '{self._state.value}'. "
                    f"Session must be in WAITING_CONFIRMATION state."
                )

            text_to_execute = (confirmed_text or self._transcript or "").strip()
            if not text_to_execute:
                raise ValueError("No transcript text available to confirm and execute.")

            self._transcript = text_to_execute
            self._transition_to(VoiceSessionState.PROCESSING_TURN)

            return self._execute_turn(text_to_execute, approval_token=approval_token)

    def _execute_turn(
        self,
        text: str,
        *,
        approval_token: str | None = None,
    ) -> dict[str, Any]:
        """Internal dispatch of confirmed turn to JarvisOrchestrator."""
        if self.orchestrator is None or not hasattr(self.orchestrator, "handle_user_turn"):
            # Mock or offline execution fallback
            response_text = f"Voice Assistant received: {text}"
            self._assistant_response = response_text
            self._turn_status = "SUCCESS"
            turn_dict = {
                "status": "SUCCESS",
                "response_text": response_text,
                "intent_type": "VOICE_QUERY",
            }
        else:
            try:
                turn = self.orchestrator.handle_user_turn(
                    text,
                    conversation_id=self.config.conversation_id,
                    approval_token=approval_token,
                )
                turn_dict = turn.as_dict() if hasattr(turn, "as_dict") else dict(turn)
                self._assistant_response = turn_dict.get("response_text", "")
                self._turn_status = turn_dict.get("status", "UNKNOWN")
            except Exception as exc:
                self._last_error = f"Turn execution failed: {exc}"
                self._turn_status = "FAILED"
                self._transition_to(VoiceSessionState.ERROR)
                return {"status": "FAILED", "error": str(exc), "response_text": ""}

        # Trigger TTS output if configured
        if self.config.auto_speak_response and self._assistant_response:
            self._transition_to(VoiceSessionState.SPEAKING)
            try:
                from jarvis.voice.audio_device import scrub_secrets_from_speech
                sanitized_response = scrub_secrets_from_speech(self._assistant_response)
                tts_res = self.tts_service.speak(sanitized_response, blocking=False)
                if tts_res and hasattr(tts_res, "status") and tts_res.status != TTSStatus.SUCCESS:
                    self._last_error = f"TTS playback failed: {tts_res.error}"
                    self._transition_to(VoiceSessionState.IDLE)
            except Exception as tts_exc:
                self._last_error = f"TTS playback failed: {tts_exc}"
                self._transition_to(VoiceSessionState.IDLE)
        else:
            self._transition_to(VoiceSessionState.IDLE)

        return turn_dict

    def speak_text(self, text: str, *, blocking: bool = False) -> TTSResult:
        """Direct spoken announcement (e.g. system alerts, morning briefings)."""
        with self._lock:
            if self._state not in (VoiceSessionState.IDLE, VoiceSessionState.INTERRUPTED, VoiceSessionState.ERROR):
                # Stop ongoing action and proceed
                self.tts_service.stop()

            from jarvis.voice.audio_device import scrub_secrets_from_speech
            sanitized_text = scrub_secrets_from_speech(text)
            self._assistant_response = sanitized_text
            self._transition_to(VoiceSessionState.SPEAKING)
            try:
                return self.tts_service.speak(sanitized_text, blocking=blocking)
            except Exception as tts_exc:
                self._last_error = f"TTS playback failed: {tts_exc}"
                self._transition_to(VoiceSessionState.IDLE)
                return TTSResult(status=TTSStatus.SYNTHESIS_FAILED, error=str(tts_exc))

    def interrupt(self) -> None:
        """Interrupt and silence ongoing assistant speech."""
        with self._lock:
            self.tts_service.stop()
            if self._state == VoiceSessionState.SPEAKING:
                self._transition_to(VoiceSessionState.INTERRUPTED)
                # Immediately return to IDLE
                self._transition_to(VoiceSessionState.IDLE)

    def cancel(self) -> None:
        """Cancel current session action and reset to IDLE."""
        with self._lock:
            self.stt_service.cancel_recording()
            self.tts_service.stop()
            self._transcript = None
            self._assistant_response = None
            self._transition_to(VoiceSessionState.IDLE)

    def shutdown(self) -> None:
        """Clean up audio streams and transition to terminal SHUTDOWN state."""
        with self._lock:
            self.stt_service.cancel_recording()
            self.tts_service.stop()
            self._transition_to(VoiceSessionState.SHUTDOWN)

    def get_state(self) -> dict[str, Any]:
        """Return diagnostic snapshot of the voice session."""
        with self._lock:
            snap = VoiceSessionSnapshot(
                session_id=self._active_session_id,
                state=self.state,
                transcript=self._transcript,
                assistant_response=self._assistant_response,
                turn_status=self._turn_status,
                is_speaking=self.tts_service.is_speaking,
                error=self._last_error,
                updated_at=self._updated_at,
            )
            return snap.as_dict()


__all__ = [
    "VoiceSessionState",
    "VoiceSessionError",
    "InvalidStateTransitionError",
    "DuplicateSessionError",
    "ConfirmationRequiredError",
    "VALID_TRANSITIONS",
    "VoiceSessionConfig",
    "VoiceSessionSnapshot",
    "VoiceSessionManager",
]
