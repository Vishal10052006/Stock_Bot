"""Detects ACCEPT TRADE button activation transitions and dispatches alerts."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from threading import RLock
import time
from typing import Any, Callable, Mapping

from jarvis.tasks.notifications import (
    Notification,
    NotificationManager,
    NotificationSeverity,
    NotificationType,
)
from market.monitoring_watchlist import (
    get_current_session_date,
    get_monitoring_watchlist_service,
)

_IST = timezone(timedelta(hours=5, minutes=30))
_ACTIONABLE_DIRS = frozenset({"LONG", "SHORT", "BUY", "SELL"})
_BLOCKED_TOKENS = ("BLOCKED", "REJECT", "NO_TRADE", "WAIT")
_CONFIRMED_TOKENS = ("CONFIRMED", "APPROVED", "ELIGIBLE")


def _to_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return num


def is_accept_active(setup: Mapping[str, Any] | None) -> bool:
    """Return True when the setup satisfies the UI ACCEPT TRADE activation rules."""
    if not isinstance(setup, Mapping):
        return False

    direction = str(setup.get("direction") or setup.get("signal") or "STAND_ASIDE").strip().upper()
    if direction not in _ACTIONABLE_DIRS:
        return False

    setup_status = str(setup.get("setup_status") or "").strip().upper()
    is_blocked = (
        any(tok in setup_status for tok in _BLOCKED_TOKENS)
        or setup.get("market_structure_blocked") is True
        or setup.get("is_entry_eligible") is False
    )
    if is_blocked:
        return False

    is_confirmed = setup_status == "VALID_SETUP" or any(tok in setup_status for tok in _CONFIRMED_TOKENS)
    if not is_confirmed:
        return False

    entry = _to_float(setup.get("entry"))
    stop_loss = _to_float(setup.get("stop_loss"))
    return entry is not None and entry > 0 and stop_loss is not None and stop_loss > 0


def _extract_rvol(setup: Mapping[str, Any]) -> float | None:
    for key in ("rvol", "relative_volume"):
        val = _to_float(setup.get(key))
        if val is not None:
            return val
    ms = setup.get("market_structure")
    if isinstance(ms, Mapping):
        for key in ("rvol", "relative_volume"):
            val = _to_float(ms.get(key))
            if val is not None:
                return val
    return None


def _compute_risk_reward(setup: Mapping[str, Any]) -> float | None:
    rr = _to_float(setup.get("risk_reward"))
    if rr is not None and rr > 0:
        return rr
    entry = _to_float(setup.get("entry"))
    stop_loss = _to_float(setup.get("stop_loss"))
    target_2 = _to_float(setup.get("target_2")) or _to_float(setup.get("target_1"))
    if entry and stop_loss and target_2:
        risk = abs(entry - stop_loss)
        if risk > 0:
            return round(abs(target_2 - entry) / risk, 2)
    return None


def is_best_trade_quality(
    setup: Mapping[str, Any] | None,
    *,
    min_rvol: float = 0.80,
    min_risk_reward: float = 1.25,
) -> bool:
    """Return True only when an active setup meets volume and risk/reward quality thresholds."""
    if not is_accept_active(setup) or not isinstance(setup, Mapping):
        return False

    rvol = _extract_rvol(setup)
    if rvol is not None and rvol < min_rvol:
        return False

    explicit_rr = _to_float(setup.get("risk_reward"))
    if explicit_rr is not None and explicit_rr > 0 and explicit_rr < min_risk_reward:
        return False

    entry = _to_float(setup.get("entry"))
    stop_loss = _to_float(setup.get("stop_loss"))
    target_2 = _to_float(setup.get("target_2"))
    target_1 = _to_float(setup.get("target_1"))
    current_price = _to_float(setup.get("price"))
    direction = str(setup.get("direction") or setup.get("signal") or "").strip().upper()
    if entry and stop_loss:
        risk = abs(entry - stop_loss)
        if risk > 0:
            # Check live effective R:R if current_price has already chased past entry
            ref_price = entry
            if current_price is not None and current_price > 0:
                if direction in ("LONG", "BUY") and current_price > entry:
                    ref_price = current_price
                elif direction in ("SHORT", "SELL") and current_price < entry:
                    ref_price = current_price
            live_risk = abs(ref_price - stop_loss)
            if live_risk <= 0:
                return False
            if target_2 is not None and target_2 > 0:
                if (abs(target_2 - ref_price) / live_risk) < min_risk_reward:
                    return False
            elif target_1 is not None and target_1 > 0:
                if (abs(target_1 - ref_price) / live_risk) < 1.0:
                    return False

    return True


def _format_price(val: Any) -> str:
    num = _to_float(val)
    if num is None or num <= 0:
        return "N/A"
    return f"₹{num:,.2f}"


def _format_ist_time(raw_ts: Any) -> str:
    if isinstance(raw_ts, str) and raw_ts.strip():
        try:
            dt = datetime.fromisoformat(raw_ts.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(_IST).strftime("%H:%M:%S IST")
        except ValueError:
            return raw_ts.strip()
    return datetime.now(_IST).strftime("%H:%M:%S IST")


def extract_scanner_source(snap_data: Mapping[str, Any] | None) -> Mapping[str, Any] | None:
    """Locate the scanner dict inside a runtime snapshot (supports views.scanner, scanner, or top-level)."""
    if not isinstance(snap_data, Mapping):
        return None
    for candidate in (
        snap_data.get("scanner"),
        (snap_data.get("views") or {}).get("scanner") if isinstance(snap_data.get("views"), Mapping) else None,
        snap_data.get("stock_scanner"),
        snap_data,
    ):
        if isinstance(candidate, Mapping) and ("rows" in candidate or "top_candidates" in candidate):
            return candidate
    return None


def extract_qualified_scanner_symbols(scanner_state: Mapping[str, Any] | None) -> list[str]:
    """Extract unique qualified stock symbols from a Stock Scanner state payload."""
    if not isinstance(scanner_state, Mapping):
        return []

    symbols: list[str] = []
    seen: set[str] = set()

    top_candidates = scanner_state.get("top_candidates")
    if isinstance(top_candidates, (list, tuple)):
        for cand in top_candidates:
            if not isinstance(cand, Mapping):
                continue
            sym = str(cand.get("symbol") or "").strip().upper()
            if sym and sym not in seen:
                seen.add(sym)
                symbols.append(sym)
        return symbols

    rows = scanner_state.get("rows")
    if isinstance(rows, (list, tuple)):
        for row in rows:
            if not isinstance(row, Mapping):
                continue
            sym = str(row.get("symbol") or "").strip().upper()
            if not sym or sym in seen:
                continue
            if row.get("qualified") is True or is_accept_active(row):
                seen.add(sym)
                symbols.append(sym)
    return symbols


class AcceptTradeNotifier:
    """Tracks per-symbol ACCEPT TRADE state, auto-pins qualified scanner stocks, and emits alerts."""

    def __init__(
        self,
        notification_manager: NotificationManager,
        *,
        cooldown_seconds: float = 300.0,
        alert_hold_seconds: float = 600.0,
        min_rvol: float = 0.80,
        min_risk_reward: float = 1.25,
        clock: Callable[[], float] | None = None,
        watchlist_service: Any | None = None,
    ) -> None:
        self._notification_manager = notification_manager
        self._cooldown_seconds = float(cooldown_seconds)
        self._alert_hold_seconds = float(alert_hold_seconds)
        self._min_rvol = float(min_rvol)
        self._min_risk_reward = float(min_risk_reward)
        self._clock = clock or time.monotonic
        self._watchlist_service = watchlist_service
        self._lock = RLock()
        self._active_symbols: dict[str, bool] = {}
        self._last_sent: dict[str, tuple[tuple[Any, ...], float]] = {}
        self._alerted_setups: dict[str, tuple[dict[str, Any], float]] = {}
        self._auto_pinned: set[tuple[str, str]] = set()
        self._morning_update_dates: set[str] = set()

    def emit_morning_update_if_due(
        self,
        market_state: Mapping[str, Any] | None,
        scanner_state: Mapping[str, Any] | None = None,
    ) -> Notification | None:
        """Push a once-per-day Morning Market Update when live market opens."""
        if not isinstance(market_state, Mapping):
            return None
        session_lbl = str(market_state.get("market_session") or market_state.get("session_status") or "").upper()
        if not any(tok in session_lbl for tok in ("OPEN", "ENTRY_WINDOW", "LIVE_MARKET")):
            return None

        now_ist = datetime.now(_IST)
        if not (9 <= now_ist.hour <= 10 and (now_ist.hour > 9 or now_ist.minute >= 0)):
            return None
        today_key = now_ist.strftime("%Y-%m-%d")

        with self._lock:
            if today_key in self._morning_update_dates:
                return None
            self._morning_update_dates.add(today_key)

        qualified = extract_qualified_scanner_symbols(scanner_state)
        picks_str = ", ".join(qualified) if qualified else "Scanning NSE universe..."
        pinned = market_state.get("pinned_symbols") or []
        pinned_str = ", ".join(str(s) for s in pinned) if pinned else "None yet"

        msg = (
            f"📅 <b>Date:</b> {today_key} ({now_ist.strftime('%H:%M IST')})\n"
            f"🏛️ <b>Session:</b> {session_lbl}\n"
            f"🎯 <b>Top Scanner Picks:</b> {picks_str}\n"
            f"📌 <b>Monitored Watchlist:</b> {pinned_str}\n\n"
            "Automated <b>ACCEPT TRADE</b> alerts are active—no action needed."
        )
        return self._notification_manager.emit(
            NotificationType.MARKET_ALERT,
            NotificationSeverity.INFO,
            title="🌅 MORNING MARKET UPDATE — NSE LIVE",
            message=msg,
            correlation_id=f"morning_update:{today_key}",
            metadata={"telegram": True, "event": "morning_update", "date": today_key},
        )

    def get_active_alerted_setups(self) -> dict[str, dict[str, Any]]:
        """Return setups recently alerted to Telegram within the hold window so UI keeps Accept unlocked."""
        now = self._clock()
        with self._lock:
            expired = [sym for sym, (_, ts) in self._alerted_setups.items() if (now - ts) > self._alert_hold_seconds]
            for sym in expired:
                self._alerted_setups.pop(sym, None)
            return {sym: dict(payload) for sym, (payload, _) in self._alerted_setups.items()}

    def process_scanner_state(self, scanner_state: Mapping[str, Any] | None) -> list[str]:
        """Auto-pin newly qualified scanner stocks to the Market Dashboard watchlist."""
        qualified = extract_qualified_scanner_symbols(scanner_state)
        if not qualified:
            return []

        svc = self._watchlist_service or get_monitoring_watchlist_service()
        session_date = get_current_session_date()
        newly_pinned: list[str] = []

        with self._lock:
            existing_pinned = {
                str(rec.symbol).strip().upper()
                for rec in svc.get_pinned_records(session_date=session_date)
            }
            for sym in qualified:
                key = (session_date, sym)
                if key in self._auto_pinned:
                    continue
                self._auto_pinned.add(key)
                if sym not in existing_pinned:
                    svc.pin_symbol(sym, user_id="scanner_auto")
                    existing_pinned.add(sym)
                    newly_pinned.append(sym)

        return newly_pinned

    def process_market_state(
        self,
        market_state: Mapping[str, Any] | None,
        *,
        charts: Mapping[str, Any] | None = None,
    ) -> list[Notification]:
        """Inspect market dashboard state and emit notifications for newly active ACCEPT TRADE setups."""
        if not isinstance(market_state, Mapping):
            return []

        setups: dict[str, Mapping[str, Any]] = {}
        multi = market_state.get("multi_trade_setups")
        if isinstance(multi, Mapping):
            for sym, setup in multi.items():
                if isinstance(setup, Mapping):
                    setups[str(sym).upper()] = setup

        if not setups:
            primary_sym = str(market_state.get("symbol") or "").strip().upper()
            primary_setup = market_state.get("trade_setup")
            if primary_sym and isinstance(primary_setup, Mapping):
                setups[primary_sym] = primary_setup

        emitted: list[Notification] = []
        now = self._clock()

        with self._lock:
            # Rank newly eligible best-trade candidates by (rvol, risk_reward) so best trade goes first
            candidates: list[tuple[tuple[float, float], str, Mapping[str, Any]]] = []
            for sym, setup in setups.items():
                active = is_best_trade_quality(
                    setup,
                    min_rvol=self._min_rvol,
                    min_risk_reward=self._min_risk_reward,
                )
                was_active = self._active_symbols.get(sym, False)
                self._active_symbols[sym] = active

                if not active or was_active:
                    continue

                rvol_val = _extract_rvol(setup)
                rvol_score = rvol_val if rvol_val is not None else 1.0
                rr_score = _compute_risk_reward(setup) or 1.5
                candidates.append(((rvol_score, rr_score), sym, setup, rvol_val))

            candidates.sort(key=lambda item: item[0], reverse=True)
            for idx, ((rvol_score, rr_score), sym, setup, rvol_val) in enumerate(candidates):
                direction = str(setup.get("direction") or setup.get("signal") or "").strip().upper()
                status = str(setup.get("setup_status") or "CONFIRMED SETUP").strip()
                entry = _to_float(setup.get("entry"))
                stop_loss = _to_float(setup.get("stop_loss"))
                target_1 = _to_float(setup.get("target_1"))
                target_2 = _to_float(setup.get("target_2"))

                sig = (sym, direction, status, entry, stop_loss, target_1)
                prev = self._last_sent.get(sym)
                if prev is not None:
                    prev_sig, prev_ts = prev
                    if prev_sig == sig and (now - prev_ts) < self._cooldown_seconds:
                        continue

                entry_zone = str(setup.get("entry_zone") or "").strip() or _format_price(entry)
                alert_time_str = _format_ist_time(
                    market_state.get("observed_at") or market_state.get("timestamp")
                )
                raw_candle_ts = setup.get("candle_timestamp")
                candle_time_str = _format_ist_time(raw_candle_ts) if raw_candle_ts else None
                decision_id = str(setup.get("decision_id") or f"ACCEPT-{sym}")
                is_top_pick = idx == 0
                dir_emoji = "📈" if direction in ("LONG", "BUY") else "📉"

                lines = [
                    f"{dir_emoji} Direction: {direction}" + (" (🏆 BEST TRADE)" if is_top_pick else ""),
                    f"✅ Status: {status}",
                    f"💰 Entry: {entry_zone}",
                    f"🛑 Stop Loss: {_format_price(stop_loss)}",
                ]
                if target_1 is not None and target_1 > 0:
                    t_line = f"🎯 Target 1: {_format_price(target_1)}"
                    if target_2 is not None and target_2 > 0:
                        t_line += f"  |  Target 2: {_format_price(target_2)}"
                    lines.append(t_line)
                rvol_text = f"{rvol_val:.2f}x" if rvol_val is not None else "N/A"
                lines.append(f"📊 Quality: R:R 1:{rr_score:.2f}  |  RVOL {rvol_text}")
                lines.append(f"⏰ Alerted: {alert_time_str}")
                if candle_time_str:
                    lines.append(f"🕯️ Candle: {candle_time_str}")

                chart_png: bytes | None = None
                if isinstance(charts, Mapping):
                    sym_candles = charts.get(sym)
                    if isinstance(sym_candles, (list, tuple)) and len(sym_candles) >= 2:
                        try:
                            from desktop.chart_snapshot import render_trade_setup_chart_png

                            chart_png = render_trade_setup_chart_png(
                                sym,
                                sym_candles,
                                direction=direction,
                                entry=entry,
                                stop_loss=stop_loss,
                                target_1=target_1,
                                target_2=target_2,
                                current_price=_to_float(setup.get("price")),
                                status=status,
                            )
                        except Exception:
                            chart_png = None

                notif_meta: dict[str, Any] = {
                    "telegram": True,
                    "event": "accept_trade_activated",
                    "symbol": sym,
                    "direction": direction,
                    "decision_id": decision_id,
                    "best_trade": is_top_pick,
                    "risk_reward": rr_score,
                    "rvol": rvol_score,
                }
                if chart_png:
                    notif_meta["image_bytes"] = chart_png

                notif = self._notification_manager.emit(
                    NotificationType.DECISION_ALERT,
                    NotificationSeverity.INFO,
                    title=f"{'🏆 BEST ' if is_top_pick else '🚨 '}ACCEPT TRADE ACTIVE: {sym}",
                    message="\n".join(lines),
                    correlation_id=f"accept_trade:{decision_id}:{direction}:{entry}:{stop_loss}",
                    metadata=notif_meta,
                )
                self._last_sent[sym] = (sig, now)
                self._alerted_setups[sym] = (
                    {
                        "symbol": sym,
                        "direction": direction,
                        "setup_status": status,
                        "entry": entry,
                        "entry_zone": entry_zone,
                        "stop_loss": stop_loss,
                        "target_1": target_1,
                        "target_2": target_2,
                        "target_3": _to_float(setup.get("target_3")),
                        "risk_reward": rr_score,
                        "rvol": rvol_score,
                        "decision_id": decision_id,
                        "alerted_at": alert_time_str,
                        "best_trade": is_top_pick,
                    },
                    now,
                )
                emitted.append(notif)

        return emitted
