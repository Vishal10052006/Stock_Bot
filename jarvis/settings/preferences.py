"""Preferences and Autonomy Settings Manager for Module H02.

Manages voice settings, multilingual configuration (Hindi/English),
approved task allowlists, runtime autonomy boundaries, and notification rules.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
from pathlib import Path
from threading import RLock
from typing import Any, Mapping, Sequence

from jarvis.core.permissions import AutonomyLevel, PermissionTier
from jarvis.core.tools import ToolDefinition, ToolParameter, ToolRegistry


@dataclass(frozen=True, slots=True)
class VoiceSettings:
    """Multimodal voice and speech synthesis preferences."""

    enabled: bool = True
    engine: str = "mock"  # mock, piper, pyttsx3
    language: str = "en-US"  # en-US, hi-IN, en-IN
    speech_rate: int = 175
    volume: float = 0.9
    push_to_talk: bool = True

    def as_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "engine": self.engine,
            "language": self.language,
            "speech_rate": self.speech_rate,
            "volume": self.volume,
            "push_to_talk": self.push_to_talk,
        }


@dataclass(frozen=True, slots=True)
class AutonomySettings:
    """Permissions, task allowlists, and execution boundaries."""

    default_level: AutonomyLevel = AutonomyLevel.ASSISTED
    approved_tasks: tuple[str, ...] = (
        "market_status_lookup",
        "paper_portfolio_summary",
        "system_health_check",
        "research_corpus_query",
        "experiment_lineage_query",
        "system_telemetry_query",
        "system_disk_usage_query",
    )
    require_confirmation_for_destructive: bool = True
    max_concurrent_tasks: int = 4

    def as_dict(self) -> dict[str, Any]:
        return {
            "default_level": self.default_level.value,
            "approved_tasks": list(self.approved_tasks),
            "require_confirmation_for_destructive": self.require_confirmation_for_destructive,
            "max_concurrent_tasks": self.max_concurrent_tasks,
        }


@dataclass(frozen=True, slots=True)
class NotificationSettings:
    """Operator notification channels, severity filters, and mute controls."""

    desktop_notifications_enabled: bool = True
    sound_alerts_enabled: bool = True
    min_alert_severity: str = "INFO"  # INFO, WARNING, CRITICAL
    muted_categories: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "desktop_notifications_enabled": self.desktop_notifications_enabled,
            "sound_alerts_enabled": self.sound_alerts_enabled,
            "min_alert_severity": self.min_alert_severity,
            "muted_categories": list(self.muted_categories),
        }


@dataclass(frozen=True, slots=True)
class UserPreferences:
    """Root preference aggregate."""

    voice: VoiceSettings = field(default_factory=VoiceSettings)
    autonomy: AutonomySettings = field(default_factory=AutonomySettings)
    notifications: NotificationSettings = field(default_factory=NotificationSettings)
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def as_dict(self) -> dict[str, Any]:
        return {
            "voice": self.voice.as_dict(),
            "autonomy": self.autonomy.as_dict(),
            "notifications": self.notifications.as_dict(),
            "updated_at": self.updated_at.isoformat(),
        }


class PreferencesManager:
    """Thread-safe persistent preferences manager."""

    def __init__(self, persistence_path: Path | str | None = None) -> None:
        self._lock = RLock()
        self._persistence_path = Path(persistence_path) if persistence_path else None
        self._preferences = UserPreferences()
        if self._persistence_path and self._persistence_path.exists():
            self._load()

    def get_preferences(self) -> UserPreferences:
        with self._lock:
            return self._preferences

    def update_voice(
        self,
        *,
        enabled: bool | None = None,
        engine: str | None = None,
        language: str | None = None,
        speech_rate: int | None = None,
        volume: float | None = None,
        push_to_talk: bool | None = None,
    ) -> UserPreferences:
        """Update voice preferences."""
        with self._lock:
            curr = self._preferences.voice
            new_voice = VoiceSettings(
                enabled=enabled if enabled is not None else curr.enabled,
                engine=engine if engine is not None else curr.engine,
                language=language if language is not None else curr.language,
                speech_rate=speech_rate if speech_rate is not None else curr.speech_rate,
                volume=volume if volume is not None else curr.volume,
                push_to_talk=push_to_talk if push_to_talk is not None else curr.push_to_talk,
            )
            self._preferences = UserPreferences(
                voice=new_voice,
                autonomy=self._preferences.autonomy,
                notifications=self._preferences.notifications,
                updated_at=datetime.now(timezone.utc),
            )
            self._save()
            return self._preferences

    def update_autonomy(
        self,
        *,
        default_level: AutonomyLevel | None = None,
        approved_tasks: Sequence[str] | None = None,
        require_confirmation_for_destructive: bool | None = None,
        max_concurrent_tasks: int | None = None,
    ) -> UserPreferences:
        """Update autonomy and permission settings."""
        with self._lock:
            curr = self._preferences.autonomy
            new_autonomy = AutonomySettings(
                default_level=default_level if default_level is not None else curr.default_level,
                approved_tasks=tuple(approved_tasks) if approved_tasks is not None else curr.approved_tasks,
                require_confirmation_for_destructive=(
                    require_confirmation_for_destructive
                    if require_confirmation_for_destructive is not None
                    else curr.require_confirmation_for_destructive
                ),
                max_concurrent_tasks=(
                    max_concurrent_tasks if max_concurrent_tasks is not None else curr.max_concurrent_tasks
                ),
            )
            self._preferences = UserPreferences(
                voice=self._preferences.voice,
                autonomy=new_autonomy,
                notifications=self._preferences.notifications,
                updated_at=datetime.now(timezone.utc),
            )
            self._save()
            return self._preferences

    def update_notifications(
        self,
        *,
        desktop_notifications_enabled: bool | None = None,
        sound_alerts_enabled: bool | None = None,
        min_alert_severity: str | None = None,
        muted_categories: Sequence[str] | None = None,
    ) -> UserPreferences:
        """Update notification rules."""
        with self._lock:
            curr = self._preferences.notifications
            new_notifications = NotificationSettings(
                desktop_notifications_enabled=(
                    desktop_notifications_enabled
                    if desktop_notifications_enabled is not None
                    else curr.desktop_notifications_enabled
                ),
                sound_alerts_enabled=(
                    sound_alerts_enabled if sound_alerts_enabled is not None else curr.sound_alerts_enabled
                ),
                min_alert_severity=(
                    min_alert_severity if min_alert_severity is not None else curr.min_alert_severity
                ),
                muted_categories=(
                    tuple(muted_categories) if muted_categories is not None else curr.muted_categories
                ),
            )
            self._preferences = UserPreferences(
                voice=self._preferences.voice,
                autonomy=self._preferences.autonomy,
                notifications=new_notifications,
                updated_at=datetime.now(timezone.utc),
            )
            self._save()
            return self._preferences

    def reset_to_defaults(self) -> UserPreferences:
        """Reset all preferences to baseline defaults."""
        with self._lock:
            self._preferences = UserPreferences()
            self._save()
            return self._preferences

    def _save(self) -> None:
        if self._persistence_path:
            try:
                self._persistence_path.parent.mkdir(parents=True, exist_ok=True)
                self._persistence_path.write_text(
                    json.dumps(self._preferences.as_dict(), indent=2),
                    encoding="utf-8",
                )
            except OSError:
                pass

    def _load(self) -> None:
        if self._persistence_path and self._persistence_path.exists():
            try:
                data = json.loads(self._persistence_path.read_text(encoding="utf-8"))
                v_data = data.get("voice", {})
                a_data = data.get("autonomy", {})
                n_data = data.get("notifications", {})

                voice = VoiceSettings(
                    enabled=bool(v_data.get("enabled", True)),
                    engine=str(v_data.get("engine", "mock")),
                    language=str(v_data.get("language", "en-US")),
                    speech_rate=int(v_data.get("speech_rate", 175)),
                    volume=float(v_data.get("volume", 0.9)),
                    push_to_talk=bool(v_data.get("push_to_talk", True)),
                )
                autonomy = AutonomySettings(
                    default_level=AutonomyLevel(a_data.get("default_level", "ASSISTED")),
                    approved_tasks=tuple(a_data.get("approved_tasks", ())),
                    require_confirmation_for_destructive=bool(
                        a_data.get("require_confirmation_for_destructive", True)
                    ),
                    max_concurrent_tasks=int(a_data.get("max_concurrent_tasks", 4)),
                )
                notifications = NotificationSettings(
                    desktop_notifications_enabled=bool(n_data.get("desktop_notifications_enabled", True)),
                    sound_alerts_enabled=bool(n_data.get("sound_alerts_enabled", True)),
                    min_alert_severity=str(n_data.get("min_alert_severity", "INFO")),
                    muted_categories=tuple(n_data.get("muted_categories", ())),
                )
                self._preferences = UserPreferences(
                    voice=voice,
                    autonomy=autonomy,
                    notifications=notifications,
                )
            except Exception:
                self._preferences = UserPreferences()

    def register_tools(self, registry: ToolRegistry) -> None:
        """Register Module H02 tools with the Jarvis ToolRegistry."""

        def get_pref_handler(params: Mapping[str, Any]) -> dict[str, Any]:
            return self.get_preferences().as_dict()

        def update_pref_handler(params: Mapping[str, Any]) -> dict[str, Any]:
            lang = params.get("language")
            if lang:
                self.update_voice(language=str(lang))
            level = params.get("autonomy_level")
            if level:
                try:
                    self.update_autonomy(default_level=AutonomyLevel(str(level).upper()))
                except ValueError:
                    pass
            return self.get_preferences().as_dict()

        registry.register(
            ToolDefinition(
                tool_id="preferences_query",
                name="preferences_query",
                description="Query user preferences for voice, language, autonomy level, and notifications.",
                tier=PermissionTier.READ_ONLY_OBSERVATION,
                parameters=(),
                handler=get_pref_handler,
                is_idempotent=True,
            )
        )

        registry.register(
            ToolDefinition(
                tool_id="preferences_update",
                name="preferences_update",
                description="Update user settings such as language (en-US, hi-IN) or autonomy level.",
                tier=PermissionTier.DESKTOP_SYSTEM,
                parameters=(
                    ToolParameter("language", str, "Optional language code (e.g. en-US, hi-IN)", required=False, default=None),
                    ToolParameter("autonomy_level", str, "Optional autonomy level (READ_ONLY, ASSISTED, AUTONOMOUS_RESEARCH)", required=False, default=None),
                ),
                handler=update_pref_handler,
                is_idempotent=False,
            )
        )

