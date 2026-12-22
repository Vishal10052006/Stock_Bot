"""Regression tests preventing cross-symbol price contamination in TradeLifecycleService & read_models."""

from __future__ import annotations

from pathlib import Path

from desktop.read_models import build_market_dashboard
from trading.lifecycle.contracts import TradeLifecycleStatus
from trading.lifecycle.service import TradeLifecycleService


def test_cross_symbol_outlier_price_rejected_by_lifecycle_service(tmp_path: Path) -> None:
    svc = TradeLifecycleService(storage_dir=tmp_path / "accepted_trades")
    rec = svc.accept_trade(
        {
            "symbol": "BSE",
            "direction": "LONG",
            "entry": 4203.40,
            "stop_loss": 4178.17,
            "target_1": 4224.85,
            "target_2": 4253.86,
        },
        {"actual_entry_price": 4203.40, "quantity": 10.0, "executed_at": "2026-12-18T04:49:19+00:00"},
    )

    # Anomalous RELIANCE-scale price (1230.80, -70.7%) must NOT trigger STOP_LOSS_HIT on BSE
    svc.update_price_and_evaluate("BSE", 1230.80, timestamp="2026-12-21T15:10:00+05:30")
    refreshed = next(t for t in svc.get_all_trades() if t.trade_id == rec.trade_id)
    assert refreshed is not None
    assert refreshed.current_trade_status == TradeLifecycleStatus.ACCEPTED
    assert refreshed.exit_price is None


def test_build_market_dashboard_skips_lifecycle_eval_on_symbol_mismatch(
    tmp_path: Path, monkeypatch
) -> None:
    svc = TradeLifecycleService(storage_dir=tmp_path / "accepted_trades")
    rec = svc.accept_trade(
        {
            "symbol": "BSE",
            "direction": "LONG",
            "entry": 4203.40,
            "stop_loss": 4178.17,
            "target_1": 4224.85,
        },
        {"actual_entry_price": 4203.40, "quantity": 10.0, "executed_at": "2026-12-18T04:49:19+00:00"},
    )
    monkeypatch.setattr("trading.lifecycle.service.TradeLifecycleService", lambda *a, **kw: svc)

    # Snapshot top-level market is RELIANCE @ 1230.80, while requested symbol is BSE
    build_market_dashboard(
        market={"symbol": "RELIANCE", "price": 1230.80},
        symbol="BSE",
    )
    refreshed = next(t for t in svc.get_all_trades() if t.trade_id == rec.trade_id)
    assert refreshed is not None
    assert refreshed.current_trade_status == TradeLifecycleStatus.ACCEPTED
