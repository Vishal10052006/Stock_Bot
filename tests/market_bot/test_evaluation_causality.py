"""Adversarial tests for Market Bot evaluation and causal validation."""
import pandas as pd
import pytest

from market.bot.evaluation import audit_feature_availability, leakage_check


def _features():
    decision = pd.date_range("2026-01-01", periods=3, freq="D", tz="UTC")
    return pd.DataFrame({
        "timestamp": decision,
        "rsi": [40.0, 45.0, 50.0],
        "rsi_available_at": decision,
        "news_score": [0.1, 0.2, 0.3],
        "news_available_at": decision - pd.Timedelta(hours=1),
    })


def test_availability_audit_accepts_explicit_causal_metadata():
    result = audit_feature_availability(
        _features(),
        availability_columns={
            "rsi": "rsi_available_at",
            "news_score": "news_available_at",
        },
    )
    assert result.audited_features == ("news_score", "rsi")
    assert result.observations == 3
    assert result.checked_values == 6


def test_availability_audit_rejects_feature_available_after_decision():
    data = _features()
    data.loc[1, "news_available_at"] = data.loc[1, "timestamp"] + pd.Timedelta(seconds=1)
    with pytest.raises(ValueError, match="unavailable at decision time"):
        audit_feature_availability(
            data, availability_columns={"news_score": "news_available_at"}
        )


def test_availability_audit_fails_closed_when_metadata_is_missing():
    with pytest.raises(ValueError, match="explicit per-feature availability"):
        audit_feature_availability(_features(), availability_columns={})


def test_availability_audit_rejects_missing_availability_column():
    with pytest.raises(ValueError, match="availability column missing"):
        audit_feature_availability(
            _features(), availability_columns={"rsi": "rsi_available"}
        )


def test_availability_audit_rejects_invalid_availability_timestamp():
    data = _features()
    # Pandas 3 rejects assigning an invalid string directly to a datetime64 column.
    # Use object dtype so the audit receives malformed external input as intended.
    values = data["rsi_available_at"].tolist()
    values[0] = "not-a-timestamp"
    data["rsi_available_at"] = pd.Series(values, dtype="object")
    with pytest.raises(ValueError, match="invalid or missing"):
        audit_feature_availability(
            data, availability_columns={"rsi": "rsi_available_at"}
        )


def test_leakage_check_is_only_timestamp_structure_validation():
    # Ordered timestamps alone do not prove a feature was available in time.
    data = _features()
    data.loc[2, "news_available_at"] = data.loc[2, "timestamp"] + pd.Timedelta(days=1)
    leakage_check(data)
    with pytest.raises(ValueError, match="unavailable at decision time"):
        audit_feature_availability(
            data, availability_columns={"news_score": "news_available_at"}
        )
