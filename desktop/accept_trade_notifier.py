"""Detects ACCEPT TRADE button activation transitions and dispatches alerts."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from threading import RLock
import time
from typing import Any, Callable, Mapping, Sequence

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


def _load_runtime_nifty_candles(max_bars: int = 40) -> list[dict[str, Any]] | None:
    """Load recent NIFTY 50 5m candles from today's observation ledger when charts omit NIFTY 50."""
    try:
        from pathlib import Path
        import json

        today_tag = datetime.now(_IST).strftime("%Y%m%d")
        obs_path = Path(f".stock_bot_runtime/production_observation/SESSION-{today_tag}-STAGE-B/observation_candles.jsonl")
        if not obs_path.exists():
            return None
        bars: list[dict[str, Any]] = []
        with obs_path.open("r", encoding="utf-8") as fh:
            for line in fh:
                if '"NIFTY 50"' not in line:
                    continue
                rec = json.loads(line)
                if rec.get("symbol") == "NIFTY 50":
                    bars.append(rec)
        return bars[-max_bars:] if bars else None
    except Exception:
        return None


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


def evaluate_entry_quality_guard(
    setup: Mapping[str, Any] | None,
    *,
    sym_candles: Sequence[Mapping[str, Any]] | None = None,
    nifty_candles: Sequence[Mapping[str, Any]] | None = None,
    max_vwap_stretch_pct: float = 0.0075,
    min_obstacle_r: float = 0.35,
) -> tuple[bool, str | None]:
    """Reject chased vertical peaks, zero-room obstacles, adverse regime/index trends, and NIFTY ceiling/floor traps."""
    if not isinstance(setup, Mapping):
        return False, "Missing setup payload"

    direction = str(setup.get("direction") or setup.get("signal") or "").strip().upper()
    entry = _to_float(setup.get("entry"))
    stop_loss = _to_float(setup.get("stop_loss"))
    current_price = _to_float(setup.get("price"))
    if entry is None or stop_loss is None:
        return True, None

    # 0. Index / Sector alignment check when regime metadata is present
    nifty_trend = str(setup.get("nifty_trend") or setup.get("nifty_trend_at_entry") or "").strip().upper()
    sector_trend = str(setup.get("sector_trend") or setup.get("sector_trend_at_entry") or "").strip().upper()
    if direction in ("LONG", "BUY"):
        if "BEARISH" in nifty_trend:
            return False, f"NIFTY trend adverse for LONG ({nifty_trend})"
        if "LAGGING" in sector_trend:
            return False, f"Sector trend lagging for LONG ({sector_trend})"
    elif direction in ("SHORT", "SELL"):
        if "BULLISH" in nifty_trend:
            return False, f"NIFTY trend adverse for SHORT ({nifty_trend})"
        if "LEADING" in sector_trend:
            return False, f"Sector trend leading for SHORT ({sector_trend})"

    risk = abs(entry - stop_loss)
    ref_price = entry
    if current_price is not None and current_price > 0:
        if direction in ("LONG", "BUY") and current_price > entry:
            ref_price = current_price
        elif direction in ("SHORT", "SELL") and current_price < entry:
            ref_price = current_price

    # 1. Immediate structural obstacle check (insufficient R-room before resistance/support)
    if risk > 0:
        if direction in ("LONG", "BUY"):
            res = setup.get("nearest_resistance")
            if isinstance(res, Mapping):
                res_lvl = _to_float(res.get("low") or res.get("level"))
                if res_lvl is not None and 0 <= (res_lvl - ref_price) / risk < min_obstacle_r:
                    return False, "Overhead resistance too close (<0.35R room)"
        elif direction in ("SHORT", "SELL"):
            sup = setup.get("nearest_support")
            if isinstance(sup, Mapping):
                sup_lvl = _to_float(sup.get("high") or sup.get("level"))
                if sup_lvl is not None and 0 <= (ref_price - sup_lvl) / risk < min_obstacle_r:
                    return False, "Underlying support too close (<0.35R room)"

    # 2. Overextended VWAP distance / vertical consecutive-bar chase check
    vwap = _to_float(setup.get("vwap"))
    if isinstance(sym_candles, (list, tuple)) and len(sym_candles) >= 2:
        parsed_bars: list[tuple[float, float, float, float, float, str]] = []
        for bar in sym_candles:
            if not isinstance(bar, Mapping):
                continue
            o = _to_float(bar.get("open"))
            h = _to_float(bar.get("high"))
            l = _to_float(bar.get("low"))
            c = _to_float(bar.get("close"))
            v = _to_float(bar.get("volume")) or 0.0
            ts_raw = str(bar.get("timestamp") or bar.get("candle_timestamp") or bar.get("time") or "")
            date_prefix = ts_raw[:10] if len(ts_raw) >= 10 and ts_raw[4:5] == "-" else ""
            if None in (o, h, l, c) or c <= 0:
                continue
            parsed_bars.append((o, h, l, c, max(0.0, v), date_prefix))
        if (vwap is None or vwap <= 0) and parsed_bars:
            latest_date = parsed_bars[-1][5]
            session_bars = [b for b in parsed_bars if not latest_date or b[5] == latest_date]
            pv_sum = 0.0
            vol_sum = 0.0
            for _o, h, l, c, v, _d in session_bars:
                if v > 0:
                    pv_sum += ((h + l + c) / 3.0) * v
                    vol_sum += v
            if vol_sum > 0:
                vwap = pv_sum / vol_sum
        if len(parsed_bars) >= 2:
            consec = 0
            base_open = parsed_bars[-1][0]
            for o, _h, _l, c, _v, _d in reversed(parsed_bars[-6:]):
                if direction in ("LONG", "BUY") and c > o:
                    consec += 1
                    base_open = o
                elif direction in ("SHORT", "SELL") and c < o:
                    consec += 1
                    base_open = o
                else:
                    break
            if consec >= 4 and base_open > 0:
                impulse_pct = abs(parsed_bars[-1][3] - base_open) / base_open
                if impulse_pct >= 0.0065:
                    return False, f"Vertical {consec}-bar chase ({impulse_pct * 100:.2f}%) without pullback"
            if consec >= 2 and base_open > 0:
                impulse_pct = abs(parsed_bars[-1][3] - base_open) / base_open
                if impulse_pct >= 0.0080:
                    return False, f"Vertical {consec}-bar spike ({impulse_pct * 100:.2f}%) without pullback"

    if vwap is not None and vwap > 0:
        if direction in ("LONG", "BUY"):
            stretch = (ref_price - vwap) / vwap
            if stretch > max_vwap_stretch_pct:
                return False, f"Extended +{stretch * 100:.2f}% above VWAP — wait for pullback"
        elif direction in ("SHORT", "SELL"):
            stretch = (vwap - ref_price) / vwap
            if stretch > max_vwap_stretch_pct:
                return False, f"Extended -{stretch * 100:.2f}% below VWAP — wait for pullback"

    # 3. Benchmark NIFTY 50 intraday ceiling/floor guard (prevent buying stock into NIFTY resistance)
    if isinstance(nifty_candles, (list, tuple)) and len(nifty_candles) >= 8:
        nbars: list[tuple[float, float, float, float]] = []
        for bar in nifty_candles[-30:]:
            if not isinstance(bar, Mapping):
                continue
            o = _to_float(bar.get("open"))
            h = _to_float(bar.get("high"))
            l = _to_float(bar.get("low"))
            c = _to_float(bar.get("close"))
            if None in (o, h, l, c) or c <= 0 or h <= 0 or l <= 0:
                continue
            nbars.append((o, h, l, c))
        if len(nbars) >= 8:
            swing_high = max(b[1] for b in nbars[:-1])
            swing_low = min(b[2] for b in nbars[:-1])
            last_o, _last_h, _last_l, last_c = nbars[-1]
            prev_c = nbars[-2][3]
            if direction in ("LONG", "BUY") and swing_high > swing_low:
                near_res = ((swing_high - last_c) / swing_high) <= 0.0008 and ((last_c - swing_low) / swing_low) >= 0.0030
                overbought_ceiling = ((swing_high - last_c) / swing_high) <= 0.0015 and ((last_c - swing_low) / swing_low) >= 0.0090
                rejecting_res = last_c < last_o and last_c < prev_c and ((swing_high - max(b[1] for b in nbars[-2:])) / swing_high) <= 0.0012
                two_red_off_high = (
                    len(nbars) >= 3
                    and last_c < last_o
                    and nbars[-2][3] < nbars[-2][0]
                    and last_c < prev_c
                    and ((swing_high - max(b[1] for b in nbars[-3:])) / swing_high) <= 0.0025
                )
                if near_res or overbought_ceiling or rejecting_res or two_red_off_high:
                    return False, "NIFTY 50 pressing/rejecting intraday resistance"
            elif direction in ("SHORT", "SELL") and swing_high > swing_low:
                near_sup = ((last_c - swing_low) / swing_low) <= 0.0008 and ((swing_high - last_c) / swing_high) >= 0.0030
                oversold_floor = ((last_c - swing_low) / swing_low) <= 0.0015 and ((swing_high - last_c) / swing_high) >= 0.0090
                bouncing_sup = last_c > last_o and last_c > prev_c and ((min(b[2] for b in nbars[-2:]) - swing_low) / swing_low) <= 0.0012
                two_green_off_low = (
                    len(nbars) >= 3
                    and last_c > last_o
                    and nbars[-2][3] > nbars[-2][0]
                    and last_c > prev_c
                    and ((min(b[2] for b in nbars[-3:]) - swing_low) / swing_low) <= 0.0025
                )
                if near_sup or oversold_floor or bouncing_sup or two_green_off_low:
                    return False, "NIFTY 50 pressing/bouncing off intraday support"

    return True, None


