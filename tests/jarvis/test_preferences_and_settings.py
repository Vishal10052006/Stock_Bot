"""Comprehensive unit tests for Preferences and Autonomy Settings (Module H02)."""

from __future__ import annotations

from pathlib import Path
import pytest
import tempfile

from jarvis.core.permissions import AutonomyLevel
from jarvis.settings.preferences import (
    AutonomySettings,
    NotificationSettings,
    PreferencesManager,
    UserPreferences,
    VoiceSettings,
)
from jarvis.core.tools import ToolRegistry


def test_h02_preferences_defaults_and_updates():
    mgr = PreferencesManager()
    prefs = mgr.get_preferences()

    assert isinstance(prefs, UserPreferences)
    assert prefs.voice.language == "en-US"
    assert prefs.autonomy.default_level == AutonomyLevel.ASSISTED
    assert prefs.notifications.min_alert_severity == "INFO"

    # Update voice to Hindi
    updated = mgr.update_voice(language="hi-IN", volume=0.8)
    assert updated.voice.language == "hi-IN"
    assert updated.voice.volume == 0.8
    assert updated.voice.speech_rate == 175  # preserved

    # Update autonomy level
    updated_autonomy = mgr.update_autonomy(default_level=AutonomyLevel.AUTONOMOUS_RESEARCH)
    assert updated_autonomy.autonomy.default_level == AutonomyLevel.AUTONOMOUS_RESEARCH

    # Reset to defaults
    reset_prefs = mgr.reset_to_defaults()
    assert reset_prefs.voice.language == "en-US"
    assert reset_prefs.autonomy.default_level == AutonomyLevel.ASSISTED


def test_h02_preferences_persistence():
    with tempfile.TemporaryDirectory() as tmp_dir:
        pref_file = Path(tmp_dir) / "preferences.json"

        # Initialize manager with persistence file
        mgr1 = PreferencesManager(persistence_path=pref_file)
        mgr1.update_voice(language="hi-IN")
        mgr1.update_notifications(min_alert_severity="WARNING")

        assert pref_file.exists()

        # Re-initialize from persisted file
        mgr2 = PreferencesManager(persistence_path=pref_file)
        loaded = mgr2.get_preferences()
        assert loaded.voice.language == "hi-IN"
        assert loaded.notifications.min_alert_severity == "WARNING"


def test_h02_preferences_tool_registration():
    registry = ToolRegistry()
    mgr = PreferencesManager()
    mgr.register_tools(registry)

    registered = {t.name for t in registry.list_tools()}
    assert "preferences_query" in registered
    assert "preferences_update" in registered

    # Query via registry
    q_res = registry.execute("preferences_query", {})
    assert q_res.data["voice"]["language"] == "en-US"

    # Update via registry
    u_res = registry.execute("preferences_update", {"language": "hi-IN"})
    assert u_res.data["voice"]["language"] == "hi-IN"

