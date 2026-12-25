"""Phase 1 tests for D3 PIT universe wrapper, diffs, corporate actions, and pure facades."""

from __future__ import annotations

import ast
from datetime import date
import json
from pathlib import Path
import subprocess
import sys

import pandas as pd
import pytest

from market.data.historical.corporate_actions import CorporateActionType
from market.data.historical.corporate_actions_engine import (
    AdjustmentSeriesType,
    CorporateActionRecord,
    CorporateActionsEngine,
    detect_unexplained_overnight_gaps,
    load_nse_circular_actions,
    save_raw_and_adjusted_series,
)
from market.data.historical.point_in_time_universe import (
    resolve_symbol_isin,
    resolve_symbol_rename,
    universe_as_of,
    universe_coverage,
    universe_members_with_metadata,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
VERIFIED_FIXTURE_PATH = (
    REPO_ROOT
    / "data"
    / "reference"
    / "nse"
    / "corporate_actions"
    / "phase1_verified_splits_bonuses.json"
)
UNIVERSE_DIFF_MD = REPO_ROOT / "docs" / "phase1" / "UNIVERSE_DIFF.md"


def test_nifty100_pit_differs_from_3_plus_years_ago_and_no_network_imports() -> None:
    start_d, end_d = universe_coverage("Nifty 100")
    assert start_d <= date(2016, 1, 1)
    assert end_d >= date(2026, 12, 1)

    past = set(universe_as_of("Nifty 100", "2020-06-15"))
    latest = set(universe_as_of("Nifty 100", end_d))
    assert len(past) >= 99
    assert len(latest) >= 99
    assert (past - latest) or (latest - past)
    assert len(past ^ latest) >= 10

    # Ensure build.py / update_monthly.py from vendored PIT repo were never imported
    for forbidden in ("build", "update_monthly"):
        mod = sys.modules.get(forbidden)
        if mod is not None:
            assert "india_index_pit_universe" not in str(getattr(mod, "__file__", ""))


def test_symbol_renames_and_isin_resolution_and_nifty50_diff_report() -> None:
    assert resolve_symbol_rename("TATAMOTORS") == "TMPV"
    assert resolve_symbol_rename("ZOMATO") == "ETERNAL"
    assert resolve_symbol_rename("TMPV", as_of_date="2020-01-15", to_current=False) == "TATAMOTORS"
    assert resolve_symbol_isin("TATAMOTORS") == "INE155A01022"
    assert resolve_symbol_isin("ZOMATO") == "INE758T01015"

    n50_cur = universe_members_with_metadata("NIFTY50", "2026-10-15")
    by_cur = {r["current_symbol"]: r for r in n50_cur}
    assert "TMPV" in by_cur
    assert by_cur["TMPV"]["isin"] == "INE155A01022"
    assert "ETERNAL" in by_cur
    assert by_cur["ETERNAL"]["isin"] == "INE758T01015"
    assert "BSE" in by_cur

    assert UNIVERSE_DIFF_MD.is_file()
    diff_text = UNIVERSE_DIFF_MD.read_text(encoding="utf-8")
    assert "WIPRO" in diff_text and "BSE" in diff_text
    assert "TMPV" in diff_text and "ETERNAL" in diff_text


def test_corporate_actions_circulars_fixture_and_raw_vs_adjusted_storage(tmp_path: Path) -> None:
    all_actions = load_nse_circular_actions(include_unresolved=True)
    assert len(all_actions) == 18

    fixture = json.loads(VERIFIED_FIXTURE_PATH.read_text(encoding="utf-8"))
    assert fixture["verified_count"] == 7
    records = fixture["records"]
    assert len(records) == 7

    by_cid = {a.source_circular_id: a for a in all_actions}
    for rec in records:
        cid = rec["circular_id"]
        assert cid in by_cid
        ca = by_cid[cid]
        assert ca.calculate_factor() == pytest.approx(float(rec["expected_price_factor"]), rel=1e-6)

    # Reverse split / consolidation check (e.g. 10 shares -> 1 share, FV Rs 1 -> Rs 10 -> factor=10.0)
    consolidation = CorporateActionRecord(
        symbol="TESTCONSOL",
        isin="INE000000001",
        action_type=CorporateActionType.SPLIT,
        ex_date=date(2025, 1, 10),
        source_circular_id="SYNTH/CONSOL",
        source_sha256="0" * 64,
        ratio_numerator=1.0,
        ratio_denominator=10.0,
    )
    assert consolidation.calculate_factor() == pytest.approx(10.0)

    # Separate RAW & ADJUSTED storage; raw must never be overwritten with adjusted data
    df_raw = pd.DataFrame(
        [
            {"date": date(2019, 9, 18), "symbol": "HDFCBANK", "open": 2200.0, "high": 2250.0, "low": 2180.0, "close": 2240.0, "volume": 100_000.0},
            {"date": date(2019, 9, 19), "symbol": "HDFCBANK", "open": 1120.0, "high": 1140.0, "low": 1100.0, "close": 1125.0, "volume": 250_000.0},
        ]
    )
    raw_path = tmp_path / "raw_series.parquet"
    adj_path = tmp_path / "adj_series.parquet"
    raw_saved, adj_saved = save_raw_and_adjusted_series(
        df_raw,
        raw_path,
        adj_path,
        action_records=all_actions,
        series_type=AdjustmentSeriesType.PRICE_RETURN,
    )
    assert raw_path.is_file() and adj_path.is_file()
    raw_disk = pd.read_parquet(raw_path)
    adj_disk = pd.read_parquet(adj_path)
    assert "adj_close" not in raw_disk.columns
    assert float(raw_disk.loc[0, "close"]) == pytest.approx(2240.0)
    assert float(adj_disk.loc[0, "adj_close"]) == pytest.approx(1120.0)
    assert float(adj_disk.loc[0, "adj_volume"]) == pytest.approx(200_000.0)
    assert CorporateActionsEngine(all_actions).adjust_dataset(raw_saved).shape == adj_saved.shape


def test_detect_unexplained_overnight_gaps() -> None:
    actions = load_nse_circular_actions(include_unresolved=False)
    df = pd.DataFrame(
        [
            # Explained by HDFCBANK 2:1 split on 2019-09-19 (~50% drop)
            {"date": date(2019, 9, 18), "symbol": "HDFCBANK", "open": 2200.0, "close": 2240.0},
            {"date": date(2019, 9, 19), "symbol": "HDFCBANK", "open": 1120.0, "close": 1125.0},
            # Unexplained 12% gap on INFY
            {"date": date(2026, 3, 10), "symbol": "INFY", "open": 1500.0, "close": 1500.0},
            {"date": date(2026, 3, 11), "symbol": "INFY", "open": 1680.0, "close": 1690.0},
        ]
    )
    gaps = detect_unexplained_overnight_gaps(df, actions, threshold_pct=8.0)
    assert len(gaps) == 1
    assert gaps.iloc[0]["symbol"] == "INFY"
    assert gaps.iloc[0]["gap_pct"] == pytest.approx(12.0)

    # Higher threshold suppresses the 12% alert
    assert detect_unexplained_overnight_gaps(df, actions, threshold_pct=15.0).empty


def test_nse_universe_facades_are_pure_reexports_and_import_cycle_free() -> None:
    for rel in (
        "nse_universe/point_in_time_universe.py",
        "nse_universe/corporate_actions_engine.py",
    ):
        tree = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                raise AssertionError(f"Facade {rel} must contain no def/class definitions")

    # Subprocess reverse and forward import checks (must not hit circular ImportError)
    for stmt in (
        "import nse_universe, nse_universe.point_in_time_universe, nse_universe.corporate_actions_engine",
        "import nse_universe.point_in_time_universe, market.data.historical.point_in_time_universe",
        "import market.data.historical.corporate_actions_engine, nse_universe.corporate_actions_engine",
    ):
        proc = subprocess.run(
            [sys.executable, "-c", stmt],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"Import cycle / failure on `{stmt}`:\n{proc.stderr}"


def test_causal_5m_corp_action_join_prevents_fake_gap_and_is_prefix_invariant() -> None:
    from market.data.historical.corporate_actions_engine import attach_causal_corp_action_context_to_5m
    from nse_universe.corporate_actions_engine import (
        attach_causal_corp_action_context_to_5m as facade_attach_5m,
    )

    assert facade_attach_5m is attach_causal_corp_action_context_to_5m

    # Mix HDFCBANK 2:1 split boundary (2019-09-18 -> 2019-09-19), RELIANCE 1:1 bonus (2024-10-25 -> 2024-10-28),
    # and AXISBANK 2026-10-15 absence-audit day (must NOT falsely trigger is_corp_action_ex_date).
    bars_5m = pd.DataFrame(
        [
            {"symbol": "HDFCBANK", "timestamp": "2019-09-18 15:25:00+05:30", "open": 2238.0, "high": 2242.0, "low": 2235.0, "close": 2240.0, "volume": 10_000.0},
            {"symbol": "HDFCBANK", "timestamp": "2019-09-19 09:15:00+05:30", "open": 1120.0, "high": 1126.0, "low": 1118.0, "close": 1122.0, "volume": 24_000.0},
            {"symbol": "HDFCBANK", "timestamp": "2019-09-19 09:20:00+05:30", "open": 1122.0, "high": 1128.0, "low": 1121.0, "close": 1125.0, "volume": 18_000.0},
            {"symbol": "RELIANCE", "timestamp": "2024-10-25 15:25:00+05:30", "open": 2660.0, "high": 2672.0, "low": 2655.0, "close": 2668.0, "volume": 15_000.0},
            {"symbol": "RELIANCE", "timestamp": "2024-10-28 09:15:00+05:30", "open": 1334.0, "high": 1340.0, "low": 1330.0, "close": 1336.0, "volume": 32_000.0},
            {"symbol": "AXISBANK", "timestamp": "2026-10-15 09:15:00+05:30", "open": 1285.0, "high": 1290.0, "low": 1282.0, "close": 1288.0, "volume": 8_000.0},
        ]
    )

    full = attach_causal_corp_action_context_to_5m(bars_5m)
    assert full["adjustment_factor"].tolist()[:5] == pytest.approx([0.5, 1.0, 1.0, 0.5, 1.0])
    assert full["is_corp_action_ex_date"].tolist() == [False, True, True, False, True, False]
    assert "SPLIT" in full.loc[1, "corp_action_types"]
    assert "BONUS" in full.loc[4, "corp_action_types"]

    # Adjusted close->open across HDFCBANK 2:1 split and RELIANCE 1:1 bonus eliminates fake -50% overnight gap
    assert full.loc[0, "adj_close"] == pytest.approx(1120.0)
    assert full.loc[1, "adj_open"] == pytest.approx(1120.0)
    assert full.loc[3, "adj_close"] == pytest.approx(1334.0)
    assert full.loc[4, "adj_open"] == pytest.approx(1334.0)

    # Strict prefix invariance: truncating bars_5m at any cutoff k must yield identical values on rows 0..k-1
    check_cols = ["trading_date", "adjustment_factor", "is_corp_action_ex_date", "corp_action_types", "adj_open", "adj_close", "adj_volume"]
    for cutoff in range(1, len(bars_5m) + 1):
        pref = attach_causal_corp_action_context_to_5m(bars_5m.iloc[:cutoff].copy())
        pd.testing.assert_frame_equal(pref[check_cols].reset_index(drop=True), full.iloc[:cutoff][check_cols].reset_index(drop=True))

