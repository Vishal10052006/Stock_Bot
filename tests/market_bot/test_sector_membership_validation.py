"""Point-in-time sector membership input validation tests."""
import pandas as pd
import pytest

from market.bot.validation_pipeline import validate_sector_membership


def test_membership_rejects_duplicate_timestamp_symbol_pairs():
    ts = pd.date_range("2026-01-01", periods=2, tz="UTC")
    frame = pd.DataFrame({
        "timestamp": [ts[0], ts[0]],
        "symbol": ["AAA", "AAA"],
        "sector": ["IT", "IT"],
    })
    with pytest.raises(ValueError, match="duplicate timestamp/symbol"):
        validate_sector_membership(frame)


def test_membership_rejects_blank_symbol_and_sector():
    ts = pd.date_range("2026-01-01", periods=1, tz="UTC")
    for field in ("symbol", "sector"):
        frame = pd.DataFrame({"timestamp": ts, "symbol": ["AAA"], "sector": ["IT"]})
        frame.loc[0, field] = " "
        with pytest.raises(ValueError, match="empty"):
            validate_sector_membership(frame)


def test_membership_rejects_invalid_timestamp():
    frame = pd.DataFrame({
        "timestamp": ["not-a-timestamp"], "symbol": ["AAA"], "sector": ["IT"]
    })
    with pytest.raises(ValueError, match="invalid timestamps"):
        validate_sector_membership(frame)
