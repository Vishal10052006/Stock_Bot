"""Non-blocking Background Upstox V3 WebSocket Runner for Scalping, Microstructure & LOB Logging.

Strict safety invariants:
- PAPER_TRADING = True is enforced by default (Navia-only execution boundary).
- Runs in a background daemon thread with automatic reconnect so it never blocks
  the HTTP server or existing observation pipelines.
"""

from __future__ import annotations

import os

# Single-thread BLAS/OMP pinning on live entrypoint to keep ML inference <50ms
for _env_var in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_env_var, "1")

import gzip
import json
import logging
from pathlib import Path
import random
import threading
import time
import uuid
from typing import Any

from core.environment import load_environment
from market.data.ingestion.providers.upstox.auth import get_authorized_websocket_uri
from market.data.ingestion.providers.upstox.decoder import decode_feed_message
from market.data.ingestion.providers.upstox.generated import MarketDataFeedV3_pb2
from market.data.ingestion.providers.upstox.instrument_mapper import (
    CANONICAL_BENCHMARK_INSTRUMENT_KEY,
    is_benchmark_symbol,
)
from prediction_engine.config import TRAINING_UNIVERSE_25, ScalpingConfig
from prediction_engine.lob_logger import get_global_lob_logger, validate_lob_feed_mode
from prediction_engine.models import ScalpingPredictor
from prediction_engine.universe import PreOpenMetric, get_global_watchlist_selector
from trading.market_structure.microstructure_engine import (
    NormalizedTick,
    extract_upstox_v3_ticks,
    get_global_microstructure_registry,
)
from trading.scalping_manager import get_global_scalping_manager

logger = logging.getLogger(__name__)
REPO_ROOT = Path(__file__).resolve().parent.parent

_FALLBACK_ISIN_MAP: dict[str, str] = {
    "RELIANCE": "NSE_EQ|INE002A01018",
    "HDFCBANK": "NSE_EQ|INE040A01034",
    "ICICIBANK": "NSE_EQ|INE090A01021",
    "INFY": "NSE_EQ|INE009A01021",
    "TCS": "NSE_EQ|INE467B01029",
    "SBIN": "NSE_EQ|INE062A01020",
    "LT": "NSE_EQ|INE018A01030",
    "ITC": "NSE_EQ|INE154A01025",
    "BHARTIARTL": "NSE_EQ|INE397D01024",
    "AXISBANK": "NSE_EQ|INE238A01034",
    "KOTAKBANK": "NSE_EQ|INE237A01028",
    "HCLTECH": "NSE_EQ|INE860A01027",
    "BAJFINANCE": "NSE_EQ|INE296A01024",
    "TATASTEEL": "NSE_EQ|INE081A01020",
    "M&M": "NSE_EQ|INE101A01026",
    "MARUTI": "NSE_EQ|INE585B01010",
    "SUNPHARMA": "NSE_EQ|INE044A01036",
    "HINDALCO": "NSE_EQ|INE038A01020",
    "JSWSTEEL": "NSE_EQ|INE019A01038",
    "ADANIENT": "NSE_EQ|INE423A01024",
    "ADANIPORTS": "NSE_EQ|INE742F01042",
    "NTPC": "NSE_EQ|INE733E01010",
    "POWERGRID": "NSE_EQ|INE752E01010",
    "TRENT": "NSE_EQ|INE849A01020",
    "EICHERMOT": "NSE_EQ|INE066A01021",
}


def build_scalping_instrument_map(symbols: tuple[str, ...] = TRAINING_UNIVERSE_25) -> dict[str, str]:
    """Resolve symbol -> NSE_EQ|INE... using NSE.json.gz, .env UPSTOX_INSTRUMENT_MAP, and fallbacks."""
    resolved: dict[str, str] = {}

    gz_path = REPO_ROOT / "data/reference/upstox/NSE.json.gz"
    if gz_path.exists():
        try:
            with gzip.open(gz_path, "rt", encoding="utf-8") as fh:
                rows = json.load(fh)
            eq_map = {
                str(r.get("trading_symbol") or "").strip().upper(): str(r.get("instrument_key") or "").strip()
                for r in rows
                if r.get("segment") == "NSE_EQ" and r.get("instrument_type") == "EQ"
            }
            for sym in symbols:
                if sym in eq_map and eq_map[sym]:
                    resolved[sym] = eq_map[sym]
        except Exception as exc:
            logger.warning("Failed to load NSE.json.gz instrument map: %s", exc)

    raw_env_map = os.environ.get("UPSTOX_INSTRUMENT_MAP", "").strip()
    if raw_env_map:
        try:
            parsed = json.loads(raw_env_map)
            if isinstance(parsed, dict):
                for k, v in parsed.items():
                    ku = str(k).strip().upper()
                    vs = str(v).strip()
                    if ku and vs and not is_benchmark_symbol(ku):
                        resolved.setdefault(ku, vs)
        except Exception:
            pass

    for sym in symbols:
        if sym not in resolved and sym in _FALLBACK_ISIN_MAP:
            resolved[sym] = _FALLBACK_ISIN_MAP[sym]

    return resolved


