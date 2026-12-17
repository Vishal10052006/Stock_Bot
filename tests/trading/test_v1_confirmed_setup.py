"""Tests for V1 ConfirmedSetup contract, SHORT semantics, and SetupStore lifecycle state machine."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
import pytest

from v1_signal import (
    ConfirmedSetup,
    IllegalStateTransitionError,
    SetupStore,
    V1SetupStatus,
    V1Signal,
    V1SignalContract,
    validate_setup_transition,
)


def _dt(hour: int = 9, minute: int = 15, second: int = 0) -> datetime:
    return datetime(2026, 10, 14, hour, minute, second, tzinfo=timezone.utc)


class TestV1DirectionalGeometry:
    """Test directional trade geometry ($SL < Entry < Target$ for BUY, $Target < Entry < SL$ for SHORT)."""

    def test_valid_buy_geometry(self) -> None:
        setup = ConfirmedSetup.create(
            symbol="ITC",
            exchange="NSE",
            direction=V1Signal.BUY,
            entry_price=262.00,
            stop_loss_price=260.00,
            target_price=266.00,
            decision_timestamp=_dt(9, 30),
            valid_until=_dt(9, 35),
            entry_trigger="Consolidation breakout above VWAP",
            strategy_id="v1-momentum-vwap",
            model_version="phase9-logistic-v1",
            data_provenance="UPSTOX_LIVE",
            hard_gates_passed=("tradable", "causal", "strategy_approved", "risk_approved"),
        )
        assert setup.direction == V1Signal.BUY
        assert setup.entry_price == 262.00
        assert setup.stop_loss_price == 260.00
        assert setup.target_price == 266.00
        assert setup.risk_reward_ratio == pytest.approx(2.0, rel=1e-3)
        assert setup.status == V1SetupStatus.CONFIRMED

    def test_buy_rejects_target_less_than_or_equal_to_entry(self) -> None:
        with pytest.raises(ValueError, match="Invalid BUY price geometry"):
            ConfirmedSetup.create(
                symbol="ITC",
                exchange="NSE",
                direction=V1Signal.BUY,
                entry_price=262.00,
                stop_loss_price=260.00,
                target_price=262.00,  # Target == Entry
                decision_timestamp=_dt(9, 30),
                valid_until=_dt(9, 35),
                entry_trigger="Breakout",
                strategy_id="v1-strat",
                model_version="m1",
                data_provenance="LIVE",
            )

    def test_buy_rejects_stop_loss_greater_than_or_equal_to_entry(self) -> None:
        with pytest.raises(ValueError, match="Invalid BUY price geometry"):
            ConfirmedSetup.create(
                symbol="ITC",
                exchange="NSE",
                direction=V1Signal.BUY,
                entry_price=262.00,
                stop_loss_price=263.00,  # SL > Entry
                target_price=268.00,
                decision_timestamp=_dt(9, 30),
                valid_until=_dt(9, 35),
                entry_trigger="Breakout",
                strategy_id="v1-strat",
                model_version="m1",
                data_provenance="LIVE",
            )

    def test_valid_short_geometry(self) -> None:
        setup = ConfirmedSetup.create(
            symbol="HDFCBANK",
            exchange="NSE",
            direction=V1Signal.SHORT,
            entry_price=700.00,
            stop_loss_price=704.00,
            target_price=692.00,
            decision_timestamp=_dt(9, 30),
            valid_until=_dt(9, 35),
            entry_trigger="Distribution breakdown below VWAP",
            strategy_id="v1-momentum-vwap",
            model_version="phase9-logistic-v1",
            data_provenance="UPSTOX_LIVE",
            hard_gates_passed=("tradable", "causal", "strategy_approved", "risk_approved"),
        )
        assert setup.direction == V1Signal.SHORT
        assert setup.entry_price == 700.00
        assert setup.stop_loss_price == 704.00
        assert setup.target_price == 692.00
        assert setup.risk_reward_ratio == pytest.approx(2.0, rel=1e-3)

    def test_short_rejects_target_greater_than_or_equal_to_entry(self) -> None:
        with pytest.raises(ValueError, match="Invalid SHORT price geometry"):
            ConfirmedSetup.create(
                symbol="HDFCBANK",
                exchange="NSE",
                direction=V1Signal.SHORT,
                entry_price=700.00,
                stop_loss_price=705.00,
                target_price=702.00,  # Target > Entry
                decision_timestamp=_dt(9, 30),
                valid_until=_dt(9, 35),
                entry_trigger="Breakdown",
                strategy_id="v1-strat",
                model_version="m1",
                data_provenance="LIVE",
            )

    def test_short_rejects_stop_loss_less_than_or_equal_to_entry(self) -> None:
        with pytest.raises(ValueError, match="Invalid SHORT price geometry"):
            ConfirmedSetup.create(
                symbol="HDFCBANK",
                exchange="NSE",
                direction=V1Signal.SHORT,
                entry_price=700.00,
                stop_loss_price=698.00,  # SL < Entry
                target_price=690.00,
                decision_timestamp=_dt(9, 30),
                valid_until=_dt(9, 35),
                entry_trigger="Breakdown",
                strategy_id="v1-strat",
                model_version="m1",
                data_provenance="LIVE",
            )

    def test_rejects_risk_reward_less_than_1_5(self) -> None:
        with pytest.raises(ValueError, match="minimum 1.5R policy"):
            ConfirmedSetup.create(
                symbol="ITC",
                exchange="NSE",
                direction=V1Signal.BUY,
                entry_price=260.00,
                stop_loss_price=258.00,  # risk = 2.0
                target_price=262.50,     # reward = 2.5, R:R = 1.25 < 1.5
                decision_timestamp=_dt(9, 30),
                valid_until=_dt(9, 35),
                entry_trigger="Breakout",
                strategy_id="v1-strat",
                model_version="m1",
                data_provenance="LIVE",
            )

    def test_rejects_naive_timestamp(self) -> None:
        with pytest.raises(ValueError, match="must be timezone-aware"):
            ConfirmedSetup.create(
                symbol="ITC",
                exchange="NSE",
                direction=V1Signal.BUY,
                entry_price=260.00,
                stop_loss_price=258.00,
                target_price=265.00,
                decision_timestamp=datetime(2026, 10, 14, 9, 30),  # Naive
                valid_until=_dt(9, 35),
                entry_trigger="Breakout",
                strategy_id="v1-strat",
                model_version="m1",
                data_provenance="LIVE",
            )

    def test_rejects_valid_until_before_decision(self) -> None:
        with pytest.raises(ValueError, match="valid_until must not precede decision_timestamp"):
            ConfirmedSetup.create(
                symbol="ITC",
                exchange="NSE",
                direction=V1Signal.BUY,
                entry_price=260.00,
                stop_loss_price=258.00,
                target_price=265.00,
                decision_timestamp=_dt(9, 35),
                valid_until=_dt(9, 30),
                entry_trigger="Breakout",
                strategy_id="v1-strat",
                model_version="m1",
                data_provenance="LIVE",
            )


class TestV1SetupLifecycleStateMachine:
    """Test setup lifecycle states, transitions, and rejection of illegal state changes."""

    def test_valid_lifecycle_progression(self) -> None:
        setup = ConfirmedSetup.create(
            symbol="ITC",
            exchange="NSE",
            direction=V1Signal.BUY,
            entry_price=262.00,
            stop_loss_price=260.00,
            target_price=266.00,
            decision_timestamp=_dt(9, 30),
            valid_until=_dt(9, 35),
            entry_trigger="Breakout",
            strategy_id="v1-strat",
            model_version="m1",
            data_provenance="LIVE",
            status=V1SetupStatus.PENDING_CONFIRMATION,
        )
        assert setup.status == V1SetupStatus.PENDING_CONFIRMATION

        confirmed = setup.transition_to(V1SetupStatus.CONFIRMED, reason="All gates approved")
        assert confirmed.status == V1SetupStatus.CONFIRMED
        assert confirmed.confirmation_reason == "All gates approved"
        assert confirmed.confirmed_at is not None

        waiting = confirmed.transition_to(V1SetupStatus.WAITING_TRIGGER, reason="Awaiting limit touch")
        assert waiting.status == V1SetupStatus.WAITING_TRIGGER

        triggered = waiting.transition_to(V1SetupStatus.TRIGGERED, reason="Price reached 262.05")
        assert triggered.status == V1SetupStatus.TRIGGERED

    def test_invalidation_from_confirmed(self) -> None:
        setup = ConfirmedSetup.create(
            symbol="ITC",
            exchange="NSE",
            direction=V1Signal.BUY,
            entry_price=262.00,
            stop_loss_price=260.00,
            target_price=266.00,
            decision_timestamp=_dt(9, 30),
            valid_until=_dt(9, 35),
            entry_trigger="Breakout",
            strategy_id="v1-strat",
            model_version="m1",
            data_provenance="LIVE",
            status=V1SetupStatus.CONFIRMED,
        )
        invalidated = setup.transition_to(V1SetupStatus.INVALIDATED, reason="Market data freshness degraded")
        assert invalidated.status == V1SetupStatus.INVALIDATED
        assert invalidated.invalidation_reason == "Market data freshness degraded"

    def test_expiration_from_confirmed(self) -> None:
        setup = ConfirmedSetup.create(
            symbol="ITC",
            exchange="NSE",
            direction=V1Signal.BUY,
            entry_price=262.00,
            stop_loss_price=260.00,
            target_price=266.00,
            decision_timestamp=_dt(9, 30),
            valid_until=_dt(9, 35),
            entry_trigger="Breakout",
            strategy_id="v1-strat",
            model_version="m1",
            data_provenance="LIVE",
            status=V1SetupStatus.CONFIRMED,
        )
        expired = setup.transition_to(V1SetupStatus.EXPIRED, reason="Validity window elapsed")
        assert expired.status == V1SetupStatus.EXPIRED

    def test_illegal_transition_from_invalidated_raises_error(self) -> None:
        setup = ConfirmedSetup.create(
            symbol="ITC",
            exchange="NSE",
            direction=V1Signal.BUY,
            entry_price=262.00,
            stop_loss_price=260.00,
            target_price=266.00,
            decision_timestamp=_dt(9, 30),
            valid_until=_dt(9, 35),
            entry_trigger="Breakout",
            strategy_id="v1-strat",
            model_version="m1",
            data_provenance="LIVE",
            status=V1SetupStatus.CONFIRMED,
        )
        invalidated = setup.transition_to(V1SetupStatus.INVALIDATED, reason="Gate failed")

        with pytest.raises(IllegalStateTransitionError, match="Illegal setup lifecycle transition"):
            invalidated.transition_to(V1SetupStatus.CONFIRMED, reason="Attempted revival")

    def test_illegal_transition_from_expired_raises_error(self) -> None:
        setup = ConfirmedSetup.create(
            symbol="ITC",
            exchange="NSE",
            direction=V1Signal.BUY,
            entry_price=262.00,
            stop_loss_price=260.00,
            target_price=266.00,
            decision_timestamp=_dt(9, 30),
            valid_until=_dt(9, 35),
            entry_trigger="Breakout",
            strategy_id="v1-strat",
            model_version="m1",
            data_provenance="LIVE",
            status=V1SetupStatus.CONFIRMED,
        )
        expired = setup.transition_to(V1SetupStatus.EXPIRED, reason="Expired")

        with pytest.raises(IllegalStateTransitionError):
            expired.transition_to(V1SetupStatus.TRIGGERED, reason="Late execution")


class TestV1SetupRevisionsAndLineage:
    """Test monotonic version numbering and revision lineage."""

    def test_create_revision_increments_version(self) -> None:
        setup_v1 = ConfirmedSetup.create(
            symbol="ITC",
            exchange="NSE",
            direction=V1Signal.BUY,
            entry_price=262.00,
            stop_loss_price=260.00,
            target_price=266.00,
            decision_timestamp=_dt(9, 30),
            valid_until=_dt(9, 35),
            entry_trigger="Breakout",
            strategy_id="v1-strat",
            model_version="m1",
            data_provenance="LIVE",
            status=V1SetupStatus.CONFIRMED,
        )
        assert setup_v1.version == 1
        assert setup_v1.previous_version_id is None

        setup_v2 = setup_v1.create_revision(
            new_entry_price=262.50,
            new_stop_loss_price=260.50,
            new_target_price=267.50,
            reason="Trailing stop update after morning range contraction",
            updated_at=_dt(9, 33),
        )
        assert setup_v2.version == 2
        assert setup_v2.previous_version_id == f"{setup_v1.setup_id}:v1"
        assert setup_v2.revision_reason == "Trailing stop update after morning range contraction"
        assert setup_v2.entry_price == 262.50
        assert setup_v2.stop_loss_price == 260.50
        assert setup_v2.target_price == 267.50
        assert setup_v2.risk_reward_ratio == pytest.approx(2.5, rel=1e-3)


class TestV1SetupStorePersistence:
    """Test SetupStore append-only JSONL persistence, idempotency, and retrieval."""

    def test_save_and_retrieve_setup(self, tmp_path: Path) -> None:
        store_path = tmp_path / "confirmed_setups.jsonl"
        store = SetupStore(store_path)

        setup = ConfirmedSetup.create(
            symbol="ITC",
            exchange="NSE",
            direction=V1Signal.BUY,
            entry_price=262.00,
            stop_loss_price=260.00,
            target_price=266.00,
            decision_timestamp=_dt(9, 30),
            valid_until=_dt(9, 35),
            entry_trigger="Breakout",
            strategy_id="v1-strat",
            model_version="m1",
            data_provenance="LIVE",
            status=V1SetupStatus.CONFIRMED,
        )

        store.save(setup)

        # Retrieve by ID
        loaded = store.get(setup.setup_id)
        assert loaded is not None
        assert loaded.setup_id == setup.setup_id
        assert loaded.symbol == "ITC"
        assert loaded.entry_price == 262.00
        assert loaded.status == V1SetupStatus.CONFIRMED

        # Retrieve active setup
        active = store.get_active_setup("ITC", as_of=_dt(9, 32))
        assert active is not None
        assert active.setup_id == setup.setup_id

    def test_idempotent_save(self, tmp_path: Path) -> None:
        store_path = tmp_path / "confirmed_setups.jsonl"
        store = SetupStore(store_path)

        setup = ConfirmedSetup.create(
            symbol="ITC",
            exchange="NSE",
            direction=V1Signal.BUY,
            entry_price=262.00,
            stop_loss_price=260.00,
            target_price=266.00,
            decision_timestamp=_dt(9, 30),
            valid_until=_dt(9, 35),
            entry_trigger="Breakout",
            strategy_id="v1-strat",
            model_version="m1",
            data_provenance="LIVE",
            status=V1SetupStatus.CONFIRMED,
        )

        store.save(setup)
        store.save(setup)  # Repeated write
        store.save(setup)  # Repeated write

        lineage = store.get_lineage(setup.setup_id)
        assert len(lineage) == 1

        # Check line count in file
        lines = store_path.read_text(encoding="utf-8").strip().splitlines()
        assert len(lines) == 1

    def test_auto_expiry_when_as_of_exceeds_valid_until(self, tmp_path: Path) -> None:
        store_path = tmp_path / "confirmed_setups.jsonl"
        store = SetupStore(store_path)

        setup = ConfirmedSetup.create(
            symbol="ITC",
            exchange="NSE",
            direction=V1Signal.BUY,
            entry_price=262.00,
            stop_loss_price=260.00,
            target_price=266.00,
            decision_timestamp=_dt(9, 30),
            valid_until=_dt(9, 35),
            entry_trigger="Breakout",
            strategy_id="v1-strat",
            model_version="m1",
            data_provenance="LIVE",
            status=V1SetupStatus.CONFIRMED,
        )
        store.save(setup)

        # Before expiry
        assert store.get_active_setup("ITC", as_of=_dt(9, 34)) is not None

        # At/after expiry
        expired_active = store.get_active_setup("ITC", as_of=_dt(9, 36))
        assert expired_active is None

        # Verify state in store transitioned to EXPIRED
        stored = store.get(setup.setup_id)
        assert stored is not None
        assert stored.status == V1SetupStatus.EXPIRED

    def test_explicit_invalidation_records_audit_trail(self, tmp_path: Path) -> None:
        store_path = tmp_path / "confirmed_setups.jsonl"
        store = SetupStore(store_path)

        setup = ConfirmedSetup.create(
            symbol="ITC",
            exchange="NSE",
            direction=V1Signal.BUY,
            entry_price=262.00,
            stop_loss_price=260.00,
            target_price=266.00,
            decision_timestamp=_dt(9, 30),
            valid_until=_dt(9, 35),
            entry_trigger="Breakout",
            strategy_id="v1-strat",
            model_version="m1",
            data_provenance="LIVE",
            status=V1SetupStatus.CONFIRMED,
        )
        store.save(setup)

        invalidated = store.invalidate(setup.setup_id, reason="Price violated stop loss floor", as_of=_dt(9, 32))
        assert invalidated.status == V1SetupStatus.INVALIDATED
        assert invalidated.invalidation_reason == "Price violated stop loss floor"

        # Active setup is now None
        assert store.get_active_setup("ITC", as_of=_dt(9, 33)) is None


class TestV1SnapshotPublisherSetupFreezing:
    """Test that publish_snapshot keeps confirmed setup levels strictly frozen across tick updates."""

    def test_confirmed_levels_remain_frozen_across_market_ticks(self, tmp_path: Path, monkeypatch) -> None:
        import scripts.publish_live_review_snapshot as pub

        store_file = tmp_path / "confirmed_setups.jsonl"
        setup_store = SetupStore(store_file)
        cycles_store = pub.ShadowCycleStore(tmp_path / "cycles.jsonl")

        monkeypatch.setattr(
            pub,
            "_get_live_news_risk",
            lambda sym, dt: {
                "gate_status": "CLEAR",
                "status": "APPROVED",
                "risk_level": "LOW",
                "risk_score": 0.1,
                "explanation": "Clear news",
            },
        )
        monkeypatch.setattr(
            pub,
            "_get_live_canonical_decision",
            lambda sym, dt, nr, st, en, sl, tg, **kw: {
                "decision_status": "APPROVED",
                "status": "APPROVED",
                "eligibility_status": "ELIGIBLE",
                "reasons": [],
                "reason_codes": [],
                "manual_review_required": True,
                "execution_locked": True,
            },
        )

        # Seed an active confirmed setup for ITC at frozen levels
        setup = ConfirmedSetup.create(
            symbol="ITC",
            exchange="NSE",
            direction=V1Signal.BUY,
            entry_price=262.07,
            stop_loss_price=260.50,
            target_price=265.90,
            decision_timestamp=_dt(4, 30),
            valid_until=_dt(4, 45),
            entry_trigger="5-minute breakout above VWAP",
            strategy_id="v1-momentum-vwap",
            model_version="phase9-logistic-v1",
            data_provenance="UPSTOX_LIVE",
            status=V1SetupStatus.CONFIRMED,
        )
        setup_store.save(setup)

        snap_file = tmp_path / "operator_snapshot.json"

        # Mock feed and live candles
        live_candle = {
            "timestamp": "2026-10-14T04:30:00Z",
            "open": 262.0,
            "high": 263.0,
            "low": 261.5,
            "close": 262.8,
            "volume": 80000,
            "provenance": "UPSTOX_LIVE_FEED",
        }
        monkeypatch.setattr(pub.MaahiMarketFeed, "fetch_candles", lambda self, sym, **kw: [live_candle] * 10)
        feed = pub.MaahiMarketFeed(access_token="test_token")
        feed.healthy = True

        # First snapshot at LTP ₹262.50
        mock_quotes_1 = {
            "NSE_EQ|INE154A01025": {"last_price": 262.50, "net_change": 1.50, "ohlc": {"open": 261.0, "close": 261.0, "high": 263.0, "low": 260.5}},
        }
        monkeypatch.setattr(pub, "fetch_live_quotes", lambda keys: mock_quotes_1)

        snap1 = pub.publish_snapshot(
            snap_file,
            market_feed=feed,
            now_dt=_dt(4, 32),
            setup_store=setup_store,
            cycles_store=cycles_store,
        )
        itc_sig1 = snap1["views"]["v1_signals"]["ITC"]
        assert itc_sig1["entry"] == 262.07
        assert itc_sig1["stop_loss"] == 260.50
        assert itc_sig1["target"] == 265.90
        assert itc_sig1["confirmed_setup"]["status"] == "CONFIRMED"

        # Second snapshot at fluctuating LTP ₹263.20 (market price moved up)
        mock_quotes_2 = {
            "NSE_EQ|INE154A01025": {"last_price": 263.20, "net_change": 2.20, "ohlc": {"open": 261.0, "close": 261.0, "high": 263.5, "low": 260.5}},
        }
        monkeypatch.setattr(pub, "fetch_live_quotes", lambda keys: mock_quotes_2)

        snap2 = pub.publish_snapshot(
            snap_file,
            market_feed=feed,
            now_dt=_dt(4, 33),
            setup_store=setup_store,
            cycles_store=cycles_store,
        )
        itc_sig2 = snap2["views"]["v1_signals"]["ITC"]

        # CRITICAL ASSERTION: The levels must be completely invariant despite LTP change
        assert itc_sig2["entry"] == 262.07
        assert itc_sig2["stop_loss"] == 260.50
        assert itc_sig2["target"] == 265.90
        assert itc_sig2["risk_reward"] == itc_sig1["risk_reward"]
        assert itc_sig2["confirmed_setup"]["setup_id"] == setup.setup_id
        assert itc_sig2["confirmed_setup"]["version"] == 1


class TestV1SetupLifecycleAndShortlistPinning:
    """Regression tests for SB-LIVE-SETUP-01:
    1. Shortlist pinning against ranking churn.
    2. Intrabar forming candle ticks do not prematurely invalidate confirmed setups.
    3. Expired setups remain visible in history/shortlist with EXPIRED badge.
    """

    def test_confirmed_setup_pinned_against_ranking_churn(self, tmp_path: Path, monkeypatch) -> None:
        import scripts.publish_live_review_snapshot as pub

        store_file = tmp_path / "confirmed_setups.jsonl"
        setup_store = SetupStore(store_file)
        cycles_store = pub.ShadowCycleStore(tmp_path / "cycles.jsonl")

        monkeypatch.setattr(
            pub,
            "_get_live_news_risk",
            lambda sym, dt: {
                "gate_status": "CLEAR",
                "status": "APPROVED",
                "risk_level": "LOW",
                "risk_score": 0.1,
                "explanation": "Clear news",
            },
        )
        monkeypatch.setattr(
            pub,
            "_get_live_canonical_decision",
            lambda sym, dt, nr, st, en, sl, tg, **kw: {
                "decision_status": "APPROVED",
                "status": "APPROVED",
                "eligibility_status": "ELIGIBLE",
                "reasons": [],
                "reason_codes": [],
                "manual_review_required": True,
                "execution_locked": True,
            },
        )

        # Seed an active confirmed setup for HDFCBANK
        hdfc_setup = ConfirmedSetup.create(
            symbol="HDFCBANK",
            exchange="NSE",
            direction=V1Signal.BUY,
            entry_price=998.00,
            stop_loss_price=993.70,
            target_price=1006.60,
            decision_timestamp=_dt(4, 15),
            valid_until=_dt(4, 25),
            entry_trigger="VWAP breakout above 998.00",
            strategy_id="v1-momentum-vwap",
            model_version="phase9-logistic-v1",
            data_provenance="UPSTOX_LIVE",
            status=V1SetupStatus.CONFIRMED,
        )
        setup_store.save(hdfc_setup)

        snap_file = tmp_path / "operator_snapshot.json"
        live_candle = {
            "timestamp": "2026-10-14T04:18:00Z",
            "open": 997.5,
            "high": 999.0,
            "low": 997.0,
            "close": 998.5,
            "volume": 80000,
            "provenance": "UPSTOX_LIVE_FEED",
        }
        monkeypatch.setattr(pub.MaahiMarketFeed, "fetch_candles", lambda self, sym, **kw: [live_candle] * 10)
        feed = pub.MaahiMarketFeed(access_token="test_token")
        feed.healthy = True

        mock_quotes = {
            "NSE_EQ|INE040A01034": {"last_price": 998.20, "net_change": 1.20, "ohlc": {"open": 995.0, "close": 995.0, "high": 999.0, "low": 994.0}},
            "NSE_EQ|INE154A01025": {"last_price": 264.50, "net_change": 5.00, "ohlc": {"open": 260.0, "close": 260.0, "high": 265.0, "low": 259.0}},
            "NSE_EQ|INE467B01029": {"last_price": 3450.00, "net_change": 30.00, "ohlc": {"open": 3400.0, "close": 3400.0, "high": 3460.0, "low": 3390.0}},
            "NSE_EQ|INE002A01018": {"last_price": 2800.00, "net_change": -10.00, "ohlc": {"open": 2820.0, "close": 2820.0, "high": 2830.0, "low": 2790.0}},
        }
        monkeypatch.setattr(pub, "fetch_live_quotes", lambda keys: mock_quotes)

        # Snapshot within validity window (04:19 UTC is 09:49 IST)
        snap = pub.publish_snapshot(
            snap_file,
            market_feed=feed,
            now_dt=_dt(4, 19),
            setup_store=setup_store,
            cycles_store=cycles_store,
        )

        daily_shortlist = snap["views"]["daily_shortlist"]
        active_symbols = [item["symbol"] for item in daily_shortlist["active"]]

        # CRITICAL: HDFCBANK must be pinned in active shortlist despite ranking scores of other symbols
        assert "HDFCBANK" in active_symbols
        hdfc_item = next(item for item in daily_shortlist["active"] if item["symbol"] == "HDFCBANK")
        assert hdfc_item["setup_id"] == hdfc_setup.setup_id
        assert hdfc_item["entry"] == 998.00
        assert hdfc_item["status"] == "CONFIRMED"

    def test_intrabar_forming_candle_tick_does_not_invalidate_setup(self, tmp_path: Path, monkeypatch) -> None:
        import scripts.publish_live_review_snapshot as pub

        store_file = tmp_path / "confirmed_setups.jsonl"
        setup_store = SetupStore(store_file)
        cycles_store = pub.ShadowCycleStore(tmp_path / "cycles.jsonl")

        monkeypatch.setattr(
            pub,
            "_get_live_news_risk",
            lambda sym, dt: {
                "gate_status": "CLEAR",
                "status": "APPROVED",
                "risk_level": "LOW",
                "risk_score": 0.1,
                "explanation": "Clear news",
            },
        )
        monkeypatch.setattr(
            pub,
            "_get_live_canonical_decision",
            lambda sym, dt, nr, st, en, sl, tg, **kw: {
                "decision_status": "APPROVED",
                "status": "APPROVED",
                "eligibility_status": "ELIGIBLE",
                "reasons": [],
                "reason_codes": [],
                "manual_review_required": True,
                "execution_locked": True,
            },
        )

        hdfc_setup = ConfirmedSetup.create(
            symbol="HDFCBANK",
            exchange="NSE",
            direction=V1Signal.BUY,
            entry_price=998.00,
            stop_loss_price=993.70,
            target_price=1006.60,
            decision_timestamp=_dt(4, 17),
            valid_until=_dt(4, 22),
            entry_trigger="VWAP breakout above 998.00",
            strategy_id="v1-momentum-vwap",
            model_version="phase9-logistic-v1",
            data_provenance="UPSTOX_LIVE",
            status=V1SetupStatus.CONFIRMED,
        )
        setup_store.save(hdfc_setup)

        snap_file = tmp_path / "operator_snapshot.json"
        # Forming candle with an intrabar dip (997.00), below VWAP but above SL 993.70
        live_candle = {
            "timestamp": "2026-10-14T04:18:00Z",
            "open": 998.5,
            "high": 999.0,
            "low": 996.8,
            "close": 997.0,
            "volume": 80000,
            "provenance": "UPSTOX_LIVE_FEED",
        }
        monkeypatch.setattr(pub.MaahiMarketFeed, "fetch_candles", lambda self, sym, **kw: [live_candle] * 10)
        feed = pub.MaahiMarketFeed(access_token="test_token")
        feed.healthy = True

        mock_quotes = {
            "NSE_EQ|INE040A01034": {"last_price": 997.00, "net_change": 0.50, "ohlc": {"open": 995.0, "close": 995.0, "high": 999.0, "low": 994.0}},
        }
        monkeypatch.setattr(pub, "fetch_live_quotes", lambda keys: mock_quotes)

        # Snapshot at 04:19 UTC (forming tick, within validity window)
        snap = pub.publish_snapshot(
            snap_file,
            market_feed=feed,
            now_dt=_dt(4, 19),
            setup_store=setup_store,
            cycles_store=cycles_store,
        )

        # CRITICAL: Setup must NOT be invalidated by intrabar tick
        hdfc_sig = snap["views"]["v1_signals"]["HDFCBANK"]
        assert hdfc_sig["confirmed_setup"]["status"] == "CONFIRMED"
        assert hdfc_sig["signal"] == "BUY"

    def test_expired_setup_remains_visible_with_expired_badge(self, tmp_path: Path, monkeypatch) -> None:
        import scripts.publish_live_review_snapshot as pub

        store_file = tmp_path / "confirmed_setups.jsonl"
        setup_store = SetupStore(store_file)
        cycles_store = pub.ShadowCycleStore(tmp_path / "cycles.jsonl")

        monkeypatch.setattr(
            pub,
            "_get_live_news_risk",
            lambda sym, dt: {
                "gate_status": "CLEAR",
                "status": "APPROVED",
                "risk_level": "LOW",
                "risk_score": 0.1,
                "explanation": "Clear news",
            },
        )
        monkeypatch.setattr(
            pub,
            "_get_live_canonical_decision",
            lambda sym, dt, nr, st, en, sl, tg, **kw: {
                "decision_status": "APPROVED",
                "status": "APPROVED",
                "eligibility_status": "ELIGIBLE",
                "reasons": [],
                "reason_codes": [],
                "manual_review_required": True,
                "execution_locked": True,
            },
        )

        hdfc_setup = ConfirmedSetup.create(
            symbol="HDFCBANK",
            exchange="NSE",
            direction=V1Signal.BUY,
            entry_price=998.00,
            stop_loss_price=993.70,
            target_price=1006.60,
            decision_timestamp=_dt(4, 15),
            valid_until=_dt(4, 20),
            entry_trigger="VWAP breakout above 998.00",
            strategy_id="v1-momentum-vwap",
            model_version="phase9-logistic-v1",
            data_provenance="UPSTOX_LIVE",
            status=V1SetupStatus.CONFIRMED,
        )
        setup_store.save(hdfc_setup)

        snap_file = tmp_path / "operator_snapshot.json"
        live_candle = {
            "timestamp": "2026-10-14T04:22:00Z",
            "open": 998.0,
            "high": 999.0,
            "low": 997.0,
            "close": 998.2,
            "volume": 80000,
            "provenance": "UPSTOX_LIVE_FEED",
        }
        monkeypatch.setattr(pub.MaahiMarketFeed, "fetch_candles", lambda self, sym, **kw: [live_candle] * 10)
        feed = pub.MaahiMarketFeed(access_token="test_token")
        feed.healthy = True

        mock_quotes = {
            "NSE_EQ|INE040A01034": {"last_price": 998.20, "net_change": 1.20, "ohlc": {"open": 995.0, "close": 995.0, "high": 999.0, "low": 994.0}},
        }
        monkeypatch.setattr(pub, "fetch_live_quotes", lambda keys: mock_quotes)

        # Snapshot at 04:23 UTC (past validity window)
        snap = pub.publish_snapshot(
            snap_file,
            market_feed=feed,
            now_dt=_dt(4, 23),
            setup_store=setup_store,
            cycles_store=cycles_store,
        )

        # In store, setup is expired
        persisted = setup_store.get_setup(hdfc_setup.setup_id)
        assert persisted.status == V1SetupStatus.EXPIRED

        # In snapshot, expired setup remains visible in daily_shortlist history
        history = snap["views"]["daily_shortlist"]["history"]
        hist_ids = [item["setup_id"] for item in history]
        assert hdfc_setup.setup_id in hist_ids
        hist_item = next(item for item in history if item["setup_id"] == hdfc_setup.setup_id)
        assert hist_item["status"] == "EXPIRED"

        # In final_candidate historical_candidates, expired setup is visible with explicit status
        hist_cands = snap["views"]["final_candidate"].get("historical_candidates", [])
        hist_cand_ids = [item["setup_id"] for item in hist_cands]
        assert hdfc_setup.setup_id in hist_cand_ids
        hist_cand_entry = next(c for c in hist_cands if c["setup_id"] == hdfc_setup.setup_id)
        assert hist_cand_entry["status"] == "EXPIRED"


class TestPublisherStartupAndImportRegression:
    """Regression tests verifying publisher imports and startup path."""

    def test_reproduce_publisher_imports_confirmed_setup_and_setup_store(self) -> None:
        """Verify ConfirmedSetup and SetupStore are exported from v1_signal and importable."""
        from v1_signal import (
            ConfirmedSetup,
            SetupStore,
            V1SetupStatus,
            V1Signal,
            validate_setup_transition,
        )
        assert ConfirmedSetup is not None
        assert SetupStore is not None
        assert V1SetupStatus.CONFIRMED.value == "CONFIRMED"

        # Verify publisher script module imports cleanly without ImportError
        import scripts.publish_live_review_snapshot as pub
        assert hasattr(pub, "publish_snapshot")
        assert hasattr(pub, "ConfirmedSetup")
        assert hasattr(pub, "SetupStore")

    def test_publisher_cli_help_flag(self) -> None:
        """Verify the publisher CLI launches and displays help with exit code 0."""
        import subprocess
        import sys

        result = subprocess.run(
            [sys.executable, "scripts/publish_live_review_snapshot.py", "--help"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert result.returncode == 0
        assert "Publish live review snapshot to dashboard" in result.stdout
        assert "--continuous" in result.stdout

    def test_publisher_generates_isolated_snapshot(self, tmp_path: Path) -> None:
        """Verify publish_snapshot executes and produces a valid snapshot file."""
        import scripts.publish_live_review_snapshot as pub

        snap_file = tmp_path / "test_snapshot.json"
        cycles_file = tmp_path / "test_cycles.jsonl"
        setups_file = tmp_path / "test_setups.jsonl"

        setup_store = SetupStore(setups_file)
        cycles_store = pub.ShadowCycleStore(cycles_file)

        snap = pub.publish_snapshot(
            output_path=snap_file,
            cycles_store=cycles_store,
            setup_store=setup_store,
        )

        assert snap_file.exists()
        assert "session" in snap
        assert "views" in snap
        assert "v1_signals" in snap["views"]
        assert snap["authority"] == "OBSERVATION_ONLY"
