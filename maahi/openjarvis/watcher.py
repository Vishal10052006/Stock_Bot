"""Autonomous server-side scalping watcher with native Ubuntu speaker TTS, notify-send, and Telegram."""

from __future__ import annotations

import logging
import os
from pathlib import Path
import shutil
import subprocess
import threading
import time
from typing import Any, Callable

logger = logging.getLogger(__name__)


def detect_tts_binary() -> str | None:
    """Auto-detect available Linux speaker TTS CLI (spd-say > espeak-ng > espeak)."""
    for binary in ("spd-say", "espeak-ng", "espeak"):
        found = shutil.which(binary)
        if found:
            return found
    return None


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


class _NativeLinuxSpeaker:
    """Non-blocking native Linux speaker wrapper (never crashes without audio)."""

    def __init__(self, binary: str | None = None) -> None:
        self.binary = binary if binary is not None else detect_tts_binary()
        self._last_proc: subprocess.Popen[Any] | None = None

    def speak(self, text: str) -> bool:
        clean = str(text or "").strip()
        if not clean or not self.binary:
            return False
        name = Path(self.binary).name
        if name == "spd-say":
            cmd = [self.binary, "-r", "-10", clean]
        elif name in {"espeak-ng", "espeak"}:
            cmd = [self.binary, "-s", "155", clean]
        else:
            cmd = [self.binary, clean]
        try:
            # Reap completed prior process handle if any.
            if self._last_proc is not None and self._last_proc.poll() is not None:
                self._last_proc = None
            self._last_proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        except Exception as exc:
            logger.debug("Native TTS invocation failed: %s", exc)
            return False

    def cancel(self) -> None:
        if not self.binary:
            return
        name = Path(self.binary).name
        try:
            if name == "spd-say":
                subprocess.Popen(
                    [self.binary, "-C"],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            elif self._last_proc is not None and self._last_proc.poll() is None:
                self._last_proc.terminate()
        except Exception:
            pass


def _default_notify_send(title: str, body: str) -> bool:
    bin_path = shutil.which("notify-send")
    if not bin_path:
        return False
    try:
        subprocess.Popen(
            [bin_path, "-u", "critical", str(title), str(body)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return True
    except Exception as exc:
        logger.debug("notify-send failed: %s", exc)
        return False


def _default_telegram_send(title: str, body: str) -> bool:
    try:
        from jarvis.tasks.notifications import Notification, NotificationType, TelegramBotSink

        sink = TelegramBotSink.from_env()
        if sink is None:
            return False
        notif = Notification(
            title=str(title),
            message=str(body),
            notification_type=NotificationType.MARKET_ALERT,
            metadata={"telegram": True, "source": "maahi_autonomous_watcher"},
        )
        return bool(sink.deliver(notif))
    except Exception as exc:
        logger.debug("Telegram scalp alert failed: %s", exc)
        return False


class AutonomousScalpWatcher:
    """Zero-command daemon loop polling agent.build_scalp_alert() with native Ubuntu speaker TTS.

    Guarantees:
    - Zero LLM calls (calls deterministic build_scalp_alert() only).
    - Never crashes if audio device, notify-send, or Telegram are unavailable.
    - Stops scanning during FOCUS_MODE and speaks focus milestones directly through speakers.
    - Auto-caps repeats (default 12) and honors acknowledge(alert_id) immediately.
    """

    def __init__(
        self,
        agent: Any,
        *,
        poll_interval_sec: float = 5.0,
        repeat_interval_sec: float = 4.0,
        max_repeats: int = 12,
        ack_ttl_sec: float = 300.0,
        speaker_enabled: bool | None = None,
        speaker_fn: Callable[[str], Any] | None = None,
        cancel_fn: Callable[[], Any] | None = None,
        notify_fn: Callable[[str, str], Any] | None = None,
        telegram_fn: Callable[[str, str], Any] | None = None,
        clock_fn: Callable[[], float] | None = None,
    ) -> None:
        self.agent = agent
        self.poll_interval_sec = max(0.05, float(poll_interval_sec))
        self.repeat_interval_sec = max(0.05, float(repeat_interval_sec))
        self.max_repeats = max(1, int(max_repeats))
        self.ack_ttl_sec = max(10.0, float(ack_ttl_sec))
        self.speaker_enabled = (
            _env_bool("MAAHI_SERVER_SPEAKER_ALARM", True)
            if speaker_enabled is None
            else bool(speaker_enabled)
        )
        self._speaker = _NativeLinuxSpeaker() if speaker_fn is None else None
        self._speaker_fn = speaker_fn if speaker_fn is not None else self._speaker.speak
        self._cancel_fn = cancel_fn if cancel_fn is not None else (self._speaker.cancel if self._speaker else None)
        self._notify_fn = notify_fn if notify_fn is not None else _default_notify_send
        self._telegram_fn = telegram_fn if telegram_fn is not None else _default_telegram_send
        self._clock_fn = clock_fn or time.monotonic

        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: threading.Thread | None = None

        self._acknowledged_scan_ids: dict[str, float] = {}
        self._acknowledged_focus_ids: set[str] = set()
        self._notified_ids: set[str] = set()

        self._active_alarm_id: str | None = None
        self._active_alarm_kind: str = ""  # "scan" | "focus_urgent"
        self._active_alarm_text: str = ""
        self._alarm_repeats: int = 0
        self._alarm_next_ts: float = 0.0
        self._last_mode: str = "IDLE"
        self._last_poll_ts: float = 0.0
        self._total_speaks: int = 0

    @property
    def tts_binary(self) -> str | None:
        return self._speaker.binary if self._speaker is not None else "custom_speaker"

    @property
    def server_audio_active(self) -> bool:
        if not self.speaker_enabled:
            return False
        if self._speaker is not None:
            return self._speaker.binary is not None
        return True

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._wake_event.clear()
            self._thread = threading.Thread(
                target=self._loop,
                name="maahi-autonomous-scalp-watcher",
                daemon=True,
            )
            self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self._stop_event.set()
        self._wake_event.set()
        th = self._thread
        if th is not None and th.is_alive():
            th.join(timeout=timeout)
        self._clear_alarm(cancel_audio=True)

    def _clear_alarm(self, *, cancel_audio: bool = False) -> bool:
        with self._lock:
            was_active = self._active_alarm_id is not None
            self._active_alarm_id = None
            self._active_alarm_kind = ""
            self._active_alarm_text = ""
            self._alarm_repeats = 0
            self._alarm_next_ts = 0.0
        if cancel_audio and self._cancel_fn is not None:
            try:
                self._cancel_fn()
            except Exception:
                pass
        return was_active

    def acknowledge(self, alert_id: str | None = None) -> dict[str, Any]:
        now = self._clock_fn()
        aid = str(alert_id or "").strip()
        stopped = False
        with self._lock:
            if aid:
                self._acknowledged_scan_ids[aid] = now + self.ack_ttl_sec
                self._acknowledged_focus_ids.add(aid)
                if self._active_alarm_id == aid:
                    self._active_alarm_id = None
                    self._active_alarm_kind = ""
                    self._active_alarm_text = ""
                    self._alarm_repeats = 0
                    self._alarm_next_ts = 0.0
                    stopped = True
            else:
                if self._active_alarm_id is not None:
                    cur_id = self._active_alarm_id
                    if self._active_alarm_kind == "focus_urgent":
                        self._acknowledged_focus_ids.add(cur_id)
                    else:
                        self._acknowledged_scan_ids[cur_id] = now + self.ack_ttl_sec
                    self._active_alarm_id = None
                    self._active_alarm_kind = ""
                    self._active_alarm_text = ""
                    self._alarm_repeats = 0
                    self._alarm_next_ts = 0.0
                    stopped = True
        if stopped and self._cancel_fn is not None:
            try:
                self._cancel_fn()
            except Exception:
                pass
        self._wake_event.set()
        return {
            "ok": True,
            "acknowledged_id": aid or None,
            "stopped": stopped,
            "server_audio_active": self.server_audio_active,
        }

    def _safe_speak(self, text: str) -> None:
        if not self.speaker_enabled or not text:
            return
        try:
            self._speaker_fn(text)
            with self._lock:
                self._total_speaks += 1
        except Exception as exc:
            logger.debug("Speaker callback failed: %s", exc)

    def _safe_notify_once(self, event_id: str, title: str, body: str) -> None:
        with self._lock:
            if event_id in self._notified_ids:
                return
            self._notified_ids.add(event_id)
        try:
            self._notify_fn(title, body)
        except Exception as exc:
            logger.debug("Desktop notify callback failed: %s", exc)
        try:
            self._telegram_fn(title, body)
        except Exception as exc:
            logger.debug("Telegram callback failed: %s", exc)

    def run_once(self, *, force_poll: bool = True) -> dict[str, Any]:
        """Execute one deterministic poll and/or repeat tick."""
        now = self._clock_fn()

        # First handle any pending scheduled repeat even between full polls.
        due_text = ""
        due_id = ""
        due_kind = ""
        with self._lock:
            expired = [k for k, exp in self._acknowledged_scan_ids.items() if exp <= now]
            for k in expired:
                del self._acknowledged_scan_ids[k]
            should_poll = force_poll or (now - self._last_poll_ts >= self.poll_interval_sec)

        alert: dict[str, Any] | None = None
        if should_poll:
            try:
                alert = self.agent.build_scalp_alert()
            except Exception as exc:
                logger.debug("AutonomousScalpWatcher poll error: %s", exc)
                return {"ok": False, "error": str(exc)}
            with self._lock:
                self._last_poll_ts = now
                self._last_mode = str(alert.get("mode") or "SNIPER_SCAN")

            mode = str(alert.get("mode") or "SNIPER_SCAN")
            if mode == "FOCUS_MODE":
                trade = alert.get("active_trade") or {}
                ev_id = str(trade.get("alert_event_id") or "")
                spoken = str(alert.get("focus_spoken_alert") or trade.get("focus_spoken_alert") or "")
                action = str(trade.get("suggested_action") or "HOLD")
                if spoken and ev_id:
                    sym = str(trade.get("symbol") or "").upper()
                    self._safe_notify_once(ev_id, f"FOCUS: {sym} {action}", spoken)
                    with self._lock:
                        already_acked = ev_id in self._acknowledged_focus_ids
                    if not already_acked:
                        if action in {"EXIT_TARGET_HIT", "EXIT_SL_HIT"}:
                            with self._lock:
                                if self._active_alarm_id != ev_id:
                                    self._active_alarm_id = ev_id
                                    self._active_alarm_kind = "focus_urgent"
                                    self._active_alarm_text = spoken
                                    self._alarm_repeats = 0
                                    self._alarm_next_ts = now
                        else:
                            # One-shot focus milestone (BE / OFI warning / time stop)
                            with self._lock:
                                self._acknowledged_focus_ids.add(ev_id)
                                if self._active_alarm_kind == "scan":
                                    self._active_alarm_id = None
                                    self._active_alarm_kind = ""
                                    self._active_alarm_text = ""
                                    self._alarm_repeats = 0
                                    self._alarm_next_ts = 0.0
                            self._safe_speak(spoken)
                else:
                    # No active milestone on this tick -> clear any old scan alarm
                    with self._lock:
                        if self._active_alarm_kind == "scan":
                            self._active_alarm_id = None
                            self._active_alarm_kind = ""
                            self._active_alarm_text = ""
                            self._alarm_repeats = 0
                            self._alarm_next_ts = 0.0

            elif mode == "SNIPER_SCAN" and alert.get("has_opportunity") and alert.get("alert_id"):
                alert_id = str(alert["alert_id"])
                spoken = str(alert.get("spoken_alert") or "Scalp found! Scalp found!")
                opps = list(alert.get("opportunities") or [])
                detail = ", ".join(
                    f"{str(o.get('symbol') or '').upper()} {str(o.get('signal') or 'BUY').upper()} @ {o.get('ltp')}"
                    for o in opps[:3]
                )
                with self._lock:
                    acked = alert_id in self._acknowledged_scan_ids
                if not acked:
                    self._safe_notify_once(alert_id, "🚨 SCALP FOUND", detail or spoken)
                    with self._lock:
                        if self._active_alarm_id != alert_id:
                            self._active_alarm_id = alert_id
                            self._active_alarm_kind = "scan"
                            self._active_alarm_text = spoken
                            self._alarm_repeats = 0
                            self._alarm_next_ts = now
                else:
                    self._clear_alarm(cancel_audio=False)
            else:
                # DAILY_CAP_REACHED or no actionable opportunity -> clear repeating alarm.
                self._clear_alarm(cancel_audio=False)

        # Check if repeating alarm is due now
        cap_hit = False
        with self._lock:
            if (
                self._active_alarm_id is not None
                and self._active_alarm_text
                and now >= self._alarm_next_ts
            ):
                if self._alarm_repeats >= self.max_repeats:
                    if self._active_alarm_kind == "focus_urgent":
                        self._acknowledged_focus_ids.add(self._active_alarm_id)
                    else:
                        self._acknowledged_scan_ids[self._active_alarm_id] = now + self.ack_ttl_sec
                    self._active_alarm_id = None
                    self._active_alarm_kind = ""
                    self._active_alarm_text = ""
                    self._alarm_repeats = 0
                    self._alarm_next_ts = 0.0
                    cap_hit = True
                else:
                    due_id = self._active_alarm_id
                    due_kind = self._active_alarm_kind
                    due_text = self._active_alarm_text
                    self._alarm_repeats += 1
                    self._alarm_next_ts = now + self.repeat_interval_sec

        if due_text:
            self._safe_speak(due_text)

        return {
            "ok": True,
            "mode": self._last_mode,
            "spoke": bool(due_text),
            "alarm_id": due_id or None,
            "alarm_kind": due_kind or None,
            "cap_reached": cap_hit,
            "status": self.status(),
        }

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.run_once(force_poll=False)
            except Exception as exc:
                logger.debug("AutonomousScalpWatcher loop error: %s", exc)
            now = self._clock_fn()
            with self._lock:
                next_poll_in = max(0.05, self.poll_interval_sec - (now - self._last_poll_ts))
                if self._active_alarm_id is not None and self._alarm_next_ts > 0:
                    next_rep_in = max(0.05, self._alarm_next_ts - now)
                    wait_sec = min(next_poll_in, next_rep_in)
                else:
                    wait_sec = next_poll_in
            self._wake_event.wait(timeout=wait_sec)
            self._wake_event.clear()

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "running": bool(self._thread is not None and self._thread.is_alive()),
                "speaker_enabled": self.speaker_enabled,
                "tts_binary": self.tts_binary,
                "server_audio_active": self.server_audio_active,
                "active_alarm_id": self._active_alarm_id,
                "active_alarm_kind": self._active_alarm_kind,
                "alarm_repeats": self._alarm_repeats,
                "max_repeats": self.max_repeats,
                "last_mode": self._last_mode,
                "total_speaks": self._total_speaks,
                "acknowledged_scan_count": len(self._acknowledged_scan_ids),
            }
