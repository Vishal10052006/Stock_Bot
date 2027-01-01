"""Unit tests for centralized environment loading and configuration boundary."""

from __future__ import annotations

import os
from pathlib import Path
import pytest

from core.environment import load_environment
from market.data.ingestion.providers.upstox.config import UpstoxFeedConfig
from market.data.ingestion.providers.upstox.instrument_mapper import UpstoxInstrumentMapper
from scripts.validate_live_review_env import validate_live_review_environment
from trading.paper.upstox_history import UpstoxHistoryProvider


@pytest.fixture(autouse=True)
def isolate_environ(monkeypatch):
    """Ensure environment mutations do not leak across tests."""
    original = dict(os.environ)
    yield
    os.environ.clear()
    os.environ.update(original)


def test_load_environment_from_file(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("CUSTOM_TEST_VAR", raising=False)
    env_file = tmp_path / "custom.env"
    env_file.write_text("CUSTOM_TEST_VAR=loaded_value\n")

    loaded = load_environment(env_file)
    assert loaded is True
    assert os.getenv("CUSTOM_TEST_VAR") == "loaded_value"


def test_load_environment_does_not_override_existing_by_default(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("EXISTING_KEY", "initial_value")
    env_file = tmp_path / "test.env"
    env_file.write_text("EXISTING_KEY=new_file_value\n")

    loaded = load_environment(env_file, override=False)
    assert loaded is True
    assert os.getenv("EXISTING_KEY") == "initial_value"


def test_load_environment_override_when_explicitly_requested(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("EXISTING_KEY", "initial_value")
    env_file = tmp_path / "test.env"
    env_file.write_text("EXISTING_KEY=new_file_value\n")

    loaded = load_environment(env_file, override=True)
    assert loaded is True
    assert os.getenv("EXISTING_KEY") == "new_file_value"


def test_load_environment_returns_false_for_missing_file() -> None:
    missing_path = Path("/tmp/nonexistent_env_file_123456789.env")
    assert load_environment(missing_path) is False


def test_load_environment_via_env_var_pointer(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("TARGET_POINTER_VAR", raising=False)
    env_file = tmp_path / "pointer.env"
    env_file.write_text("TARGET_POINTER_VAR=pointer_works\n")

    monkeypatch.setenv("STOCK_BOT_ENV_FILE", str(env_file))
    loaded = load_environment()
    assert loaded is True
    assert os.getenv("TARGET_POINTER_VAR") == "pointer_works"


def test_upstox_feed_config_loads_from_explicit_env_file(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.delenv("UPSTOX_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("UPSTOX_FEED_MODE", raising=False)
    monkeypatch.delenv("UPSTOX_FEED_TIMEOUT_SECONDS", raising=False)
    monkeypatch.delenv("UPSTOX_FEED_TIMEOUT_SECONDS", raising=False)

    env_file = tmp_path / "upstox.env"
    env_file.write_text(
        "UPSTOX_ACCESS_TOKEN=test_token_from_file\n"
        "UPSTOX_FEED_MODE=ltpc\n"
        "UPSTOX_FEED_TIMEOUT_SECONDS=15\n"
    )

    config = UpstoxFeedConfig.from_env(env_file=env_file)
    assert config.access_token == "test_token_from_file"
    assert config.mode == "ltpc"
    assert config.timeout_seconds == 15.0


def test_upstox_history_provider_loads_from_explicit_env_file(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.delenv("UPSTOX_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("UPSTOX_HISTORY_LOOKBACK_DAYS", raising=False)

    env_file = tmp_path / "upstox_history.env"
    env_file.write_text(
        "UPSTOX_ACCESS_TOKEN=test_token_for_history\n"
        "UPSTOX_HISTORY_LOOKBACK_DAYS=7\n"
    )

    mapper = UpstoxInstrumentMapper({"RELIANCE": "NSE_EQ|INE002A01018"})
    provider = UpstoxHistoryProvider.from_env(mapper, env_file=env_file)
    assert provider.access_token == "test_token_for_history"
    assert provider.lookback_days == 7


def test_missing_credentials_fails_clearly(monkeypatch) -> None:
    monkeypatch.delenv("UPSTOX_ACCESS_TOKEN", raising=False)

    with pytest.raises(ValueError, match="UPSTOX_ACCESS_TOKEN is required"):
        UpstoxFeedConfig.from_env()

    mapper = UpstoxInstrumentMapper({"RELIANCE": "NSE_EQ|INE002A01018"})
    with pytest.raises(ValueError, match="UPSTOX_ACCESS_TOKEN is required"):
        UpstoxHistoryProvider.from_env(mapper)


def test_upstox_instrument_mapper_loads_from_explicit_env_file(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.delenv("UPSTOX_INSTRUMENT_MAP", raising=False)

    env_file = tmp_path / "upstox_mapper.env"
    env_file.write_text('UPSTOX_INSTRUMENT_MAP={"INFY":"NSE_EQ|INE009A01021"}\n')

    mapper = UpstoxInstrumentMapper.from_env(env_file=env_file)
    assert mapper.instrument_key("INFY") == "NSE_EQ|INE009A01021"


def test_load_environment_directory_path_returns_false(tmp_path: Path) -> None:
    # A directory path is not a file and should cleanly return False
    assert load_environment(tmp_path) is False


def test_load_environment_handles_missing_dotenv_module(monkeypatch) -> None:
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "dotenv":
            raise ImportError("No module named 'dotenv'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    assert load_environment() is False

