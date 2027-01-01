"""Comprehensive Multi-Symbol Live Market Review Test Suite.

Verifies:
1. Multi-symbol universe ingestion, normalization, and setup generation across all configured symbols.
2. Complete cross-symbol isolation: timestamps, candle ages, and freshness states never contaminate other symbols.
3. Independent per-symbol market data freshness and fail-closed validation.
4. Independent per-symbol M3 news-risk evaluation and gate reconciliation.
5. Accurate distinction between live market sessions and post-market closing references.
6. Desktop read models and REST API per-symbol querying and fallback.
7. Strict broker lock invariant (STOCK_BOT_LIVE_BROKER_ENABLED=false, zero orders generated).
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
import pytest

from dashboard.server import _final_selected_symbol
from desktop.read_models import build_live_review
from maahi.market_feed import DEFAULT_INSTRUMENT_MAP, MaahiMarketFeed
from market.data.validation import MarketDataFreshnessValidator
import scripts.publish_live_review_snapshot as pub
from v1_signal import ConfirmedSetup, SetupStore, V1SetupStatus, V1Signal

UTC = timezone.utc
IST = ZoneInfo("Asia/Kolkata")


def _make_candle(
    timestamp_str: str,
    open_p: float = 100.0,
    high_p: float = 102.0,
    low_p: float = 99.0,
    close_p: float = 101.0,
    volume: int = 50000,
    provenance: str = "UPSTOX_LIVE_FEED",
) -> dict:
    return {
        "timestamp": timestamp_str,
        "start_time": timestamp_str,
        "end_time": (
            datetime.fromisoformat(timestamp_str.replace("Z", "+00:00")) + timedelta(minutes=5)
        ).isoformat(),
        "source_event_time": timestamp_str,
        "ingestion_time": timestamp_str,
        "open": open_p,
        "high": high_p,
        "low": low_p,
        "close": close_p,
        "volume": volume,
        "provenance": provenance,
    }


class TestMultiSymbolUniverseConfiguration:
    """Tests multi-symbol universe configuration, dynamic symbols, and primary symbol focus."""

    def test_default_universe_includes_all_core_symbols(self, tmp_path: Path, monkeypatch) -> None:
        snap_path = tmp_path / "snapshot.json"
        cycles_path = tmp_path / "cycles.jsonl"
        setup_path = tmp_path / "setups.jsonl"

        setup_store = SetupStore(setup_path)
        cycles_store = pub.ShadowCycleStore(cycles_path)
        test_now = datetime(2026, 10, 26, 4, 30, tzinfo=UTC)  # 10:00 IST Monday (live market)

        snap = pub.publish_snapshot(
            output_path=snap_path,
            now_dt=test_now,
            setup_store=setup_store,
            cycles_store=cycles_store,
        )

        expected_core = {"ITC", "HDFCBANK", "RELIANCE", "TCS", "EICHERMOT"}
        session_symbols = set(snap["session"]["symbols"])
        assert expected_core.issubset(session_symbols)

        # All core symbols have views populated
        v1_signals = snap["views"]["v1_signals"]
        charts = snap["views"]["charts"]
        charts_meta = snap["views"]["charts_meta"]
        candidate_audit = snap["views"]["candidate_audit"]
        conf_profiles = snap["views"]["confirmation_profiles"]

        for sym in expected_core:
            assert sym in v1_signals, f"{sym} missing from v1_signals"
            assert sym in charts, f"{sym} missing from charts"
            assert sym in charts_meta, f"{sym} missing from charts_meta"
            assert sym in candidate_audit, f"{sym} missing from candidate_audit"
            assert sym in conf_profiles, f"{sym} missing from confirmation_profiles"

    def test_custom_symbol_universe_via_cli_argument(self, tmp_path: Path) -> None:
        snap_path = tmp_path / "custom_snapshot.json"
        cycles_path = tmp_path / "custom_cycles.jsonl"
        setup_path = tmp_path / "custom_setups.jsonl"

        setup_store = SetupStore(setup_path)
        cycles_store = pub.ShadowCycleStore(cycles_path)
        test_now = datetime(2026, 10, 26, 4, 30, tzinfo=UTC)

        custom_universe = ["TCS", "INFY", "ITC"]
        snap = pub.publish_snapshot(
            output_path=snap_path,
            now_dt=test_now,
            setup_store=setup_store,
            cycles_store=cycles_store,
            symbols=custom_universe,
        )

        assert snap["session"]["symbols"] == ["TCS", "INFY", "ITC"]
        assert set(snap["views"]["v1_signals"].keys()) == {"TCS", "INFY", "ITC"}
        assert "INFY" in snap["views"]["charts_meta"]
        assert "INFY" in snap["views"]["candidate_audit"]

    def test_primary_symbol_selection_overrides_default_top_symbol(self, tmp_path: Path) -> None:
        snap_path = tmp_path / "primary_snapshot.json"
        cycles_path = tmp_path / "primary_cycles.jsonl"
        setup_path = tmp_path / "primary_setups.jsonl"

        setup_store = SetupStore(setup_path)
        cycles_store = pub.ShadowCycleStore(cycles_path)
        test_now = datetime(2026, 10, 26, 4, 30, tzinfo=UTC)

        snap = pub.publish_snapshot(
            output_path=snap_path,
            now_dt=test_now,
            setup_store=setup_store,
            cycles_store=cycles_store,
            primary_symbol="TCS",
        )

        assert snap["symbol"] == "TCS"
        assert snap["market"]["symbol"] == "TCS"
        assert snap["session"]["symbol"] == "TCS"
        assert snap["final_trade_setup"]["symbol"] == "TCS"


class TestCrossSymbolDataAndTimestampIsolation:
    """Verifies that candle timestamps, ages, and prices never leak across symbols."""

    def test_market_object_reflects_top_symbol_not_itc_leakage(self, tmp_path: Path, monkeypatch) -> None:
        snap_path = tmp_path / "isolation_snapshot.json"
        cycles_path = tmp_path / "isolation_cycles.jsonl"
        setup_path = tmp_path / "isolation_setups.jsonl"

        setup_store = SetupStore(setup_path)
        cycles_store = pub.ShadowCycleStore(cycles_path)
        test_now = datetime(2026, 10, 26, 4, 30, tzinfo=UTC)

        tcs_stamp = "2026-10-26T04:25:00+00:00"
        itc_stamp = "2026-10-26T04:10:00+00:00"

        def mock_fetch_candles(self, symbol, **kw):
            if symbol == "TCS":
                return [_make_candle(tcs_stamp, open_p=2200.0, close_p=2208.5)] * 5
            elif symbol == "ITC":
                return [_make_candle(itc_stamp, open_p=258.0, close_p=259.35)] * 5
            return [_make_candle("2026-10-26T04:20:00+00:00", open_p=100.0, close_p=101.0)] * 5

        monkeypatch.setattr(pub.MaahiMarketFeed, "fetch_candles", mock_fetch_candles)
        monkeypatch.setattr(pub, "fetch_live_quotes", lambda *a, **k: {})

        snap = pub.publish_snapshot(
            output_path=snap_path,
            now_dt=test_now,
            setup_store=setup_store,
            cycles_store=cycles_store,
            primary_symbol="TCS",
        )

        market = snap["market"]
        meta = snap["metadata"]

        # Market must be TCS, with TCS timestamp, NOT ITC timestamp!
        assert market["symbol"] == "TCS"
        assert market["price"] == pytest.approx(2208.5)
        assert market["candle_time"] == tcs_stamp
        assert market["last_valid_candle_time"] == tcs_stamp
        assert meta["candle_start_time"] == tcs_stamp
        assert market["candle_time"] != itc_stamp

        # Check views meta for both symbols are preserved and isolated
        charts_meta = snap["views"]["charts_meta"]
        assert charts_meta["TCS"]["candle_time"] == tcs_stamp
        assert charts_meta["ITC"]["candle_time"] == itc_stamp
        assert charts_meta["TCS"]["candle_age_seconds"] != charts_meta["ITC"]["candle_age_seconds"]

    def test_selected_symbol_quote_precedence_over_candle(self, tmp_path: Path, monkeypatch) -> None:
        """Verifies that a valid live quote for the selected symbol takes precedence over its candle close."""
        snap_path = tmp_path / "quote_precedence_snapshot.json"
        setup_store = SetupStore(tmp_path / "setups.jsonl")
        cycles_store = pub.ShadowCycleStore(tmp_path / "cycles.jsonl")
        test_now = datetime(2026, 10, 26, 4, 30, tzinfo=UTC)
        tcs_stamp = "2026-10-26T04:25:00+00:00"

        def mock_fetch_candles(self, symbol, **kw):
            return [_make_candle(tcs_stamp, open_p=2200.0, close_p=2208.5)] * 5

        monkeypatch.setattr(pub.MaahiMarketFeed, "fetch_candles", mock_fetch_candles)
        monkeypatch.setattr(
            pub,
            "fetch_live_quotes",
            lambda *a, **k: {
                "NSE_EQ|INE467B01029": {"last_price": 2215.0, "net_change": 6.5, "ohlc": {"open": 2200.0, "close": 2200.0}},
            },
        )

        snap = pub.publish_snapshot(
            output_path=snap_path,
            now_dt=test_now,
            setup_store=setup_store,
            cycles_store=cycles_store,
            primary_symbol="TCS",
        )

        market = snap["market"]
        assert market["symbol"] == "TCS"
        # Quote precedence: 2215.0 overrides candle close 2208.5
        assert market["price"] == pytest.approx(2215.0)

    def test_selected_symbol_candle_fallback_when_quote_missing_or_other_symbol_only(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        """Verifies that missing quote falls back to symbol's own candle close, never leaking another symbol's quote."""
        snap_path = tmp_path / "candle_fallback_snapshot.json"
        setup_store = SetupStore(tmp_path / "setups.jsonl")
        cycles_store = pub.ShadowCycleStore(tmp_path / "cycles.jsonl")
        test_now = datetime(2026, 10, 26, 4, 30, tzinfo=UTC)
        tcs_stamp = "2026-10-26T04:25:00+00:00"
        itc_stamp = "2026-10-26T04:10:00+00:00"

        def mock_fetch_candles(self, symbol, **kw):
            if symbol == "TCS":
                return [_make_candle(tcs_stamp, open_p=2200.0, close_p=2208.5)] * 5
            elif symbol == "ITC":
                return [_make_candle(itc_stamp, open_p=258.0, close_p=259.35)] * 5
            return [_make_candle("2026-10-26T04:20:00+00:00", open_p=100.0, close_p=101.0)] * 5

        monkeypatch.setattr(pub.MaahiMarketFeed, "fetch_candles", mock_fetch_candles)
        # Quote is ONLY present for ITC, NOT TCS
        monkeypatch.setattr(
            pub,
            "fetch_live_quotes",
            lambda *a, **k: {
                "NSE_EQ|INE154A01025": {"last_price": 259.35, "net_change": 0.5, "ohlc": {"open": 258.0, "close": 258.0}},
            },
        )

        snap = pub.publish_snapshot(
            output_path=snap_path,
            now_dt=test_now,
            setup_store=setup_store,
            cycles_store=cycles_store,
            primary_symbol="TCS",
        )

        market = snap["market"]
        assert market["symbol"] == "TCS"
        # Must fall back to TCS candle price 2208.5, NOT ITC price 259.35
        assert market["price"] == pytest.approx(2208.5)
        assert market["candle_time"] == tcs_stamp
        assert market["last_valid_candle_time"] == tcs_stamp
        assert snap["metadata"]["candle_start_time"] == tcs_stamp

    def test_stale_symbol_does_not_contaminate_fresh_symbol(self, tmp_path: Path, monkeypatch) -> None:
        snap_path = tmp_path / "stale_isolation.json"
        cycles_path = tmp_path / "stale_isolation_cycles.jsonl"
        setup_path = tmp_path / "stale_isolation_setups.jsonl"

        setup_store = SetupStore(setup_path)
        cycles_store = pub.ShadowCycleStore(cycles_path)
        test_now = datetime(2026, 10, 26, 4, 30, tzinfo=UTC)

        rel_stamp = (test_now - timedelta(minutes=2)).isoformat()
        eicher_stale_stamp = (test_now - timedelta(hours=3)).isoformat()

        def mock_fetch_candles(self, symbol, **kw):
            if symbol == "RELIANCE":
                return [_make_candle(rel_stamp, open_p=1160.0, close_p=1162.3)] * 10
            elif symbol == "EICHERMOT":
                return [_make_candle(eicher_stale_stamp, open_p=7100.0, close_p=7132.5)] * 10
            return [_make_candle(rel_stamp, open_p=200.0, close_p=201.0)] * 10

        monkeypatch.setattr(pub.MaahiMarketFeed, "fetch_candles", mock_fetch_candles)
        monkeypatch.setattr(pub, "fetch_live_quotes", lambda *a, **k: {})
        feed = pub.MaahiMarketFeed(access_token="test_token")
        feed.healthy = True

        snap = pub.publish_snapshot(
            output_path=snap_path,
            market_feed=feed,
            now_dt=test_now,
            setup_store=setup_store,
            cycles_store=cycles_store,
        )

        charts_meta = snap["views"]["charts_meta"]
        rel_meta = charts_meta["RELIANCE"]
        eicher_meta = charts_meta["EICHERMOT"]

        assert rel_meta["freshness_state"] in ("LIVE", "FRESH", "CURRENT_FORMING")
        assert eicher_meta["freshness_state"] == "STALE"

        # RELIANCE data_fresh gate passes, EICHERMOT data_fresh gate fails
        v1_signals = snap["views"]["v1_signals"]
        assert v1_signals["RELIANCE"]["gates"]["states"]["data_fresh"] is True
        assert v1_signals["EICHERMOT"]["gates"]["states"]["data_fresh"] is False
        assert "data_fresh" in v1_signals["EICHERMOT"]["gates"]["failed"]


class TestIndependentNewsRiskAndGateReconciliation:
    """Verifies that M3 news risk is evaluated strictly per-symbol and gates reconcile cleanly."""

    def test_independent_per_symbol_news_risk_clear_vs_blocked(self, tmp_path: Path, monkeypatch) -> None:
        snap_path = tmp_path / "news_risk_isolation.json"
        cycles_path = tmp_path / "news_risk_cycles.jsonl"
        setup_path = tmp_path / "news_risk_setups.jsonl"

        setup_store = SetupStore(setup_path)
        cycles_store = pub.ShadowCycleStore(cycles_path)
        test_now = datetime(2026, 10, 26, 4, 30, tzinfo=UTC)

        def mock_news_risk(symbol, dt):
            if symbol == "TCS":
                return {
                    "gate_status": "CLEAR",
                    "status": "CLEAR",
                    "risk_level": "LOW",
                    "risk_score": 0.05,
                    "reason_codes": [],
                    "reasons": [],
                    "explanation": "No adverse news for TCS",
                    "evaluated": True,
                }
            elif symbol == "HDFCBANK":
                return {
                    "gate_status": "BLOCK",
                    "status": "BLOCK",
                    "risk_level": "HIGH",
                    "risk_score": 0.85,
                    "reason_codes": ["ADVERSE_REGULATORY_PROBE"],
                    "reasons": ["Regulatory inspection fine pending"],
                    "explanation": "High severity regulatory news event detected",
                    "evaluated": True,
                }
            return {
                "gate_status": "CLEAR",
                "status": "CLEAR",
                "risk_level": "LOW",
                "risk_score": 0.0,
                "reasons": [],
                "explanation": "Neutral baseline",
                "evaluated": True,
            }

        monkeypatch.setattr(pub, "_get_live_news_risk", mock_news_risk)

        snap = pub.publish_snapshot(
            output_path=snap_path,
            now_dt=test_now,
            setup_store=setup_store,
            cycles_store=cycles_store,
        )

        v1_signals = snap["views"]["v1_signals"]

        # TCS news risk is CLEAR and passes news_risk_approved
        tcs_sig = v1_signals["TCS"]
        assert tcs_sig["news_risk"]["gate_status"] == "CLEAR"
        assert tcs_sig["gates"]["news_risk_approved"] is True
        assert "news_risk" not in tcs_sig["gates"]["failed"]

        # HDFCBANK news risk is BLOCK: setup is BLOCKED, signal is WAIT
        hdfc_sig = v1_signals["HDFCBANK"]
        assert hdfc_sig["news_risk"]["gate_status"] == "BLOCK"
        assert hdfc_sig["gates"]["news_risk_approved"] is False
        assert "news_risk" in hdfc_sig["gates"]["failed"]
        assert hdfc_sig["signal"] == "WAIT"
        assert hdfc_sig["confidence"] == 0.0


class TestMarketSessionAndClosingReferences:
    """Verifies that post-market closing references are clearly distinguished from live quotes."""

    def test_post_market_session_uses_historical_fallback_clearly_tagged(self, tmp_path: Path) -> None:
        snap_path = tmp_path / "closed_market_snap.json"
        cycles_path = tmp_path / "closed_market_cycles.jsonl"
        setup_path = tmp_path / "closed_market_setups.jsonl"

        setup_store = SetupStore(setup_path)
        cycles_store = pub.ShadowCycleStore(cycles_path)

        # Sunday Oct 25, 2026 (weekend: market closed)
        weekend_now = datetime(2026, 10, 25, 6, 0, tzinfo=UTC)

        snap = pub.publish_snapshot(
            output_path=snap_path,
            now_dt=weekend_now,
            setup_store=setup_store,
            cycles_store=cycles_store,
        )

        market = snap["market"]
        assert market["is_live"] is False
        assert market["freshness_state"] == "MARKET_CLOSED"
        assert "Market session is closed" in market["freshness_reason"]
        assert snap["authority"] == "OBSERVATION_ONLY"

        # Check closing references for every symbol in chart_metadata
        for sym, meta in snap["views"]["charts_meta"].items():
            assert meta["freshness_state"] == "MARKET_CLOSED"
            assert "Historical fallback" in meta["data_provider"] or meta["data_provenance"] == "UPSTOX_HISTORICAL_FALLBACK"

    def test_post_market_session_historical_session_provenance_variant(self, tmp_path: Path, monkeypatch) -> None:
        """Verifies that non-live historical session candles are tagged as non-live with UPSTOX_HISTORICAL_SESSION."""
        snap_path = tmp_path / "closed_hist_session_snap.json"
        setup_store = SetupStore(tmp_path / "setups.jsonl")
        cycles_store = pub.ShadowCycleStore(tmp_path / "cycles.jsonl")
        weekend_now = datetime(2026, 10, 25, 6, 0, tzinfo=UTC)
        hist_stamp = "2026-10-23T15:25:00+05:30"

        def mock_fetch_candles(self, symbol, **kw):
            return [_make_candle(hist_stamp, open_p=100.0, close_p=102.0, provenance="UPSTOX_HISTORICAL_SESSION")] * 10

        monkeypatch.setattr(pub.MaahiMarketFeed, "fetch_candles", mock_fetch_candles)
        monkeypatch.setattr(pub, "fetch_live_quotes", lambda *a, **k: {})

        snap = pub.publish_snapshot(
            output_path=snap_path,
            now_dt=weekend_now,
            setup_store=setup_store,
            cycles_store=cycles_store,
        )

        market = snap["market"]
        assert market["is_live"] is False
        assert market["freshness_state"] == "MARKET_CLOSED"
        assert "Historical fallback" in market["data_provider"]

        for sym, meta in snap["views"]["charts_meta"].items():
            assert meta["freshness_state"] == "MARKET_CLOSED"
            assert "Historical fallback" in meta["data_provider"]
            assert meta["data_provenance"] == "UPSTOX_HISTORICAL_SESSION"

    def test_post_market_session_historical_fallback_provenance_variant(self, tmp_path: Path, monkeypatch) -> None:
        """Verifies that generated fallback candles are tagged with UPSTOX_HISTORICAL_FALLBACK and Historical fallback."""
        snap_path = tmp_path / "closed_hist_fallback_snap.json"
        setup_store = SetupStore(tmp_path / "setups.jsonl")
        cycles_store = pub.ShadowCycleStore(tmp_path / "cycles.jsonl")
        weekend_now = datetime(2026, 10, 25, 6, 0, tzinfo=UTC)

        # Empty feed triggers canonical _get_fallback_candle_series
        monkeypatch.setattr(pub.MaahiMarketFeed, "fetch_candles", lambda *a, **k: [])
        monkeypatch.setattr(pub, "fetch_live_quotes", lambda *a, **k: {})

        snap = pub.publish_snapshot(
            output_path=snap_path,
            now_dt=weekend_now,
            setup_store=setup_store,
            cycles_store=cycles_store,
        )

        market = snap["market"]
        assert market["is_live"] is False
        assert market["freshness_state"] == "MARKET_CLOSED"
        assert "Historical fallback" in market["data_provider"]

        for sym, meta in snap["views"]["charts_meta"].items():
            assert meta["freshness_state"] == "MARKET_CLOSED"
            assert "Historical fallback" in meta["data_provider"]
            assert meta["data_provenance"] == "UPSTOX_HISTORICAL_FALLBACK"


class TestDesktopReadModelsAndDashboardIntegration:
    """Verifies that desktop read models and dashboard endpoints support every symbol correctly."""

    def test_build_live_review_returns_symbol_specific_levels(self, tmp_path: Path) -> None:
        snap_path = tmp_path / "test_read_models.json"
        setup_store = SetupStore(tmp_path / "setups.jsonl")
        cycles_store = pub.ShadowCycleStore(tmp_path / "cycles.jsonl")
        test_now = datetime(2026, 10, 26, 4, 30, tzinfo=UTC)

        snap = pub.publish_snapshot(
            output_path=snap_path,
            now_dt=test_now,
            setup_store=setup_store,
            cycles_store=cycles_store,
        )

        # Query live review for TCS
        tcs_review = build_live_review(snap, symbol="TCS")
        assert tcs_review.symbol == "TCS"
        assert tcs_review.last_price > 0

        # Query live review for HDFCBANK
        hdfc_review = build_live_review(snap, symbol="HDFCBANK")
        assert hdfc_review.symbol == "HDFCBANK"
        assert hdfc_review.last_price > 0

        # Query live review for unknown symbol fails closed cleanly
        unknown_review = build_live_review(snap, symbol="UNKNOWN_SYM")
        assert unknown_review.symbol == "UNKNOWN_SYM"
        assert unknown_review.status == "UNAVAILABLE"
        assert unknown_review.freshness_state == "UNAVAILABLE"

    def test_dashboard_server_final_selected_symbol_matches_any_candidate(self, tmp_path: Path, monkeypatch) -> None:
        snap_path = tmp_path / "dashboard_selection.json"
        setup_store = SetupStore(tmp_path / "setups.jsonl")
        cycles_store = pub.ShadowCycleStore(tmp_path / "cycles.jsonl")
        test_now = datetime(2026, 10, 26, 4, 30, tzinfo=UTC)

        monkeypatch.setattr(pub, "fetch_live_quotes", lambda *a, **k: {})
        monkeypatch.setattr(
            pub.MaahiMarketFeed,
            "fetch_candles",
            lambda self, sym, **kw: [_make_candle((test_now - timedelta(minutes=2)).isoformat(), open_p=1160.0, close_p=1162.3)] * 10,
        )
        monkeypatch.setattr(
            pub,
            "_get_live_news_risk",
            lambda sym, dt: {
                "gate_status": "CLEAR",
                "status": "CLEAR",
                "risk_level": "LOW",
                "risk_score": 0.0,
                "reasons": [],
                "explanation": "Clear news",
                "evaluated": True,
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
        feed = pub.MaahiMarketFeed(access_token="test_token")
        feed.healthy = True

        rel_setup = ConfirmedSetup.create(
            symbol="RELIANCE",
            exchange="NSE",
            direction=V1Signal.BUY,
            entry_price=1160.0,
            stop_loss_price=1150.0,
            target_price=1180.0,
            decision_timestamp=test_now,
            valid_until=test_now + timedelta(minutes=10),
            entry_trigger="VWAP breakout",
            strategy_id="v1-momentum-vwap",
            model_version="phase9-logistic-v1",
            data_provenance="UPSTOX_LIVE",
            status=V1SetupStatus.CONFIRMED,
        )
        setup_store.save(rel_setup)

        itc_setup = ConfirmedSetup.create(
            symbol="ITC",
            exchange="NSE",
            direction=V1Signal.BUY,
            entry_price=262.0,
            stop_loss_price=260.0,
            target_price=266.0,
            decision_timestamp=test_now,
            valid_until=test_now + timedelta(minutes=10),
            entry_trigger="VWAP breakout",
            strategy_id="v1-momentum-vwap",
            model_version="phase9-logistic-v1",
            data_provenance="UPSTOX_LIVE",
            status=V1SetupStatus.CONFIRMED,
        )
        setup_store.save(itc_setup)

        snap = pub.publish_snapshot(
            output_path=snap_path,
            market_feed=feed,
            now_dt=test_now,
            setup_store=setup_store,
            cycles_store=cycles_store,
            primary_symbol="RELIANCE",
        )

        # Default query resolves top candidate
        selected = _final_selected_symbol(snap)
        assert selected == "RELIANCE"

        # Explicit query for approved symbol on v1_signals succeeds
        selected_itc = _final_selected_symbol(snap, requested_symbol="ITC")
        assert selected_itc == "ITC"

        # Explicit query for unapproved/non-existent symbol does NOT authorize that symbol
        assert _final_selected_symbol(snap, requested_symbol="INVALID_SYM") != "INVALID_SYM"

        # record_review blocks review for unapproved symbol
        from dashboard.server import record_review
        from journal.manual_review import ManualReviewJournal
        with pytest.raises(ValueError, match="not the final selected candidate"):
            record_review(
                snapshot_path=snap_path,
                journal=ManualReviewJournal(tmp_path / "journal.jsonl"),
                action="REJECT",
                reviewed_at=test_now,
                review_note="Test note",
                symbol="INVALID_SYM",
            )


class TestBrokerLockSafetyInvariant:
    """Verifies that live broker execution remains permanently locked across all multi-symbol operations."""

    def test_broker_lock_always_enforced(self, tmp_path: Path) -> None:
        snap_path = tmp_path / "broker_lock_snapshot.json"
        setup_store = SetupStore(tmp_path / "setups.jsonl")
        cycles_store = pub.ShadowCycleStore(tmp_path / "cycles.jsonl")
        test_now = datetime(2026, 10, 26, 4, 30, tzinfo=UTC)

        snap = pub.publish_snapshot(
            output_path=snap_path,
            now_dt=test_now,
            setup_store=setup_store,
            cycles_store=cycles_store,
        )

        assert snap["authority"] == "OBSERVATION_ONLY"
        assert snap["risk"]["limits"]["live_broker_execution"] == "LOCKED"
        assert snap["execution"]["automated_execution"] is False
        assert snap["execution"]["broker_orders"] == 0
        assert snap["maahi"]["broker_lock"]["status"] == "LOCKED"
        assert snap["maahi"]["broker_lock"]["automated_execution"] is False


class TestLiveSessionObservationValidation:
    """Verifies live-session multi-symbol market review behavior and safety gates."""

    def test_open_market_session_validation(self, tmp_path: Path, monkeypatch) -> None:
        snap_path = tmp_path / "live_session_snapshot.json"
        setup_store = SetupStore(tmp_path / "setups.jsonl")
        cycles_store = pub.ShadowCycleStore(tmp_path / "cycles.jsonl")

        # 09:25 IST on a trading Tuesday (2026-10-27)
        test_now = datetime(2026, 10, 27, 3, 55, tzinfo=UTC)

        c_ts = (test_now - timedelta(minutes=5)).isoformat()
        candles_map = {
            "ITC": [_make_candle(c_ts, 258.5, 259.5, 258.0, 259.0, provenance="UPSTOX_LIVE_SESSION")],
            "RELIANCE": [_make_candle(c_ts, 1198.0, 1200.0, 1192.0, 1195.0, provenance="UPSTOX_LIVE_SESSION")],
            "HDFCBANK": [_make_candle(c_ts, 686.0, 689.0, 685.0, 688.0, provenance="UPSTOX_LIVE_SESSION")],
            "TCS": [_make_candle(c_ts, 2495.0, 2500.0, 2485.0, 2490.0, provenance="UPSTOX_LIVE_SESSION")],
            "EICHERMOT": [_make_candle(c_ts, 7100.0, 7130.0, 7090.0, 7120.0, provenance="UPSTOX_LIVE_SESSION")],
        }

        quotes_map = {
            "NSE_EQ|INE154A01025": {"last_price": 259.0, "net_change": 0.5, "ohlc": {"open": 258.5, "close": 258.5}},
            "NSE_EQ|INE002A01018": {"last_price": 1195.0, "net_change": -5.0, "ohlc": {"open": 1200.0, "close": 1200.0}},
            "NSE_EQ|INE040A01034": {"last_price": 688.0, "net_change": 1.0, "ohlc": {"open": 687.0, "close": 687.0}},
            "NSE_EQ|INE467B01029": {"last_price": 2490.0, "net_change": -10.0, "ohlc": {"open": 2500.0, "close": 2500.0}},
            "NSE_EQ|INE066A01021": {"last_price": 7120.0, "net_change": 25.0, "ohlc": {"open": 7095.0, "close": 7095.0}},
        }

        monkeypatch.setattr(pub.MaahiMarketFeed, "fetch_candles", lambda self, s, **k: candles_map.get(s, []))
        monkeypatch.setattr(pub, "fetch_live_quotes", lambda *a, **k: quotes_map)
        monkeypatch.setattr(
            pub,
            "_get_live_news_risk",
            lambda sym, as_of: {
                "gate_status": "UNKNOWN",
                "status": "UNKNOWN",
                "data_freshness": "STALE",
                "explanation": "Research data is stale beyond maximum allowable policy window; failing safe.",
            },
        )
        feed = pub.MaahiMarketFeed(access_token="test_token")
        feed.healthy = True

        snap = pub.publish_snapshot(
            output_path=snap_path,
            market_feed=feed,
            now_dt=test_now,
            setup_store=setup_store,
            cycles_store=cycles_store,
        )

        assert snap["market"]["freshness_state"] == "LIVE"
        assert snap["metadata"]["session_state"]["is_open"] is True
        assert snap["metadata"]["session_state"]["status"] == "LIVE_MARKET_OPEN"

        # Verify read model extraction for all 5 symbols
        for sym in ("ITC", "RELIANCE", "HDFCBANK", "TCS", "EICHERMOT"):
            panel = build_live_review(snap, symbol=sym, now=test_now)
            assert panel.symbol == sym
            assert panel.status == "LIVE"
            assert panel.freshness_state == "LIVE"
            assert panel.candle_age_seconds == 0.0
            assert panel.last_price is not None
            assert panel.gates_summary["states"]["data_fresh"] is True
            # News risk gate remains fail-closed (blocked) when research data is stale
            assert panel.gates_summary["states"]["research_valid"] is False
            assert panel.signal == "WAIT"
            assert panel.setup_status == "BLOCKED"