class LiveUpstoxScalpingFeed:
    """Connects to Upstox V3 WebSocket and dispatches ticks to LOB, Microstructure, Watchlist & Scalping."""

    def __init__(self, *, env_file: Path | str = REPO_ROOT / ".env") -> None:
        load_environment(env_file)
        self.access_token = os.environ.get("UPSTOX_ACCESS_TOKEN", "").strip()
        raw_mode = os.environ.get("UPSTOX_FEED_MODE", "full").strip().lower() or "full"
        self.mode = validate_lob_feed_mode(raw_mode, scalping_active=True)

        self.symbol_to_key = build_scalping_instrument_map(TRAINING_UNIVERSE_25)
        self.key_to_symbol: dict[str, str] = {v.upper(): k for k, v in self.symbol_to_key.items()}
        self.key_to_symbol[CANONICAL_BENCHMARK_INSTRUMENT_KEY.upper()] = "NIFTY 50"

        self.lob_logger = get_global_lob_logger()
        self.ms_registry = get_global_microstructure_registry()
        self.watchlist_selector = get_global_watchlist_selector()
        self.scalping_manager = get_global_scalping_manager()

        cfg = ScalpingConfig(paper_trading=True)
        self.predictor = ScalpingPredictor.load_default(cfg)

        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.RLock()
        self._symbol_metrics: dict[str, dict[str, float]] = {}
        self._last_rank_ts = 0.0
        self._last_timer_ts = 0.0
        self.ticks_received: int = 0
        self.connected: bool = False
        self.last_error: str | None = None

    def start(self) -> bool:
        if not self.access_token:
            self.last_error = "UPSTOX_ACCESS_TOKEN missing"
            logger.warning("LiveUpstoxScalpingFeed not started: UPSTOX_ACCESS_TOKEN missing")
            return False
        force_second_ws = os.environ.get("STOCK_BOT_FORCE_SECOND_WS", "").strip().lower() in {"1", "true", "yes", "on"}
        if not getattr(self.lob_logger, "is_write_enabled", True) and not force_second_ws:
            self.last_error = "skipped_read_only_lob_owner"
            logger.info(
                "LiveUpstoxScalpingFeed skipped: LOB Parquet writer lock held by another process "
                "(READ_ONLY mode); set STOCK_BOT_FORCE_SECOND_WS=true to override."
            )
            return False
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return True
            self._stop_event.clear()
            self.lob_logger.start()
            self.scalping_manager.start_watchdog()
            self._thread = threading.Thread(
                target=self._run_loop,
                name="upstox-v3-scalping-feed",
                daemon=True,
            )
            self._thread.start()
            return True

    def stop(self) -> None:
        self._stop_event.set()
        self.scalping_manager.stop_watchdog()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=3.0)

    def _run_loop(self) -> None:
        import websocket

        backoff = 2.0
        while not self._stop_event.is_set():
            ws = None
            stream_start_ts = time.monotonic()
            try:
                uri = get_authorized_websocket_uri(self.access_token, timeout_seconds=10.0)
                ws = websocket.create_connection(uri, timeout=10.0)
                instrument_keys = [CANONICAL_BENCHMARK_INSTRUMENT_KEY] + list(self.symbol_to_key.values())
                sub_req = {
                    "guid": str(uuid.uuid4()),
                    "method": "sub",
                    "data": {
                        "mode": self.mode,
                        "instrumentKeys": instrument_keys,
                    },
                }
                ws.send(json.dumps(sub_req).encode("utf-8"), opcode=websocket.ABNF.OPCODE_BINARY)
                self.connected = True
                self.last_error = None
                stream_start_ts = time.monotonic()
                self.scalping_manager.watchdog.record_ws_heartbeat()
                logger.info(
                    "LiveUpstoxScalpingFeed connected (%s mode, %d instruments)",
                    self.mode,
                    len(instrument_keys),
                )

                while not self._stop_event.is_set():
                    try:
                        raw = ws.recv()
                    except websocket.WebSocketTimeoutException:
                        self._maybe_tick_timers()
                        if (time.monotonic() - stream_start_ts) >= 30.0:
                            backoff = 2.0
                        continue
                    if raw is None:
                        break
                    if isinstance(raw, str):
                        continue
                    decoded = decode_feed_message(raw, MarketDataFeedV3_pb2)
                    self._process_decoded_message(decoded)
                    self._maybe_tick_timers()
                    if (time.monotonic() - stream_start_ts) >= 30.0:
                        backoff = 2.0

            except Exception as exc:
                self.connected = False
                self.last_error = str(exc)
                logger.warning("LiveUpstoxScalpingFeed reconnecting after error: %s", exc)
            finally:
                self.connected = False
                if ws is not None:
                    try:
                        ws.close()
                    except Exception:
                        pass

            if not self._stop_event.is_set():
                if (time.monotonic() - stream_start_ts) >= 30.0:
                    backoff = 2.0
                jitter_wait = min(60.0, backoff * random.uniform(0.85, 1.15))
                self._stop_event.wait(jitter_wait)
                backoff = min(60.0, backoff * 2.0)

    def _maybe_tick_timers(self) -> None:
        now = time.monotonic()
        if now - self._last_timer_ts >= 1.0:
            self._last_timer_ts = now
            self.scalping_manager.on_timer(int(time.time() * 1000))
        if now - self._last_rank_ts >= 2.0 and self._symbol_metrics:
            self._last_rank_ts = now
            self._refresh_watchlist()

    def _refresh_watchlist(self) -> None:
        metrics_list: list[PreOpenMetric] = []
        with self._lock:
            items = list(self._symbol_metrics.items())
        for sym, m in items:
            ltp = m.get("ltp", 0.0)
            if ltp <= 0:
                continue
            metrics_list.append(
                PreOpenMetric(
                    symbol=sym,
                    opening_volume=m.get("volume", 1.0),
                    avg_20d_opening_volume=max(1.0, m.get("avg_vol", 1.0)),
                    prev_close=m.get("prev_close", ltp),
                    ltp=ltp,
                    bid1=m.get("bid1", 0.0),
                    ask1=m.get("ask1", 0.0),
                    vwap=m.get("vwap", ltp),
                )
            )
        if metrics_list:
            self.watchlist_selector.rank_and_select(metrics_list)

    def _process_decoded_message(self, decoded: Any) -> None:
        raw_ticks = extract_upstox_v3_ticks(decoded)
        if not raw_ticks:
            return

        active_wl = set(self.watchlist_selector.get_active_symbols(include_nifty=False))
        for raw_tick in raw_ticks:
            clean_sym = self.key_to_symbol.get(raw_tick.symbol.upper(), raw_tick.symbol.upper())
            tick = NormalizedTick(
                symbol=clean_sym,
                timestamp_ms=raw_tick.timestamp_ms,
                ltp=raw_tick.ltp,
                ltq=raw_tick.ltq,
                vtt=raw_tick.vtt,
                bids=raw_tick.bids,
                asks=raw_tick.asks,
                vwap_hint=raw_tick.vwap_hint,
            )
            self.ticks_received += 1
            self.scalping_manager.watchdog.record_ws_heartbeat()

            # 1. Microstructure Engine (Heatmap, DOM, VWAP, Delta/CVD, Events)
            self.ms_registry.ingest_tick(tick)
            ms_eng = self.ms_registry.get_or_create(clean_sym)
            live_vwap = tick.vwap_hint if (tick.vwap_hint and tick.vwap_hint > 0) else ms_eng.vwap

            if clean_sym == "NIFTY 50" or is_benchmark_symbol(clean_sym):
                self.watchlist_selector.update_nifty(tick.ltp, live_vwap)
                self.scalping_manager.update_nifty_state(tick.ltp, live_vwap)
                continue

            # 2. Parquet LOB Logger (non-blocking background write)
            self.lob_logger.enqueue_tick(tick)

            bid1 = tick.bids[0].price if tick.bids else 0.0
            ask1 = tick.asks[0].price if tick.asks else 0.0

            # 3. Update live Watchlist metrics
            with self._lock:
                st = self._symbol_metrics.setdefault(
                    clean_sym,
                    {"prev_close": tick.ltp, "avg_vol": max(1000.0, tick.vtt or tick.ltq or 1000.0)},
                )
                st["ltp"] = tick.ltp
                st["vwap"] = live_vwap
                st["bid1"] = bid1
                st["ask1"] = ask1
                st["volume"] = float(tick.vtt or (st.get("volume", 0.0) + tick.ltq))

            # 4. Scalping Lifecycle & Predictor (strictly PAPER_TRADING=True)
            self.scalping_manager.on_tick(clean_sym, tick.ltp, tick.timestamp_ms, bid1=bid1, ask1=ask1)
            if self.predictor is not None and (not active_wl or clean_sym in active_wl):
                try:
                    signal = self.predictor.predict_tick(tick)
                    if signal.side in ("BUY", "SHORT") and not signal.regime_blocked and not signal.block_reason:
                        self.scalping_manager.on_signal(signal)
                except Exception:
                    pass


_GLOBAL_SCALPING_FEED: LiveUpstoxScalpingFeed | None = None
_GLOBAL_FEED_LOCK = threading.Lock()


def start_live_upstox_scalping_feed() -> None:
    """Start process-wide Upstox V3 WebSocket feed asynchronously (never blocks server startup)."""
    def _boot() -> None:
        global _GLOBAL_SCALPING_FEED
        try:
            with _GLOBAL_FEED_LOCK:
                if _GLOBAL_SCALPING_FEED is None:
                    _GLOBAL_SCALPING_FEED = LiveUpstoxScalpingFeed()
                _GLOBAL_SCALPING_FEED.start()
        except Exception as exc:
            logger.warning("Async Upstox V3 Scalping Feed boot failed: %s", exc)

    threading.Thread(target=_boot, name="upstox-v3-scalping-boot", daemon=True).start()