def is_best_trade_quality(
    setup: Mapping[str, Any] | None,
    *,
    min_rvol: float = 0.55,
    min_risk_reward: float = 1.25,
    sym_candles: Sequence[Mapping[str, Any]] | None = None,
    nifty_candles: Sequence[Mapping[str, Any]] | None = None,
) -> bool:
    """Return True only when an active setup meets volume, risk/reward, and anti-chase thresholds."""
    if not is_accept_active(setup) or not isinstance(setup, Mapping):
        return False

    rvol = _extract_rvol(setup)
    if rvol is not None and rvol < min_rvol:
        return False

    regime = str(setup.get("market_regime") or setup.get("regime") or "").strip().upper()
    if any(tok in regime for tok in ("RANGE", "SIDEWAYS")) and rvol is not None and rvol < 1.35:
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

    guard_ok, _reason = evaluate_entry_quality_guard(
        setup,
        sym_candles=sym_candles,
        nifty_candles=nifty_candles,
    )
    return guard_ok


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
        min_rvol: float = 0.55,
        min_risk_reward: float = 1.25,
        strict_quality_gate: bool = True,
        clock: Callable[[], float] | None = None,
        watchlist_service: Any | None = None,
    ) -> None:
        self._notification_manager = notification_manager
        self._cooldown_seconds = float(cooldown_seconds)
        self._alert_hold_seconds = float(alert_hold_seconds)
        self._min_rvol = float(min_rvol)
        self._min_risk_reward = float(min_risk_reward)
        self._strict_quality_gate = bool(strict_quality_gate)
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
        session_lbl = str(
            market_state.get("market_session")
            or market_state.get("session_status")
            or ""
        ).upper()
        freshness = str(market_state.get("freshness_state") or market_state.get("data_freshness") or "").upper()
        feed_st = str(market_state.get("feed_status") or "").upper()
        if "CLOSED" in session_lbl:
            return None
        is_open_session = any(tok in session_lbl for tok in ("OPEN", "ENTRY_WINDOW", "LIVE_MARKET"))
        is_live_connected = (freshness == "LIVE" and feed_st == "CONNECTED")
        if not is_open_session and not is_live_connected:
            return None
        if not session_lbl:
            session_lbl = "LIVE_MARKET_OPEN"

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
            f"📅 Date: {today_key} ({now_ist.strftime('%H:%M IST')})\n"
            f"🏛️ Session: {session_lbl}\n"
            f"🎯 Top Scanner Picks: {picks_str}\n"
            f"📌 Monitored Watchlist: {pinned_str}\n\n"
            "Automated ACCEPT TRADE alerts are active—no action needed."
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

        nifty_candles: Sequence[Mapping[str, Any]] | None = None
        if isinstance(charts, Mapping):
            raw_nifty = (
                charts.get("NIFTY 50")
                or charts.get("NIFTY50")
                or charts.get("NIFTY")
                or charts.get("^NSEI")
            )
            if isinstance(raw_nifty, (list, tuple)):
                nifty_candles = raw_nifty
        if nifty_candles is None:
            raw_mkt_nifty = market_state.get("nifty_candles")
            if isinstance(raw_mkt_nifty, (list, tuple)):
                nifty_candles = raw_mkt_nifty
        if nifty_candles is None:
            nifty_candles = _load_runtime_nifty_candles()

        with self._lock:
            # Rank newly eligible best-trade candidates by (rvol, risk_reward) so best trade goes first
            candidates: list[tuple[tuple[int, float, float], str, Mapping[str, Any], float | None, bool]] = []
            for sym, setup in setups.items():
                raw_sym_c = charts.get(sym) if isinstance(charts, Mapping) else None
                sym_candles = raw_sym_c if isinstance(raw_sym_c, (list, tuple)) else None
                rvol_val = _extract_rvol(setup)
                rr_val = _compute_risk_reward(setup)
                is_best = is_best_trade_quality(
                    setup,
                    min_rvol=self._min_rvol,
                    min_risk_reward=self._min_risk_reward,
                    sym_candles=sym_candles,
                    nifty_candles=nifty_candles,
                )
                if self._strict_quality_gate:
                    active = is_best
                else:
                    active = (
                        is_accept_active(setup)
                        and (rvol_val is None or rvol_val >= self._min_rvol)
                        and (rr_val is None or rr_val >= self._min_risk_reward)
                    )
                was_active = self._active_symbols.get(sym, False)
                self._active_symbols[sym] = active

                if not active or was_active:
                    continue

                rvol_score = rvol_val if rvol_val is not None else 1.0
                rr_score = rr_val or 1.5
                candidates.append(((1 if is_best else 0, rvol_score, rr_score), sym, setup, rvol_val, is_best))

            candidates.sort(key=lambda item: item[0], reverse=True)
            for idx, ((_best_flag, rvol_score, rr_score), sym, setup, rvol_val, is_best) in enumerate(candidates):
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
                is_top_pick = is_best and idx == 0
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
