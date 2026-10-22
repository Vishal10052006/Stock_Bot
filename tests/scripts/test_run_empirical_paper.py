from pathlib import Path

import pandas as pd
import pytest

from scripts.trading.run_empirical_paper import _indexed_map, _load_rows, _load_sidecar


def _row(timestamp: str) -> dict[str, object]:
    return {
        "timestamp": timestamp,
        "symbol": "RELIANCE",
        "close": 100.0,
        "regime": "TREND_UP",
        "regime_probability": 0.9,
        "vwap_distance_pct": 0.5,
        "rvol_20": 1.4,
        "higher_high": True,
        "higher_low": True,
        "lower_low": False,
        "lower_high": False,
    }


def test_empirical_loader_requires_preordered_rows(tmp_path: Path) -> None:
    path = tmp_path / "rows.parquet"
    pd.DataFrame(
        [_row("2026-09-21T10:05:00Z"), _row("2026-09-21T10:00:00Z")]
    ).to_parquet(path)
    with pytest.raises(ValueError, match="chronological order"):
        _load_rows(path)


def test_empirical_loader_requires_symbol_order_for_equal_timestamps(tmp_path: Path) -> None:
    path = tmp_path / "rows.parquet"
    pd.DataFrame(
        [
            _row("2026-09-21T10:00:00Z") | {"symbol": "RELIANCE"},
            _row("2026-09-21T10:00:00Z") | {"symbol": "ITC"},
        ]
    ).to_parquet(path)
    with pytest.raises(ValueError, match="ordered by timestamp and symbol"):
        _load_rows(path)


def test_empirical_loader_rejects_duplicate_symbol_timestamp(tmp_path: Path) -> None:
    path = tmp_path / "rows.parquet"
    pd.DataFrame(
        [_row("2026-09-21T10:00:00Z"), _row("2026-09-21T10:00:00Z")]
    ).to_parquet(path)
    with pytest.raises(ValueError, match="duplicate"):
        _load_rows(path)


def test_empirical_loader_normalizes_symbol_and_timestamp(tmp_path: Path) -> None:
    path = tmp_path / "rows.parquet"
    row = _row("2026-09-21T10:00:00+05:30")
    row["symbol"] = " reliance "
    pd.DataFrame([row]).to_parquet(path)
    frame = _load_rows(path)
    assert frame.loc[0, "symbol"] == "RELIANCE"
    assert str(frame.loc[0, "timestamp"].tz) == "UTC"


def test_sidecar_index_must_be_within_decision_rows() -> None:
    with pytest.raises(ValueError, match="outside valid range"):
        _indexed_map(
            {"fill_timestamps": {"2": "2026-09-21T10:00:01Z"}},
            "fill_timestamps",
            step_count=2,
        )


def test_sidecar_rejects_duplicate_normalized_indexes() -> None:
    with pytest.raises(ValueError, match="duplicate normalized step index"):
        _indexed_map(
            {"false_signals": {"1": True, "01": False}},
            "false_signals",
            step_count=2,
        )


def test_sidecar_rejects_negative_indexes() -> None:
    with pytest.raises(ValueError, match="negative step index"):
        _indexed_map(
            {"equity_observations": {"-1": 100000.0}},
            "equity_observations",
            step_count=2,
        )


def test_sidecar_rejects_duplicate_json_keys(tmp_path: Path) -> None:
    path = tmp_path / "evidence.json"
    path.write_text(
        '{"false_signals": {"1": true, "1": false}}',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="duplicate JSON key"):
        _load_sidecar(path)


def test_sidecar_must_be_object(tmp_path: Path) -> None:
    path = tmp_path / "evidence.json"
    path.write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match="JSON object"):
        _load_sidecar(path)
