"""Tests for 08:55 IST pre-open health check, runtime holiday calendar, and universe loader."""

from __future__ import annotations

from datetime import date
import json
from types import SimpleNamespace

import pytest

from jarvis.tasks.notifications import TelegramBotSink
from market_data.recorder.calendar import check_nse_trading_day
from market_data.recorder.preopen_check import run_preopen_health_check
from market_data.recorder.universe_loader import (
    INDIA_VIX_KEY,
    NIFTY50_INDEX_KEY,
    resolve_recorder_universe,
    validate_feed_mode,
)


class _DummyResponse:
    def __init__(self, status_code: int, payload: dict) -> None:
        self.status_code = status_code
        self.ok = 200 <= status_code < 400
        self._payload = payload

    def json(self) -> dict:
        return self._payload


def test_universe_loader_nifty50_default_and_isin_bridge() -> None:
    plan = resolve_recorder_universe(universe="nifty50", as_of_date=date(2026, 12, 22))
    assert plan.universe == "nifty50"
    assert plan.horizon_clamped is True
    assert plan.effective_date == "2026-10-15"
    # 50 equities + India VIX + Nifty 50 index
    assert len(plan.entries) == 52
    assert plan.missing_symbols == ()
    key_to_sym = plan.instrument_key_to_symbol()
    assert INDIA_VIX_KEY in key_to_sym
    assert NIFTY50_INDEX_KEY in key_to_sym
    assert key_to_sym["NSE_EQ|INE155A01022"] == "TMPV"
    assert key_to_sym["NSE_EQ|INE758T01015"] == "ETERNAL"
    assert len(plan.connections) == 1
    assert plan.connections[0].total_keys == 52


def test_universe_loader_nifty100_marketcalls_and_sharding() -> None:
    plan = resolve_recorder_universe(
        universe="nifty100",
        as_of_date=date(2026, 11, 30),
        max_keys_per_connection=60,
    )
    assert plan.universe == "nifty100"
    assert plan.horizon_clamped is False
    assert len(plan.entries) == 102
    assert plan.missing_symbols == ()
    assert len(plan.connections) == 2
    assert plan.connections[0].total_keys == 60
    assert plan.connections[1].total_keys == 42


def test_full_d30_mode_is_rejected() -> None:
    with pytest.raises(ValueError, match="full_d30"):
        validate_feed_mode("full_d30")
    with pytest.raises(ValueError, match="full_d30"):
        resolve_recorder_universe(group_modes={"equities": "full_d30"})


def test_calendar_uses_upstox_api_and_warns_on_2027_fallback() -> None:
    def _fake_holidays_get(url, **kwargs):
        return _DummyResponse(
            200,
            {
                "status": "success",
                "data": [
                    {
                        "date": "2027-01-26",
                        "description": "Republic Day",
                        "holiday_type": "TRADING_HOLIDAY",
                        "closed_exchanges": ["NSE", "BSE"],
                    }
                ],
            },
        )

    res_api = check_nse_trading_day(date(2027, 1, 26), http_get=_fake_holidays_get)
    assert res_api.source == "upstox_api"
    assert res_api.is_trading_day is False
    assert res_api.is_holiday is True
    assert res_api.holiday_description == "Republic Day"

    def _failing_get(url, **kwargs):
        raise RuntimeError("offline")

    res_fb = check_nse_trading_day(date(2027, 1, 27), http_get=_failing_get)
    assert res_fb.source == "static_fallback"
    assert res_fb.warning is not None and "2027-01-01" in res_fb.warning


def test_preopen_check_expired_token_sends_redacted_telegram_alert(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    secret_tok = "SECRET_UPSTOX_JWT_XYZ123456"
    monkeypatch.setenv("UPSTOX_ACCESS_TOKEN", secret_tok)
    monkeypatch.setenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false")

    sent: list[tuple[str, str]] = []

    def _fake_transport(url: str, body: bytes, timeout: float) -> int:
        payload = json.loads(body.decode("utf-8"))
        sent.append((url, payload["text"]))
        return 200

    sink = TelegramBotSink(
        bot_token="111:TG_SECRET_TOK",
        chat_id="999",
        transport=_fake_transport,
    )

    def _fake_401(url, **kwargs):
        return _DummyResponse(401, {"status": "error", "message": f"bad {secret_tok}"})

    report = run_preopen_health_check(
        universe="nifty50",
        as_of_date=date(2026, 12, 22),
        data_root=tmp_path,
        http_get=_fake_401,
        ntp_probe=lambda: 5.0,
        disk_usage_fn=lambda _: SimpleNamespace(free=50 * 1024**3),
        telegram_sink=sink,
    )
    assert report.passed is False
    assert report.alert_sent is True
    tok_item = next(c for c in report.checks if c.name == "upstox_token")
    assert tok_item.passed is False
    assert "Upstox token invalid or expired: regenerate before 09:00 IST" in tok_item.detail
    assert len(sent) == 1
    assert secret_tok not in sent[0][1]
    assert "TG_SECRET_TOK" not in sent[0][1]
    assert "invalid or expired: regenerate before 09:00 IST" in sent[0][1]


def test_preopen_check_all_green(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.setenv("UPSTOX_ACCESS_TOKEN", "VALID_TOKEN_FOR_TEST_12345")
    monkeypatch.setenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false")

    report = run_preopen_health_check(
        universe="nifty50",
        as_of_date=date(2026, 12, 22),
        data_root=tmp_path,
        http_get=lambda url, **kw: _DummyResponse(200, {"status": "success", "data": {"user_id": "X"}}),
        ntp_probe=lambda: 12.5,
        disk_usage_fn=lambda _: SimpleNamespace(free=50 * 1024**3),
    )
    assert report.passed is True
    assert report.alert_sent is False


def test_preopen_check_fails_on_low_disk_and_ntp_drift(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.setenv("UPSTOX_ACCESS_TOKEN", "VALID_TOKEN_FOR_TEST_12345")
    monkeypatch.setenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false")

    sink = TelegramBotSink(
        bot_token="111:TG_SECRET_TOK",
        chat_id="999",
        transport=lambda url, body, timeout: 200,
    )
    report = run_preopen_health_check(
        universe="nifty50",
        as_of_date=date(2026, 12, 22),
        data_root=tmp_path,
        min_free_gb=5.0,
        max_clock_offset_ms=500.0,
        http_get=lambda url, **kw: _DummyResponse(200, {"status": "success"}),
        ntp_probe=lambda: 3500.0,
        disk_usage_fn=lambda _: SimpleNamespace(free=1 * 1024**3),
        telegram_sink=sink,
    )
    assert report.passed is False
    assert report.alert_sent is True
    by_name = {c.name: c for c in report.checks}
    assert by_name["disk_space"].passed is False
    assert by_name["ntp_clock"].passed is False
