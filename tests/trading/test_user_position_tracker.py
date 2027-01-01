"""Tests for UserPositionTracker and external real-money position monitoring."""

from pathlib import Path
from trading.autonomous.user_position import UserPositionTracker, UserRealMoneyPosition


def test_register_external_position(tmp_path: Path) -> None:
    tracker = UserPositionTracker(storage_dir=tmp_path)
    pos = tracker.register_position(
        symbol="INFY",
        direction="SHORT",
        quantity=37.0,
        entry_price=1145.50,
        stop_loss=1152.03,
        target=1132.84,
        broker_source="Groww Terminal",
        notes=["Manually placed real-money order"],
    )

    assert pos.symbol == "INFY"
    assert pos.direction == "SHORT"
    assert pos.quantity == 37.0
    assert pos.entry_price == 1145.50
    assert pos.is_paper_trade is False
    assert pos.execution_type == "EXTERNAL_USER_REAL_MONEY"
    assert pos.priority_monitoring is True

    # Check persistence reload
    tracker2 = UserPositionTracker(storage_dir=tmp_path)
    loaded = tracker2.get_position("INFY")
    assert loaded is not None
    assert loaded.quantity == 37.0
    assert loaded.entry_price == 1145.50


def test_evaluate_live_adverse_excursion_and_stop_breach(tmp_path: Path) -> None:
    tracker = UserPositionTracker(storage_dir=tmp_path)
    tracker.register_position(
        symbol="INFY",
        direction="SHORT",
        quantity=37.0,
        entry_price=1145.50,
        stop_loss=1152.03,
        target=1132.84,
    )

    # 1. Normal adverse excursion (price moves to 1147.30)
    pos = tracker.evaluate_live("INFY", 1147.30, news_status="CLEAR")
    assert pos.current_price == 1147.30
    assert pos.unrealized_pnl == round((1145.50 - 1147.30) * 37, 2)  # -66.60
    assert pos.current_recommendation == "HOLD"
    assert pos.stop_consumed_pct < 50.0

    # 2. Risk warning when >= 50% stop consumed (stop is 1152.03, total risk is 6.53, 50% is 3.265 pts -> 1148.80)
    pos_warn = tracker.evaluate_live("INFY", 1149.00)
    assert pos_warn.current_recommendation == "RISK_WARNING"
    assert pos_warn.recommended_action == "PREPARE_DISCIPLINED_STOP_LOSS"

    # 3. Stop loss breach (price reaches 1152.10)
    pos_exit = tracker.evaluate_live("INFY", 1152.10)
    assert pos_exit.current_recommendation == "EXIT"
    assert pos_exit.recommended_action == "TRIGGER_STOP_LOSS_EXIT"


def test_evaluate_live_target_hit(tmp_path: Path) -> None:
    tracker = UserPositionTracker(storage_dir=tmp_path)
    tracker.register_position(
        symbol="INFY",
        direction="SHORT",
        quantity=37.0,
        entry_price=1145.50,
        stop_loss=1152.03,
        target=1132.84,
    )

    pos_tgt = tracker.evaluate_live("INFY", 1132.50)
    assert pos_tgt.current_recommendation == "EXIT"
    assert pos_tgt.recommended_action == "TRIGGER_TARGET_PROFIT_EXIT"
    assert pos_tgt.unrealized_pnl > 0
