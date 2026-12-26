"""Phase 3 independent cross-check tests against vectorbt (optional dependency)."""

from __future__ import annotations

import pytest

vbt = pytest.importorskip("vectorbt")

from research.crosscheck_vectorbt import run_crosscheck  # noqa: E402


def test_vectorbt_crosscheck_matches_stock_bot_exactly() -> None:
    zero_cost, simple_cost, next_bar_open = run_crosscheck()

    for res in (zero_cost, simple_cost, next_bar_open):
        assert res.sb_trade_count == res.vbt_trade_count == 3
        assert res.entry_timestamps_match is True
        assert res.exit_timestamps_match is True
        assert res.pnl_diff < 1e-9
        assert res.max_per_trade_pnl_diff < 1e-9
        assert res.sb_max_drawdown_inr == pytest.approx(res.vbt_max_drawdown_inr, abs=1e-9)
