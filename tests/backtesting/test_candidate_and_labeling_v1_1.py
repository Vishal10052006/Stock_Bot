"""Task 4 tests: opt-in NEXT_BAR_OPEN (structure_atr_v1.1) and v1.0 regression."""

from __future__ import annotations

import pandas as pd
import pytest

from ml.labeling.engine import label_candidate
from ml.labeling.models import (
    LabelingConfig,
    PredictionLabel,
    TradeCandidate as LabelCandidate,
    TradeDirection,
)
from trading.signals.candidate import build_candidate
from trading.signals.models import CandidateConfig, CandidateDirection
from utils.fingerprint import artifact_fingerprint


def _decision_row(ts: str = "2026-01-01 09:15:00+05:30") -> pd.Series:
    return pd.Series(
        {
            "timestamp": pd.Timestamp(ts),
            "symbol": "ITC",
            "open": 99.0,
            "high": 100.5,
            "low": 98.5,
            "close": 100.0,
            "atr_14": 2.0,
            "support_20": 95.0,
            "resistance_20": 105.0,
        }
    )


def _next_bar_row(ts: str = "2026-01-01 09:20:00+05:30", *, open_p: float = 101.0) -> pd.Series:
    return pd.Series(
        {
            "timestamp": pd.Timestamp(ts),
            "symbol": "ITC",
            "open": open_p,
            "high": open_p + 10.0,
            "low": open_p - 10.0,
            "close": open_p + 1.0,
            "atr_14": 5.0,
            "support_20": 80.0,
            "resistance_20": 120.0,
        }
    )


def test_v1_1_is_default_and_v1_0_opt_in_is_byte_identical() -> None:
    default_cfg = CandidateConfig()
    assert default_cfg.policy_version == "structure_atr_v1.1"
    assert default_cfg.entry_method == "NEXT_BAR_OPEN"

    cfg = CandidateConfig(policy_version="structure_atr_v1.0", entry_method="DECISION_CLOSE")
    assert cfg.policy_version == "structure_atr_v1.0"
    assert cfg.entry_method == "DECISION_CLOSE"

    cand = build_candidate(_decision_row(), CandidateDirection.LONG, config=cfg)
    assert cand.entry_price == 100.0
    assert cand.stop_price == 97.0  # max(95.0, 100.0 - 1.5 * 2.0)
    assert cand.entry_timestamp is None
    assert cand.policy_version == "structure_atr_v1.0"

    candles = pd.DataFrame(
        [
            {"timestamp": "2026-01-01 09:15:00+05:30", "symbol": "ITC", "open": 99.0, "high": 100.5, "low": 98.5, "close": 100.0},
            {"timestamp": "2026-01-01 09:20:00+05:30", "symbol": "ITC", "open": 100.0, "high": 105.0, "low": 99.5, "close": 104.5},
        ]
    )
    lbl_cand = LabelCandidate(
        timestamp=cand.timestamp,
        symbol=cand.symbol,
        direction=TradeDirection.LONG,
        entry_price=cand.entry_price,
        stop_price=cand.stop_price,
    )
    out1 = label_candidate(candles, lbl_cand, LabelingConfig())
    out2 = label_candidate(candles, lbl_cand, LabelingConfig())
    assert out1.label is PredictionLabel.LONG_SUCCESS
    assert out1.outcome_bars == 1
    assert artifact_fingerprint(out1) == artifact_fingerprint(out2)


def test_v1_1_next_bar_open_recomputes_stop_and_labels_strictly_after_entry_bar() -> None:
    cfg = CandidateConfig.v1_1()
    assert cfg.policy_version == "structure_atr_v1.1"
    assert cfg.entry_method == "NEXT_BAR_OPEN"

    dec_row = _decision_row()
    nxt_row = _next_bar_row(open_p=101.0)
    cand = build_candidate(dec_row, CandidateDirection.LONG, config=cfg, next_bar_row=nxt_row)

    # Entry at t+1 open (101.0); stop uses decision-bar ATR (2.0) & support (95.0)
    assert cand.entry_price == pytest.approx(101.0)
    assert cand.stop_price == pytest.approx(98.0)  # max(95.0, 101.0 - 1.5*2.0)
    assert cand.entry_timestamp == pd.Timestamp("2026-01-01 09:20:00+05:30")

    # Bar t+1 (09:20) has high=111, low=91 (would hit both barriers if scanned!).
    # Because labeling starts strictly AFTER entry_timestamp (09:20), 09:20 is NOT scanned.
    candles = pd.DataFrame(
        [
            {"timestamp": "2026-01-01 09:15:00+05:30", "symbol": "ITC", "open": 99.0, "high": 100.5, "low": 98.5, "close": 100.0},
            {"timestamp": "2026-01-01 09:20:00+05:30", "symbol": "ITC", "open": 101.0, "high": 111.0, "low": 91.0, "close": 102.0},
            {"timestamp": "2026-01-01 09:25:00+05:30", "symbol": "ITC", "open": 102.0, "high": 106.0, "low": 101.5, "close": 105.5},
        ]
    )
    lbl_cand = LabelCandidate(
        timestamp=cand.timestamp,
        symbol=cand.symbol,
        direction=TradeDirection.LONG,
        entry_price=cand.entry_price,
        stop_price=cand.stop_price,
        entry_timestamp=cand.entry_timestamp,
    )
    out = label_candidate(candles, lbl_cand, LabelingConfig())
    assert out.label is PredictionLabel.LONG_SUCCESS
    assert out.outcome_timestamp == pd.Timestamp("2026-01-01 09:25:00+05:30")
    assert out.outcome_bars == 1


def test_v1_1_causality_future_high_low_close_do_not_leak_into_entry_or_stop() -> None:
    cfg = CandidateConfig.v1_1()
    dec_row = _decision_row()
    nxt1 = _next_bar_row(open_p=101.0)
    nxt2 = nxt1.copy()
    # Perturb t+1 high/low/close/atr_14/support_20 (unknown at t+1 open!)
    nxt2["high"] = 200.0
    nxt2["low"] = 50.0
    nxt2["close"] = 180.0
    nxt2["atr_14"] = 99.0
    nxt2["support_20"] = 10.0

    c1 = build_candidate(dec_row, CandidateDirection.LONG, config=cfg, next_bar_row=nxt1)
    c2 = build_candidate(dec_row, CandidateDirection.LONG, config=cfg, next_bar_row=nxt2)
    assert c1.entry_price == c2.entry_price
    assert c1.stop_price == c2.stop_price
    assert c1.entry_timestamp == c2.entry_timestamp
